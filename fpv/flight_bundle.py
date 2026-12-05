"""Record or replay a First Footing flight and export route-risk v2 inputs."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import mujoco
import numpy as np

from .first_footing import build_flight_scene
from .sim import BASELINE, DT, MAX_CONTROL_TICKS, fly, gate_crossed, sites


ROOT = Path(__file__).resolve().parent
COURSE_FILE = "course.run.json"
SCENE_FILE = "first_footing.xml"
SWEEP_FILE = "trials.json"
TAPE_FILE = "trajectory.npz"


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_revisions(names):
    return {name: digest((ROOT / name).read_bytes()) for name in names}


def runner_revision():
    # The Git pin describes the running code only when all flight inputs match
    # the checkout, including untracked files during exporter development.
    inputs = ("sim.py", "flight_bundle.py", "first_footing.py", "dynamics.py", "maps/airframe.xml",
              "maps/propulsion.xml", "../course_maker/build_pack.py", "../course_maker/build_course.py",
              "../course_maker/map_pack.json")
    dirty = subprocess.check_output(["git", "status", "--porcelain", "--", *inputs], cwd=ROOT)
    if dirty:
        return "sha256:" + digest(json_bytes(file_revisions(inputs)))
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def capture_states(model, seed, policy):
    samples = {"time_s": [], "qpos": [], "qvel": [], "motor_speed_rad_s": []}

    def sample(data):
        samples["time_s"].append(round(data.time, 9))
        samples["qpos"].append(data.qpos.copy())
        samples["qvel"].append(data.qvel.copy())
        samples["motor_speed_rad_s"].append(data.userdata[:4].copy())

    result = fly(model, policy, seed, on_sample=sample)
    tape = {name: np.asarray(values) for name, values in samples.items()}
    return result, tape


def gate_trace(model, gates, result, tape):
    if [gate["site"] for gate in gates] != [site.name for site in sites(model, "gate_")]:
        raise ValueError("Authored flight gates differ from the scored scene sites")
    planned = [gate["lane_id"] for gate in gates if gate["kind"] == "lane"]
    actual, events = [], []
    for gate, scored_at in zip(gates, result["gate_times_s"]):
        # The native scorer records the control tick ending the crossing.
        # Interpolate the center's plane intersection on that same segment.
        tick = int(np.searchsorted(tape["time_s"], scored_at))
        if not 0 < tick < len(tape["time_s"]) or tape["time_s"][tick] != scored_at:
            raise ValueError("Scored gate has no matching control tick")
        center = model.site(gate["site"]).pos
        before, after = tape["qpos"][tick - 1:tick + 1, :3]
        if not gate_crossed(before, after, center):
            raise ValueError(f"Recorded state did not cross {gate['site']} at {scored_at} s")
        fraction = (center[0] - before[0]) / (after[0] - before[0])
        offset = before + fraction * (after - before) - center
        t0, t1 = tape["time_s"][tick - 1:tick + 1]
        lane = gate["lane_id"]
        is_exit = gate["kind"] == "exit"
        if not is_exit:
            actual.append(lane)
        events.append(dict(type="gate_exit" if is_exit else "gate_entry",
                           gate_id=gate["downstream_node"] if is_exit else gate["site"],
                           flight_gate_id=gate["site"], lane_id=lane, direction="forward",
                           time_s=scored_at, plane_crossing_time_s=round(float(t0 + fraction * (t1 - t0)), 7),
                           lateral_error_m=round(float(offset[1]), 7),
                           altitude_error_m=round(float(offset[2]), 7)))
    outcome = result["outcome"]
    events.append(dict(type="trial_end", outcome=outcome, finished=outcome == "finish", time_s=result["time_s"]))
    return planned, actual, events


def flight(scene_bytes, course, seed, policy, source_revision):
    if seed < 0 or not all(np.isfinite(policy)) or min(policy) <= 0:
        raise ValueError("Use a non-negative seed and a finite positive speed and position gain")
    scene_hash = digest(scene_bytes)
    if course["scene_sha256"] != scene_hash:
        raise ValueError("Flight scene SHA-256 differs from the course pin")
    model = mujoco.MjModel.from_xml_string(scene_bytes.decode())
    result, tape = capture_states(model, seed, policy)
    planned, actual, events = gate_trace(model, course["flight_gates"], result, tape)
    outcome = result["outcome"]
    pilot = dict(speed_m_s=policy[0], position_gain=policy[1])
    plant_files = file_revisions(("dynamics.py", "maps/airframe.xml", "maps/propulsion.xml"))
    controller = dict(files=file_revisions(("sim.py",)), policy=pilot)
    engine = dict(mujoco=mujoco.__version__, numpy=np.__version__)
    identity = dict(vehicle_id=result["vehicle_model"], vehicle_revision=digest(json_bytes(plant_files)),
                    controller_revision=digest(json_bytes(controller)))
    sweep_id = "first_footing-" + digest(json_bytes([scene_hash, identity, engine, source_revision]))
    run = dict(**identity, course_id=course["course_id"], course_revision=scene_hash,
               course_metadata_sha256=digest(json_bytes(course)), source_revision=source_revision,
               sweep_id=sweep_id, run_id=f"{sweep_id}-spawn-{seed}", draw_id=f"spawn-{seed}",
               seed=seed, environment_seed=seed,
               environment_realization={"spawn_lateral_offset_m": float(tape["qpos"][0, 1] - model.qpos0[1])},
               engine=engine, policy=pilot, scene=SCENE_FILE, scene_metadata=COURSE_FILE, trajectory=TAPE_FILE,
               planned_route_ids=planned, actual_route_ids=actual,
               conditions=dict(friction_profile=None, friction_coefficient=None, wind_profile_id=None,
                               lateral_offset_m=None, yaw_offset_deg=None, gyro_fault=None, imu_recovery_enabled=None),
               outcome=outcome, finished=outcome == "finish", time_s=result["time_s"], events=events)
    sweep = dict(version=2, **identity, sweep_id=sweep_id, evidence_source="simulation",
                 independent_holdout=False, simulated_deadline_s=DT * MAX_CONTROL_TICKS, runs=[run])
    return sweep, tape


def record(directory, seed, policy):
    if directory.exists():
        raise FileExistsError(f"Bundle already exists: {directory}")
    scene_xml, course = build_flight_scene()
    scene_bytes = scene_xml.encode()
    course.update(scene=SCENE_FILE, scene_sha256=digest(scene_bytes))
    sweep, tape = flight(scene_bytes, course, seed, policy, runner_revision())
    directory.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory.parent) as temp:
        staged = Path(temp) / "flight"
        staged.mkdir()
        (staged / SCENE_FILE).write_bytes(scene_bytes)
        (staged / COURSE_FILE).write_bytes(json_bytes(course))
        (staged / SWEEP_FILE).write_bytes(json_bytes(sweep))
        np.savez_compressed(staged / TAPE_FILE, **tape)
        staged.rename(directory)
    return sweep["runs"][0]


def replay(directory):
    course = json.loads((directory / COURSE_FILE).read_bytes())
    recorded = json.loads((directory / SWEEP_FILE).read_bytes())
    run, = recorded["runs"]
    policy = (run["policy"]["speed_m_s"], run["policy"]["position_gain"])
    expected, tape = flight((directory / SCENE_FILE).read_bytes(), course, run["environment_seed"],
                            policy, run["source_revision"])
    if recorded != expected:
        raise ValueError("Replay differs from the recorded gates, outcome or provenance")
    with np.load(directory / TAPE_FILE, allow_pickle=False) as saved:
        if set(saved.files) != set(tape):
            raise ValueError("Replay trajectory channels differ")
        for name, values in tape.items():
            if saved[name].shape != values.shape:
                raise ValueError(f"Replay {name} sample count or dimensions differ")
            np.testing.assert_allclose(saved[name], values, rtol=0, atol=1e-8, err_msg=f"Replay {name} differs")
    return run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("record", help="write a new measured bundle")
    capture.add_argument("directory", type=Path)
    capture.add_argument("--seed", type=int, default=7)
    capture.add_argument("--speed-m-s", type=float, default=BASELINE[0])
    capture.add_argument("--position-gain", type=float, default=BASELINE[1])
    check = commands.add_parser("replay", help="re-fly the saved MJCF and verify events and state samples")
    check.add_argument("directory", type=Path)
    args = parser.parse_args()
    if args.command == "record":
        run = record(args.directory, args.seed, (args.speed_m_s, args.position_gain))
    else:
        run = replay(args.directory)
    print(json.dumps({key: run[key] for key in ("run_id", "outcome", "time_s", "actual_route_ids")}))


if __name__ == "__main__":
    main()
