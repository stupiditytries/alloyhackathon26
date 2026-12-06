"""Replay the two Razor Ridge paths with the map runner's stock G1 policy."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from map_trial import MapTrial
from robotics_course.humanoid.bank import BankCrossing
from robotics_course.humanoid.sim import DT, MODEL, POLICY
from stage_search import Controls, course_state, traverse


HERE = Path(__file__).resolve().parent


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_scene(map_path, plan):
    metadata = json.loads(map_path.read_bytes())
    if (digest(map_path) != plan["metadata_sha256"]
            or metadata["course_id"] != plan["map_id"]
            or metadata["scene_sha256"] != plan["scene_sha256"]
            or digest(map_path.parent / metadata["scene"]) != plan["scene_sha256"]):
        raise ValueError("Razor Ridge metadata or scene differs from the recorded course")
    if (digest(POLICY / "exported/policy.onnx") != plan["policy_sha256"]
            or digest(MODEL / "g1_29dof.xml") != plan["model_sha256"]):
        raise ValueError("G1 policy or model differs from the recorded assets")
    return metadata


def state_digest(robot):
    physics, action, histories = robot.snapshot()
    digest = hashlib.sha256()
    for term in (physics, action, *(item for history in histories for item in history)):
        digest.update(np.ascontiguousarray(term).tobytes())
    return digest.hexdigest()


def lateral_offset(x, waypoints):
    """Interpolate world-Y offsets along the bank, returning to center outside the path."""
    for (xa, ya), (xb, yb) in zip(waypoints, waypoints[1:]):
        if xa <= x < xb:
            return ya + (yb - ya) * (x - xa) / (xb - xa)
    return 0.0


class PathTrial(MapTrial):
    crossing = None
    waypoints = ()

    def bank_command(self, command):
        if self.crossing is None:
            return command
        x, y, _, yaw, _ = course_state(self)
        return self.crossing.command(command, x, y, yaw, self.data.qvel[1],
                                     lateral_offset=lateral_offset(x, self.waypoints))


class MeasuredTrial(PathTrial):
    def __init__(self, metadata, tape):
        super().__init__(metadata)
        self.tape = tape
        self.commands = []
        self.lane = None
        self.contacts = {}
        self.max_supported_x = None

    def advance(self, nominal):
        frame = len(self.commands)
        if self.tape is None:
            command = self.bank_command(nominal)
        else:
            if frame >= len(self.tape):
                raise ValueError(f"Command tape ended before the trial at frame {frame}")
            command = self.tape[frame]
        self.commands.append(command)
        super().advance(command)
        frame += 1
        grounds = self.grounds()
        for platform in self.lane["platforms"]:
            if platform in grounds:
                self.contacts.setdefault(platform, [frame, frame])[1] = frame
        if self.crossing and self.bank_deck_id in grounds:
            x = float(self.data.qpos[0])
            if self.max_supported_x is None or self.max_supported_x < x:
                self.max_supported_x = x


def run_trial(metadata, plan, waypoints, tape=None):
    robot = MeasuredTrial(metadata, tape)
    robot.begin()
    result = {"reset_state_sha256": state_digest(robot), "stages": []}
    nodes = {node["id"]: node for node in metadata["route_graph"]["nodes"]}
    routes = {lane["id"]: lane for lane in metadata["route_graph"]["routes"]}
    frames, node = 0, "start"
    for stage in plan["stages"]:
        lane = routes[stage["route_id"]]
        if lane["from"] != node:
            raise ValueError(f"{lane['id']} does not start at {node}")
        robot.lane, robot.contacts = lane, {}
        robot.crossing = None
        if lane["id"] == plan["bank_route_id"]:
            robot.crossing = BankCrossing.from_route(metadata, lane)
            robot.bank_deck_id, = (p["id"] for p in metadata["geometry"]["platforms"]
                                   if p["id"] in lane["platforms"] and p["roll_degrees"])
            robot.waypoints = waypoints
            result["bank_approach_state_sha256"] = state_digest(robot)
        frames, outcome = traverse(robot, lane, nodes, Controls(**stage["controls"]), frames)
        if outcome == "passed" and robot.crossing is not None:
            if list(robot.contacts) != lane["platforms"]:
                outcome = "off_route"
        if outcome == "passed" and not robot.contacts:
            outcome = "off_route"
        passed = outcome == "passed"
        result["stages"].append({
            "route_id": lane["id"], "outcome": outcome, "frame": frames,
            "gate": lane["to"] if passed else None, "first_last_foot_contact_frames": robot.contacts,
        })
        if not passed:
            break
        node = lane["to"]
    if tape is not None and frames != len(tape):
        raise ValueError(f"Trial ended at frame {frames} with {len(tape)} commands on tape")
    result.update(outcome="finished" if node == "finish" else outcome, frames=frames,
                  elapsed_s=frames * DT, final_pelvis_m=robot.data.qpos[:3].tolist(),
                  max_pelvis_x_in_bank_foot_contact_m=robot.max_supported_x,
                  terminal_state_sha256=state_digest(robot))
    return result, np.asarray(robot.commands, dtype="<f8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("map", type=Path)
    parser.add_argument("variant", choices=("baseline", "candidate"))
    parser.add_argument("--tape", action="store_true", help="drive the robot with the saved commands")
    args = parser.parse_args()
    plan = json.loads((HERE / "plan.json").read_text())
    metadata = load_scene(args.map, plan)
    with np.load(HERE / "commands.npz", allow_pickle=False) as saved:
        tape = saved[args.variant]
    measured, commands = run_trial(metadata, plan, plan["waypoints"][args.variant],
                                   tape=tape if args.tape else None)
    expected = json.loads((HERE / "measured.json").read_text())[args.variant]
    print(json.dumps(measured, indent=2, allow_nan=False))
    if measured != expected or not np.array_equal(commands, tape):
        raise SystemExit("Measured trial differs from the saved replay")


if __name__ == "__main__":
    main()
