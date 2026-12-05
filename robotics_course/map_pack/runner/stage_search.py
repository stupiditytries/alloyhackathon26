"""Search complete contact-gated routes through the authored map geometry."""

from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path

import numpy as np

from course_maker.wind import acceleration_at
from map_trial import MapTrial
from robotics_course.humanoid.sim import DT


@dataclass(frozen=True)
class Controls:
    speed: float
    wind_gain: float = 0.85
    steer_gain: float = 3.2
    lateral_cap: float = 0.4
    cross_damping: float = 0.0
    wind_heading: float = 0.0
    slope_lift: float = 0.0


@dataclass
class Prefix:
    snapshot: object
    stages: tuple
    frames: int


def course_state(robot):
    x, y, z, w, qx, qy, qz = robot.data.qpos[:7]
    yaw = math.atan2(2 * (w * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
    return x, y, z, yaw, 1 - 2 * (qx * qx + qy * qy)


def target_command(robot, controls, dx, dy, pose):
    x, y, z, yaw, _ = pose
    acceleration = acceleration_at(
        robot.metadata["wind_zones"], (x, y, z), robot.data.time
    )
    forward = float(
        np.clip(dx * 1.8 - controls.wind_gain * acceleration[0], -0.22, controls.speed)
    )
    correction = (
        dy * controls.steer_gain
        - controls.wind_gain * acceleration[1]
        - controls.cross_damping * robot.data.qvel[1]
    )
    lateral = float(np.clip(correction, -controls.lateral_cap, controls.lateral_cap))
    dx_body = math.cos(yaw) * forward + math.sin(yaw) * lateral
    dy_body = -math.sin(yaw) * forward + math.cos(yaw) * lateral
    yaw_target = float(np.clip(-acceleration[1] * controls.wind_heading, -0.33, 0.33))
    command = (
        dx_body,
        dy_body,
        float(
            np.clip(
                -2.5 * (yaw - yaw_target),
                -0.32 if controls.wind_heading else -0.26,
                0.32 if controls.wind_heading else 0.26,
            )
        ),
    )
    if getattr(robot, "incline", False) and controls.slope_lift:
        feet = sorted(robot.foot_bodies)
        supports = set()
        for contact in robot.data.contact:
            for a, b in (
                (contact.geom1, contact.geom2),
                (contact.geom2, contact.geom1),
            ):
                body = robot.model.geom_bodyid[b]
                if a in robot.platforms and body in feet:
                    supports.add(feet.index(body))
        if len(supports) == 1:
            stance = supports.pop()
            offsets = np.zeros(robot.model.nu)
            support_leg, swing_leg = (
                ("left", "right") if stance == 0 else ("right", "left")
            )
            for joint, multiplier in (
                ("hip_pitch", -0.65),
                ("knee", 1.0),
                ("ankle_pitch", -0.35),
            ):
                offsets[robot.joint_index[f"{swing_leg}_{joint}_joint"]] = (
                    controls.slope_lift * multiplier
                )
            offsets[robot.joint_index[f"{support_leg}_knee_joint"]] = (
                -0.42 * controls.slope_lift
            )
            offsets[robot.joint_index[f"{support_leg}_ankle_pitch_joint"]] = (
                0.25 * controls.slope_lift
            )
            return (*command, *offsets.tolist())
    return command


def walk(
    robot,
    target_x,
    target_y,
    controls,
    gate=None,
    frames=0,
    observe=None,
    deadline=None,
):
    for _ in range(2500):
        pose = course_state(robot)
        x, y, z, _, upright = pose
        if z < robot.metadata["fall_below_z"] or upright < 0.7:
            return frames, "fall"
        dx, dy = target_x - x, target_y - y
        if gate is None:
            if abs(dx) < 0.27 and abs(dy) < 0.14:
                return frames, "passed"
        elif abs(dx) < 0.39 and abs(dy) < 0.33 and gate in robot.grounds():
            return frames, "passed"
        if deadline is not None and frames >= deadline:
            return frames, "timeout"
        robot.advance(target_command(robot, controls, dx, dy, pose))
        frames += 1
        if observe and frames % 5 == 0:
            observe(frames, robot)
    return frames, "checkpoint timeout"


def traverse(robot, route, nodes, controls, frames=0, observe=None, deadline=None):
    robot.incline = False
    frames, outcome = walk(
        robot,
        nodes[route["from"]]["center"][0],
        route["entry"][1],
        controls,
        frames=frames,
        observe=observe,
        deadline=deadline,
    )
    if outcome != "passed":
        return frames, outcome
    robot.incline = route["obstacle"] == "climb"
    try:
        return walk(
            robot,
            nodes[route["to"]]["center"][0],
            route["exit"][1],
            controls,
            gate=route["to"],
            frames=frames,
            observe=observe,
            deadline=deadline,
        )
    finally:
        robot.incline = False


def options(route):
    if route["obstacle"] == "wind":
        for speed, gain, reach in [
            (0.55, 0.85, 0.4),
            (0.45, 1.15, 0.4),
            (0.72, 0.85, 0.4),
            (0.45, 2.0, 0.5),
            (0.35, 1.6, 0.45),
            (0.65, 1.6, 0.45),
            (0.82, 1.15, 0.45),
            (0.45, 0.5, 0.4),
        ]:
            yield Controls(speed, gain, lateral_cap=reach)
        for speed, gain, heading, damping in [
            (0.4, 1.45, 0.65, 0.4),
            (0.55, 1.45, 0.45, 0.65),
            (0.68, 1.15, 0.80, 0.55),
            (0.50, 0.9, 0.65, 0.85),
            (0.34, 1.1, 1.0, 0.75),
            (0.6, 1.7, 1.2, 0.40),
        ]:
            yield Controls(
                speed,
                gain,
                steer_gain=2.7,
                lateral_cap=0.48,
                cross_damping=damping,
                wind_heading=heading,
            )
    elif route["obstacle"] == "climb":
        for speed in [0.55, 0.45, 0.72, 0.36, 0.82, 1.05, 0.27]:
            yield Controls(speed)
        for speed in [0.4, 0.6, 0.8, 1.0]:
            for lift in [0.16, 0.27, 0.40]:
                yield Controls(speed, slope_lift=lift)
    elif route["obstacle"] == "bank":
        for speed in [0.55, 0.45, 0.72, 0.36, 0.82, 1.05, 0.27, 0.65, 0.98]:
            yield Controls(speed, steer_gain=2.1, lateral_cap=0.38, cross_damping=0.65)
        yield Controls(0.55)
    else:
        for speed in [0.55, 0.45, 0.72, 0.36, 0.82, 1.05, 0.27]:
            yield Controls(speed)


def initial_order(route):
    priorities = {
        "walkway": 0,
        "ice": 1,
        "balance": 2,
        "climb": 3,
        "rollers": 4,
        "wind": 5,
        "bank": 6,
    }
    return max(route["gap_lengths_m"], default=0), priorities.get(route["obstacle"], 7)


def plan(metadata, width, on_stage=None, on_attempt=None):
    robot = MapTrial(metadata)
    robot.begin()
    nodes = {node["id"]: node for node in metadata["route_graph"]["nodes"]}
    choices = {}
    for route in metadata["route_graph"]["routes"]:
        choices.setdefault(route["from"], []).append(route)
    frontier = [Prefix(robot.snapshot(), (), 0)]
    node = "start"
    trials = 0
    while node != "finish":
        next_prefixes = []
        both = sorted(choices[node], key=initial_order)
        for route in both:
            found = []
            for controls in options(route):
                for prefix in frontier:
                    robot.restore(prefix.snapshot)
                    frames, outcome = traverse(
                        robot, route, nodes, controls, prefix.frames
                    )
                    trials += 1
                    if on_attempt:
                        on_attempt(
                            {
                                "from_gate": node,
                                "target_gate": route["to"],
                                "route_id": route["id"],
                                "prefix_routes": [
                                    step["route_id"] for step in prefix.stages
                                ],
                                "controls": asdict(controls),
                                "outcome": outcome,
                                "start_s": prefix.frames * DT,
                                "end_s": frames * DT,
                                "final_pelvis_m": robot.data.qpos[:3].tolist(),
                            }
                        )
                    if outcome != "passed":
                        continue
                    step = {"route_id": route["id"], "controls": asdict(controls)}
                    found.append(
                        Prefix(robot.snapshot(), (*prefix.stages, step), frames)
                    )
                    break
                if len(found) >= width:
                    break
            next_prefixes += found
        if not next_prefixes:
            best = min(frontier, key=lambda p: p.frames)
            return {
                "stages": best.stages,
                "gate_count": len(best.stages),
                "trials": trials,
                "sim_time_s": best.frames * DT,
                "finished": False,
                "blocked_at": node,
            }
        node = both[0]["to"]
        frontier = sorted(next_prefixes, key=lambda p: p.frames)[:width]
        if on_stage:
            on_stage(node, trials, len(frontier))
    best = min(frontier, key=lambda p: p.frames)
    return {
        "stages": best.stages,
        "gate_count": len(best.stages),
        "trials": trials,
        "sim_time_s": best.frames * DT,
        "finished": True,
    }


def verify(metadata, stages, observe=None):
    robot = MapTrial(metadata)
    robot.begin()
    nodes = {node["id"]: node for node in metadata["route_graph"]["nodes"]}
    routes = {route["id"]: route for route in metadata["route_graph"]["routes"]}
    node = "start"
    gates, frames = [], 0
    for stage in stages:
        route = routes[stage["route_id"]]
        if route["from"] != node:
            raise ValueError(f"route {route['id']} does not start at {node}")
        frames, outcome = traverse(
            robot, route, nodes, Controls(**stage["controls"]), frames, observe
        )
        if outcome != "passed":
            return {
                "finished": False,
                "contact_gates": gates,
                "elapsed_s": frames * DT,
                "outcome": outcome,
            }
        node = route["to"]
        gates.append(node)
    return {
        "finished": node == "finish",
        "contact_gates": gates,
        "elapsed_s": frames * DT,
        "outcome": node,
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--width", type=int, default=2)
    parser.add_argument("--write", type=Path)
    args = parser.parse_args()
    metadata = json.loads(args.path.read_text())
    output = plan(
        metadata, args.width, lambda node, trials, n: print(node, trials, n, flush=True)
    )
    output["map_id"] = metadata["course_id"]
    output["scene_sha256"] = metadata["scene_sha256"]
    output["verification"] = verify(metadata, output["stages"])
    if args.write:
        args.write.write_text(json.dumps(output, indent=2) + "\n")
    print(json.dumps(output), flush=True)
