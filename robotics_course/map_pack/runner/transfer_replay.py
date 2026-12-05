"""Replay a course with an instrumented precision transfer, from reset."""

from map_trial import MapTrial
from robotics_course.humanoid.sim import DT
from stage_search import Controls, course_state, traverse, walk


def run_replay(metadata, recorded, on_frame=None):
    robot = MapTrial(metadata)
    robot.overlay_limit = 0.62
    robot.begin()
    nodes = {node["id"]: node for node in metadata["route_graph"]["nodes"]}
    routes = {route["id"]: route for route in metadata["route_graph"]["routes"]}
    transfer = routes[recorded["route_id"]]
    frames = 0
    gates = []
    lane_contacts = []
    contact_windows = {}
    expected_node = "start"

    def observation(frame, sim):
        if on_frame:
            on_frame(frame, sim, len(gates))

    def result(outcome):
        return {
            "finished": outcome == "finished",
            "outcome": outcome,
            "contact_gates": gates,
            "elapsed_s": frames * DT,
            "actual_route_ids": lane_contacts,
            "contact_windows": contact_windows,
            "final_pelvis_m": robot.data.qpos[:3].tolist(),
        }

    def replay_steps(items):
        nonlocal frames, expected_node
        for entry in items:
            lane = routes[entry["route_id"]]
            if lane["from"] != expected_node:
                raise ValueError(
                    f"Route {lane['id']} starts at {lane['from']}, expected {expected_node}"
                )
            supports = set()

            def observe_route(frame, sim):
                supports.update(sim.grounds())
                observation(frame, sim)

            frames, outcome = traverse(
                robot, lane, nodes, Controls(**entry["controls"]), frames, observe_route
            )
            if outcome != "passed":
                return outcome
            if not supports.intersection(lane["platforms"]):
                return "off_route"
            lane_contacts.append(lane["id"])
            gates.append(lane["to"])
            expected_node = lane["to"]
        return "passed"

    status = replay_steps(recorded["approach_stages"])
    if status != "passed":
        return result(status)
    if transfer["from"] != expected_node:
        raise ValueError(
            f"Transfer lane {transfer['id']} does not start at {expected_node}"
        )
    x = nodes[transfer["from"]]["center"][0]
    y = transfer["entry"][1]
    frames, status = walk(
        robot, x, y, Controls(0.55), frames=frames, observe=observation
    )
    if status != "passed":
        return result(status)
    for command in recorded["commands"]:
        pose = course_state(robot)
        if pose[2] < metadata["fall_below_z"] or pose[4] < 0.7:
            return result("fall")
        supports = robot.grounds()
        for platform in transfer["platforms"]:
            if platform in supports:
                contact_windows.setdefault(platform, [frames, frames])[1] = frames
        robot.advance(command)
        frames += 1
        if frames % 5 == 0:
            observation(frames, robot)
    if list(contact_windows) != transfer["platforms"]:
        return result("missing ordered transfer contacts")
    end = nodes[transfer["to"]]["center"][0]
    frames, status = walk(
        robot,
        end,
        transfer["exit"][1],
        Controls(0.55),
        gate=transfer["to"],
        frames=frames,
        observe=observation,
    )
    if status != "passed":
        return result(status)
    gates.append(transfer["to"])
    lane_contacts.append(transfer["id"])
    expected_node = transfer["to"]
    status = replay_steps(recorded["tail"])
    if status != "passed":
        return result(status)
    return result("finished" if expected_node == "finish" else "incomplete replay")


def main():
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("map", type=Path)
    parser.add_argument("recorded_plan", type=Path)
    args = parser.parse_args()
    metadata = json.loads(args.map.read_text())
    source = json.loads(args.recorded_plan.read_text())
    if (
        metadata["course_id"] != source["map_id"]
        or metadata["scene_sha256"] != source["scene_sha256"]
    ):
        parser.error("The course ID and scene hash must match the recorded plan")
    result = run_replay(metadata, source)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result["finished"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
