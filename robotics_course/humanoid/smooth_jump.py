"""Refine a verified jump with phase-shaped, rate-limited limb targets."""
from ..artifact_paths import DATA

import argparse
from copy import copy
from dataclasses import dataclass
import json
import math
from pathlib import Path
import random
import time

import numpy as np

from .directives import evaluate_jump
from .jump import JumpCourse, JumpMeasure, LANDING, LAND_SURFACE, LAUNCH_SURFACE, replay
from .sim import DT


@dataclass(frozen=True)
class LandingFeedback:
    launch_shift_frames: int
    reach_window_s: float
    lateral_gain: float
    yaw_rate_gain: float


def smoothstep(x):
    x=max(0.,min(1.,x))
    return x*x*(3.-2.*x)


def action_vector(sim, command):
    size=sim.model.nu+3
    if len(command)==3:
        return np.pad(np.asarray(command,dtype=float),(0,size-3))
    if len(command)!=size:
        raise ValueError("the refinement seed must use relative joint overlays")
    return np.asarray(command,dtype=float)


def technique(sim,state,measure,tick,launch_frame,genes,reach_window_s=.22):
    push,swing,reach,absorb,mix,_ = genes
    overlay=np.zeros(sim.model.nu)
    left,right=sorted(sim.foot_bodies)
    lead=0 if sim.data.xpos[left,0]>sim.data.xpos[right,0] else 1
    flight=measure.takeoff is not None and measure.touchdown is None and not state.stance
    body_velocity=state.velocity[0]
    if flight:
        foot_z=min(sim.data.xpos[left,2],sim.data.xpos[right,2])-.04
        eta=evaluate_jump(state,"flight",foot_z=foot_z,mat_height=sim.mat_height,landing_x=LANDING,mass=0)
        late=smoothstep((reach_window_s-eta.eta_s)/.15)
        early=smoothstep(measure.air/4)*(1-.75*late)
        for lf,side in enumerate(("left","right")):
            overlay[sim.joint_index[f"{side}_hip_pitch_joint"]]=-.12*early-reach*late
            overlay[sim.joint_index[f"{side}_knee_joint"]]=.19*early-.24*late
            overlay[sim.joint_index[f"{side}_ankle_pitch_joint"]]=-.12*late
            overlay[sim.joint_index[f"{side}_shoulder_pitch_joint"]]=(-.20 if lf==lead else .20)*early+.12*late
        return overlay,mix
    if measure.touchdown:
        age=tick-measure.touchdown[0]
        absorb_window=smoothstep((age+2)/4)*(1-smoothstep((age-6)/9))
        for side in ("left","right"):
            overlay[sim.joint_index[f"{side}_knee_joint"]]=absorb*absorb_window
            overlay[sim.joint_index[f"{side}_hip_pitch_joint"]]=-.11*absorb_window
            overlay[sim.joint_index[f"{side}_ankle_pitch_joint"]]=-.085*absorb_window
        return overlay,mix
    t=tick-launch_frame
    lower=smoothstep((t+15)/7)*(1-smoothstep((t+8)/5))
    extend=smoothstep((t+9)/5)*(1-smoothstep((t+2)/6))
    for lf,side in enumerate(("left","right")):
        stance=bool(state.stance & (1<<lf))
        overlay[sim.joint_index[f"{side}_hip_pitch_joint"]]=(-.13*lower+.16*extend) if stance else -.22*swing*extend
        overlay[sim.joint_index[f"{side}_knee_joint"]]=(.27*lower-push*extend) if stance else .30*swing*extend
        overlay[sim.joint_index[f"{side}_ankle_pitch_joint"]]=(-.13*lower+.26*extend) if stance else 0
        overlay[sim.joint_index[f"{side}_shoulder_pitch_joint"]]=(.32 if stance else -.24)*extend
    return overlay,mix*min(1.,max(.55,body_velocity))


def jerk(samples,takeoff,landing):
    if takeoff is None or landing is None:
        return math.inf
    window=np.array(samples[max(0,takeoff-7):min(len(samples),landing+12)])
    if len(window)<5:
        return math.inf
    j=np.diff(window,n=2,axis=0)/DT**2
    return float(np.sqrt(np.mean(j*j)))


def sample(sim,ref,anchor,genes,feedback=None):
    start,save,measure,history=anchor
    sim.restore(save)
    measure=copy(measure)
    qd=list(history)
    actions=list(ref["commands"][:start])
    previous=action_vector(sim,actions[-1])
    takeoff=ref["takeoff"][0]
    reach_window = .22
    if feedback:
        takeoff += feedback.launch_shift_frames
        reach_window = feedback.reach_window_s
        landing_y = sim.model.geom("landing_mat").pos[1]
        feet = sorted(sim.foot_bodies)
    for tick in range(start,len(ref["commands"])+25):
        state=sim.read()
        original=action_vector(sim,ref["commands"][min(tick,len(ref["commands"])-1)])
        overlay,mix=technique(sim,state,measure,tick,takeoff,genes,reach_window)
        if measure.touchdown and tick-measure.touchdown[0] > 14:
            mix=0
        desired=original.copy()
        desired[3:]=(1-mix)*original[3:]+mix*overlay
        if feedback and measure.takeoff and not measure.touchdown and not state.stance:
            foot_z = min(sim.data.xpos[foot, 2] for foot in feet) - .04
            hit = evaluate_jump(state, "flight", foot_z=foot_z, mat_height=sim.mat_height,
                                landing_x=LANDING, mass=0)
            projected_y = state.xyz[1] + min(hit.eta_s, .35) * state.velocity[1]
            shift = feedback.lateral_gain * (landing_y - projected_y)
            desired[0] = max(0.0, desired[0] + math.sin(state.yaw) * shift)
            desired[1] = np.clip(desired[1] + math.cos(state.yaw) * shift, -.3, .3)
            desired[2] = np.clip(desired[2] - feedback.yaw_rate_gain * sim.data.qvel[5], -.2, .2)
        desired[:3]=previous[:3]+np.clip(desired[:3]-previous[:3],-.13,.13)
        delta=genes[-1]
        desired[3:]=previous[3:]+np.clip(desired[3:]-previous[3:],-delta,delta)
        command=tuple(float(v) for v in desired)
        previous=desired
        deck=sim.foot_contact_x(LAUNCH_SURFACE)
        after=sim.step(command)
        actions.append(command)
        qd.append(sim.data.qvel[sim.qvel_ids].copy())
        measure.update(tick+1,state,after,deck,sim.foot_contact_x(LAND_SURFACE))
        if after.fallen or measure.valid:
            break
    if after.fallen or not measure.valid:
        return None
    span=measure.land_foot_x-measure.launch_foot_x
    smooth=jerk(qd,measure.takeoff[0],measure.touchdown[0])
    return span,smooth,actions,measure


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seconds",type=float,default=100)
    p.add_argument("--verify", type=Path, help="Replay a recorded jump and verify the contact gates")
    p.add_argument("--count", type=int, help="Maximum number of candidate rollouts")
    p.add_argument("--adaptive", action="store_true", help="Screen launch timing and projected landing feedback")
    p.add_argument("--seed",type=int,default=92)
    p.add_argument("--input",type=Path,default=DATA / "run_and_jump.json")
    p.add_argument("--output",type=Path,default=DATA / "smooth_jump.json")
    args=p.parse_args()
    if args.verify:
        recorded = json.loads(args.verify.read_text())
        sim = JumpCourse(recorded["kicker_rise"], recorded.get("mat_height", .335),
                         legacy="mat_height" not in recorded)
        outcome, marks, digest = replay(sim, recorded["commands"])
        if not outcome["completed"] or marks != recorded["milestones"] or digest != recorded["final_state_sha256"]:
            raise ValueError("Jump replay differs from the saved result")
        print(f"Verified {len(recorded['commands'])} frames, gates {marks}, hash {digest}")
        return
    if not math.isfinite(args.seconds) or args.seconds <= 0 or (args.count is not None and args.count < 1):
        p.error("seconds and count must be positive")
    ref=json.loads(args.input.read_text())
    sim=JumpCourse(ref["kicker_rise"],ref["mat_height"])
    rng=random.Random(args.seed)
    anchors=[]
    measure=JumpMeasure()
    qd=[]
    for tick,command in enumerate(ref["commands"]):
        state=sim.read()
        if ref["takeoff"][0]-18<=tick<=ref["takeoff"][0]+7:
            anchors.append((tick,sim.snapshot(),copy(measure),tuple(qd)))
        deck=sim.foot_contact_x(LAUNCH_SURFACE)
        after=sim.step(command)
        qd.append(sim.data.qvel[sim.qvel_ids].copy())
        measure.update(tick+1,state,after,deck,sim.foot_contact_x(LAND_SURFACE))
    if not measure.valid:
        raise ValueError("refinement seed did not finish")
    base_span=measure.land_foot_x-measure.launch_foot_x
    base_jerk=jerk(qd,measure.takeoff[0],measure.touchdown[0])
    deadline=time.monotonic()+args.seconds
    print("baseline",base_span,base_jerk,flush=True)
    best_score=0.
    tried=valid=0
    while time.monotonic()<deadline and (args.count is None or tried < args.count):
        tried+=1
        anchor=rng.choice(anchors)
        params=(rng.uniform(.22,.46),rng.uniform(.5,1.0),rng.uniform(.25,.52),
                rng.uniform(.13,.33),rng.uniform(.08,.63),rng.uniform(.025,.16))
        feedback = None
        if args.adaptive:
            feedback = LandingFeedback(rng.randint(-4, 4), rng.uniform(.17, .29),
                                       rng.uniform(.10, 1.5), rng.uniform(.02, .18))
        result=sample(sim,ref,anchor,params,feedback)
        if not result:
            continue
        valid+=1
        span,smooth,actions,measure=result
        score=(span/base_span-1.)+.8*(1.-smooth/base_jerk)
        if span<=base_span or smooth>=base_jerk or score<=best_score:
            continue
        outcome,marks,digest=replay(JumpCourse(ref["kicker_rise"],ref["mat_height"]),actions)
        if not outcome["completed"]:
            raise ValueError("refinement did not replay")
        best_score=score
        payload={**ref,**outcome,"commands":actions,"milestones":marks,"final_state_sha256":digest,
                 "baseline_foot_span_m":base_span,"foot_span_m":span,"baseline_jerk_rad_s3":base_jerk,
                 "jerk_rad_s3":smooth,"refinement_genes":params,
                 "landing_feedback": vars(feedback) if feedback else None}
        args.output.write_text(json.dumps(payload,separators=(",",":"))+"\n")
        print("improved",tried,"span",span,"jerk",smooth,"frames",len(actions),flush=True)
    print("evaluated",tried,"finished",valid,"joint improvement",best_score,flush=True)


if __name__=="__main__":
    main()
