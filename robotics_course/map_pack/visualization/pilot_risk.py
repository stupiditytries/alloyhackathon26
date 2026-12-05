"""Build an observed route-risk report from the published G1 friction pilot."""

import argparse
import json
from pathlib import Path

from robotics_course.route_risk import analyze


def pilot_report():
    directory = Path(__file__).resolve().parent
    index = json.loads((directory / "index.json").read_text())
    rows = []
    scenes = {}
    for name in index["manifests"]:
        manifest = directory / name
        for row in json.loads(manifest.read_text())["runs"]:
            if row.get("cohort") != "matched_friction" or row["course_id"] != "first_footing":
                continue
            conditions = dict(row["conditions"])
            conditions["friction_profile"] = conditions.pop("profile")
            conditions["wind_profile_id"] = conditions.pop("wind_profile")
            phase = conditions.pop("gust_phase_offset_s")
            scene = json.loads((manifest.parent / row["scene_metadata"]).read_text())
            if (scene["course_id"] != row["course_id"] or scene["scene_sha256"] != row["course_revision"]
                    or scene["surface_friction"] != conditions["friction_coefficient"]):
                raise ValueError(f"Scene mismatch for {row['run_id']}")
            key = (conditions["friction_profile"], conditions["friction_coefficient"])
            if scenes.setdefault(key, scene)["scene_sha256"] != scene["scene_sha256"]:
                raise ValueError(f"Conflicting scene revisions for {key}")
            rows.append({
                **row, "conditions": conditions, "environment_seed": row["seed"],
                "environment_realization": {"gust_phase_offset_s": phase},
                "vehicle_id": "G1", "controller_revision": row["policy_source_revision"],
                "events": json.loads((manifest.parent / row["events"]).read_text()),
            })
    if not rows:
        raise ValueError("The index contains no First Footing matched-friction trials")
    course = dict(next(iter(scenes.values())))
    course["scene_variants"] = [
        {"friction_profile": profile, "friction_coefficient": friction,
         "course_revision": scene["scene_sha256"]}
        for (profile, friction), scene in sorted(scenes.items())
    ]
    return analyze(course, {
        "sweep_id": rows[0]["sweep_id"], "evidence_source": "simulation",
        "independent_holdout": False, "vehicle_id": "G1",
        "controller_revision": rows[0]["controller_revision"], "runs": rows,
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.write_text(json.dumps(pilot_report(), indent=2, allow_nan=False) + "\n")
