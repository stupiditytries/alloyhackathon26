"""Record full 50 Hz MuJoCo state and controls during the original reset runners."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

import mujoco as mj
import numpy as np

import map_trial
import precision_replay
from robotics_course.humanoid.sim import DT, MODEL, POLICY

RUN_IDS = {
    "first_footing": "587ebc849ab740e0927cc71fda9225d6",
    "orchard_switch": "e32cc676c858402f86b5369f2e97c9ff",
}

def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def capture(course_id, historical, output):
    scene = Path("maps") / f"{course_id}.usda"
    meta_path = scene.with_suffix(".run.json")
    metadata = json.loads(meta_path.read_text())
    if digest(scene) != metadata["scene_sha256"]:
        raise RuntimeError("The authored course revision differs from the metadata")
    if historical["run_id"] != RUN_IDS[course_id] or historical["course_revision"] != digest(scene):
        raise RuntimeError("The chosen historical trace does not match the reproduction")
    qpos, qvel, times, ground_rows, commands = [], [], [], [], []
    platform_ids = [p["id"] for p in metadata["geometry"]["platforms"]]
    robot = None

    class CaptureTrial(map_trial.MapTrial):
        def begin(self):
            nonlocal robot
            robot = self
            super().begin()
            self.record()

        def advance(self, command):
            commands.append(tuple(command))
            super().advance(command)
            self.record()

        def record(self):
            qpos.append(self.data.qpos.copy())
            qvel.append(self.data.qvel.copy())
            times.append(float(self.data.time))
            ground = self.grounds()
            ground_rows.append([platform_id in ground for platform_id in platform_ids])

    if course_id == "first_footing":
        options = {"choices": "RLL", "speed": 0.55, "wind_gain": 0.85}
        route_ids = [r["id"] for r in map_trial.select_routes(metadata, options["choices"].lower())]
        with patch.object(map_trial, "MapTrial", CaptureTrial):
            gates, frames, position, outcome = map_trial.replay(
                metadata, options["choices"].lower(), options["speed"], options["wind_gain"])
        verified = dict(gates=gates, frames=frames, elapsed_s=frames * DT, outcome=outcome,
                        finished=outcome == "finished", final_xyz=list(position))
    else:
        source_path = Path("replay_inputs") / f"{course_id}.json"
        source = json.loads(source_path.read_text())
        if source["scene_sha256"] != digest(scene):
            raise RuntimeError("The precision tape targets a different scene")
        route_ids = source["route_ids"]
        options = {"precision_tape": str(source_path), "precision_tape_sha256": digest(source_path)}
        with patch.object(precision_replay, "MapTrial", CaptureTrial):
            verified = precision_replay.replay_precision(metadata, source)
        expected_routes = verified["actual_route_ids"]
        if expected_routes != route_ids:
            raise RuntimeError("The precision replay missed lane contacts")
        verified["frames"] = len(commands)
        verified["final_xyz"] = qpos[-1][:3].tolist()

    if (not verified["finished"] or verified["frames"] != len(commands)
            or verified["elapsed_s"] != historical["elapsed_s"]):
        raise RuntimeError(f"Replay outcome differs from the published record: {verified}")
    pose = np.asarray(qpos)
    grounds = np.asarray(ground_rows, dtype=bool)
    nodes = {row["id"]: row for row in metadata["route_graph"]["nodes"]}
    routes = {row["id"]: row for row in metadata["route_graph"]["routes"]}
    expected_gates = [routes[route_id]["to"] for route_id in route_ids]
    if verified["gates"] != expected_gates:
        raise RuntimeError(f"Unexpected gates: {verified['gates']}")
    route_segments = []
    start = 0
    for route_id in route_ids:
        route = routes[route_id]
        gate = route["to"]
        x_limit, y_limit = nodes[gate]["center"][0], route["exit"][1]
        first_valid = ((np.abs(pose[:, 0] - x_limit) < 0.39)
                       & (np.abs(pose[:, 1] - y_limit) < 0.33)
                       & grounds[:, platform_ids.index(gate)])
        gate_frame = int(np.flatnonzero(first_valid[start:])[0]) + start
        contacts = {}
        for item in route["platforms"]:
            touches = np.flatnonzero(grounds[start:gate_frame+1, platform_ids.index(item)])
            if touches.size:
                contacts[item] = [int(touches[0]) + start, int(touches[-1]) + start]
        if not contacts:
            raise RuntimeError(f"No actual foot contact on {route_id}")
        route_segments.append({"route_id": route_id, "gate": gate, "gate_frame": gate_frame,
                               "lane_contact_windows_frames": contacts})
        start = gate_frame
    if start != len(commands):
        raise RuntimeError(f"Recorded finish gate ({start}) differs from runner finish ({len(commands)})")

    samples = historical["frames"]
    sample_ids = [sample["frame"] for sample in samples]
    recorded = np.asarray([sample["pelvis_xyz_m"] + sample["pelvis_quat_wxyz"] for sample in samples])
    errors = np.abs(pose[sample_ids, :7] - recorded)
    controls = np.full((len(commands), max(map(len, commands))), np.nan)
    for tick, command in enumerate(commands):
        controls[tick, :len(command)] = command
    model = robot.model
    output.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(output / f"{course_id}.npz",
                        qpos=pose, qvel=np.asarray(qvel), time_s=np.arange(len(qpos)) * DT,
                        mujoco_time_s=np.asarray(times), foot_platform_contacts=grounds,
                        platform_ids=np.asarray(platform_ids), controls=controls,
                        control_lengths=np.asarray(list(map(len, commands))))
    report = {
        "kind": "new local reset reproduction from the original runner settings",
        "historical_antioch_run_id": historical["run_id"],
        "course_id": course_id,
        "maps_revision": "e1b559efc5cc160825674bca7f24476887f62b32",
        "scene_sha256": digest(scene),
        "map_metadata_sha256": digest(meta_path),
        "mujoco": mj.__version__,
        "unitree_mujoco_revision": "1eb6642e3f3fdfb7fb13a9794fd6a2dd93ea0e7d",
        "unitree_rl_lab_revision": "4960b84732b0c2ec593dccbfe963fda1bcd7b1e3",
        "vendor_model_sha256": digest(MODEL / "g1_29dof.xml"),
        "vendor_policy_sha256": digest(POLICY / "exported/policy.onnx"),
        "controller_dt_s": DT,
        "options": options,
        "rng_seed": None,
        "verified": verified,
        "actual_route_contacts": route_segments,
        "published_pelvis_comparison": {
            "samples": len(samples),
            "max_position_component_error_m": float(errors[:, :3].max()),
            "max_quaternion_component_error": float(errors[:, 3:].max()),
        },
        "joints": [{"name": model.joint(i).name, "type": mj.mjtJoint(model.jnt_type[i]).name,
                    "qpos_address": int(model.jnt_qposadr[i]), "dof_address": int(model.jnt_dofadr[i]),
                    "body": model.body(model.jnt_bodyid[i]).name} for i in range(model.njnt)],
        "moving_obstacles": [ball["id"] for ball in metadata["geometry"]["balls"]],
    }
    (output / f"{course_id}.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("course_id", "verified", "actual_route_contacts", "published_pelvis_comparison", "moving_obstacles")}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("course_id", choices=RUN_IDS)
    parser.add_argument("historical_trajectory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    capture(args.course_id, json.loads(args.historical_trajectory.read_text()), args.output)
