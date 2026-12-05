"""Search lateral waypoint sequences on the Razor Ridge bank with the stock walking policy."""

import argparse
from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path

from robotics_course.humanoid.bank import BankCrossing
from stage_search import Controls, course_state, target_command, traverse, walk

from replay import HERE, PathTrial, load_scene


OFFSETS = (-0.65, -0.45, -0.25, 0.0, 0.25, 0.45, 0.5, 0.65)
STATIONS = (0.5, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 6.6, 7.2)
WIDTH = 40


class SearchTrial(PathTrial):
    def advance(self, command):
        super().advance(self.bank_command(command))


@dataclass
class Prefix:
    state: tuple
    frame: int
    path: tuple
    score: float
    y: float


def retain(children):
    # Allocate slots across lateral positions and target offsets so closely related
    # prefixes cannot occupy the entire beam. Fill spare slots by score.
    distinct = []
    for child in sorted(children, key=lambda p: -p.score):
        if all(abs(child.score - other.score) > 1e-5 for other in distinct):
            distinct.append(child)
    cells = Counter()
    retained, overflow = [], []
    for child in distinct:
        cell = round(child.y / 0.09), round(child.path[-1][1] / 0.2)
        cells[cell] += 1
        (retained if cells[cell] <= 3 else overflow).append(child)
    return (retained + overflow)[:WIDTH]


def next_station(robot, parent, waypoint, controls, goal):
    robot.restore(parent.state)
    robot.waypoints = (*parent.path, waypoint)
    for frame in range(parent.frame, parent.frame + 600):
        pose = course_state(robot)
        x, y, z, _, upright = pose
        if z < robot.metadata["fall_below_z"] or upright < 0.7:
            return None
        if x >= waypoint[0]:
            if abs(y - goal[1]) > 0.74:
                return None
            # Prefer upright, centered states with low lateral speed and roll rate.
            score = (upright - 0.50 * abs(y - goal[1] + 0.1)
                     - 0.14 * abs(robot.data.qvel[1]) - 0.04 * abs(robot.data.qvel[3]))
            return Prefix(robot.snapshot(), frame, robot.waypoints, score, y)
        robot.advance(target_command(robot, controls, goal[0] - x, goal[1] - y, pose))
    return None


def search(metadata, plan):
    robot = SearchTrial(metadata)
    robot.begin()
    nodes = {node["id"]: node for node in metadata["route_graph"]["nodes"]}
    routes = {lane["id"]: lane for lane in metadata["route_graph"]["routes"]}
    frame = 0
    for stage in plan["stages"]:
        lane = routes[stage["route_id"]]
        controls = Controls(**stage["controls"])
        if lane["id"] == plan["bank_route_id"]:
            break
        frame, outcome = traverse(robot, lane, nodes, controls, frame)
        if outcome != "passed":
            raise ValueError(f"Approach failed on {lane['id']}")
    frame, outcome = walk(robot, nodes[lane["from"]]["center"][0], lane["entry"][1], controls,
                          frames=frame)
    if outcome != "passed":
        raise ValueError("Could not align with the bank lane")
    deck = robot.crossing = BankCrossing.from_route(metadata, lane)
    goal = nodes[lane["to"]]["center"][0], lane["exit"][1]
    frontier = [Prefix(robot.snapshot(), frame, ((deck.start_x - 0.25, 0.0),), 0.0, goal[1])]
    for station in STATIONS:
        children = []
        for parent in frontier:
            for offset in OFFSETS:
                child = next_station(robot, parent, (deck.start_x + station, offset), controls, goal)
                if child is not None:
                    children.append(child)
        if not children:
            break
        frontier = retain(children)

    # Every finalist continues to the actual contact gate or fall. A gate outranks
    # any fall. Terminal pelvis X breaks ties in this forward-only lane.
    finalists = []
    for parent in frontier:
        robot.restore(parent.state)
        robot.waypoints = (*parent.path, (goal[0], 0.0))
        frame, outcome = walk(robot, *goal, controls, gate=lane["to"], frames=parent.frame)
        finalists.append({"waypoints": robot.waypoints, "outcome": outcome, "frame": frame,
                          "terminal_x_m": float(robot.data.qpos[0])})
    return max(finalists, key=lambda r: (r["outcome"] == "passed", r["terminal_x_m"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("map", type=Path)
    args = parser.parse_args()
    plan = json.loads((HERE / "plan.json").read_text())
    print(json.dumps(search(load_scene(args.map, plan), plan), indent=2))
