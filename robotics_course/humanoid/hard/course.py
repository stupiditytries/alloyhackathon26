"""A physical obstacle course with compliant balls and force-limited sweepers."""
from dataclasses import dataclass, replace
import json
import math
import os
from pathlib import Path

import mujoco as mj
import numpy as np

from ..sim import Humanoid

ROOT = Path(__file__).resolve().parent
# GAUNTLET_ATLAS selects a course variant, e.g. hard/variants/two_ball.json; default is the original.
ATLAS_PATH = Path(os.environ.get("GAUNTLET_ATLAS", ROOT / "atlas.json"))
ATLAS = json.loads(ATLAS_PATH.read_text())
STAGES = ATLAS["stages"]
BALLS_BY_ID = {ball["id"]: ball for ball in ATLAS["balls"]}
SURFACES_BY_ID = {surface["id"]: surface for surface in ATLAS["surfaces"]}
FORK_LANES = ATLAS.get("fork", {}).get("lanes", [])
BALL_LANDING_HALF_WIDTH = .62


def is_ball_transfer(stage):
    return 0 < stage < len(STAGES) and STAGES[stage-1]["surface"] in BALLS_BY_ID


def terrain(runup=False, parked_poles=False):
    parts = ['<geom name="pit" type="plane" size="18 10 .1" rgba=".08 .15 .23 1"/>']
    for pad in ATLAS["surfaces"]:
        lo, hi = pad["x"]
        if runup and pad["id"]=="runway":
            lo=ATLAS["runup"]["surface_start_x"]
        y, top, rise = pad["y"], pad["top"], pad.get("rise", 0)
        angle = math.atan2(rise, hi-lo)
        thickness = .085
        color = ".17 .54 .68" if not rise else ".87 .58 .15"
        parts.append(f'<geom name="{pad["id"]}" type="box" size="{math.hypot(hi-lo,rise)/2} {pad["width"]/2} {thickness}" '
                     f'pos="{(hi+lo)/2+thickness*math.sin(angle)} {y} {top+rise/2-thickness*math.cos(angle)}" '
                     f'euler="0 {-angle} 0" friction=".88 .008 .001" rgba="{color} 1"/>')
    for ball in ATLAS["balls"]:
        parts.append(f'''
        <body name="{ball["id"]}_body" pos="{ball["x"]} {ball["y"]} {ball["z"]}">
          <joint type="slide" axis="1 0 0" stiffness="1700" damping="21" range="-.085 .085" limited="true"/>
          <joint type="slide" axis="0 1 0" stiffness="1200" damping="17" range="-.12 .12" limited="true"/>
          <joint type="slide" axis="0 0 1" stiffness="2200" damping="16" springref=".035" range="-.14 .09" limited="true"/>
          <geom name="{ball["id"]}" type="sphere" size="{ball["radius"]}" mass="7"
                friction="1 .012 .001" solref=".018 .48" rgba=".91 .12 .16 1"/>
        </body>''')
    for authored in ATLAS["poles"]:
        pole = {**authored, "pivot_z": authored["pivot_z"] + 2.0} if parked_poles else authored
        parts.append(f'''
        <geom type="capsule" fromto="{pole["x"]} {pole["pivot_y"]} 0 {pole["x"]} {pole["pivot_y"]} {pole["pivot_z"]}"
              size=".055" contype="0" conaffinity="0" rgba=".32 .36 .45 1"/>
        <body pos="{pole["x"]} {pole["pivot_y"]} {pole["pivot_z"]}">
          <joint name="{pole["id"]}_joint" type="hinge" axis="1 0 0" damping="1"
                 limited="true" range="-1.24 1.24"/>
          <geom name="{pole["id"]}" type="capsule" fromto="0 0 0 0 0 {-pole["length"]}"
                size=".095" mass="4.8" friction=".56 .009 .001" rgba=".98 .58 .09 1"/>
        </body>''')
    # Fork lanes come last so the original course keeps its geom order and replays unchanged.
    for lane in FORK_LANES:
        (x0, y0), (x1, y1) = lane["from"], lane["to"]
        yaw = math.atan2(y1-y0, x1-x0)
        bank = math.radians(lane.get("bank_deg", 0))
        thickness = .085
        # Rotate by yaw about z, then bank about the lane's own long axis.
        q = (math.cos(yaw/2)*math.cos(bank/2), math.cos(yaw/2)*math.sin(bank/2),
             math.sin(yaw/2)*math.sin(bank/2), math.sin(yaw/2)*math.cos(bank/2))
        normal_y = -math.sin(bank)  # lane-frame normal tilt, rotated into world below
        nx, ny = -math.sin(yaw)*normal_y, math.cos(yaw)*normal_y
        color = ".93 .36 .22" if bank else ".17 .54 .68"
        parts.append(f'<geom name="{lane["id"]}" type="box" '
                     f'size="{math.hypot(x1-x0, y1-y0)/2} {lane["width"]/2} {thickness}" '
                     f'pos="{(x0+x1)/2 - thickness*nx} {(y0+y1)/2 - thickness*ny} {lane["top"]-thickness*math.cos(bank)}" '
                     f'quat="{q[0]} {q[1]} {q[2]} {q[3]}" friction=".88 .008 .001" rgba="{color} 1"/>')
    return "".join(parts)


@dataclass(frozen=True)
class State:
    xyz: tuple
    velocity: tuple
    stage: int
    support: int
    stance: int
    yaw: float
    pitch: float
    pole_angle: tuple
    pole_omega: tuple
    ball_motion: tuple
    fallen: bool
    robot: object = None
    ball_support_normal: float = 0.0
    ball_support_normal_y: float = 0.0
    support_ball_vz: float = 0.0
    obstacle_time: float = 0.0
    nearby_balls: tuple = ()
    intended_contact: bool = False
    ball_landing_offsets: tuple = ()


class Gauntlet(Humanoid):
    overlay_limit = .62

    def __init__(self, use_robot_facets=False, runup=False, parked_poles=False):
        self.start_x=ATLAS["runup"]["start_x"] if runup else 0.0
        self.parked_poles = parked_poles
        super().__init__(terrain(runup, parked_poles))
        from ..facets import RobotFacets
        self.robot_facets = RobotFacets(self) if use_robot_facets else None
        self.pit = self.model.geom("pit").id
        self.supports = {self.model.geom(item["id"]).id: i
                         for i,item in enumerate([*ATLAS["surfaces"], *ATLAS["balls"], *FORK_LANES])}
        self.stage_mask = [1 << self.supports[self.model.geom(item["surface"]).id] for item in STAGES]
        self.ordered_feet = tuple(self.model.body(f"{side}_ankle_roll_link").id for side in ("left", "right"))
        self.foot_mask = {body: 1 << i for i, body in enumerate(self.ordered_feet)}
        self.poles = [self.model.joint(pole["id"]+"_joint").id for pole in ATLAS["poles"]]
        self.pole_q = self.model.jnt_qposadr[self.poles]
        self.pole_v = self.model.jnt_dofadr[self.poles]
        self.robot_bodies = set(range(1, min(self.model.body(ball["id"]+"_body").id for ball in ATLAS["balls"])))
        self.ball_q = [self.model.jnt_qposadr[self.model.body(ball["id"]+"_body").jntadr[0]] for ball in ATLAS["balls"]]
        self.ball_vz = [self.model.jnt_dofadr[self.model.body(ball["id"]+"_body").jntadr[0]+2]
                        for ball in ATLAS["balls"]]
        self.reset()

    def reset(self):
        super().reset(ATLAS["start_height"])
        if self.start_x:
            self.data.qpos[0]=self.start_x
            mj.mj_forward(self.model,self.data)
        self.stage = self.dwell = 0
        self.fallen = False

    def advance_obstacles(self):
        for i, pole in enumerate(ATLAS["poles"]):
            q, v = self.pole_q[i], self.pole_v[i]
            sign = 1 if i == 0 else -1
            target = sign * (.45 + .64*math.sin(2*math.pi*self.data.time/pole["period"]+pole["phase"]))
            self.data.qfrc_applied[v] = np.clip(70*(target-self.data.qpos[q])-6*self.data.qvel[v], -72, 72)

    def read(self):
        x,y,z,w,qx,qy,qz = self.data.qpos[:7]
        yaw = math.atan2(2*(w*qz+qx*qy), 1-2*(qy*qy+qz*qz))
        pitch = math.asin(float(np.clip(2*(w*qy-qz*qx), -1, 1)))
        fallen = self.fallen or bool(1-2*(qx*qx+qy*qy) < .68 or z < .73)
        support = stance = 0
        ball_support_normal = 0.0
        ball_support_normal_y = 0.0
        support_ball_vz = 0.0
        support_contacts = []
        for contact in self.data.contact:
            a, b = map(int, contact.geom)
            if self.model.geom_bodyid[a] in self.robot_bodies:
                a, b = b, a
            body = self.model.geom_bodyid[b]
            if body not in self.robot_bodies:
                continue
            if a == self.pit:
                fallen = True
            if a in self.supports or a == self.pit:
                if self.robot_facets:
                    support_contacts.append((a,body,contact.pos.copy()))
            if a in self.supports:
                foot = self.foot_mask.get(body, 0)
                if foot:
                    stance |= foot
                    support |= 1 << self.supports[a]
                    if len(ATLAS["surfaces"]) <= self.supports[a] < len(ATLAS["surfaces"])+len(ATLAS["balls"]):
                        sign = 1 if contact.geom[0] == a else -1
                        normal = sign*contact.frame[2]
                        if normal > ball_support_normal:
                            ball_support_normal = normal
                            ball_support_normal_y = sign*float(contact.frame[1])
                            ball = self.supports[a] - len(ATLAS["surfaces"])
                            support_ball_vz = float(self.data.qvel[self.ball_vz[ball]])
                else:
                    fallen = True
        ball_motion = ()
        nearby_balls = []
        target = STAGES[self.stage]["surface"] if self.stage < len(STAGES) else None
        for index, ball in enumerate(ATLAS["balls"]):
            nearby = math.hypot(x-ball["x"], y-ball["y"]) < .85
            if target == ball["id"] or nearby:
                addr = self.ball_q[index]
                motion = tuple(float(v) for v in self.data.qpos[addr:addr+3])
                if target == ball["id"]:
                    ball_motion = motion
                if nearby:
                    nearby_balls.append((ball["id"], motion, float(self.data.qvel[self.ball_vz[index]])))
        state = State(tuple(float(v) for v in (x,y,z)), tuple(float(v) for v in self.data.qvel[:3]),
                      self.stage,support,stance,yaw,pitch,tuple(self.data.qpos[self.pole_q]),
                      tuple(self.data.qvel[self.pole_v]),ball_motion,fallen,
                      ball_support_normal=ball_support_normal, ball_support_normal_y=ball_support_normal_y,
                      support_ball_vz=support_ball_vz,
                      obstacle_time=float(self.data.time), nearby_balls=tuple(nearby_balls),
                      intended_contact=target is not None and bool(support & self.stage_mask[self.stage]))
        if self.robot_facets:
            landing_offsets = ()
            ball = BALLS_BY_ID.get(target)
            if ball is not None and abs(x - STAGES[self.stage]["gate_x"]) < BALL_LANDING_HALF_WIDTH:
                cap = self.data.geom(target).xpos.copy()
                cap[2] += ball["radius"]
                landing_offsets = tuple(tuple(self.data.xpos[foot] - cap) for foot in self.ordered_feet)
            return replace(state, robot=self.robot_facets.observe(self,state,support_contacts),
                           ball_landing_offsets=landing_offsets)
        return state

    def step(self, command):
        self.advance(command)
        state = self.read()
        self.fallen = state.fallen
        if not self.fallen and self.stage < len(STAGES):
            goal = STAGES[self.stage]
            landed = bool(state.support & self.stage_mask[self.stage] and state.xyz[0] >= goal["gate_x"])
            if self.stage == len(STAGES)-1:
                self.dwell = self.dwell+1 if landed and math.hypot(*state.velocity[:2]) < .17 else 0
                landed = self.dwell >= 12
            if landed:
                self.stage += 1
                return self.read()
        return state

    def snapshot(self):
        return super().snapshot(), self.stage, self.dwell, self.fallen

    def restore(self, snapshot):
        physics, self.stage, self.dwell, self.fallen = snapshot
        super().restore(physics)
