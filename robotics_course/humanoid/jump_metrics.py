"""Independent jump-mechanics diagnostics from the actual contact solver."""
import argparse
import json
import math
from pathlib import Path

import mujoco as mj
import numpy as np

from .directives import evaluate_jump
from .jump import JumpCourse, LANDING, LAND_SURFACE, LAUNCH_SURFACE, replay
from .sim import DT

GRAVITY=9.81


class ContactMeter:
    def __init__(self, sim):
        self.sides = {body:i for i,body in enumerate(sorted(sim.foot_bodies))}
        self.wrench = np.zeros(6)
        self.mass = float(sim.model.body_subtreemass[sim.model.body("pelvis").id])
        self.clear()

    def clear(self):
        self.impulse = np.zeros((2,3))
        self.deck_impulse = np.zeros(3)
        self.mat_peak = 0.0
        self.vertical_peak = 0.0
        self.work = 0.0

    def collect(self, sim):
        dt = sim.model.opt.timestep
        normal = mat = 0.0
        for index,contact in enumerate(sim.data.contact):
            geom_a,geom_b = map(int,contact.geom)
            body_a,body_b = (int(sim.model.geom_bodyid[g]) for g in (geom_a,geom_b))
            if body_b in self.sides and geom_a in sim.platforms:
                side,support,sign = self.sides[body_b],sim.platforms[geom_a],1
            elif body_a in self.sides and geom_b in sim.platforms:
                side,support,sign = self.sides[body_a],sim.platforms[geom_b],-1
            else:
                continue
            mj.mj_contactForce(sim.model,sim.data,index,self.wrench)
            force = sign*contact.frame.reshape(3,3).T@self.wrench[:3]
            self.impulse[side] += force*dt
            normal += max(0.,force[2])
            if support==LAUNCH_SURFACE:
                self.deck_impulse += force*dt
            if support==LAND_SURFACE:
                mat += max(0.,force[2])
        self.vertical_peak=max(self.vertical_peak,normal)
        self.mat_peak=max(self.mat_peak,mat)
        torque=sim.data.actuator_force
        joint_velocity=sim.data.qvel[sim.qvel_ids]
        self.work+=float(np.maximum(0.,torque*joint_velocity).sum())*dt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay",type=Path)
    parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    trace=json.loads(args.replay.read_text())
    sim=JumpCourse(trace["kicker_rise"],trace["mat_height"])
    sim.contact_meter=ContactMeter(sim)
    m=sim.contact_meter
    takeoff=trace["takeoff"][0]
    landing=trace["landing"][0]
    series=[]
    push=np.zeros(3)
    work=0.0
    mat_peak=0.0

    def frame(tick,state):
        nonlocal work,mat_peak
        if takeoff-8<tick<=takeoff:
            push[:]+=m.deck_impulse
        if tick>=landing:
            mat_peak=max(mat_peak,m.mat_peak)
        work+=m.work
        if tick<takeoff-8:
            return
        phase=("load" if tick<takeoff else "flight" if tick<landing else "settle")
        if tick==len(trace["commands"]) and trace["completed"]:
            phase="complete"
        foot_z=min(float(sim.data.xpos[foot,2]) for foot in sim.foot_bodies)-.035
        estimate=evaluate_jump(state,phase,foot_z=foot_z,mat_height=sim.mat_height,
                               landing_x=LANDING,mass=m.mass)
        series.append({"frame":tick,"phase":estimate.phase,
                       "eta_s":estimate.eta_s if math.isfinite(estimate.eta_s) else None,
                       "launch_deficit_ns":estimate.launch_deficit_ns,
                       "predicted_touchdown_x":estimate.predicted_touchdown_x,
                       "foot_impulse_ns":m.impulse.tolist(),"peak_vertical_force_n":m.vertical_peak,
                       "joint_work_j":m.work})

    result,events,checksum=replay(sim,trace["commands"],frame)
    if not result["completed"] or events!=trace["milestones"] or checksum!=trace["final_state_sha256"]:
        raise ValueError("contact instrumentation did not reproduce the jump")
    summary={"robot_mass_kg":m.mass,"push_window_s":8*DT,"ground_impulse_ns":push.tolist(),
             "net_vertical_impulse_ns":float(push[2]-m.mass*GRAVITY*8*DT),
             "landing_peak_force_n":mat_peak,"landing_peak_bodyweights":mat_peak/(m.mass*GRAVITY),
             "total_positive_joint_work_j":work,"air_time_s":(landing-takeoff)*DT}
    print(json.dumps(summary,indent=2))
    if args.output:
        args.output.write_text(json.dumps({"summary":summary,"frames":series},indent=2)+"\n")


if __name__=="__main__":
    main()
