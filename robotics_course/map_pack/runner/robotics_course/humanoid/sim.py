"""Free-base Unitree G1 with the vendor's 29-DoF velocity controller."""

from collections import deque
from xml.sax.saxutils import quoteattr

import mujoco as mj
import numpy as np
import onnxruntime as ort
import yaml

DT = 0.02
SUBSTEPS = 10
from .fetch_assets import ASSETS

MODEL = ASSETS / "unitree_mujoco/unitree_robots/g1"
POLICY = ASSETS / "unitree_rl_lab/deploy/robots/g1_29dof/config/policy/velocity/v0"


class Humanoid:
    overlay_limit = 0.28

    def __init__(self, terrain):
        self.model = mj.MjModel.from_xml_string(
            f"""
        <mujoco model="G1 Ninja Course">
          <include file={quoteattr(str(MODEL / "g1_29dof.xml"))}/>
          <option timestep="{DT / SUBSTEPS}" integrator="implicitfast"/>
          <visual><global offwidth="1280" offheight="720"/><quality shadowsize="2048"/></visual>
          <worldbody>
            <light pos="2 -4 5" dir="0 .4 -1" directional="true" diffuse=".88 .88 .88"/>
            <light pos="1 4 4" dir="0 -.7 -1" directional="true" diffuse=".35 .4 .48"/>
            {terrain}
          </worldbody>
        </mujoco>
        """,
            assets={
                f"meshes/{p.name}": p.read_bytes()
                for p in (MODEL / "meshes").glob("*.STL")
            },
        )
        self.data = mj.MjData(self.model)
        config = yaml.safe_load((POLICY / "params/deploy.yaml").read_text())
        self.order = np.array(config["joint_ids_map"])
        joints = self.model.actuator_trnid[:, 0]
        self.qpos_ids = self.model.jnt_qposadr[joints]
        self.qvel_ids = self.model.jnt_dofadr[joints]
        self.joint_index = {
            self.model.joint(joint).name: motor for motor, joint in enumerate(joints)
        }
        self.target_limits = self.model.jnt_range[joints]
        self.nominal = np.empty(self.model.nu)
        self.nominal[self.order] = config["default_joint_pos"]
        self.kp = np.array(config["stiffness"])
        self.kd = np.array(config["damping"])
        self.scale = np.array(config["actions"]["JointPositionAction"]["scale"])
        self.spec = mj.mjtState.mjSTATE_INTEGRATION
        self.foot_bodies = {
            self.model.body(f"{side}_ankle_roll_link").id for side in ("left", "right")
        }
        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        self.policy = ort.InferenceSession(
            str(POLICY / "exported/policy.onnx"),
            options,
            providers=["CPUExecutionProvider"],
        )
        self.input_name = self.policy.get_inputs()[0].name

    def reset(self, height):
        mj.mj_resetData(self.model, self.data)
        self.data.qpos[2] = height + 0.79
        self.data.qpos[self.qpos_ids] = self.nominal
        mj.mj_forward(self.model, self.data)
        sole = min(
            self.data.geom_xpos[g, 2] - self.model.geom_size[g, 0]
            for g in range(self.model.ngeom)
            if self.model.geom_bodyid[g] in self.foot_bodies
            and self.model.geom_contype[g]
        )
        self.data.qpos[2] += height + 0.002 - sole
        mj.mj_forward(self.model, self.data)
        self.last_action = np.zeros(self.model.nu, dtype=np.float32)
        self.history = [
            deque([term] * 5, maxlen=5) for term in self.observation((0, 0, 0))
        ]

    def observation(self, command):
        rotation = np.empty(9)
        mj.mju_quat2Mat(rotation, self.data.qpos[3:7])
        return (
            self.data.qvel[3:6] * 0.2,
            -rotation[6:9],
            np.asarray(command),
            (self.data.qpos[self.qpos_ids] - self.nominal)[self.order],
            self.data.qvel[self.qvel_ids][self.order] * 0.05,
            self.last_action,
        )

    def advance(self, command):
        for history, term in zip(self.history, self.observation(command[:3])):
            history.append(term.copy())
        obs = np.concatenate(
            [value for history in self.history for value in history]
        ).astype(np.float32)
        self.last_action = self.policy.run(None, {self.input_name: obs[None]})[0][0]
        target = self.nominal.copy()
        target[self.order] += self.scale * self.last_action
        if len(command) > 3:
            overlay = np.asarray(command[3:])
            if not np.isfinite(overlay).all():
                raise ValueError("joint-target overlay contains a non-finite value")
            if overlay.size == target.size:
                target += np.clip(overlay, -self.overlay_limit, self.overlay_limit)
            elif overlay.size == 2 * target.size:
                reference, mask = np.split(overlay, 2)
                weight = np.clip(mask, 0, 1)
                target += weight * np.clip(
                    reference - target, -self.overlay_limit, self.overlay_limit
                )
            else:
                raise ValueError("joint-target overlay has an unexpected shape")
            target = np.clip(target, *self.target_limits.T)
        for _ in range(SUBSTEPS):
            self.advance_obstacles()
            torque = (
                self.kp * (target - self.data.qpos[self.qpos_ids])
                - self.kd * self.data.qvel[self.qvel_ids]
            )
            self.data.ctrl[:] = np.clip(torque, *self.model.actuator_ctrlrange.T)
            mj.mj_step(self.model, self.data)
            self.observe_substep()
        mj.mj_forward(self.model, self.data)

    def advance_obstacles(self):
        """Apply obstacle actuator forces before a physics step."""

    def observe_substep(self):
        """Read optional diagnostics without changing integrated state."""

    def snapshot(self):
        physics = np.empty(mj.mj_stateSize(self.model, self.spec))
        mj.mj_getState(self.model, self.data, physics, self.spec)
        return (
            physics,
            self.last_action.copy(),
            tuple(tuple(history) for history in self.history),
        )

    def restore(self, snapshot):
        physics, action, histories = snapshot
        mj.mj_setState(self.model, self.data, physics, self.spec)
        mj.mj_forward(self.model, self.data)
        mj.mj_setState(self.model, self.data, physics, self.spec)
        self.last_action = action.copy()
        self.history = [deque(history, maxlen=5) for history in histories]
