"""Replay an ordered G1 stage plan with the Antioch map-pack MuJoCo runner.

With the map runner on PYTHONPATH and ALLOY_G1_ASSETS set, run
python bank_replay.py MAP.run.json PLAN.json [--baseline] [--output FILE].
"""

import argparse
import json
from pathlib import Path

from map_trial import MapTrial
from stage_search import Controls, course_state, traverse
from robotics_course.humanoid.sim import DT

if __package__:
    from .bank import BankCrossing
else:
    from bank import BankCrossing


class BankMapTrial(MapTrial):
    def __init__(self, metadata, observe):
        super().__init__(metadata)
        self.observe = observe
        self.frame = self.gate_count = 0
        self.crossing = None
        self.lane_platforms = set()
        self.touched_lane = False

    def advance(self, command):
        if self.observe and self.frame % 5 == 0:
            self.observe(self.frame, self, self.gate_count)
        if self.crossing is not None:
            x, y, _, yaw, _ = course_state(self)
            command = self.crossing.command(command, x, y, yaw, self.data.qvel[1])
        super().advance(command)
        self.frame += 1
        if not self.touched_lane:
            self.touched_lane = bool(self.lane_platforms.intersection(self.grounds()))


def replay(metadata, plan, *, baseline=False, observe=None):
    if (plan["map_id"], plan["scene_sha256"]) != (metadata["course_id"], metadata["scene_sha256"]):
        raise ValueError("stage plan and scene do not match")
    nodes = {n["id"]: n for n in metadata["route_graph"]["nodes"]}
    routes = {r["id"]: r for r in metadata["route_graph"]["routes"]}
    stages = plan["stages"]
    node = "start"
    for stage in stages:
        route = routes[stage["route_id"]]
        if route["from"] != node:
            raise ValueError(f"{route['id']} does not start at {node}")
        node = route["to"]
    if node != "finish":
        raise ValueError("stage plan must reach the finish")

    robot = BankMapTrial(metadata, observe)
    robot.begin()
    frames = 0
    actual, gates = [], []
    for stage in stages:
        route = routes[stage["route_id"]]
        robot.lane_platforms = set(route["platforms"])
        robot.touched_lane = False
        crossing = BankCrossing.from_route(metadata, route) if stage.get("bank_steering") else None
        robot.crossing = None if baseline else crossing
        frames, outcome = traverse(robot, route, nodes, Controls(**stage["controls"]), frames)
        if robot.touched_lane:
            actual.append(route["id"])
        if outcome != "passed":
            break
        if not robot.touched_lane:
            outcome = "off_route"
            break
        gates.append(route["to"])
        robot.gate_count = len(gates)
    if observe:
        observe(frames, robot, len(gates))
    finished = bool(gates and gates[-1] == "finish")
    return {"map_id": plan["map_id"], "scene_sha256": plan["scene_sha256"],
            "planned_route_ids": [stage["route_id"] for stage in stages],
            "actual_route_ids": actual, "gates": gates, "frames": frames, "elapsed_s": frames * DT,
            "finished": finished, "outcome": "finished" if finished else outcome}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("map", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--baseline", action="store_true", help="use the original stage commands")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = replay(json.loads(args.map.read_text()), json.loads(args.plan.read_text()),
                    baseline=args.baseline)
    output = json.dumps(result, indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(output + "\n")
    print(output)
    return 0 if result["finished"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
