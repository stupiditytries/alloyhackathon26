"""Contact-gated obstacle route running on the free-base G1."""
from dataclasses import dataclass
import json
import math
from pathlib import Path

import mujoco as mj
import numpy as np

from .sim import Humanoid

ROOT = Path(__file__).resolve().parent
ATLAS = json.loads((ROOT / "atlas.json").read_text())
STAGES = ATLAS["stages"]


def terrain_xml(long_approach=False):
    obstacles = [
        '<geom name="floor" type="plane" size="10 8 .1" rgba=".055 .095 .14 1"/>',
    ]
    for surface in ATLAS["surfaces"]:
        x, y, top = surface["pose"]
        length, width = surface["size"]
        if long_approach and surface["id"] == "start":
            x -= 1.65
            length += 3.3
        rise = surface.get("rise", 0)
        angle = math.atan2(rise, length)
        depth = .08
        obstacles.append(
            f'<geom name="{surface["id"]}" type="box" '
            f'pos="{x + depth * math.sin(angle)} {y} {top + rise/2 - depth * math.cos(angle)}" '
            f'euler="0 {-angle} 0" size="{math.hypot(length,rise)/2} {width/2} {depth}" '
            f'friction=".9 .01 .001" rgba="{surface["color"]}"/>'
        )
        for end in (-.32, .32):
            post_z = .5 * (top + rise * (.5 + end) - 2 * depth)
            obstacles.append(
                f'<geom type="box" pos="{x + end*length} {y} {post_z}" '
                f'size=".07 {width*.32} {post_z}" rgba=".20 .28 .34 1" '
                'contype="0" conaffinity="0"/>'
            )
    return "".join(obstacles)


@dataclass(frozen=True)
class State:
    xyz: tuple
    velocity: tuple
    stage: int
    support: int
    stance: int
    yaw: float
    fallen: bool
    robot: object = None


class Course(Humanoid):
    def __init__(self, long_approach=False, use_robot_facets=False):
        self.start_x = -3.45 if long_approach else 0.0
        super().__init__(terrain_xml(long_approach))
        self.platforms = {self.model.geom(surface["id"]).id: index
                          for index, surface in enumerate(ATLAS["surfaces"], 1)}
        self.floor = self.model.geom("floor").id
        self.foot_mask = {body: 1 << i for i, body in enumerate(sorted(self.foot_bodies))}
        from .facets import RobotFacets
        self.robot_facets = RobotFacets(self) if use_robot_facets else None
        self.reset()

    def reset(self):
        super().reset(ATLAS["start_height"])
        if self.start_x:
            self.data.qpos[0] = self.start_x
            mj.mj_forward(self.model, self.data)
        self.stage = self.stop_frames = 0
        self.fallen = False

    def recoverable_posture(self, x, z, upright):
        return upright >= .73 and z >= ATLAS["start_height"]+.53

    def read(self):
        x, _, z, w, qx, qy, qz = self.data.qpos[:7]
        yaw = math.atan2(2*(w*qz + qx*qy), 1-2*(qy*qy + qz*qz))
        upright = 1-2*(qx*qx + qy*qy)
        support, stance = 0, 0
        fallen = self.fallen or not self.recoverable_posture(x,z,upright)
        support_contacts = []
        for contact in self.data.contact:
            a, b = map(int, contact.geom)
            if self.model.geom_bodyid[b] == 0:
                a, b = b, a
            body = self.model.geom_bodyid[b]
            if a == self.floor:
                fallen = True
            if self.robot_facets and (a in self.platforms or a==self.floor) and body != 0:
                support_contacts.append((a,body,contact.pos.copy()))
            if a in self.platforms and body != 0:
                foot = self.foot_mask.get(body, 0)
                if not foot:
                    fallen = True
                else:
                    stance |= foot
                    support |= 1 << self.platforms[a]
        state = State(tuple(self.data.qpos[:3]), tuple(self.data.qvel[:3]), self.stage, support, stance, yaw, fallen)
        if self.robot_facets:
            from dataclasses import replace
            return replace(state,robot=self.robot_facets.observe(self,state,support_contacts))
        return state

    def step(self, command):
        self.advance(command)
        state = self.read()
        self.fallen = state.fallen
        if self.stage < len(STAGES) and not self.fallen:
            objective = STAGES[self.stage]
            mask = 1 << self.platforms[self.model.geom(objective["support"]).id]
            if state.xyz[0] >= objective["gate_x"] and state.support & mask:
                if objective["directive"] != "brake":
                    self.stage += 1
                else:
                    speed = math.hypot(*state.velocity[:2])
                    self.stop_frames = self.stop_frames + 1 if speed < .15 else 0
                    if self.stop_frames >= 12:
                        self.stage += 1
            elif objective["directive"] == "brake":
                self.stop_frames = 0
        return self.read()

    def snapshot(self):
        return super().snapshot(), self.stage, self.stop_frames, self.fallen

    def restore(self, snapshot):
        physics, self.stage, self.stop_frames, self.fallen = snapshot
        super().restore(physics)


def control(state, genes):
    speed, lateral_gain, anticipation, brake_x = genes
    stage = STAGES[state.stage]
    x, y, _ = state.xyz
    target_y = stage["target_y"]
    if state.stage == 0:
        # Shift laterally once the front of the wider offset pad is close.
        target_y += .17 * np.clip((x-anticipation)/.42, 0, .75)
    lateral = float(np.clip(lateral_gain * (target_y-y), -.24, .24))
    if stage["directive"] == "ascend":
        speed *= .88
    if stage["directive"] == "brake":
        speed = float(np.clip((brake_x-x)*2.6, 0, speed))
    yaw = float(np.clip(-2.5*state.yaw, -.2, .2))
    vx = math.cos(state.yaw)*speed + math.sin(state.yaw)*lateral
    vy = -math.sin(state.yaw)*speed + math.cos(state.yaw)*lateral
    return (float(np.clip(vx, 0, 1)), float(np.clip(vy, -.3, .3)), yaw)
