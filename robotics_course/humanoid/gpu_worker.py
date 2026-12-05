"""Persistent CUDA GPU batch evaluator sidecar for Rust `g1-oss2-gpu` RhController.

Runs on Antioch RTX Pro 6000 using MuJoCo Warp (CUDA Graph ScopedCapture) +
exact 4-layer ELU MLP extracted from `policy.onnx` on CUDA.

Fixes & upgrades:
- Initializes GPU worlds from EXACT FP64 CPU `Gauntlet` prefix state (zero FP32 ball drift!).
- EMA low-pass smoothing on per-frame controls (`alpha=0.28`) + smoothness penalty for fluid motion.
- Optional buzzer button + victory light + sideways punching wall support.
- Clamps `min_t` to `alive_steps` so fitness never collapses to -1e18.
- Emits Godfather Secret #8 live physics diagnostics on stderr for the best rollout.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import struct
import sys

# Reserve fd 1 exclusively for binary Rust<->GPU protocol; route Warp/PyTorch banners to stderr!
_PROTO_FD = os.dup(1)
os.dup2(2, 1)
sys.stdout = sys.stderr
_PROTO_OUT = os.fdopen(_PROTO_FD, "wb", buffering=0)

import numpy as np
import warp as wp

from .gpu_batch import batch_policy, build_execution
from .gpu_rh import (
    CHANNELS,
    HAS_TORCH_CUDA,
    CudaPolicyMLP,
    eval_objective_vec,
    pads_to_commands_vec,
    wall_objectives,
)
from .hard.course import ATLAS as HARD_ATLAS, STAGES as HARD_STAGES, Gauntlet


def read_exact(stream, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            raise EOFError("pipe closed")
        buf.extend(chunk)
    return bytes(buf)


def cpu_state_to_gpu_arrays(sim: Gauntlet, W: int):
    """Clone exact FP64 CPU MuJoCo state + policy history into W parallel GPU worlds."""
    qpos = np.repeat(sim.data.qpos[None].astype(np.float32), W, axis=0)
    qvel = np.repeat(sim.data.qvel[None].astype(np.float32), W, axis=0)
    qacc = np.repeat(sim.data.qacc_warmstart[None].astype(np.float32), W, axis=0)
    t_arr = np.full((W,), float(sim.data.time), dtype=np.float32)
    hist = [np.repeat(np.stack(term)[None].astype(np.float32), W, axis=0) for term in sim.history]
    last = np.repeat(sim.last_action[None].astype(np.float32), W, axis=0)
    stage = np.full((W,), int(sim.stage), dtype=np.int32)
    dwell = np.full((W,), int(sim.dwell), dtype=np.int32)
    return (qpos, qvel, qacc, t_arr), hist, last, stage, dwell


def main():
    stdin = sys.stdin.buffer
    stdout = _PROTO_OUT

    cfg_line = stdin.readline()
    if not cfg_line:
        return
    cfg = json.loads(cfg_line.decode("utf-8"))

    W = int(cfg["worlds"])
    gamma = float(cfg["gamma"])
    bonus = float(cfg["bonus"])
    death = float(cfg["death"])
    window_size = int(cfg["window"])
    seed_replay = cfg["seed_replay"]
    from_frame = int(cfg["from_frame"])
    use_buzzer = bool(cfg.get("buzzer", False))
    use_punch = bool(cfg.get("punch_wall", False))
    ema_alpha = float(cfg.get("ema_alpha", 0.30))
    smooth_w = float(cfg.get("smooth_weight", 16.0))

    sim = Gauntlet(use_robot_facets=True, runup=True, buzzer=use_buzzer, punch_wall=use_punch)
    payload = json.loads(Path(seed_replay).read_text())
    cut = from_frame if from_frame > 0 else len(payload["commands"])
    prefix = payload["commands"][:cut]

    # Step prefix on EXACT FP64 CPU MuJoCo (takes ~0.25s, ZERO ball-contact drift!)
    sim.reset()
    for cmd in prefix:
        st = sim.step(cmd)
        if st.fallen:
            raise RuntimeError(f"CPU prefix fell before frame {cut}")

    execution = build_execution(sim, W, hard=True, track_feet=True, load_stock=not HAS_TORCH_CUDA)
    d, target, launch, cpu_policy, _baseline, probe = execution
    cuda_mlp = CudaPolicyMLP() if HAS_TORCH_CUDA else None

    cur_state, cur_hist, cur_last, cur_stage, cur_dwell = cpu_state_to_gpu_arrays(sim, W)

    l_body = sim.model.body("left_ankle_roll_link").id
    r_body = sim.model.body("right_ankle_roll_link").id
    hand_ids = [sim.model.body(f"{side}_wrist_pitch_link").id for side in ("left", "right")]
    bz_cfg = HARD_ATLAS.get("buzzer", {})
    bz_xyz = np.array([bz_cfg.get("x", 9.32) - 0.02, bz_cfg.get("y", 0.03),
                       bz_cfg.get("base_z", 1.41) + bz_cfg.get("pedestal_height", 0.68) + 0.055], dtype=np.float64)
    gx = np.array([g["gate_x"] for g in HARD_STAGES], dtype=np.float64)
    gmask = np.array(sim.stage_mask, dtype=np.int32)
    objs = wall_objectives()
    if use_buzzer:
        objs.append({"name": "buzzer_press", "kind": "buzzer", "tx": float(bz_xyz[0]), "ty": float(bz_xyz[1])})

    frozen_tape = list(prefix)
    step_counter = 0

    ready_info = {
        "status": "READY",
        "device": str(wp.get_device()),
        "torch_cuda_mlp": HAS_TORCH_CUDA,
        "worlds": W,
        "prefix_frames": len(prefix),
        "prefix_gate": int(sim.stage),
        "prefix_xyz": list(sim.read().xyz),
        "buzzer": use_buzzer,
        "punch_wall": use_punch,
    }
    stdout.write((json.dumps(ready_info) + "\n").encode("utf-8"))
    stdout.flush()

    while True:
        hdr = stdin.read(4)
        if not hdr or len(hdr) < 4:
            break
        (op,) = struct.unpack("<I", hdr)
        if op == 0:
            break
        elif op == 1:
            step_counter += 1
            w_in, L, min_k, flat, obj_idx = struct.unpack("<5I", read_exact(stdin, 20))
            raw_pads = read_exact(stdin, w_in * L * CHANNELS * 4)
            pads_in = np.frombuffer(raw_pads, dtype=np.float32).reshape(w_in, L, CHANNELS)
            if w_in < W:
                pads = np.empty((W, L, CHANNELS), dtype=np.float32)
                pads[:w_in] = pads_in
                pads[w_in:] = pads_in[-1:]
            else:
                pads = pads_in[:W]

            # Apply smooth EMA low-pass filter along time so movements are fluid & natural!
            if ema_alpha < 0.99:
                smooth = np.empty_like(pads)
                smooth[:, 0] = pads[:, 0]
                a = np.float32(ema_alpha)
                b_a = np.float32(1.0 - ema_alpha)
                for t in range(1, L):
                    smooth[:, t] = a * pads[:, t] + b_a * smooth[:, t - 1]
                pads = smooth

            win = objs[obj_idx:min(len(objs), obj_idx + window_size)]
            for field, val in zip((d.qpos, d.qvel, d.qacc_warmstart, d.time), cur_state):
                field.assign(val)
            hist = [h.copy() for h in cur_hist]
            last = cur_last.copy()
            stage = cur_stage.copy()
            dwell = cur_dwell.copy()
            buzzer_hit = np.zeros(W, dtype=bool)
            alive = np.ones(W, dtype=bool)
            obj_cursor = np.zeros(W, dtype=np.int32)

            pos0 = d.qpos.numpy()
            vel0 = d.qvel.numpy()
            qw, qx, qy, qz = pos0[:, 3:7].T
            yaw0 = np.arctan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
            pitch0 = np.arcsin(np.clip(2 * (qw * qy - qz * qx), -1.0, 1.0))
            up0 = 1.0 - 2.0 * (qx * qx + qy * qy)
            sup0, _, fsup0 = probe()
            xpos0 = d.xpos.numpy()
            lx0, rx0 = xpos0[:, l_body, 0], xpos0[:, r_body, 0]
            _, prev_eta = eval_objective_vec(
                win[0], pos0, vel0, pitch0, yaw0, up0, stage, dwell, sup0, np.maximum(lx0, rx0)
            )

            sums = np.zeros(W, dtype=np.float64)
            best_sum = np.full(W, -1e18, dtype=np.float64)
            best_at = np.zeros(W, dtype=np.int32)
            dones_max = np.zeros(W, dtype=np.int32)
            first_done = np.full(W, 0xFFFFFFFF, dtype=np.uint32)
            done_any = np.zeros(W, dtype=bool)
            done_all = np.zeros(W, dtype=bool)
            death_disc = np.zeros(W, dtype=np.float64)
            max_x = pos0[:, 0].copy()
            max_stage = stage.copy()
            max_dwell = dwell.copy()
            alive_steps = np.zeros(W, dtype=np.int32)
            stepped_total = np.zeros(W, dtype=np.int32)
            disc = 1.0
            min_t = max(1, min(min_k, L))

            realized_cmds = np.empty((L, W, 3 + sim.model.nu), dtype=np.float32)

            for t in range(L):
                pos = d.qpos.numpy()
                vel = d.qvel.numpy()
                qw, qx, qy, qz = pos[:, 3:7].T
                yaw = np.arctan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
                xpos = d.xpos.numpy()
                lx, rx = xpos[:, l_body, 0], xpos[:, r_body, 0]
                stance = (fsup0[:, 0] != 0).astype(np.int32) + 2 * (fsup0[:, 1] != 0).astype(np.int32)

                ty = np.full(W, 0.03, dtype=np.float64)
                cmd3, ov = pads_to_commands_vec(sim, pads[:, t], pos, yaw, stance, lx, rx, ty)
                realized_cmds[t, :, :3] = cmd3
                realized_cmds[t, :, 3:] = ov

                gravity = -np.array((2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy))).T
                feats = (
                    vel[:, 3:6] * 0.2,
                    gravity,
                    cmd3,
                    (pos[:, sim.qpos_ids] - sim.nominal)[:, sim.order],
                    vel[:, sim.qvel_ids][:, sim.order] * 0.05,
                    last,
                )
                for buf, fr in zip(hist, feats):
                    buf[:, :-1] = buf[:, 1:]
                    buf[:, -1] = fr
                obs = np.concatenate([buf.reshape(W, -1) for buf in hist], axis=1)
                action = (
                    cuda_mlp(obs)
                    if cuda_mlp is not None
                    else cpu_policy.run(None, {cpu_policy.get_inputs()[0].name: obs})[0]
                )
                last = action
                des = np.broadcast_to(sim.nominal, (W, sim.model.nu)).copy()
                des[:, sim.order] += sim.scale * action
                des = np.clip(des + np.clip(ov, -sim.overlay_limit, sim.overlay_limit), *sim.target_limits.T)
                target.assign(des.astype(np.float32))
                launch()

                pos = d.qpos.numpy()
                vel = d.qvel.numpy()
                was_active = alive & ~done_all
                stepped_total += was_active.astype(np.int32)
                sup0, falls, fsup0 = probe()
                upright = 1.0 - 2.0 * np.sum(pos[:, 4:6] ** 2, axis=1)
                finished = stage == len(HARD_STAGES)
                alive &= finished | ((pos[:, 2] >= 0.73) & (upright >= 0.68) & ~falls)
                just_died = was_active & ~alive

                xpos = d.xpos.numpy()
                if use_buzzer:
                    d_l = np.linalg.norm(xpos[:, hand_ids[0]] - bz_xyz, axis=1)
                    d_r = np.linalg.norm(xpos[:, hand_ids[1]] - bz_xyz, axis=1)
                    hand_dist = np.minimum(d_l, d_r)
                    buzzer_hit |= alive & (hand_dist <= 0.19)
                else:
                    hand_dist = np.full(W, 9.99)

                t_stage = np.minimum(stage, len(HARD_STAGES) - 1)
                landed = (~finished) & (pos[:, 0] >= gx[t_stage]) & ((sup0 & gmask[t_stage]) != 0) & alive
                fin_m = stage == len(HARD_STAGES) - 1
                if fin_m.any():
                    slow = np.linalg.norm(vel[:, :2], axis=1) < 0.17
                    dwell[:] = np.where(fin_m & landed & slow, dwell + 1, 0)
                    landed &= ~fin_m | ((dwell >= 12) & ((not use_buzzer) | buzzer_hit))
                stage += landed

                alive_steps += (alive & ~done_all).astype(np.int32)
                max_x = np.where(alive, np.maximum(max_x, pos[:, 0]), max_x)
                max_stage = np.where(alive, np.maximum(max_stage, stage), max_stage)
                max_dwell = np.where(alive, np.maximum(max_dwell, dwell), max_dwell)

                qw, qx, qy, qz = pos[:, 3:7].T
                yaw = np.arctan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
                pitch = np.arcsin(np.clip(2 * (qw * qy - qz * qx), -1.0, 1.0))
                fx_max = np.maximum(xpos[:, l_body, 0], xpos[:, r_body, 0])

                # Smoothness regularization (penalize control jerk + wild torso spin)
                if t > 0:
                    du = pads[:, t] - pads[:, t - 1]
                    jerk = np.sum(du * du, axis=1)
                else:
                    jerk = np.zeros(W, dtype=np.float64)
                ang_pen = np.linalg.norm(vel[:, 3:6], axis=1)

                r = np.zeros(W, dtype=np.float64)
                r[just_died] = -death
                death_disc[just_died] = disc

                for wi, obj in enumerate(win):
                    act = alive & ~done_all & (obj_cursor == wi)
                    if not act.any():
                        continue
                    if obj["kind"] == "buzzer":
                        done_w = buzzer_hit
                        eta_w = np.where(done_w, 0.0, 220.0 * hand_dist + 40.0 * np.abs(pos[:, 1] - 0.03))
                    else:
                        done_w, eta_w = eval_objective_vec(obj, pos, vel, pitch, yaw, upright, stage, dwell, sup0, fx_max)
                    smooth_pen = smooth_w * jerk + 0.55 * ang_pen
                    r = np.where(act, prev_eta - eta_w - smooth_pen + np.where(done_w, bonus, 0.0), r)
                    hit = act & done_w
                    if hit.any():
                        obj_cursor[hit] += 1
                        done_any[hit] = True
                        first_done = np.where(hit & (first_done == 0xFFFFFFFF), t + 1, first_done)
                        if t + 1 <= min_k:
                            dones_max[hit] = t + 1
                        if wi + 1 < len(win):
                            nxt_obj = win[wi + 1]
                            if nxt_obj["kind"] == "buzzer":
                                next_eta = np.where(buzzer_hit, 0.0, 220.0 * hand_dist)
                            else:
                                _, next_eta = eval_objective_vec(
                                    nxt_obj, pos, vel, pitch, yaw, upright, stage, dwell, sup0, fx_max
                                )
                            prev_eta = np.where(hit, next_eta, prev_eta)
                        else:
                            done_all[hit] = True
                            prev_eta = np.where(hit, 0.0, prev_eta)
                    prev_eta = np.where(act & ~done_w, eta_w, prev_eta)

                sums += disc * r
                if t >= flat:
                    disc *= gamma
                # Clamp min_t safely: ALWAYS record peak on survival past min_t OR on terminal step!
                can_score = (t + 1 >= min_t) | just_died | done_all | (t + 1 == L)
                upd = can_score & ((sums > best_sum) | (best_at == 0))
                best_sum = np.where(upd, sums, best_sum)
                best_at = np.where(upd, t + 1, best_at)
                if not (alive & ~done_all).any():
                    break

            dead_no_done = (~alive) & (~done_any) & (best_at < alive_steps + 1)
            fitness = np.where(dead_no_done, best_sum - death_disc * death, best_sum)
            # Never allow NaN/inf from solver blowup to win argmax!
            bad_fit = ~np.isfinite(fitness) | ~np.isfinite(max_x)
            fitness = np.where(bad_fit, -1e9, fitness)
            max_x = np.where(bad_fit, pos0[:, 0], max_x)
            end_code = np.where(bad_fit, 2, np.where(done_all, 1, np.where(~alive, 2, 0))).astype(np.uint32)

            bi = int(np.argmax(fitness[:w_in]))
            b_len = max(1, int(alive_steps[bi]))
            b_cmds = np.ascontiguousarray(realized_cmds[:b_len, bi], dtype=np.float32)

            # Godfather Secret #8: periodic live physics telemetry on stderr
            if step_counter <= 3 or step_counter % 10 == 0 or int(max_stage[bi]) >= 7:
                sys.stderr.write(
                    f"[gpu-diag step={step_counter}] alive_end={int(alive.sum())}/{W} "
                    f"max_stg={int(max_stage[:w_in].max())} max_x={float(max_x[:w_in].max()):.3f} "
                    f"best=(i={bi} stg={int(max_stage[bi])} dw={int(max_dwell[bi])} x={float(max_x[bi]):.3f} "
                    f"len={b_len} fit={float(fitness[bi]):+.1f} buz={int(buzzer_hit[bi])})\n"
                )
                sys.stderr.flush()

            out_buf = bytearray()
            for i in range(w_in):
                out_buf.extend(
                    struct.pack(
                        "<ddIIIIIIII",
                        float(fitness[i]),
                        float(max_x[i]),
                        int(best_at[i]),
                        int(first_done[i]),
                        int(dones_max[i]),
                        int(max_stage[i]),
                        int(max_dwell[i]),
                        int(alive_steps[i]),
                        int(stepped_total[i]),
                        int(end_code[i]),
                    )
                )
            out_buf.extend(struct.pack("<II", bi, b_len))
            out_buf.extend(b_cmds.tobytes())
            stdout.write(out_buf)
            stdout.flush()

        elif op == 2:
            (c,) = struct.unpack("<I", read_exact(stdin, 4))
            raw_c = read_exact(stdin, c * 32 * 4)
            cmds_c = np.frombuffer(raw_c, dtype=np.float32).reshape(c, 32).tolist()
            for cmd in cmds_c:
                sim.step(cmd)
            frozen_tape.extend(cmds_c)
            cur_state, cur_hist, cur_last, cur_stage, cur_dwell = cpu_state_to_gpu_arrays(sim, W)
            st = sim.read()
            stdout.write(
                struct.pack(
                    "<IIIddd",
                    int(st.stage),
                    int(sim.dwell),
                    len(frozen_tape),
                    float(st.xyz[0]),
                    float(st.xyz[1]),
                    float(st.xyz[2]),
                )
            )
            stdout.flush()


if __name__ == "__main__":
    main()
