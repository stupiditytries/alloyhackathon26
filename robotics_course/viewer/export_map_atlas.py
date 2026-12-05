"""Export in-world overlay geometry from the authored Ninja Warrior maps."""
import argparse
import json
from pathlib import Path

from course_maker.build_pack import CATALOG, build_map


def overlay_atlas(spec):
    course, metadata = build_map(spec)
    graph = metadata["route_graph"]
    geometry = metadata["geometry"]
    platform_ids = {platform_id for route in graph["routes"] for platform_id in route["platforms"]}
    phases = [
        {"id": ball["id"], "kind": "rolling_ball", "shape": "sphere",
         "center": ball["center"], "radius": max(.85, 2.5*ball["radius"]),
         "follow_object_id": ball["id"], "samples": ["position", "velocity", "angular_velocity"]}
        for ball in geometry["balls"]
    ]
    phases.extend(
        {"id": zone["id"], "kind": "wind", "shape": "box",
         "center": zone["center"], "size": zone["size"], "period_s": zone["period_s"],
         "phase_s": zone["phase_s"]}
        for zone in metadata["wind_zones"]
    )
    return {"schema_version": 1, "course_id": course.id, "title": metadata["title"],
            "world_frame": {"units": "m", "up_axis": "Z"},
            "gates": graph["nodes"], "routes": graph["routes"],
            "platforms": [item for item in geometry["platforms"] if item["id"] in platform_ids],
            "phase_lenses": phases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--map", dest="map_id", help="Export one map ID. Default exports the catalog.")
    args = parser.parse_args()
    specs = json.loads(CATALOG.read_text())
    selected = [spec for spec in specs if args.map_id in (None, spec["id"])]
    if not selected:
        parser.error(f"unknown map: {args.map_id}")
    args.out.mkdir(parents=True, exist_ok=True)
    for spec in selected:
        atlas = overlay_atlas(spec)
        (args.out / f"{atlas['course_id']}.atlas.json").write_text(json.dumps(atlas, indent=2)+"\n")


if __name__ == "__main__":
    main()
