"""Isolate Python loop overhead by replaying identical G1 motor torques in native MuJoCo."""

import argparse
import json
from pathlib import Path
from time import perf_counter

import mujoco as mj
from mujoco import rollout
import numpy as np

from ..sim import DT, SUBSTEPS
from .course import PracticeCourse


def compare(frames):
    course = PracticeCourse("tilted", 5., tile_gap=.03)
    model = course.model
    state_spec = mj.mjtState.mjSTATE_FULLPHYSICS
    initial = np.empty(mj.mj_stateSize(model, state_spec))
    mj.mj_getState(model, course.data, initial, state_spec)
    warm = course.data.qacc_warmstart.copy()
    controls = []
    course.observe_substep = lambda: controls.append(course.data.ctrl.copy())
    for _ in range(frames):
        course.step((.62, 0., 0.))
    controls = np.stack(controls)
    assert len(controls) == frames*SUBSTEPS
    data = mj.MjData(model)
    history = np.empty((1, len(controls), len(initial)))
    expected = np.empty_like(history)
    timings = {"python_loop": [], "cpp_rollout": []}
    for repeat in range(9):
        modes = tuple(timings) if repeat % 2 == 0 else tuple(reversed(timings))
        for mode in modes:
            mj.mj_resetData(model, data)
            mj.mj_setState(model, data, initial, state_spec)
            data.qacc_warmstart[:] = warm
            start = perf_counter()
            if mode == "python_loop":
                for i, torque in enumerate(controls):
                    data.ctrl[:] = torque
                    mj.mj_step(model, data)
                    mj.mj_getState(model, data, expected[0, i], state_spec)
            else:
                rollout.rollout(model, data, initial, controls[None], initial_warmstart=warm,
                                state=history)
            if repeat:
                timings[mode].append(perf_counter()-start)
    medians = {mode: float(np.median(times)) for mode, times in timings.items()}
    delta = float(np.max(np.abs(expected-history)))
    if delta > 1e-9:
        raise ValueError(f"Native replay paths diverged: {delta}")
    return {"course": "5 degree alternating tiles, 3 cm gaps", "frames": frames,
            "physics_steps": len(controls), "warmup_pairs": 1, "repeats": 8,
            "interleaved_wall_s": timings, "median_wall_s": medians,
            "sim_s_per_wall_s": {k: frames*DT/v for k, v in medians.items()},
            "max_abs_all_state_samples": delta,
            "speedup_cpp_over_python": medians["python_loop"]/medians["cpp_rollout"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=int, default=125)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.frames)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result), flush=True)
