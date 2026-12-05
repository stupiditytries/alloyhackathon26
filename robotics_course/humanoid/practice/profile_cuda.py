"""Compare the live G1 controller to queued CUDA playback and trace physics on device."""

import argparse
import json
from pathlib import Path
from time import perf_counter

import mujoco_warp as mjw
import numpy as np
import warp as wp

from ..gpu_batch import batch_history, build_execution, policy_targets
from ..sim import DT
from .course import PracticeCourse


def dynamics_trace(course, qpos, qvel, samples=10):
    """Time isolated public engine operations at the same post-rollout state."""
    model = mjw.put_model(course.model)
    model.opt.deterministic = int(mjw.DeterminismType.ALL)
    data = mjw.put_data(course.model, course.data, nworld=len(qpos), nconmax=104, njmax=256)
    times = {}
    for fn in (mjw.collision, mjw.solve, mjw.forward, mjw.step):
        data.qpos.assign(qpos)
        data.qvel.assign(qvel)
        mjw.forward(model, data)
        with wp.ScopedCapture() as capture:
            fn(model, data)
        milliseconds = []
        for _ in range(samples):
            # Each timing begins at the same pose, velocity and loaded contact.
            data.qpos.assign(qpos)
            data.qvel.assign(qvel)
            mjw.forward(model, data)
            wp.synchronize()
            start = perf_counter()
            wp.capture_launch(capture.graph)
            wp.synchronize()
            milliseconds.append(1000*(perf_counter()-start))
        times[fn.__name__] = float(np.median(milliseconds))
        print("CUDA_STAGE", fn.__name__, times[fn.__name__], flush=True)
    return times


def compare(worlds, frames, warmup):
    course = PracticeCourse("tilted", 5., tile_gap=.03)
    data, target, launch, policy, initial, probe = build_execution(course, worlds, False, track_feet=True)
    saved = []
    elapsed = {}
    for live in (True, False):
        for field, value in zip((data.qpos, data.qvel, data.qacc_warmstart, data.time), initial):
            field.assign(value)
        if live:
            history, last = batch_history(course, worlds)
            qpos, qvel = initial[:2]
            commands = np.broadcast_to([.62, 0., 0.], (worlds, 3))
        else:
            targets = [wp.array(a) for a in saved]
        for f in range(warmup + frames):
            if f == warmup:
                wp.synchronize()
                start = perf_counter()
            if live:
                pose, _, last = policy_targets(course, policy, qpos, qvel, commands, history, last)
                pose = pose.astype(np.float32)
                saved.append(pose)
                target.assign(pose)
            else:
                wp.copy(target, targets[f])
            launch()
            if live:
                qpos, qvel = data.qpos.numpy(), data.qvel.numpy()
                probe()
        wp.synchronize()
        elapsed["live" if live else "queued"] = perf_counter()-start
    errors = [float(np.max(np.abs(current.numpy()-prior))) for current, prior in
              ((data.qpos, qpos), (data.qvel, qvel))]
    if errors[0] > 1e-4 or errors[1] > 1e-3:
        raise ValueError(f"Queued target replay diverged: {errors}")
    report = {"worlds": worlds, "frames": frames, "warmup": warmup, "elapsed_s": elapsed,
            "aggregate_sim_s_per_wall_s": {k: worlds*frames*DT/v for k, v in elapsed.items()},
            "qpos_qvel_max_abs_delta": errors}
    print("CUDA_REPLAY", json.dumps(report), flush=True)
    report["median_isolated_operation_ms"] = dynamics_trace(course, qpos, qvel)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worlds", type=int, default=256)
    parser.add_argument("--frames", type=int, default=24)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with wp.ScopedDevice("cuda:0"):
        result = compare(args.worlds, args.frames, warmup=6)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print("CUDA_TRACE", json.dumps(result), flush=True)
