"""Closed-loop rollout and fixed-tape replay for the practice courses in Warp."""
from copy import copy
import time

import numpy as np
import warp as wp

from ..gpu_batch import batch_history, build_execution, policy_targets
from ..sim import DT


@wp.kernel
def _foot_quaternions(xquat: wp.array2d(dtype=wp.quat), bodies: wp.array(dtype=int),
                      quats: wp.array2d(dtype=wp.quat)):
    world, side = wp.tid()
    quats[world, side] = xquat[world, bodies[side]]


@wp.kernel
def _foot_positions(xpos: wp.array2d(dtype=wp.vec3), bodies: wp.array(dtype=int),
                    positions: wp.array2d(dtype=wp.vec3)):
    world, side = wp.tid()
    positions[world, side] = xpos[world, bodies[side]]


def _gate_contacts(stages, masks, gate_frames, foot_contacts):
    """Report the first sampled target contact in each ordered leg and the gate contact."""
    def feet(frame, target):
        return [name for name,mask in zip(("left", "right"), foot_contacts[frame-1])
                if mask & target]

    previous = 1
    contacts = []
    for stage, target, frame in zip(stages, masks, gate_frames):
        target = int(target)
        hits = np.any(foot_contacts[previous-1:frame] & target, axis=1)
        first = previous + int(np.flatnonzero(hits)[0])
        contacts.append({"surface":stage["surface"], "target_mask":target, "frame":frame,
                         "feet":feet(frame,target), "first_touch_frame":first,
                         "first_touch_feet":feet(first,target)})
        previous = frame
    return contacts


def _target_codec(course, desired, commands):
    overlay = commands[:, 3:]
    if overlay.shape[1] == course.model.nu:
        desired += np.clip(overlay, -course.overlay_limit, course.overlay_limit)
    elif overlay.shape[1] == 2 * course.model.nu:
        reference, weight = np.split(overlay, 2, axis=1)
        desired += np.clip(weight, 0, 1) * np.clip(
            reference - desired, -course.overlay_limit, course.overlay_limit
        )
    if overlay.shape[1]:
        desired = np.clip(desired, *course.target_limits.T)
    return desired.astype(np.float32)


def _run(course, population, max_frames, controller, *, device, sample_every, source,
         track_foot_quat, policy_adapter, selected_world=None, track_foot_pos=False):
    worlds = len(population)
    if worlds < 1 or max_frames < 1 or sample_every < 0:
        raise ValueError("positive world count and horizon required; sample_every cannot be negative")
    if selected_world is not None and not 0 <= selected_world < worlds:
        raise ValueError("selected replay world must be within the batch")

    if policy_adapter is not None:
        # Model-specific reset posture and PD gains belong to this run. A later
        # stock-policy run may reuse the same course instance.
        course = copy(course)
        course.nominal, course.kp, course.kd = course.nominal.copy(), course.kp.copy(), course.kd.copy()
        policy_adapter.configure(course)
    course.reset()
    if policy_adapter is not None:
        policy_adapter.reset(course, worlds)
    wp.init()
    setup_started = time.perf_counter()
    with wp.ScopedDevice(device):
        data, target, launch, policy, initial, probe = build_execution(
            course, worlds, False, track_feet=True, load_stock=policy_adapter is None
        )
        for field, value in zip((data.qpos, data.qvel, data.qacc_warmstart, data.time), initial):
            field.assign(value)
        if policy_adapter is None:
            history, last = batch_history(course, worlds)
        qpos, qvel = initial[:2]
        stages = course.stages
        gate_x = np.array([gate["gate_x"] for gate in stages])
        gate_masks = np.asarray(course.stage_mask)
        stage = np.zeros(worlds, dtype=np.int32)
        support = np.zeros(worlds, dtype=np.int32)
        foot_support = np.zeros((worlds, 2), dtype=np.int32)
        if track_foot_quat or track_foot_pos:
            bodies = [course.model.body(f"{name}_ankle_roll_link").id for name in ("left", "right")]
            foot_bodies = wp.array(bodies, dtype=int)
        if track_foot_quat:
            foot_quat = np.broadcast_to(course.data.xquat[bodies], (worlds, 2, 4)).astype(np.float32)
            device_quats = wp.empty((worlds, 2), dtype=wp.quat)
        if track_foot_pos:
            foot_pos = np.broadcast_to(course.data.xpos[bodies], (worlds, 2, 3)).astype(np.float32)
            device_foot_pos = wp.empty((worlds, 2), dtype=wp.vec3)
        dwell = np.zeros(worlds, dtype=np.int32)
        alive = np.ones(worlds, dtype=bool)
        finished = np.zeros(worlds, dtype=bool)
        end_frame = np.zeros(worlds, dtype=np.int32)
        end_qpos, end_qvel = qpos.copy(), qvel.copy()
        clips = []
        gate_history = []
        support_history = []
        foot_support_history = []
        snapshots = [(0, qpos.copy(), stage.copy(), ~alive)] if sample_every else []
        setup_s = time.perf_counter() - setup_started
        started = time.perf_counter()
        for frame in range(max_frames):
            live = alive & ~finished
            observations = {
                "qpos": qpos,
                "qvel": qvel,
                "stage": stage.copy(),
                "support": support.copy(),
                "foot_support": foot_support.copy(),
                "alive": alive.copy(),
                "finished": finished.copy(),
                "dwell": dwell.copy(),
            }
            if track_foot_quat:
                observations["foot_quat"] = foot_quat
            if track_foot_pos:
                observations["foot_pos"] = foot_pos
            commands = np.array(controller(observations, population, frame), dtype=np.float64)
            widths = (3, 3 + course.model.nu, 3 + 2 * course.model.nu)
            if commands.ndim != 2 or commands.shape[0] != worlds or commands.shape[1] not in widths:
                raise ValueError(f"expected [{worlds}, {widths}] commands at frame {frame}")
            if not np.isfinite(commands[live]).all():
                raise ValueError(f"non-finite controller output at frame {frame}")
            commands[~live] = 0
            clips.append(commands)
            observed_pos = np.where(live[:, None], qpos, end_qpos)
            observed_vel = np.where(live[:, None], qvel, 0.)
            if policy_adapter is None:
                desired, _, last = policy_targets(
                    course, policy, observed_pos, observed_vel, commands[:, :3], history, last
                )
            else:
                desired = policy_adapter.targets(course, observed_pos, observed_vel, commands[:, :3], frame)
                if desired.shape != (worlds, course.model.nu) or not np.isfinite(desired[live]).all():
                    raise ValueError(f"invalid pretrained joint targets at frame {frame}")
            target.assign(_target_codec(course, desired, commands))
            launch()
            qpos, qvel = data.qpos.numpy(), data.qvel.numpy()
            support, foreign_contact, foot_support = probe()
            if track_foot_quat:
                wp.launch(_foot_quaternions, dim=(worlds, 2),
                          inputs=[data.xquat, foot_bodies, device_quats])
                foot_quat = device_quats.numpy()
            if track_foot_pos:
                wp.launch(_foot_positions, dim=(worlds, 2),
                          inputs=[data.xpos, foot_bodies, device_foot_pos])
                foot_pos = device_foot_pos.numpy()
            upright = 1. - 2. * np.sum(qpos[:, 4:6] ** 2, axis=1)
            finite = np.isfinite(qpos).all(axis=1) & np.isfinite(qvel).all(axis=1)
            valid = (qpos[:, 2] >= course.minimum_z) & (upright >= course.minimum_upright)
            alive[live] &= (valid & finite & ~foreign_contact)[live]
            expected = np.minimum(stage, len(stages) - 1)
            landed = live & alive & (qpos[:, 0] >= gate_x[expected])
            landed &= (support & gate_masks[expected]) != 0
            at_finish = stage == len(stages) - 1
            slow = np.hypot(qvel[:, 0], qvel[:, 1]) < .17
            dwell[:] = np.where(at_finish & landed & slow, dwell + 1, 0)
            landed &= ~at_finish | (dwell >= 12)
            stage += landed
            finished[:] = stage == len(stages)
            gate_history.append(landed)
            support_history.append(support.copy())
            foot_support_history.append(foot_support.copy())

            tick = frame + 1
            sample = live & finite
            end_qpos[sample], end_qvel[sample] = qpos[sample], qvel[sample]
            end_frame[live] = tick
            if sample_every and tick % sample_every == 0:
                snapshots.append((tick, end_qpos.copy(), stage.copy(), ~alive))
            if (finished | ~alive).all():
                break
        wp.synchronize()
        wall_s = time.perf_counter() - started

    gates = np.stack(gate_history)
    contacts = np.stack(support_history)
    foot_contacts = np.stack(foot_support_history)
    trials = []
    for world in range(worlds):
        trials.append({
            "world": world,
            "gate": int(stage[world]),
            "gate_frames": (np.flatnonzero(gates[:, world]) + 1).tolist(),
            "finished": bool(finished[world]),
            "fell": not bool(alive[world]),
            "end_frame": int(end_frame[world]),
            "time_s": float(end_frame[world] * DT),
            "final_qpos": end_qpos[world].tolist(),
            "final_qvel": end_qvel[world].tolist(),
        })

    def quality(trial):
        progress = -trial["end_frame"] if trial["finished"] else trial["final_qpos"][0]
        return trial["gate"], not trial["fell"], progress

    selected = max(trials, key=quality) if selected_world is None else trials[selected_world]
    best = selected.copy()
    best["world_count"] = worlds
    if policy_adapter is not None:
        best["policy_id"] = policy_adapter.policy_id
    world, last_frame = best["world"], best["end_frame"]
    best["commands"] = [command[world].tolist() for command in clips[:last_frame]]
    best["contact_masks"] = contacts[:last_frame, world].tolist()
    best["contact_hz"] = round(1/DT)
    selected_foot_contacts = foot_contacts[:last_frame, world]
    best["foot_contact_masks"] = selected_foot_contacts.tolist()
    best["gate_contacts"] = _gate_contacts(stages, gate_masks, best["gate_frames"], selected_foot_contacts)
    if sample_every:
        poses = [{"frame": frame, "qpos": pose[world].tolist(), "stage": int(gate[world]),
                  "fallen": bool(fell[world])}
                 for frame, pose, gate, fell in snapshots if frame <= last_frame]
        if poses[-1]["frame"] != last_frame:
            poses.append({"frame": last_frame, "qpos": best["final_qpos"], "stage": best["gate"],
                          "fallen": best["fell"]})
        best["poses"] = poses
    return {
        "backend": f"warp:{device}",
        "source": source,
        "atlas": course.atlas,
        "frame_dt": DT,
        "trials": trials,
        "best": best,
        "wall_s": wall_s,
        "setup_s": setup_s,
        "physical_world_control_frames": worlds * len(clips),
        "live_world_control_frames": int(end_frame.sum()),
    }


def run_practice(course, population, max_frames, controller, *, device="cuda:0",
                 sample_every=0, source="closed_loop", track_foot_quat=False,
                 track_foot_pos=False, policy_adapter=None):
    """Evaluate at 50 Hz with support masks and optional ankle link WXYZ orientations and XYZ."""
    return _run(course, population, max_frames, controller, device=device,
                sample_every=sample_every, source=source, track_foot_quat=track_foot_quat,
                policy_adapter=policy_adapter, track_foot_pos=track_foot_pos)


def replay_practice(course, tape, *, device="cuda:0", sample_every=0, worlds=2, policy_adapter=None,
                    selected_world=None):
    """Replay actions from reset, recording the original slot in a matching-width batch."""
    if isinstance(tape, dict):
        if tape.get("policy_id") != getattr(policy_adapter, "policy_id", None):
            raise ValueError("Tape and replay use different low-level policies")
        if selected_world is None and tape.get("world_count") == worlds:
            original = tape.get("world")
            if original is not None and 0 <= original < worlds:
                selected_world = original
        commands = tape["commands"]
    else:
        commands = tape

    def fixed_tape(_observations, population, frame):
        return np.broadcast_to(commands[frame], (len(population), len(commands[frame])))

    return _run(course, np.zeros((worlds, 0)), len(commands), fixed_tape, device=device,
                sample_every=sample_every, source="fixed_tape", track_foot_quat=False,
                policy_adapter=policy_adapter, selected_world=selected_world)
