"""Build the 20 authored, branching Ninja Warrior maps and their run metadata."""

import argparse
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

if __package__:
    from .build_course import Ball, Course, Platform, Region, identifier, write_course
else:
    from build_course import Ball, Course, Platform, Region, identifier, write_course


CATALOG = Path(__file__).with_name("map_pack.json")
DECK_LENGTH = 3.8
DECK_WIDTH = 9.6
LANE_OFFSET = 2.05
THICKNESS = 0.20
SURFACE_FRICTION = 0.8

DIFFICULTIES = ("beginner", "intermediate", "advanced", "expert")

# Index zero is the beginner profile. Gaps are edge-to-edge, in metres.
PRECISION_GAPS = (0.32, 0.43, 0.55, 0.69)
PRECISION_WIDTHS = (1.12, 0.88, 0.72, 0.56)
LONG_GAPS = (0.86, 1.16, 1.46, 1.82)
ICE_FRICTION = (0.38, 0.28, 0.19, 0.12)
BANK_ANGLES = (6, 10, 14, 18)
BANK_JUMP_GAPS = (0.32, 0.42, 0.52, 0.65)
BANK_JUMP_LENGTHS = (1.18, 1.08, 0.97, 0.88)
BANK_JUMP_OFFSETS = (0.16, 0.22, 0.30, 0.36)
ZIGZAG_GAPS = (0.30, 0.37, 0.44, 0.52)
ZIGZAG_LENGTHS = (1.32, 1.22, 1.12, 1.00)
ZIGZAG_OFFSETS = (0.73, 0.80, 0.87, 0.94)
CLIMB_RISES = (0.21, 0.36, 0.51, 0.66)
WIND_BASE = (0.02, 0.03, 0.035, 0.045)
WIND_PEAK = (0.055, 0.08, 0.10, 0.13)

COLORS = {
    "walkway": (0.19, 0.66, 0.53),
    "balance": (0.93, 0.61, 0.18),
    "ice": (0.35, 0.76, 0.94),
    "bank": (0.82, 0.45, 0.27),
    "bank_jump": (0.22, 0.76, 0.65),
    "zigzag_jump": (0.93, 0.40, 0.61),
    "climb": (0.72, 0.49, 0.78),
    "precision": (0.96, 0.61, 0.28),
    "leap": (0.84, 0.32, 0.38),
    "wind": (0.43, 0.54, 0.90),
    "rollers": (0.77, 0.60, 0.38),
}


def clean(value):
    return round(value, 5)


def slab(name, x0, x1, y, width, z0, z1, color, *, thickness=THICKNESS, roll=0, friction=None):
    """Place the top face from (x0, y, z0) to (x1, y, z1)."""
    slope = math.atan2(z1 - z0, x1 - x0)
    bank = math.radians(roll)
    normal = (-math.sin(slope) * math.cos(bank), -math.sin(bank), math.cos(slope) * math.cos(bank))
    midpoint = ((x0 + x1) / 2, y, (z0 + z1) / 2)
    center = tuple(clean(coord - thickness / 2 * axis) for coord, axis in zip(midpoint, normal))
    size = (clean(math.hypot(x1 - x0, z1 - z0)), width, thickness)
    return Platform(name, center, size, 0.0, color, clean(-math.degrees(slope)), roll, friction)


@dataclass
class Lane:
    id: str
    kind: str
    x0: float
    x1: float
    y: float
    direction: int
    level: int
    platforms: list[Platform] = field(default_factory=list)
    balls: list[Ball] = field(default_factory=list)
    wind_zones: list[dict] = field(default_factory=list)
    gaps: list[float] = field(default_factory=list)

    def add(self, name, start, end, width, z0=0, z1=0, *, offset_y=0.0, **kwargs):
        self.platforms.append(
            slab(f"{self.id}_{name}", start, end, clean(self.y + offset_y), width, z0, z1,
                 COLORS[self.kind], **kwargs)
        )


def padded(lane, width, **kwargs):
    entry = lane.x0 + 1.1
    exit = lane.x1 - 1.1
    lane.add("entry", lane.x0, entry, 1.75)
    lane.add("crossing", entry, exit, width, **kwargs)
    lane.add("exit", exit, lane.x1, 1.75)


def walkway(lane):
    lane.add("deck", lane.x0, lane.x1, 1.85)


def balance(lane):
    padded(lane, (0.96, 0.78, 0.62, 0.50)[lane.level])


def ice(lane):
    padded(lane, (1.75, 1.60, 1.40, 1.26)[lane.level], friction=ICE_FRICTION[lane.level])


def bank(lane):
    padded(lane, 1.55, roll=lane.direction * BANK_ANGLES[lane.level])


def angled_jumps(lane, *, pad_count, gap, offset, length, width):
    reach = pad_count * length + (pad_count + 1) * gap
    entry_end = clean((lane.x0 + lane.x1 - reach) / 2)
    lane.add("launch", lane.x0, entry_end, 1.75)
    end = entry_end
    for index in range(pad_count):
        start = clean(end + gap)
        end = clean(start + length)
        direction = lane.direction * (-1) ** index
        lane.add(
            f"pad_{index + 1}", start, end, width, 0.42, 0.42,
            offset_y=direction * offset, roll=direction * 45, friction=1.20,
        )
    lane.add("landing", clean(end + gap), lane.x1, 1.75)
    lane.gaps.extend([gap] * (pad_count + 1))


def bank_jump(lane):
    angled_jumps(
        lane, pad_count=3, gap=BANK_JUMP_GAPS[lane.level], offset=BANK_JUMP_OFFSETS[lane.level],
        length=BANK_JUMP_LENGTHS[lane.level], width=1.50,
    )


def zigzag_jump(lane):
    angled_jumps(
        lane, pad_count=4, gap=ZIGZAG_GAPS[lane.level], offset=ZIGZAG_OFFSETS[lane.level],
        length=ZIGZAG_LENGTHS[lane.level], width=1.35,
    )


def climb(lane):
    up_end = lane.x0 + 2.15
    down_start = lane.x1 - 2.15
    height = CLIMB_RISES[lane.level]
    lane.add("ascent", lane.x0, up_end, 1.54, 0, height)
    lane.add("ridge", up_end, down_start, 1.54, height, height)
    lane.add("descent", down_start, lane.x1, 1.54, height, 0)


def precision(lane):
    middle = (lane.x0 + lane.x1) / 2
    gap = PRECISION_GAPS[lane.level]
    lane.add("runup", lane.x0, middle - 0.70 - gap, 1.70)
    lane.add("step", middle - 0.70, middle + 0.70, PRECISION_WIDTHS[lane.level])
    lane.add("landing", middle + 0.70 + gap, lane.x1, 1.70)
    lane.gaps.extend([gap, gap])


def leap(lane):
    middle = (lane.x0 + lane.x1) / 2
    gap = LONG_GAPS[lane.level]
    lane.add("runup", lane.x0, middle - gap / 2, 1.83)
    lane.add("landing", middle + gap / 2, lane.x1, 1.66)
    lane.gaps.append(gap)


def wind(lane):
    width = (1.70, 1.47, 1.25, 1.05)[lane.level]
    padded(lane, width)
    lane.wind_zones.append(
        {
            "id": f"{lane.id}_gust",
            "center": [clean((lane.x0 + lane.x1) / 2), lane.y, 0.90],
            "size": [clean(lane.x1 - lane.x0 - 2.2), clean(width + 0.6), 2.2],
            "direction": [0, -lane.direction, 0],
            "base_acceleration_m_s2": clean(9.81 * WIND_BASE[lane.level]),
            "peak_acceleration_m_s2": clean(9.81 * WIND_PEAK[lane.level]),
            "period_s": 5.0,
            "ramp_s": 0.5,
            "hold_s": 1.0,
            "phase_s": 0.0 if lane.direction < 0 else 1.35,
        }
    )


def rollers(lane):
    width = 2.65
    lane.add("alley", lane.x0, lane.x1, width)
    radius = (0.24, 0.28, 0.33, 0.37)[lane.level]
    count = (2, 2, 3, 3)[lane.level]
    # Side rails keep rebounds in the lane while leaving both ends open.
    for sign in (-1, 1):
        edge = lane.y + sign * (width / 2 - 0.06)
        lane.platforms.append(
            slab(
                f"{lane.id}_rail_{'near' if sign < 0 else 'far'}",
                lane.x0 + 0.2, lane.x1 - 0.2, clean(edge), 0.12,
                radius * 1.55, radius * 1.55, COLORS["rollers"], thickness=radius * 1.55,
            )
        )
    for index in range(count):
        sign = lane.direction * (-1) ** index
        speed = (1.45, 1.85, 2.15, 2.55)[lane.level] * (1 - 0.12 * index)
        fraction = (index + 1) / (count + 1)
        x = clean(lane.x0 + fraction * (lane.x1 - lane.x0))
        y = clean(lane.y + sign * (width / 2 - radius - 0.22))
        lane.balls.append(
            Ball(
                f"{lane.id}_ball_{index + 1}", (x, y, radius + 0.015), radius,
                (1.6, 2.7, 4.2, 5.8)[lane.level], (0.0, clean(-sign * speed), 0.0),
                (clean(math.degrees(sign * speed / radius)), 0.0, 0.0),
            )
        )


BUILD_LANE = {
    "walkway": walkway,
    "balance": balance,
    "ice": ice,
    "bank": bank,
    "bank_jump": bank_jump,
    "zigzag_jump": zigzag_jump,
    "climb": climb,
    "precision": precision,
    "leap": leap,
    "wind": wind,
    "rollers": rollers,
}


def deck_region(name, x, y):
    return Region(name, (clean(x), y, 0.85), (0.8, DECK_WIDTH, 2.2))


def build_map(spec):
    level = DIFFICULTIES.index(spec["difficulty"])
    course_id = identifier(spec["id"], "map id")
    if not spec["stages"]:
        raise ValueError(f"{course_id} needs at least one stage")
    deck_x, deck_y = 0.0, 0.0
    nodes = [deck_region("start", deck_x, deck_y)]
    platforms = [
        slab("start", -DECK_LENGTH / 2, DECK_LENGTH / 2, deck_y, DECK_WIDTH, 0, 0, (0.28, 0.46, 0.58))
    ]
    routes, balls, zones = [], [], []
    for index, stage in enumerate(spec["stages"], 1):
        x0 = clean(deck_x + DECK_LENGTH / 2)
        span, centerline_shift, negative_y, positive_y = stage
        if not 7.2 <= span <= 10.5 or abs(centerline_shift) > 1.3:
            raise ValueError(f"{course_id} stage {index}: span or shift is out of range")
        if negative_y == positive_y:
            raise ValueError(f"{course_id} stage {index}: choose different obstacles")

        x1 = clean(x0 + span)
        next_y = clean(deck_y + centerline_shift)
        mid_y = clean((deck_y + next_y) / 2)
        node_id = "finish" if index == len(spec["stages"]) else f"junction_{index}"
        for name, direction, kind in (("right", -1, negative_y), ("left", 1, positive_y)):
            lane_id = f"s{index:02d}_{name}_{kind}"
            lane = Lane(lane_id, kind, x0, x1, clean(mid_y + direction * LANE_OFFSET), direction, level)
            BUILD_LANE[kind](lane)
            platforms.extend(lane.platforms)
            balls.extend(lane.balls)
            zones.extend(lane.wind_zones)
            routes.append(
                {
                    "id": lane.id, "from": nodes[-1].id, "to": node_id, "obstacle": kind,
                    "choice": name, "entry": [x0, lane.y, 0.0], "exit": [x1, lane.y, 0.0],
                    "platforms": [p.id for p in lane.platforms], "gap_lengths_m": lane.gaps,
                    "balls": [b.id for b in lane.balls], "wind_zones": [z["id"] for z in lane.wind_zones],
                }
            )
        deck_x = clean(x1 + DECK_LENGTH / 2)
        deck_y = next_y
        nodes.append(deck_region(node_id, deck_x, deck_y))
        color = (0.21, 0.69, 0.41) if node_id == "finish" else (0.28, 0.46, 0.58)
        platforms.append(slab(node_id, x1, x1 + DECK_LENGTH, deck_y, DECK_WIDTH, 0, 0, color))

    # The safety floor stays well below the run termination height.
    low_y, high_y = min(n.center[1] for n in nodes), max(n.center[1] for n in nodes)
    platforms.append(
        slab(
            "catch_floor", -3.7, deck_x + 3.7, clean((low_y + high_y) / 2), clean(high_y - low_y + 12.0),
            -2.3, -2.3, (0.13, 0.18, 0.23),
        )
    )
    course = Course(
        course_id, (0.0, 0.0, 0.0), 0.0, -0.85, SURFACE_FRICTION,
        platforms, nodes[1:-1], nodes[-1], tuple(balls),
    )
    metadata = {
        "title": spec["title"],
        "difficulty": spec["difficulty"],
        "description": spec["description"],
        "route_graph": {"nodes": [asdict(n) for n in nodes], "routes": routes},
        "geometry": {"platforms": [asdict(p) for p in platforms], "balls": [asdict(b) for b in balls]},
        "wind_zones": zones,
    }
    return course, metadata


def export_pack(catalog, output_dir, map_id=None):
    specs = json.loads(catalog.read_text(encoding="utf-8"))
    ids = [spec["id"] for spec in specs]
    if len(ids) != len(set(ids)):
        raise ValueError("map ids must be unique")
    if map_id is not None and map_id not in ids:
        raise ValueError(f"unknown map: {map_id}")
    index = []
    for spec in specs:
        if map_id is not None and spec["id"] != map_id:
            continue
        course, data = build_map(spec)
        scene = output_dir / f"{course.id}.usda"
        metadata = write_course(course, scene, data)
        index.append(
            {"id": course.id, "title": data["title"], "difficulty": data["difficulty"],
             "description": data["description"], "scene": scene.name, "metadata": metadata.name}
        )
    if map_id is None:
        (output_dir / "index.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    return index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="directory for USDA and .run.json exports")
    parser.add_argument("--map", help="export just this map id")
    args = parser.parse_args()
    try:
        index = export_pack(CATALOG, args.out, args.map)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(f"Exported {len(index)} map(s) to {args.out}")


if __name__ == "__main__":
    main()
