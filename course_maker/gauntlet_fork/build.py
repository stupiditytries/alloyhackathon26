"""Export the two-route G1 pitch course. Run as python3 -m course_maker.gauntlet_fork.build."""

import argparse
import math
from dataclasses import asdict
from pathlib import Path

from course_maker.build_course import Course, Region, SprungBall, number, write_course
from course_maker.build_pack import slab


def export(output, slope_friction):
    grip = number(slope_friction, "slope friction")
    if grip <= 0:
        raise ValueError("slope friction must be positive")
    deck_width = 3.6
    start = Region("start", (0, 0, 0.8), (0.6, deck_width, 2))
    finish = Region("finish", (4.11, 0, 0.8), (0.6, deck_width, 2))
    deck_color = (0.26, 0.40, 0.47)
    left_y, right_y = 0.9, -0.9
    takeoff = slab("takeoff", 0.8, 1.25, left_y, 0.96, 0, 0, deck_color)
    landing = slab("landing", 2.86, 3.31, left_y, 0.96, 0, 0, deck_color)
    slope = slab("side_slope", 0.8, 3.31, right_y, 1.2, 0, 0, (0.26, 0.64, 0.77),
                 roll=14, friction=grip)
    platforms = [
        slab("start", -0.8, 0.8, 0, deck_width, 0, 0, deck_color),
        takeoff, landing, slope,
        slab("finish", 3.31, 4.91, 0, deck_width, 0, 0, (0.23, 0.55, 0.43)),
        slab("catch_floor", -1.2, 5.31, 0, 4.4, -1.65, -1.65, (0.13, 0.17, 0.20)),
    ]
    balls = (
        SprungBall("red_ball_one", (1.68, 0.81, -0.29), 0.35, 7, (0, 0, 0), (0, 0, 0)),
        SprungBall("red_ball_two", (2.43, 0.99, -0.27), 0.35, 7, (0, 0, 0), (0, 0, 0)),
    )
    first, last = balls
    gaps = [
        round(first.center[0] - first.radius - 1.25, 4),
        round(math.dist(first.center[:2], last.center[:2]) - first.radius - last.radius, 4),
        round(2.86 - last.center[0] - last.radius, 4),
    ]
    routes = []
    for choice, obstacle, y, supports, ball_ids, route_gaps, required in (
        ("left", "sprung_balls", left_y, [takeoff.id, landing.id], [b.id for b in balls],
         gaps, [takeoff.id, first.id, last.id, landing.id, finish.id]),
        ("right", "slippery_slope", right_y, [slope.id], [], [], [slope.id, finish.id]),
    ):
        routes.append({
            "id": f"s01_{choice}_{obstacle}", "from": start.id, "to": finish.id,
            "choice": choice, "obstacle": obstacle, "entry": [0.8, y, 0], "exit": [3.31, y, 0],
            "platforms": supports, "balls": ball_ids, "wind_zones": [],
            "gap_lengths_m": route_gaps,
            "required_contact_order": required,
        })
    course = Course("gauntlet_fork", (0, 0, 0), 0, -0.8, 0.8, platforms, [], finish, balls)
    return write_course(course, output, {
        "title": "Gauntlet Fork",
        "description": "Two sprung balls on the left or a continuous, outward-banked slope on the right.",
        "route_graph": {"nodes": [asdict(start), asdict(finish)], "routes": routes},
        "geometry": {"platforms": [asdict(p) for p in platforms], "balls": [asdict(b) for b in balls]},
        "surface_contact_priorities": {slope.id: 2}, "wind_zones": [],
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path(__file__).with_name("gauntlet_fork.usda"))
    parser.add_argument("--slope-friction", type=float, default=0.28)
    args = parser.parse_args()
    print(export(args.out, args.slope_friction))
