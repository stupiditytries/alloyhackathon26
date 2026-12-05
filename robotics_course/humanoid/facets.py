"""Factored G1 state keys for archive compatibility across obstacle stages."""
from dataclasses import dataclass
import math

import mujoco as mj
import numpy as np


@dataclass(frozen=True)
class RobotState:
    mode: str
    local_velocity: tuple
    local_omega: tuple
    gravity: tuple
    pelvis_height: float
    knees: tuple
    knee_rates: tuple
    hips: tuple
    ankles: tuple
    elbows: tuple
    feet: tuple
    support_error: tuple
    torso_support: int


class RobotFacets:
    def __init__(self, sim):
        self.root = sim.model.joint("floating_base_joint").bodyid[0]
        self.feet = [sim.model.body(f"{side}_ankle_roll_link").id for side in ("left","right")]
        self.address = {
            joint: [sim.model.joint(f"{side}_{joint}_joint").qposadr[0] for side in ("left","right")]
            for joint in ("hip_pitch","knee","ankle_pitch","elbow")
        }
        self.knee_velocity = [sim.model.joint(f"{side}_knee_joint").dofadr[0] for side in ("left","right")]
        self.torso_support = {
            body: 1 if any(word in sim.model.body(body).name for word in ("pelvis","torso"))
            else 2 if any(word in sim.model.body(body).name for word in ("elbow","wrist","shoulder"))
            else 4 if "knee" in sim.model.body(body).name else 0
            for body in range(1,sim.model.nbody)
        }

    def observe(self, sim, state, support_contacts):
        d = sim.data
        rotation = d.xmat[self.root].reshape(3,3)
        gravity = -rotation[2]
        torso_mask = 0
        for _, body, _ in support_contacts:
            torso_mask |= self.torso_support.get(body,0)
        locations = [rotation.T@(d.xpos[body]-d.xpos[self.root]) for body in self.feet]
        supported = [pos for _,body,pos in support_contacts if body in self.feet]
        ground_z = (float(np.median([pos[2] for pos in supported])) if supported
                    else min(float(d.xpos[body,2]) for body in self.feet)-.035)
        relative_height = float(d.xpos[self.root,2])-ground_z
        if -gravity[2] < .44:
            mode = "supine" if gravity[0] < 0 else "prone"
            if abs(gravity[1]) > abs(gravity[0]):
                mode = "side"
        elif not state.stance:
            mode = "flight"
        elif relative_height < .61:
            mode = "crouch"
        else:
            mode = "stance"
        com = d.subtree_com[self.root]
        velocity = np.asarray(state.velocity)
        if supported and com[2]-ground_z > .18:
            mj.mj_subtreeVel(sim.model,d)
            com_velocity = d.subtree_linvel[self.root]
            omega = math.sqrt(9.81/(com[2]-ground_z))
            support = np.mean(supported,axis=0)
            error = rotation.T@(com+com_velocity/omega-support)
            support_error = tuple(float(value) for value in error[:2])
        else:
            support_error = ()
        values = {joint:tuple(float(x) for x in d.qpos[address]) for joint,address in self.address.items()}
        return RobotState(mode,tuple(rotation.T@velocity),tuple(d.qvel[3:6]),tuple(gravity),
                          relative_height,values["knee"],tuple(float(rate) for rate in d.qvel[self.knee_velocity]),
                          values["hip_pitch"],values["ankle_pitch"],
                          values["elbow"],tuple(tuple(foot) for foot in locations),support_error,torso_mask)


def bins(values, width, cap=8):
    return tuple(max(-cap,min(cap,round(value/width))) for value in values)


def universal(state, robot):
    """Always separate stance topology; distinguish posture at the resolution the gait needs."""
    base = (state.stage,state.support,state.stance,robot.mode,*bins(state.xyz[:2],.24,100),
            *bins(robot.local_velocity[:2],.54),*bins((state.yaw,),.40,12))
    if robot.mode == "stance":
        knees = (sum(robot.knees)/2, robot.knees[0]-robot.knees[1])
        trunk_lean = tuple(0 if abs(v)<.21 else (1 if v>0 else -1) for v in robot.gravity[:2])
        return base + (*bins(knees,.62),*trunk_lean,
                       *bins((robot.feet[0][0]-robot.feet[1][0],),.35))
    if robot.mode == "flight":
        return base + (*bins(robot.local_velocity[2:],.46),*bins(robot.knees,.40),
                       *bins(robot.local_omega[:2],.75),*bins(robot.gravity[:2],.24))
    if robot.mode == "crouch":
        return base + (*bins((robot.pelvis_height,),.10),*bins(robot.hips,.34),
                       *bins(robot.knees,.32),*bins(robot.ankles,.28))
    return base + (robot.torso_support,*bins(robot.gravity,.38),*bins(robot.elbows,.43),
                   *bins(robot.hips,.43),*bins(robot.knees,.43))


def ball_landing_facet(stance, robot, ankle_offsets):
    """Distinguish landing geometry by foot and by actual contact mode."""
    if not ankle_offsets:
        return ()
    if stance in (1, 2):
        support = stance - 1
        swing = 1 - support
        return ("landing", "single", *bins(ankle_offsets[swing], .14),
                *bins(ankle_offsets[support], .23),
                *bins((robot.knees[support], robot.ankles[support]), .27))
    left, right = ankle_offsets
    if stance == 0:
        return ("landing", "flight", *bins(left, .18), *bins(right, .18))
    return ("landing", "double", *bins(left, .18), *bins(right, .18),
            *bins(robot.knees, .32), *bins(robot.ankles, .32))


def local_locomotion(name, state, robot, target_x):
    """Use limb-specific details only where the current move makes them predictive."""
    if name in ("balance_beam","timed_push_poles") and abs(state.xyz[0]-target_x)<.85:
        dcm_y = robot.support_error[1] if robot.support_error else 0.0
        risk = abs(dcm_y) > .14 or abs(robot.gravity[1]) > .16
        return ("balance",*bins((dcm_y,),.17),
                *(bins(robot.local_omega[:1],.8) if risk else (0,)))
    if name in ("incline","warped_wall","long_jump"):
        if name=="incline" or abs(state.xyz[0]-target_x)<.9:
            stance_leg = 0 if state.stance&1 else 1
            swing_leg = 1-stance_leg
            # A slow ascent can spend several cycles in the same broad position cell.
            # Resolve stride phase and the loaded ankle locally instead of adding time.
            stride = (robot.knees[swing_leg],robot.knee_rates[swing_leg])
            return ("push_off",round(state.xyz[0]/.055),
                    *bins((robot.knees[stance_leg],robot.ankles[stance_leg]),.22),
                    *bins(stride[:1],.28),*bins(stride[1:],1.65),
                    *bins(robot.gravity[:1],.16),*bins(robot.local_velocity[2:],.32))
    return ()
