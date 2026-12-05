"""Independent Zealot G1 v28 iteration 44000 velocity policy for practice Warp.

Apache-2.0 checkpoint and deployment YAML:
https://huggingface.co/haixuantao/unitree-g1-velocity-v28/tree/9571d2de4aba2f423f7d732397ce695fd6a0bb35/velocity_v28_iter44000
Observation reference:
https://github.com/haixuanTao/zealot/blob/cddb7be7164839a6d100a7bda18d203adbef92bf/scripts/sim2sim_g1_mujoco.py
"""

import hashlib
from pathlib import Path

import numpy as np
import onnxruntime as ort
import yaml

from ..sim import DT


class ZealotV28:
    """Track body-frame velocity with a learned leg actor and held upper body."""

    policy_id = "zealot-g1-v28-iter44000@9571d2de4aba2f423f7d732397ce695fd6a0bb35"

    def __init__(self, directory):
        directory = Path(directory)
        payloads = {}
        for name, digest in {
            "env.yaml": "6bf31c2f14a75fec4e2ac06d448a9d8bad9d401a05db36aaaa83753faf89be65",
            "policy.onnx": "fd17dc1f60e360882670572d21db1f8ac1e840bb37ffe059b066bbf2aef38de7",
        }.items():
            payload = (directory / name).read_bytes()
            if hashlib.sha256(payload).hexdigest() != digest:
                raise ValueError(f"Zealot v28 digest mismatch for {name}")
            payloads[name] = payload
        self.config = yaml.safe_load(payloads["env.yaml"])
        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        self.policy = ort.InferenceSession(
            payloads["policy.onnx"], options, providers=["CPUExecutionProvider"]
        )

    def configure(self, course):
        joints = self.config["joints"]
        self.legs = np.array([course.joint_index[joint["name"]] for joint in joints])
        self.leg_nominal = np.array([joint["default_pos"] for joint in joints])
        self.pos_ids = course.qpos_ids[self.legs]
        self.limits = np.array([joint["limits"] for joint in joints])
        self.action_scale = self.config["action"]["action_scale"]
        course.nominal[self.legs] = self.leg_nominal
        course.kp[self.legs] = [joint["kp"] for joint in joints]
        course.kd[self.legs] = [joint["kd"] for joint in joints]
        for family, gains in self.config["held_joints"].items():
            for name in (f"{family}_joint", f"left_{family}_joint", f"right_{family}_joint"):
                if name in course.joint_index:
                    index = course.joint_index[name]
                    course.kp[index] = gains["kp"]
                    course.kd[index] = gains["kd"]

    def reset(self, course, worlds):
        self.history = np.zeros((worlds, 5, 53), dtype=np.float32)
        self.lag_one = np.zeros((worlds, 12), dtype=np.float32)
        self.lag_two = self.lag_one.copy()
        self.previous_q = np.broadcast_to(course.data.qpos[self.pos_ids], (worlds, 12)).copy()
        self.phase = np.zeros(worlds)

    def targets(self, course, qpos, qvel, commands, frame):
        q = qpos[:, self.pos_ids]
        w, x, y, z = qpos[:, 3:7].T
        obs = np.zeros_like(self.history[:, 0])
        obs[:, :12] = self.lag_two
        obs[:, 12:15] = commands
        obs[:, 16:28] = q - self.leg_nominal
        if frame:
            obs[:, 28:40] = (q - self.previous_q) / DT
        obs[:, 40:43] = np.array((2 * (w * y - x * z), -2 * (w * x + y * z),
                                   2 * (x * x + y * y) - 1)).T
        speed = np.linalg.norm(commands, axis=1)
        cap = self.config["commands"]["gait_speed_cap"]
        period = np.maximum(.40, .80 - .25 * np.maximum(np.minimum(speed, cap) - .1, 0) / .4)
        moving = speed >= .1
        self.phase[moving] = np.mod(max(0, frame - 1) * DT / period[moving], 1)
        obs[:, 43] = np.sin(2 * np.pi * self.phase)
        obs[:, 44] = np.cos(2 * np.pi * self.phase)
        obs[:, 45:48] = qvel[:, 3:6]
        # These trials deploy without a single-edge perception cue.
        if frame == 0:
            self.history[:] = obs[:, None, :]
        else:
            self.history[:, :-1] = self.history[:, 1:]
            self.history[:, -1] = obs
        action = self.policy.run(["action"], {"obs": self.history.reshape(-1, 265)})[0]
        self.lag_two, self.lag_one = self.lag_one, action
        self.previous_q = q
        targets = np.broadcast_to(course.nominal, (len(q), course.model.nu)).copy()
        targets[:, self.legs] = np.clip(self.leg_nominal + self.action_scale * action, *self.limits.T)
        return targets
