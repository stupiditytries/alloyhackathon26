"""MuJoCo course, physical checkpointing and route objectives."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from xml.sax.saxutils import quoteattr

import mujoco as mj
import numpy as np

ROOT = Path(__file__).resolve().parent
ATLAS = json.loads((ROOT / "atlas.json").read_text())
PADS = [ATLAS["start"], *ATLAS["stages"]]
DT = 0.02
SUBSTEPS = 10
RADIUS = 0.115


def course_xml():
    pads = []
    for index, pad in enumerate(PADS):
        x, y = pad["center"]
        width, depth = pad["size"]
        color = ["0.14 0.4 0.66", "0.07 0.65 0.67", "0.85 0.31 0.13", "0.29 0.69 0.32"][index]
        pads.append(f'<geom name="pad{index}" type="box" pos="{x} {y} {pad["top"]/2}" '
                    f'size="{width/2} {depth/2} {pad["top"]/2}" rgba="{color} 1"/>')
    return f"""<mujoco model={quoteattr(ATLAS["name"])}>
      <option timestep="{DT/SUBSTEPS}" integrator="implicitfast"/>
      <visual><global offwidth="960" offheight="540"/><quality shadowsize="2048"/></visual>
      <worldbody>
        <light pos="1 -2 5" dir="0 0 -1" diffuse="0.85 0.85 0.85"/>
        <geom name="pit" type="plane" size="8 4 .1" rgba=".07 .15 .22 1"/>
        <camera name="course" pos="2.35 -4.6 2.7" xyaxes="1 .15 0 -.06 .40 .91"/>
        {''.join(pads)}
        <body name="hopper" pos="0 0 {PADS[0]['top'] + RADIUS}">
          <joint name="x" type="slide" axis="1 0 0"/>
          <joint name="y" type="slide" axis="0 1 0"/>
          <joint name="z" type="slide" axis="0 0 1"/>
          <geom name="foot" type="sphere" size="{RADIUS}" mass="1"
                friction=".32 .01 .001" rgba="1 .77 .16 1"/>
          <geom type="capsule" fromto="0 0 .04 0 0 .25" size=".055" mass=".1"
                contype="0" conaffinity="0" rgba=".9 .93 .98 1"/>
          <geom type="sphere" pos="0 0 .27" size=".075" mass=".1" contype="0"
                conaffinity="0" rgba=".9 .93 .98 1"/>
        </body>
      </worldbody>
      <actuator>
        <motor joint="x" ctrlrange="-42 42"/>
        <motor joint="y" ctrlrange="-42 42"/>
        <motor joint="z" ctrlrange="0 230"/>
      </actuator>
    </mujoco>"""


@dataclass(frozen=True)
class State:
    xyz: tuple
    velocity: tuple
    support: int
    stage: int
    fallen: bool


class Course:
    def __init__(self):
        self.xml = course_xml()
        self.model = mj.MjModel.from_xml_string(self.xml)
        self.data = mj.MjData(self.model)
        self.spec = mj.mjtState.mjSTATE_INTEGRATION
        self.foot_id = self.model.geom("foot").id
        self.pit_id = self.model.geom("pit").id
        self.pad_ids = {self.model.geom(f"pad{i}").id: i for i in range(len(PADS))}
        self.reset()

    @property
    def fingerprint(self):
        atlas = json.dumps(ATLAS, sort_keys=True)
        return hashlib.sha256((mj.__version__ + self.xml + atlas).encode()).hexdigest()

    def reset(self):
        mj.mj_resetData(self.model, self.data)
        mj.mj_forward(self.model, self.data)
        self.stage = 0
        self.fallen = False

    def snapshot(self):
        integration = np.empty(mj.mj_stateSize(self.model, self.spec))
        mj.mj_getState(self.model, self.data, integration, self.spec)
        return integration, self.stage, self.fallen

    def restore(self, checkpoint):
        integration, self.stage, self.fallen = checkpoint
        mj.mj_setState(self.model, self.data, integration, self.spec)
        mj.mj_forward(self.model, self.data)
        mj.mj_setState(self.model, self.data, integration, self.spec)

    def read(self):
        xyz = tuple(float(value) for value in self.data.xpos[1])
        support = -1
        fallen = self.fallen
        for contact in self.data.contact:
            geoms = tuple(contact.geom)
            if self.foot_id in geoms:
                other = geoms[1] if geoms[0] == self.foot_id else geoms[0]
                if other == self.pit_id:
                    fallen = True
                pad = self.pad_ids.get(other, -1)
                if pad >= 0 and xyz[2] > PADS[pad]["top"] + RADIUS * 0.75:
                    support = pad
        return State(xyz, tuple(float(v) for v in self.data.qvel), support, self.stage, fallen)

    def step(self, control):
        self.data.ctrl[:] = control
        mj.mj_step(self.model, self.data, nstep=SUBSTEPS)
        mj.mj_forward(self.model, self.data)
        state = self.read()
        self.fallen = state.fallen
        if self.stage < len(PADS) - 1 and state.support == self.stage + 1:
            if state.support < len(PADS) - 1 or np.linalg.norm(state.velocity) < 0.38:
                self.stage += 1
        return self.read()


def facet(state):
    return (
        state.stage, state.support,
        *(round(x / ATLAS["facets"]["position_m"]) for x in state.xyz),
        *(round(v / ATLAS["facets"]["velocity_mps"]) for v in state.velocity),
    )


def eta(state, stage):
    if state.fallen:
        return float("inf")
    if state.stage > stage:
        return 0.0
    target = np.array(PADS[stage + 1]["center"])
    distance = np.linalg.norm(target - state.xyz[:2])
    return float(0.15 + distance / 2.5 + 0.07 * abs(state.velocity[2]))
