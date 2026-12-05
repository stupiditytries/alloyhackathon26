"""Compare the live G1 controller to queued CUDA playback and trace physics on device."""

import argparse
import json
from pathlib import Path
from time import perf_counter

import mujoco_warp as mjw
from mujoco_warp._src.warp_util import EventTracer
import numpy as np
import warp as wp

from ..gpu_batch import batch_history, build_execution, policy_targets
from ..sim import DT
from .course import PracticeCourse


def dynamics_trace(course, data, samples=12):
    """Time annotated nested engine functions on consecutive 2 ms steps of a loaded pose."""
    model = mjw.put_model(course.model)
    model.opt.deterministic = int(mjw.DeterminismType.ALL)
    timings = {}

    def record(trace, parent=""):
        for name, (elapsed, children) in trace.items():
            path = f"{parent}/{name}" if parent else name
            timings.setdefault(path, []).append(sum(elapsed))
            record(children, path)

    with EventTracer() as timer:
        with wp.ScopedCapture() as capture:
            mjw.step(model, data)
        for _ in range(samples):
            wp.capture_launch(capture.graph)
            wp.synchronize()
            record(timer.trace())
    return {path: float(np.median(values)) for path, values in timings.items()}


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
    return {"worlds": worlds, "frames": frames, "warmup": warmup, "elapsed_s": elapsed,
            "aggregate_sim_s_per_wall_s": {k: worlds*frames*DT/v for k, v in elapsed.items()},
            "qpos_qvel_max_abs_delta": errors, "median_engine_scope_ms": dynamics_trace(course, data)}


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
