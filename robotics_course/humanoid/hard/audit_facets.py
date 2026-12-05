"""Compare archive aliasing and dwell against a reset-verified hard-course prefix."""
from ...artifact_paths import DATA

import argparse
from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
import statistics

from ..facets import bins
from .course import Gauntlet, STAGES
from .facets import facet
from .run import verify


def summary(keys):
    runs = []
    previous = None
    reentries = 0
    seen = set()
    for key in keys:
        if key == previous:
            runs[-1] += 1
        else:
            runs.append(1)
            reentries += key in seen
            seen.add(key)
            previous = key
    return {"cells":len(seen),"compression":round(len(keys)/len(seen),2),
            "median_dwell_frames":statistics.median(runs),"max_dwell_frames":max(runs),
            "reentries":reentries}


def legacy_landing_key(state):
    """Recreate the old partition in the intended ball's approach region."""
    robot = state.robot
    support = 0 if state.stance == 1 else 1
    swing = 1 - support
    return facet(replace(state, ball_landing_offsets=())) + (
        "landing", *bins(robot.feet[swing][:1], .16), *bins(robot.feet[swing][2:], .14),
        *bins((robot.knees[support], robot.ankles[support]), .27),
    )


def landing_summary(observations):
    prior, current, stances = zip(*observations)
    old_to_new, new_to_old = {}, {}
    for old, new, _ in observations:
        old_to_new.setdefault(old, set()).add(new)
        new_to_old.setdefault(new, set()).add(old)
    return {"frames":len(observations), "old":summary(prior), "new":summary(current),
            "stance_frames":dict(Counter(("flight", "left", "right", "double")[s] for s in stances)),
            "prior_cells_split":sum(len(keys)>1 for keys in old_to_new.values()),
            "new_cells_merging_prior":sum(len(keys)>1 for keys in new_to_old.values())}


def audit(path):
    payload = json.loads(path.read_text())
    sim = Gauntlet(use_robot_facets=True,runup=payload.get("runup",False), parked_poles=payload.get("parked_poles",False))
    coarse, posture, without_phase = [], [], []
    modes = Counter()
    splits = {}
    landing_regions = {}

    def frame(_,state):
        old = facet(replace(state,robot=None))
        modern = facet(state)
        coarse.append(old)
        posture.append(modern)
        without_phase.append(facet(state, phase_lenses=False))
        modes[state.robot.mode] += 1
        splits.setdefault(old,set()).add(modern)
        if state.ball_landing_offsets:
            ball = STAGES[state.stage]["surface"]
            landing_regions.setdefault(ball, []).append((legacy_landing_key(state), modern, state.stance))

    milestones,digest = verify(sim,payload["commands"],frame)
    if digest != payload["final_state_sha256"] or milestones!=payload["milestones"]:
        raise ValueError("audit did not reproduce the input replay")
    return {"replay":path.name,"frames":len(posture),"modes":dict(modes),"baseline":summary(coarse),
            "posture":summary(posture),"without_phase_lenses":summary(without_phase),
            "legacy_cells_split":sum(len(variants)>1 for variants in splits.values()),
            "landing_regions":{ball:landing_summary(pairs) for ball,pairs in landing_regions.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, action="append", help="Replay to audit. Repeat to compare tapes.")
    args = parser.parse_args()
    results = [audit(path) for path in (args.replay or [DATA / "gauntlet.json"])]
    print(json.dumps(results[0] if len(results)==1 else results, indent=2))


if __name__ == "__main__":
    main()
