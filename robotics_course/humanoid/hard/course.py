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


def terrain(runup=False, parked_poles=False, buzzer=False, punch_wall=False):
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
    if buzzer and "buzzer" in ATLAS:
        bz = ATLAS["buzzer"]
        bx, by, base_z = bz["x"], bz["y"], bz["base_z"]
        ph = bz["pedestal_height"]
        br = bz["button_radius"]
        lz, lr = bz["light_z"], bz["light_radius"]
        top_z = base_z + ph
        parts.append(f'''
        <geom name="finish_podium" type="cylinder" size=".085 {ph/2:.4f}" pos="{bx} {by} {base_z + ph/2:.4f}"
              friction=".8 .008 .001" rgba=".18 .22 .28 1"/>
        <geom name="finish_podium_cap" type="box" size=".16 .16 .03" pos="{bx} {by} {top_z:.4f}"
              rgba=".24 .29 .36 1"/>
        <geom name="finish_light_mast" type="capsule" fromto="{bx + .14:.4f} {by} {base_z:.4f} {bx + .14:.4f} {by} {lz:.4f}"
              size=".032" contype="0" conaffinity="0" rgba=".28 .33 .40 1"/>
        <geom name="finish_light" type="sphere" size="{lr:.4f}" pos="{bx + .14:.4f} {by} {lz:.4f}"
              contype="0" conaffinity="0" rgba=".32 .08 .08 1"/>
        <light name="victory_light" pos="{bx + .14:.4f} {by} {lz + .32:.4f}" dir="0 0 -1"
               directional="false" diffuse="0 0 0" specular="0 0 0"/>
        <body name="finish_button_body" pos="{bx - .02:.4f} {by} {top_z + .055:.4f}">
          <joint name="finish_button_joint" type="slide" axis="0 0 -1" stiffness="85" damping="6"
                 range="0 .05" limited="true"/>
          <geom name="finish_button" type="cylinder" size="{br:.4f} .038" mass=".4"
                friction=".9 .01 .001" rgba=".95 .14 .14 1"/>
        </body>''')
    if punch_wall and "punch_wall" in ATLAS:
        pw = ATLAS["punch_wall"]
        x0, x1 = pw["wall_x"]
        z0, z1 = pw["wall_z"]
        wy = pw["wall_y"]
        parts.append(f'''
        <geom name="punch_wall_back" type="box" size="{(x1-x0)/2:.4f} .09 {(z1-z0)/2:.4f}"
              pos="{(x0+x1)/2:.4f} {wy:.4f} {(z0+z1)/2:.4f}" rgba=".20 .25 .34 1"/>''')
        for ram in pw["rams"]:
            parts.append(f'''
        <body name="{ram["id"]}_body" pos="{ram["x"]:.4f} {wy + .11:.4f} {ram["z"]:.4f}">
          <joint name="{ram["id"]}_joint" type="slide" axis="0 1 0" damping="12"
                 limited="true" range="0 {ram["stroke"]:.4f}"/>
          <geom name="{ram["id"]}_shaft" type="capsule" fromto="0 -.22 0 0 0 0"
                size=".055" contype="0" conaffinity="0" rgba=".42 .46 .52 1"/>
          <geom name="{ram["id"]}" type="box" size=".14 .11 .16" mass="6.0"
                friction=".6 .01 .001" rgba=".96 .82 .12 1"/>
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
    buzzer_pressed: bool = False
    hand_button_dist: float = 9.99


class Gauntlet(Humanoid):
    overlay_limit = .62

    def __init__(self, use_robot_facets=False, runup=False, parked_poles=False, buzzer=False, punch_wall=False):
        self.start_x=ATLAS["runup"]["start_x"] if runup else 0.0
        self.parked_poles = parked_poles
        self.buzzer = buzzer
        self.punch_wall = punch_wall
        super().__init__(terrain(runup, parked_poles, buzzer=buzzer, punch_wall=punch_wall))
        from ..facets import RobotFacets
        self.robot_facets = RobotFacets(self) if use_robot_facets else None
        self.pit = self.model.geom("pit").id
        self.supports = {self.model.geom(item["id"]).id: i
                         for i,item in enumerate([*ATLAS["surfaces"], *ATLAS["balls"], *FORK_LANES])}
        self.stage_mask = [1 << self.supports[self.model.geom(item["surface"]).id] for item in STAGES]
        self.ordered_feet = tuple(self.model.body(f"{side}_ankle_roll_link").id for side in ("left", "right"))
        self.foot_mask = {body: 1 << i for i, body in enumerate(self.ordered_feet)}
        self.hand_bodies = {
            self.model.body(f"{side}_{part}_link").id
            for side in ("left", "right")
            for part in ("wrist_yaw", "wrist_pitch", "wrist_roll", "elbow")
        }
        self.buzzer_geom = self.model.geom("finish_button").id if buzzer else -1
        self.light_geom = self.model.geom("finish_light").id if buzzer else -1
        self.victory_light = self.model.light("victory_light").id if buzzer else -1
        self.buzzer_q = (self.model.jnt_qposadr[self.model.joint("finish_button_joint").id]
                         if buzzer else -1)
        self.buzzer_pressed = False
        self.poles = [self.model.joint(pole["id"]+"_joint").id for pole in ATLAS["poles"]]
        self.pole_q = self.model.jnt_qposadr[self.poles]
        self.pole_v = self.model.jnt_dofadr[self.poles]
        self.rams = ([self.model.joint(ram["id"]+"_joint").id for ram in ATLAS["punch_wall"]["rams"]]
                     if punch_wall and "punch_wall" in ATLAS else [])
        self.ram_q = self.model.jnt_qposadr[self.rams] if self.rams else np.array([], dtype=int)
        self.ram_v = self.model.jnt_dofadr[self.rams] if self.rams else np.array([], dtype=int)
        self.robot_bodies = set(range(1, min(self.model.body(ball["id"]+"_body").id for ball in ATLAS["balls"])))
        self.ball_q = [self.model.jnt_qposadr[self.model.body(ball["id"]+"_body").jntadr[0]] for ball in ATLAS["balls"]]
        self.ball_vz = [self.model.jnt_dofadr[self.model.body(ball["id"]+"_body").jntadr[0]+2]
                        for ball in ATLAS["balls"]]
        self.reset()

    def _apply_light_visuals(self):
        if not self.buzzer:
            return
        if self.buzzer_pressed:
            self.model.geom_rgba[self.light_geom] = (.12, 1.0, .28, 1.0)
            self.model.geom_rgba[self.buzzer_geom] = (1.0, .86, .16, 1.0)
            self.model.light_diffuse[self.victory_light] = (.35, 1.0, .45)
            self.model.light_specular[self.victory_light] = (.4, 1.0, .5)
        else:
            self.model.geom_rgba[self.light_geom] = (.32, .08, .08, 1.0)
            self.model.geom_rgba[self.buzzer_geom] = (.95, .14, .14, 1.0)
            self.model.light_diffuse[self.victory_light] = (0., 0., 0.)
            self.model.light_specular[self.victory_light] = (0., 0., 0.)

    def reset(self):
        super().reset(ATLAS["start_height"])
        if self.start_x:
            self.data.qpos[0]=self.start_x
            mj.mj_forward(self.model,self.data)
        self.stage = self.dwell = 0
        self.fallen = False
        self.buzzer_pressed = False
        self._apply_light_visuals()

    def advance_obstacles(self):
        for i, pole in enumerate(ATLAS["poles"]):
            q, v = self.pole_q[i], self.pole_v[i]
            sign = 1 if i == 0 else -1
            target = sign * (.45 + .64*math.sin(2*math.pi*self.data.time/pole["period"]+pole["phase"]))
            self.data.qfrc_applied[v] = np.clip(70*(target-self.data.qpos[q])-6*self.data.qvel[v], -72, 72)
        if self.punch_wall and self.rams:
            for i, ram in enumerate(ATLAS["punch_wall"]["rams"]):
                q, v = self.ram_q[i], self.ram_v[i]
                wave = 0.5 * (1.0 + math.sin(2*math.pi*self.data.time/ram["period"] + ram["phase"]))
                # Sharpen the punch stroke (retreat most of the cycle, punch out crisply!)
                target = ram["stroke"] * (wave ** 3)
                self.data.qfrc_applied[v] = np.clip(420*(target - self.data.qpos[q]) - 28*self.data.qvel[v], -260, 260)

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
        buzzer_hit = self.buzzer_pressed
        for contact in self.data.contact:
            a, b = map(int, contact.geom)
            if self.model.geom_bodyid[a] in self.robot_bodies:
                a, b = b, a
            body = self.model.geom_bodyid[b]
            if body not in self.robot_bodies:
                continue
            if self.buzzer and a == self.buzzer_geom and body in self.hand_bodies:
                buzzer_hit = True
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
        hand_button_dist = 9.99
        if self.buzzer:
            if float(self.data.qpos[self.buzzer_q]) >= 0.008:
                buzzer_hit = True
            bpos = self.data.geom_xpos[self.buzzer_geom]
            hand_button_dist = float(min(
                np.linalg.norm(self.data.xpos[hb] - bpos) for hb in self.hand_bodies
            ))
        state = State(tuple(float(v) for v in (x,y,z)), tuple(float(v) for v in self.data.qvel[:3]),
                      self.stage,support,stance,yaw,pitch,tuple(self.data.qpos[self.pole_q]),
                      tuple(self.data.qvel[self.pole_v]),ball_motion,fallen,
                      ball_support_normal=ball_support_normal, ball_support_normal_y=ball_support_normal_y,
                      support_ball_vz=support_ball_vz,
                      obstacle_time=float(self.data.time), nearby_balls=tuple(nearby_balls),
                      intended_contact=target is not None and bool(support & self.stage_mask[self.stage]),
                      buzzer_pressed=buzzer_hit, hand_button_dist=hand_button_dist)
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
        if self.buzzer and state.buzzer_pressed and not self.buzzer_pressed:
            self.buzzer_pressed = True
            self._apply_light_visuals()
        if not self.fallen and self.stage < len(STAGES):
            goal = STAGES[self.stage]
            landed = bool(state.support & self.stage_mask[self.stage] and state.xyz[0] >= goal["gate_x"])
            if self.stage == len(STAGES)-1:
                self.dwell = self.dwell+1 if landed and math.hypot(*state.velocity[:2]) < .17 else 0
                landed = self.dwell >= 12 and (not self.buzzer or self.buzzer_pressed)
            if landed:
                self.stage += 1
                return self.read()
        return state

    def snapshot(self):
        if self.buzzer:
            return super().snapshot(), self.stage, self.dwell, self.fallen, self.buzzer_pressed
        return super().snapshot(), self.stage, self.dwell, self.fallen

    def restore(self, snapshot):
        if self.buzzer:
            physics, self.stage, self.dwell, self.fallen, self.buzzer_pressed = snapshot
            self._apply_light_visuals()
        else:
            physics, self.stage, self.dwell, self.fallen = snapshot
        super().restore(physics)
