"""Audit bucket dwell and nonconsecutive returns on the original G1 replays."""
from ..artifact_paths import DATA

from collections import Counter
import json
from pathlib import Path
from statistics import median

from .course import Course, STAGES
from .facets import local_locomotion, universal
from .run import facet as legacy_key, verify


def timeline(keys, states):
    blocks = []
    for index,key in enumerate(keys,1):
        if not blocks or key != blocks[-1][0]:
            blocks.append([key,index,index])
        else:
            blocks[-1][2] = index
    last = {}
    returns = []
    for key,start,end in blocks:
        if key in last:
            previous_start,previous_end = last[key]
            a,b = states[previous_end-1],states[start-1]
            returns.append({"previous":[previous_start,previous_end],"current":[start,end],
                            "intervening_frames":start-previous_end-1,
                            "stage":b.stage,"stance_changed":a.stance!=b.stance,
                            "yaw_change_rad":round(abs(a.yaw-b.yaw),3),
                            "knee_change_rad":round(max(abs(x-y) for x,y in zip(a.robot.knees,b.robot.knees)),3)})
        last[key]=(start,end)
    dwell = [end-start+1 for _,start,end in blocks]
    return {"keys":len(last),"runs":len(blocks),"reentry_events":len(returns),
            "mean_dwell":round(len(keys)/len(blocks),2),"median_dwell":median(dwell),
            "max_dwell":max(dwell),"dwell_histogram":dict(sorted(Counter(dwell).items())),
            "longest_reentries":sorted(returns,key=lambda item:item["intervening_frames"],reverse=True)[:8]}


def model_key(state, jump=False):
    key = universal(state,state.robot)
    if jump and state.stage>=3:
        from .jump import LANDING,LIP
        name = "long_jump" if state.xyz[0]<LANDING else "spring_ball_landing"
        return key+local_locomotion(name,state,state.robot,LIP if name=="long_jump" else LANDING)
    if state.stage<len(STAGES):
        stage=STAGES[state.stage]
        key += local_locomotion(stage["id"],state,state.robot,stage["gate_x"])
    return key


def audit(path):
    data=json.loads(path.read_text())
    states=[]
    is_jump = data.get("profile")=="long_jump_v1"
    if is_jump:
        from .jump import JumpCourse,replay
        sim=JumpCourse(data["kicker_rise"],data["mat_height"],use_robot_facets=True)
        _,milestones,digest=replay(sim,data["commands"],lambda _,state:states.append(state))
    else:
        sim=Course(long_approach=data.get("profile")=="sprint_balance_v1",use_robot_facets=True)
        milestones,digest=verify(sim,data["commands"],lambda _,state:states.append(state))
    if milestones!=data["milestones"] or digest!=data["final_state_sha256"]:
        raise ValueError(f"Replay hash or milestones do not match: {path}")
    return {"name":path.name,"frames":len(states),"modes":dict(Counter(s.robot.mode for s in states)),
            "legacy":timeline([legacy_key(state) for state in states],states),
            "posture":timeline([model_key(state,is_jump) for state in states],states)}


def main():
    import argparse

    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths",type=Path,nargs="*",
                        default=[DATA / name for name in ("balance.json","fast_balance.json","running_balance.json","long_jump.json")])
    parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    report=[audit(path) for path in args.paths]
    if args.output:
        args.output.write_text(json.dumps(report,indent=2)+"\n")
    for item in report:
        print(item["name"],item["frames"],item["modes"],
              {key:(item[key]["keys"],item[key]["reentry_events"],item[key]["mean_dwell"])
               for key in ("legacy","posture")})


if __name__=="__main__":
    main()
