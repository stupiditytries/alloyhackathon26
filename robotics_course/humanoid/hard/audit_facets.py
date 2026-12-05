"""Compare archive aliasing and dwell against a reset-verified hard-course prefix."""
from ...artifact_paths import DATA

import argparse
from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
import statistics

from .course import Gauntlet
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
            "median_dwell_frames":statistics.median(runs),"reentries":reentries}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay",type=Path,default=DATA / "gauntlet.json")
    args = parser.parse_args()
    payload = json.loads(args.replay.read_text())
    sim = Gauntlet(use_robot_facets=True,runup=payload.get("runup",False), parked_poles=payload.get("parked_poles",False))
    coarse, posture, without_phase = [], [], []
    modes = Counter()
    splits = {}

    def frame(_,state):
        old = facet(replace(state,robot=None))
        modern = facet(state)
        coarse.append(old)
        posture.append(modern)
        without_phase.append(facet(state, phase_lenses=False))
        modes[state.robot.mode] += 1
        splits.setdefault(old,set()).add(modern)

    milestones,digest = verify(sim,payload["commands"],frame)
    if digest != payload["final_state_sha256"] or milestones!=payload["milestones"]:
        raise ValueError("audit did not reproduce the input replay")
    result={"frames":len(posture),"modes":dict(modes),"baseline":summary(coarse),
            "posture":summary(posture),"without_phase_lenses":summary(without_phase),
            "legacy_cells_split":sum(len(variants)>1 for variants in splits.values())}
    print(json.dumps(result,indent=2))


if __name__ == "__main__":
    main()
