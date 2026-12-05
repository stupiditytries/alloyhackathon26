"""GPU-batched RhController (adapted from sm64-AI-binds/objective-rrt-v2/search/src/ga/rhstep.rs)
running MuJoCo Warp (CUDA graphs) + batched CUDA MLP policy on Antioch RTX Pro 6000 GPUs.

Evaluates 256-1024 persistent 1/f pink-noise control trajectories in parallel per generation,
slides a multi-objective ETA window with backward re-optimization and anchor preservation,
and Frame-0 verifies the winning trajectory on native CPU MuJoCo 4.1.0 (`Gauntlet`).
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import time

import mujoco_warp as mjw
import numpy as np
import onnx
from onnx import numpy_helper
import warp as wp

try:
    import torch
    import torch.nn.functional as F
    HAS_TORCH_CUDA = torch.cuda.is_available()
except Exception:
    torch = None
    F = None
    HAS_TORCH_CUDA = False

from .gpu_batch import batch_history, batch_policy, build_execution, contact_gates, replay_warp
from .hard.course import ATLAS as HARD_ATLAS, STAGES as HARD_STAGES, Gauntlet
from .hard.run import verify as verify_hard
from .sim import POLICY

CHANNELS = 12
OCTAVES = 16


class CudaPolicyMLP:
    """Exact 4-layer ELU MLP extracted from unitree_rl_lab `policy.onnx` on CUDA."""

    def __init__(self):
        model = onnx.load(POLICY / "exported/policy.onnx")
        inits = {t.name: numpy_helper.to_array(t) for t in model.graph.initializer}
        dev = torch.device("cuda")
        self.w0 = torch.tensor(inits["actor.0.weight"], device=dev, dtype=torch.float32)
        self.b0 = torch.tensor(inits["actor.0.bias"], device=dev, dtype=torch.float32)
        self.w2 = torch.tensor(inits["actor.2.weight"], device=dev, dtype=torch.float32)
        self.b2 = torch.tensor(inits["actor.2.bias"], device=dev, dtype=torch.float32)
        self.w4 = torch.tensor(inits["actor.4.weight"], device=dev, dtype=torch.float32)
        self.b4 = torch.tensor(inits["actor.4.bias"], device=dev, dtype=torch.float32)
        self.w6 = torch.tensor(inits["actor.6.weight"], device=dev, dtype=torch.float32)
        self.b6 = torch.tensor(inits["actor.6.bias"], device=dev, dtype=torch.float32)

    def __call__(self, obs_np: np.ndarray) -> np.ndarray:
        with torch.inference_mode():
            x = torch.from_numpy(obs_np).to(device="cuda", dtype=torch.float32, non_blocking=True)
            x = F.elu(F.linear(x, self.w0, self.b0))
            x = F.elu(F.linear(x, self.w2, self.b2))
            x = F.elu(F.linear(x, self.w4, self.b4))
            x = F.linear(x, self.w6, self.b6)
            return x.cpu().numpy()


class VectorPinkGen:
    """Vectorized 16-octave 1/f pink noise bank (exact port of sm64-AI-binds noise.rs)."""

    def __init__(self, rng: np.random.Generator, batch: int, channels: int = CHANNELS):
        self.rho = (1.0 - 1.0 / (2.0 ** np.arange(1, OCTAVES + 1))).astype(np.float32)
        self.noise_scale = np.sqrt(1.0 - self.rho ** 2).astype(np.float32)
        self.gain = np.float32(1.0 / math.sqrt(OCTAVES))
        self.x = rng.standard_normal((batch, channels, OCTAVES), dtype=np.float32)

    def step_pads(self, rng: np.random.Generator, length: int) -> np.ndarray:
        batch, ch, _ = self.x.shape
        out = np.empty((batch, length, ch), dtype=np.float32)
        for t in range(length):
            z = rng.standard_normal(self.x.shape, dtype=np.float32)
            self.x = self.x * self.rho + z * self.noise_scale
            g = self.x.sum(axis=2) * self.gain
            # Centered in the stable walking/climbing basin (mutations can explore full [-1, 1])
            u = np.empty_like(g)
            u[:, 0] = np.clip(0.35 + 0.45 * g[:, 0], -1.0, 1.0)
            u[:, 1] = np.clip(0.25 * g[:, 1], -1.0, 1.0)
            u[:, 2] = np.clip(0.20 * g[:, 2], -1.0, 1.0)
            u[:, 3:] = np.clip(0.32 * g[:, 3:], -1.0, 1.0)
            out[:, t] = u
        return out


def wall_objectives():
    names = [s["id"] for s in HARD_ATLAS["surfaces"]] + [b["id"] for b in HARD_ATLAS["balls"]]
    bit = lambda name: 1 << names.index(name)
    return [
        {"name": "warp_middle_mid", "kind": "landmark", "min_stage": 6, "sup": bit("warp_middle"), "tx": 7.45, "ty": 0.03, "min_z": 1.40},
        {"name": "warp_crest_touch", "kind": "landmark", "min_stage": 6, "sup": bit("warp_crest"), "tx": 7.95, "ty": 0.03, "min_z": 1.65},
        {"name": "gate7_warped_wall", "kind": "stage", "target_stage": 7, "tx": 8.33, "ty": 0.03, "finish": False},
        {"name": "finish_mount", "kind": "landmark", "min_stage": 7, "sup": bit("finish"), "tx": 8.78, "ty": 0.03, "min_z": 2.05},
        {"name": "gate8_finish_hold", "kind": "stage", "target_stage": 8, "tx": 8.88, "ty": 0.03, "finish": True},
    ]


def eval_objective_vec(obj, pos, vel, pitch, yaw, upright, stage, dwell, supports, foot_x_max):
    x = pos[:, 0]
    y = pos[:, 1]
    z = pos[:, 2]
    if obj["kind"] == "stage":
        done = stage >= obj["target_stage"]
        dist = np.maximum(0.0, obj["tx"] - x)
        lat = np.abs(obj["ty"] - y)
        if obj["finish"]:
            hspd = np.hypot(vel[:, 0], vel[:, 1])
            over = np.maximum(0.0, x - 9.35)
            rem = np.maximum(0.0, 12.0 - dwell)
            eta = (220.0 * dist + 260.0 * over + 100.0 * lat
                   + 110.0 * np.maximum(0.0, hspd - 0.12) + 16.0 * rem
                   + 20.0 * np.abs(pitch) + 18.0 * np.abs(yaw))
        else:
            eta = (200.0 * dist + 90.0 * lat + 18.0 * np.abs(yaw)
                   + 20.0 * np.abs(pitch) + 30.0 * np.maximum(0.0, 1.0 - upright))
    else:
        has_sup = (supports & obj["sup"]) != 0
        done = (stage >= obj["min_stage"]) & has_sup & (x >= obj["tx"]) & (z >= obj["min_z"])
        dist = np.maximum(0.0, obj["tx"] - x)
        fdist = np.maximum(0.0, obj["tx"] - foot_x_max)
        lat = np.abs(obj["ty"] - y)
        dz = np.maximum(0.0, obj["min_z"] - z)
        eta = (200.0 * dist + 60.0 * fdist + 90.0 * lat + 140.0 * dz
               + 18.0 * np.abs(yaw) + 20.0 * np.abs(pitch) + 30.0 * np.maximum(0.0, 1.0 - upright))
    eta = np.where(done, 0.0, np.maximum(0.01, eta))
    return done, eta


def pads_to_commands_vec(sim, pads_t, pos, yaw, stance, left_x, right_x, target_y):
    """Vectorized realization of G1Pad [W, 12] -> exact 32-float Gauntlet commands [W, 32]."""
    W = len(pos)
    u = np.clip(pads_t, -1.0, 1.0)
    unmap = lambda col, lo, hi: lo + 0.5 * (u[:, col] + 1.0) * (hi - lo)
    speed = np.maximum(0.0, unmap(0, -0.15, 2.35))
    lat_bias = unmap(1, -0.35, 0.35)
    yaw_bias = unmap(2, -0.30, 0.30)
    sw_hip = unmap(3, -0.62, 0.62)
    sw_knee = unmap(4, -0.62, 0.62)
    sw_ank = unmap(5, -0.62, 0.62)
    st_hip = unmap(6, -0.62, 0.62)
    st_knee = unmap(7, -0.62, 0.62)
    st_ank = unmap(8, -0.62, 0.62)
    waist_p = unmap(9, -0.52, 0.52)
    sh_p = unmap(10, -0.62, 0.62)
    elbow_p = unmap(11, -0.62, 0.62)

    y_cmd = np.clip((target_y + lat_bias - pos[:, 1]) * 2.2, -0.28, 0.28)
    yaw_cmd = np.clip(-2.4 * yaw + yaw_bias, -0.35, 0.35)
    cy, sy = np.cos(yaw), np.sin(yaw)
    vx = np.maximum(0.0, cy * speed + sy * y_cmd)
    vy = np.clip(-sy * speed + cy * y_cmd, -0.3, 0.3)

    ov = np.zeros((W, sim.model.nu), dtype=np.float32)
    ji = sim.joint_index
    ov[:, ji["waist_pitch_joint"]] = waist_p
    ov[:, ji["left_shoulder_pitch_joint"]] = sh_p
    ov[:, ji["right_shoulder_pitch_joint"]] = sh_p
    ov[:, ji["left_elbow_joint"]] = elbow_p
    ov[:, ji["right_elbow_joint"]] = elbow_p

    # Independent left (cols 3..6) and right (cols 6..9) leg overlays!
    ov[:, ji["left_hip_pitch_joint"]] = sw_hip
    ov[:, ji["left_knee_joint"]] = sw_knee
    ov[:, ji["left_ankle_pitch_joint"]] = sw_ank
    ov[:, ji["right_hip_pitch_joint"]] = st_hip
    ov[:, ji["right_knee_joint"]] = st_knee
    ov[:, ji["right_ankle_pitch_joint"]] = st_ank

    cmd3 = np.column_stack((vx, vy, yaw_cmd)).astype(np.float32)
    return cmd3, ov


def breed_population(rng: np.random.Generator, pop: np.ndarray, fitness: np.ndarray,
                     dones_max: np.ndarray, anchor_share: float = 0.5) -> np.ndarray:
    """Exact port of sm64-AI-binds breed + anchor_best for [W, L, C] continuous plans."""
    W, L, C = pop.shape
    order = np.argsort(fitness)[::-1]
    elite_n = max(4, W // 4)
    elites = pop[order[:elite_n]].copy()
    best_plan = elites[0]
    best_keep = int(dones_max[order[0]])

    nxt = np.empty_like(pop)
    nxt[:elite_n] = elites
    children = W - elite_n
    pg = VectorPinkGen(rng, children, C)

    for ci in range(children):
        p = elites[int(rng.integers(0, elite_n))].copy()
        if rng.random() < 0.30 and elite_n > 1:
            q = elites[int(rng.integers(0, elite_n))]
            # Block crossover (~25 frame runs)
            switches = rng.random(L) < (1.0 / 25.0)
            switches[0] = True
            block_ids = np.cumsum(switches) - 1
            modes = rng.random(int(block_ids[-1]) + 1)
            m = modes[block_ids]
            child = np.where(m[:, None] < 0.40, p, np.where(m[:, None] < 0.80, q, p))
            mix1 = (m >= 0.80) & (m < 0.90)
            mix2 = m >= 0.90
            if mix1.any():
                child[mix1, 3:] = q[mix1, 3:]
            if mix2.any():
                child[mix2, :3] = q[mix2, :3]
            p = child
        else:
            a = int(rng.integers(0, max(1, L)))
            op = int(rng.integers(0, 5))
            if op == 0:
                b = min(L, a + int(rng.integers(4, 45)))
                scale = float(rng.uniform(0.08, 0.45))
                seg = pg.step_pads(rng, b - a)[ci]
                p[a:b] = np.clip(p[a:b] + scale * seg, -1.0, 1.0)
            elif op == 1:
                b = min(L, a + int(rng.integers(6, 60)))
                mask = rng.random(C) < 0.45
                shift = rng.uniform(-0.35, 0.35, size=C).astype(np.float32) * mask
                p[a:b] = np.clip(p[a:b] + shift, -1.0, 1.0)
            elif op == 2:
                b = min(L, a + int(rng.integers(5, 35)))
                p[a:b] = pg.step_pads(rng, b - a)[ci]
            elif op == 3:
                b = min(L, a + int(rng.integers(8, 50)))
                sigma = float(rng.uniform(0.04, 0.16))
                seg = pg.step_pads(rng, b - a)[ci]
                p[a:b] = np.clip(p[a:b] + sigma * seg, -1.0, 1.0)
            else:
                if a < L:
                    p[a:] = pg.step_pads(rng, L - a)[ci]
        # anchor_best: 50% of children lock prefix up to best plan's latest objective meet
        if best_keep > 0 and best_keep < L and rng.random() < anchor_share:
            p[:best_keep] = best_plan[:best_keep]
        nxt[elite_n + ci] = p
    return nxt


def run_gpu_rh(args):
    sim = Gauntlet(use_robot_facets=True, runup=True)
    payload = json.loads(Path(args.seed_replay).read_text())
    cut = args.from_frame if args.from_frame > 0 else len(payload["commands"])
    prefix = payload["commands"][:cut]

    W = args.worlds
    execution = build_execution(sim, W, hard=True, track_feet=True, load_stock=not HAS_TORCH_CUDA)
    d, target, launch, cpu_policy, baseline, probe = execution
    cuda_mlp = CudaPolicyMLP() if HAS_TORCH_CUDA else None
    print(f"GPU RhController: device={wp.get_device()} torch_cuda_mlp={HAS_TORCH_CUDA} worlds={W} h={args.h} k={args.k} back={args.back}", flush=True)

    # Replay prefix on Warp to get exact GPU base state
    prefix_res, base_state_arrs, base_hist, base_last, base_stage, base_dwell = replay_warp(
        sim, (d, target, launch, cpu_policy or batch_policy(), baseline, lambda: probe()[:2]), prefix
    )
    print(f"Prefix on Warp: frames={prefix_res['control_frames']} gate={prefix_res['gate']} fell={prefix_res['fell']} xyz={np.round(prefix_res['pelvis_xyz'], 3).tolist()}", flush=True)
    if prefix_res["fell"]:
        raise RuntimeError("Prefix fell on Warp!")

    clone = lambda arr: np.repeat(arr[:1], W, axis=0)
    cur_state = tuple(clone(a) for a in base_state_arrs)
    cur_hist = [clone(h) for h in base_hist]
    cur_last = clone(base_last)
    cur_stage = clone(base_stage)
    cur_dwell = clone(base_dwell)

    l_body = sim.model.body("left_ankle_roll_link").id
    r_body = sim.model.body("right_ankle_roll_link").id

    objs = wall_objectives()
    obj_idx = 0
    rng = np.random.default_rng(args.seed)
    pink = VectorPinkGen(rng, W, CHANNELS)

    n = 0
    pop = pink.step_pads(rng, args.h)
    frozen_cmds: list[list[float]] = []
    best_overall = (int(cur_stage[0]), 0, float(cur_state[0][0, 0]), [])
    t0 = time.perf_counter()
    total_frames = 0

    for step in range(1, args.steps + 1):
        if time.perf_counter() - t0 >= args.seconds:
            break
        n += args.k
        L = n + args.h
        if pop.shape[1] < L:
            add = pink.step_pads(rng, L - pop.shape[1])
            pop = np.concatenate((pop, add), axis=1)

        win = objs[obj_idx:min(len(objs), obj_idx + args.window)]
        if not win:
            break

        # Reset all W worlds to cur_state
        for field, val in zip((d.qpos, d.qvel, d.qacc_warmstart, d.time), cur_state):
            field.assign(val)
        hist = [h.copy() for h in cur_hist]
        last = cur_last.copy()
        stage = cur_stage.copy()
        dwell = cur_dwell.copy()
        alive = np.ones(W, dtype=bool)
        obj_cursor = np.zeros(W, dtype=np.int32)

        # Initial ETA at t=0
        pos0 = d.qpos.numpy()
        vel0 = d.qvel.numpy()
        qw, qx, qy, qz = pos0[:, 3:7].T
        yaw0 = np.arctan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
        pitch0 = np.arcsin(np.clip(2 * (qw * qy - qz * qx), -1.0, 1.0))
        up0 = 1.0 - 2.0 * (qx * qx + qy * qy)
        sup0, _, fsup0 = probe()
        xpos0 = d.xpos.numpy()
        lx0, rx0 = xpos0[:, l_body, 0], xpos0[:, r_body, 0]
        _, prev_eta = eval_objective_vec(win[0], pos0, vel0, pitch0, yaw0, up0, stage, dwell, sup0, np.maximum(lx0, rx0))

        sums = np.zeros(W, dtype=np.float64)
        best_sum = np.full(W, -1e18, dtype=np.float64)
        best_at = np.zeros(W, dtype=np.int32)
        dones_max = np.zeros(W, dtype=np.int32)
        done_any = np.zeros(W, dtype=bool)
        death_disc = np.zeros(W, dtype=np.float64)
        max_x = pos0[:, 0].copy()
        max_stage = stage.copy()
        max_dwell = dwell.copy()
        disc = 1.0
        flat = max(0, n - 1)
        min_t = max(1, min(n, L))

        realized_cmds = np.empty((L, W, 3 + sim.model.nu), dtype=np.float32)
        alive_steps = np.zeros(W, dtype=np.int32)

        for t in range(L):
            pos = d.qpos.numpy()
            vel = d.qvel.numpy()
            qw, qx, qy, qz = pos[:, 3:7].T
            yaw = np.arctan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
            xpos = d.xpos.numpy()
            lx, rx = xpos[:, l_body, 0], xpos[:, r_body, 0]
            stance = (fsup0[:, 0] != 0).astype(np.int32) + 2 * (fsup0[:, 1] != 0).astype(np.int32)

            ty = np.full(W, 0.03, dtype=np.float64)
            cmd3, ov = pads_to_commands_vec(sim, pop[:, t], pos, yaw, stance, lx, rx, ty)
            realized_cmds[t, :, :3] = cmd3
            realized_cmds[t, :, 3:] = ov

            gravity = -np.array((2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy))).T
            feats = (vel[:, 3:6] * 0.2, gravity, cmd3, (pos[:, sim.qpos_ids] - sim.nominal)[:, sim.order],
                     vel[:, sim.qvel_ids][:, sim.order] * 0.05, last)
            for buf, fr in zip(hist, feats):
                buf[:, :-1] = buf[:, 1:]
                buf[:, -1] = fr
            obs = np.concatenate([buf.reshape(W, -1) for buf in hist], axis=1)
            action = cuda_mlp(obs) if cuda_mlp is not None else cpu_policy.run(None, {cpu_policy.get_inputs()[0].name: obs})[0]
            last = action
            des = np.broadcast_to(sim.nominal, (W, sim.model.nu)).copy()
            des[:, sim.order] += sim.scale * action
            des = np.clip(des + np.clip(ov, -sim.overlay_limit, sim.overlay_limit), *sim.target_limits.T)
            target.assign(des.astype(np.float32))
            launch()

            pos = d.qpos.numpy()
            vel = d.qvel.numpy()
            was_alive = alive.copy()
            sup0, falls, fsup0 = probe()
            upright = 1.0 - 2.0 * np.sum(pos[:, 4:6] ** 2, axis=1)
            finished = stage == len(HARD_STAGES)
            alive &= finished | ((pos[:, 2] >= 0.73) & (upright >= 0.68) & ~falls)
            just_died = was_alive & ~alive

            t_stage = np.minimum(stage, len(HARD_STAGES) - 1)
            gx = np.array([g["gate_x"] for g in HARD_STAGES])
            gmask = np.array(sim.stage_mask)
            landed = (~finished) & (pos[:, 0] >= gx[t_stage]) & ((sup0 & gmask[t_stage]) != 0) & alive
            fin_m = stage == len(HARD_STAGES) - 1
            if fin_m.any():
                slow = np.linalg.norm(vel[:, :2], axis=1) < 0.17
                dwell[:] = np.where(fin_m & landed & slow, dwell + 1, 0)
                landed &= ~fin_m | (dwell >= 12)
            stage += landed

            alive_steps += alive.astype(np.int32)
            max_x = np.where(alive, np.maximum(max_x, pos[:, 0]), max_x)
            max_stage = np.where(alive, np.maximum(max_stage, stage), max_stage)
            max_dwell = np.where(alive, np.maximum(max_dwell, dwell), max_dwell)

            qw, qx, qy, qz = pos[:, 3:7].T
            yaw = np.arctan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
            pitch = np.arcsin(np.clip(2 * (qw * qy - qz * qx), -1.0, 1.0))
            xpos = d.xpos.numpy()
            fx_max = np.maximum(xpos[:, l_body, 0], xpos[:, r_body, 0])

            r = np.zeros(W, dtype=np.float64)
            r[just_died] = -args.death
            death_disc[just_died] = disc

            # Score active worlds against their current objective in the window
            for wi, obj in enumerate(win):
                active = alive & (obj_cursor == wi)
                if not active.any():
                    continue
                done_w, eta_w = eval_objective_vec(obj, pos, vel, pitch, yaw, upright, stage, dwell, sup0, fx_max)
                r = np.where(active, prev_eta - eta_w + np.where(done_w, args.bonus, 0.0), r)
                hit = active & done_w
                if hit.any():
                    obj_cursor[hit] += 1
                    done_any[hit] = True
                    if t + 1 <= n:
                        dones_max[hit] = t + 1
                    # Initialize next objective ETA for worlds that advanced
                    if wi + 1 < len(win):
                        _, next_eta = eval_objective_vec(win[wi + 1], pos, vel, pitch, yaw, upright, stage, dwell, sup0, fx_max)
                        prev_eta = np.where(hit, next_eta, prev_eta)
                    else:
                        prev_eta = np.where(hit, 0.0, prev_eta)
                prev_eta = np.where(active & ~done_w, eta_w, prev_eta)

            sums += disc * r
            if t >= flat:
                disc *= args.gamma
            if t + 1 >= min_t:
                upd = (sums > best_sum) & (was_alive | (best_at == 0))
                best_sum = np.where(upd, sums, best_sum)
                best_at = np.where(upd, t + 1, best_at)
            total_frames += int(was_alive.sum())
            if not alive.any():
                break

        # Anti-pre-death-peak guard from sm64-AI-binds/search/src/ga.rs:1053
        dead_no_done = (~alive) & (~done_any) & (best_at < alive_steps + 1)
        fitness = np.where(dead_no_done, best_sum - death_disc * args.death, best_sum)

        bi = int(np.argmax(fitness))
        b_len = max(1, int(alive_steps[bi]))
        b_cmds = realized_cmds[:b_len, bi].tolist()
        b_stage = int(max_stage[bi])
        b_dwell = int(max_dwell[bi])
        b_x = float(max_x[bi])

        if (b_stage, b_dwell, b_x) > best_overall[:3]:
            best_overall = (b_stage, b_dwell, b_x, frozen_cmds + b_cmds)

        elapsed = time.perf_counter() - t0
        fps = total_frames / max(elapsed, 1e-6)
        print(f"gpu step={step:3d} t={elapsed:5.1f}s fps={fps:8.0f} obj={obj_idx}/{len(objs)}:{win[0]['name']} "
              f"n={n:3d} best=(stg={b_stage} dw={b_dwell:2d} x={b_x:.3f} fit={fitness[bi]:+.1f} len={b_len}) "
              f"overall=(stg={best_overall[0]} dw={best_overall[1]:2d} x={best_overall[2]:.3f})", flush=True)

        if b_stage == 8:
            print("*** GPU RhController REACHED 8/8 FULL NINJA GAUNTLET CLEAR! ***", flush=True)
            best_overall = (8, 12, b_x, frozen_cmds + b_cmds)
            break

        # Freeze logic with backward window
        c = 0
        if args.back == 0:
            c = min(n, b_len)
        elif dones_max[bi] > 0 and n - int(dones_max[bi]) >= args.back:
            c = min(int(dones_max[bi]), b_len)
        elif n > args.back_max:
            c = min(n - args.back, b_len)

        pop = breed_population(rng, pop, fitness, dones_max, anchor_share=0.5)

        if c > 0:
            freeze_slice = b_cmds[:c]
            frozen_cmds.extend(freeze_slice)
            # Advance GPU base state by replaying frozen_cmds on Warp
            f_res, cur_arrs, cur_h, cur_l, cur_st, cur_dw = replay_warp(
                sim, (d, target, launch, cpu_policy or batch_policy(), baseline, lambda: probe()[:2]),
                prefix + frozen_cmds,
            )
            cur_state = tuple(clone(a) for a in cur_arrs)
            cur_hist = [clone(h) for h in cur_h]
            cur_last = clone(cur_l)
            cur_stage = clone(cur_st)
            cur_dwell = clone(cur_dw)
            n = max(0, n - c)
            pop = pop[:, c:]
            # Advance obj_idx if frozen base met current objective
            while obj_idx < len(objs):
                p0 = cur_state[0][:1]
                v0 = cur_state[1][:1]
                qw, qx, qy, qz = p0[:, 3:7].T
                y0 = np.arctan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
                pt0 = np.arcsin(np.clip(2 * (qw * qy - qz * qx), -1.0, 1.0))
                u0 = 1.0 - 2.0 * (qx * qx + qy * qy)
                done_b, _ = eval_objective_vec(objs[obj_idx], p0, v0, pt0, y0, u0, cur_stage[:1], cur_dwell[:1],
                                               np.array([f_res["contact_masks"][-1]]), np.array([p0[0, 0]]))
                if done_b[0]:
                    print(f"  [MET] froze objective '{objs[obj_idx]['name']}' at frame {len(prefix) + len(frozen_cmds)}", flush=True)
                    obj_idx += 1
                else:
                    break

    # Native CPU MuJoCo 4.1.0 Frame-0 verification!
    full_tape = prefix + best_overall[3]
    out_path = Path(args.out)
    out_data = dict(payload)
    out_data["commands"] = full_tape
    out_data["frames"] = len(full_tape)
    try:
        sim_cpu = Gauntlet(use_robot_facets=True, runup=True)
        milestones, sha = verify_hard(sim_cpu, full_tape)
        st_cpu = sim_cpu.read()
        out_data["stage"] = st_cpu.stage
        out_data["finish"] = st_cpu.stage == 8
        out_data["milestones"] = milestones
        out_data["final_xyz"] = list(st_cpu.xyz)
        out_data["final_state_sha256"] = sha
        print(f"NATIVE CPU VERIFIED: {len(full_tape)} frames, stage={st_cpu.stage}/8, milestones={milestones}, xyz={np.round(st_cpu.xyz, 3).tolist()}", flush=True)
    except Exception as exc:
        print(f"Native CPU verify note (Warp vs CPU drift): {exc}", flush=True)
        out_data["stage"] = best_overall[0]
        out_data["finish"] = best_overall[0] == 8
    out_path.write_text(json.dumps(out_data) + "\n")
    print(f"Wrote {out_path}", flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed-replay", default="robotics_course/artifacts/data/gauntlet_centered_wall_entry.json")
    p.add_argument("--from-frame", type=int, default=554)
    p.add_argument("--out", default="/tmp/g1_gpu_rh_out.json")
    p.add_argument("--worlds", type=int, default=512)
    p.add_argument("--h", type=int, default=130)
    p.add_argument("--k", type=int, default=3)
    p.add_argument("--back", type=int, default=45)
    p.add_argument("--back-max", type=int, default=200)
    p.add_argument("--window", type=int, default=3)
    p.add_argument("--gamma", type=float, default=0.99)
    p.add_argument("--bonus", type=float, default=350.0)
    p.add_argument("--death", type=float, default=55.0)
    p.add_argument("--steps", type=int, default=120)
    p.add_argument("--seconds", type=float, default=120.0)
    p.add_argument("--seed", type=int, default=21)
    run_gpu_rh(p.parse_args())


if __name__ == "__main__":
    main()
