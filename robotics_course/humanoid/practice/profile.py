"""Time the practice rollout pipeline from a fixed reset with identical motor commands."""

import argparse
import json
from pathlib import Path
from time import perf_counter

import mujoco
import numpy as np
import warp as wp

from ..gpu_batch import batch_history, build_execution, policy_targets
from ..sim import DT, SUBSTEPS
from .course import PracticeCourse
from .warp_run import _target_codec


def measure(course, worlds, frames, warmup, device):
    started = perf_counter()
    course.reset()
    data, target, launch, policy, initial, probe = build_execution(
        course, worlds, False, track_feet=True)
    wp.synchronize_device(device)
    setup = perf_counter() - started
    trials = []
    for detailed, width in ((False, 3), (False, 32), (True, 3)):
        for field, value in zip((data.qpos, data.qvel, data.qacc_warmstart, data.time), initial):
            field.assign(value)
        qpos, qvel = initial[:2]
        cmd = np.zeros((worlds, width))
        cmd[:, 0] = .62
        history, last = batch_history(course, worlds)
        times = dict.fromkeys(("actor", "target_upload", "integrate_and_forward", "read_state", "contacts"), 0.)
        for f in range(warmup + frames):
            if f == warmup:
                wp.synchronize_device(device)
                begin = perf_counter()
            clock = perf_counter()

            def mark(key):
                nonlocal clock
                if detailed and f >= warmup:
                    wp.synchronize_device(device)
                    now = perf_counter()
                    times[key] += now - clock
                    clock = now

            desired, _, last = policy_targets(course, policy, qpos, qvel, cmd[:, :3], history, last)
            mark("actor")
            target.assign(_target_codec(course, desired, cmd))
            mark("target_upload")
            launch()
            mark("integrate_and_forward")
            qpos, qvel = data.qpos.numpy(), data.qvel.numpy()
            mark("read_state")
            probe()
            mark("contacts")
        wp.synchronize_device(device)
        elapsed = perf_counter() - begin
        row = {"command_width": width, "barriers": detailed, "frames": frames, "wall_s": elapsed,
               "aggregate_sim_s_per_wall_s": worlds*frames*DT/elapsed,
               "per_world_sim_s_per_wall_s": frames*DT/elapsed,
               "aggregate_control_frames_per_s": worlds*frames/elapsed,
               "final_x_first_world": float(qpos[0, 0]), "final_height_first_world": float(qpos[0, 2])}
        if detailed:
            row["stage_wall_s"] = times
        trials.append(row)
    return {"worlds": worlds, "setup_and_capture_s": setup, "trials": trials}


def native_reference(course, frames):
    """One CPU core on the same mesh and contact course, using its deployed stock actor."""
    course.reset()
    for _ in range(8):
        course.step((.62, 0., 0.))
    start = perf_counter()
    for _ in range(frames):
        course.step((.62, 0., 0.))
    elapsed = perf_counter()-start
    return {"frames": frames, "wall_s": elapsed, "sim_s_per_wall_s": frames*DT/elapsed,
            "mode": "native CPU, full stock actor + 10 physics steps + forward + contact gate"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="cuda:0")
    parser.add_argument("--worlds", type=int, nargs="+", default=[1, 32, 256])
    parser.add_argument("--frames", type=int, default=32)
    parser.add_argument("--warmup", type=int, default=8)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(*args.worlds, args.frames, args.warmup) < 1:
        parser.error("worlds, frames and warmup must be positive")
    with wp.ScopedDevice(args.device):
        course = PracticeCourse("tilted", 5., tile_gap=.03)
        geometric = {str(mujoco.mjtGeom(int(t))).split(".")[-1]: int(n)
                     for t, n in zip(*np.unique(course.model.geom_type, return_counts=True))}
        report = {"device": str(wp.get_device().name), "mujoco": mujoco.__version__,
                  "warp": wp.__version__, "dofs": course.model.nv, "motors": course.model.nu,
                  "geometry_counts_including_visuals": geometric, "solver_iterations": course.model.opt.iterations,
                  "physics_hz": round(SUBSTEPS/DT), "control_hz": round(1/DT),
                  "course": "5 degree alternating tiles, 3 cm gaps", "warmup": args.warmup,
                  "native_single_world": native_reference(course, args.frames*4), "warp_trials": []}
        for worlds in args.worlds:
            row = measure(course, worlds, args.frames, args.warmup, args.device)
            report["warp_trials"].append(row)
            print("PROFILE", json.dumps(row), flush=True)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, indent=2) + "\n")
        print("PROFILE_REPORT", json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
