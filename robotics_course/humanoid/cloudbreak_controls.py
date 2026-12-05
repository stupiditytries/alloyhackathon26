"""Compare gap overlays and junction steering using Zak's pinned G1 map runner.

Put the runner directory and its repository root on PYTHONPATH, then pass the
exported Cloudbreak .run.json and runner/replays/cloudbreak.json to this script.
"""
import argparse
import json
import math
from pathlib import Path
import time
from unittest.mock import patch

import numpy as np

import stage_search
import transfer_replay
from map_trial import MapTrial


def junction_command(original, cap):
    def command(robot, controls, dx, dy, pose):
        x, _, _, yaw, _ = pose
        if x < 36.:
            return original(robot, controls, dx, dy, pose)
        distance = math.hypot(dx, dy)
        heading = math.atan2(dy, max(.08, dx)) * float(np.clip((distance-.22)/.7, 0, 1))
        error = (heading-yaw+math.pi) % math.tau-math.pi
        speed = min(controls.speed, distance*1.6) * max(0., math.cos(error))
        relative = math.atan2(dy, dx)-yaw
        return (speed*math.cos(relative), float(np.clip(speed*math.sin(relative), -.18, .18)),
                float(np.clip(1.4*error, -cap, cap)))
    return command


def evaluate(course, plan, mode):
    samples = []

    class ObservedRobot(MapTrial):
        def advance(self, command):
            super().advance(command)
            x, y, _, yaw, _ = stage_search.course_state(self)
            samples.append((command[0], command[1], x, y, yaw))

    choose_command = stage_search.target_command
    if mode.startswith("turn_"):
        choose_command = junction_command(choose_command, float(mode.split("_")[1]))
    started = time.monotonic()
    with patch.object(transfer_replay, "MapTrial", ObservedRobot), patch.object(stage_search, "target_command", choose_command):
        if mode == "waypoint":
            robot = ObservedRobot(course)
            robot.overlay_limit = .62
            robot.begin()
            nodes = {n["id"]: n for n in course["route_graph"]["nodes"]}
            routes = {r["id"]: r for r in course["route_graph"]["routes"]}
            stages = [*plan["approach_stages"], {"route_id":plan["route_id"], "controls":{"speed":.55}}, *plan["tail"]]
            gates, frames = [], 0
            for stage in stages:
                lane = routes[stage["route_id"]]
                frames, outcome = stage_search.traverse(robot, lane, nodes, stage_search.Controls(**stage["controls"]), frames)
                if outcome != "passed":
                    break
                gates.append(lane["to"])
            result = {"outcome": "finished" if len(gates) == len(stages) else outcome,
                      "elapsed_s": frames*.02, "contact_gates": gates}
        else:
            if mode == "velocity_only":
                plan = {**plan, "commands": [cmd[:3] for cmd in plan["commands"]]}
            result = transfer_replay.run_replay(course, plan)
    wall = time.monotonic() - started
    vx, vy, x, y, yaw = np.array(samples).T
    sideways = (np.abs(vx)<.10) & (np.abs(vy)>.15)
    intervals = np.flatnonzero(np.diff(np.r_[False, sideways, False])).reshape(-1, 2)
    longest = None
    if len(intervals):
        a, b = max(intervals, key=lambda pair: pair[1]-pair[0])
        longest = {"start_frame": int(a+1), "end_frame": int(b), "duration_s": float((b-a)*.02),
                   "delta_xy_m": [float(x[b-1]-x[a]), float(y[b-1]-y[a])],
                   "initial_final_yaw_deg": np.degrees([yaw[a], yaw[b-1]]).tolist()}
    return {"result": result, "local_replay_wall_s": wall, "live_control_frames": len(samples),
            "sideways_command_s": float(sideways.sum()*.02), "longest_sideways_command": longest,
            "p95_abs_yaw_deg": float(np.percentile(np.abs(np.degrees(yaw)),95))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("map", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    course = json.loads(args.map.read_text())
    plan = json.loads(args.plan.read_text())
    if course["course_id"] != "cloudbreak" or plan["map_id"] != "cloudbreak" or course["scene_sha256"] != plan["scene_sha256"]:
        parser.error("use matching Cloudbreak map and plan")
    modes = ("full", "velocity_only", "waypoint", "turn_0.4", "turn_0.65")
    report = {"map": course["course_id"], "scene_sha256": course["scene_sha256"],
              "runner_revision": "2d54f90b607c062396c26087f27e0512a87cec99", "control_hz": 50,
              "sideways_definition": "Absolute commanded forward speed below 0.10 m/s and lateral speed above 0.15 m/s.",
              "precision_command_width_counts": {n: sum(len(c) == n for c in plan["commands"]) for n in (3,32,61)},
              "trials": {mode: evaluate(course, plan, mode) for mode in modes}}
    args.output.write_text(json.dumps(report, indent=2)+"\n")


if __name__ == "__main__":
    main()
