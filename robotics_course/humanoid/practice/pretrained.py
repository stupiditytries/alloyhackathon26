"""Pinned G1 velocity policies for the practice search and its fixed-tape replay."""

import hashlib
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

import numpy as np
import onnxruntime as ort

from ..fetch_assets import ASSETS
from ..sim import DT
from .zealot_v28 import ZealotV28


# Both model cards declare Apache-2.0. Store downloaded weights outside Git.
MODELS = {
    "mjlab": (
        "kramp/unitree-g1-29dof-velocity-mjlab", "5f79b5520040d193b3e8471188cc8e54ccd64942",
        {"exported/policy.onnx": "2ee446c8d7fb718d9479db0f82fe5659d382158d347fdacd5ffc35831e1d642c"},
    ),
    "zealot-v28": (
        "haixuantao/unitree-g1-velocity-v28", "9571d2de4aba2f423f7d732397ce695fd6a0bb35",
        {"velocity_v28_iter44000/policy.onnx": "fd17dc1f60e360882670572d21db1f8ac1e840bb37ffe059b066bbf2aef38de7",
         "velocity_v28_iter44000/env.yaml": "6bf31c2f14a75fec4e2ac06d448a9d8bad9d401a05db36aaaa83753faf89be65"},
    ),
}


def fetch(name):
    repo, revision, files = MODELS[name]
    directory = ASSETS / "learned" / name
    directory.mkdir(parents=True, exist_ok=True)
    for remote, digest in files.items():
        destination = directory / Path(remote).name
        if destination.is_file() and hashlib.sha256(destination.read_bytes()).hexdigest() == digest:
            continue
        url = f"https://huggingface.co/{repo}/resolve/{revision}/{remote}"
        with urlopen(url, timeout=45) as response:
            payload = response.read()
        if hashlib.sha256(payload).hexdigest() != digest:
            raise ValueError(f"Unexpected SHA-256 for {remote} at {revision}")
        with NamedTemporaryFile(dir=directory, delete=False) as stream:
            stream.write(payload)
        Path(stream.name).replace(destination)
    return directory


class MjlabVelocity:
    """Gait-clock PPO actor with a single 98-component observation per world."""

    policy_id = "kramp/unitree-g1-29dof-velocity-mjlab@" + MODELS["mjlab"][1]

    def __init__(self, directory):
        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        self.network = ort.InferenceSession(str(directory / "policy.onnx"), options,
                                            providers=["CPUExecutionProvider"])
        self.meta = self.network.get_modelmeta().custom_metadata_map
        if (self.meta["observation_names"] != "base_ang_vel,projected_gravity,command,phase,joint_pos,joint_vel,actions"
                or float(self.meta["control_frequency_hz"]) * DT != 1.):
            raise ValueError("Unexpected MJLab observation layout or control frequency")

    def configure(self, course):
        names = self.meta["joint_names"].split(",")
        if set(names) != set(course.joint_index) or len(names) != course.model.nu:
            raise ValueError("MJLab and simulated G1 joint names differ")
        self.joints = np.array([course.joint_index[name] for name in names])
        self.rest = np.fromstring(self.meta["default_joint_pos"], sep=",")
        self.scale = np.fromstring(self.meta["action_scale"], sep=",")
        course.nominal[self.joints] = self.rest
        course.kp[self.joints] = np.fromstring(self.meta["joint_stiffness"], sep=",")
        course.kd[self.joints] = np.fromstring(self.meta["joint_damping"], sep=",")

    def reset(self, course, worlds):
        self.last = np.zeros((worlds, course.model.nu), dtype=np.float32)

    def targets(self, course, qpos, qvel, commands, frame):
        w, x, y, z = qpos[:, 3:7].T
        gravity = np.column_stack((2*(w*y - x*z), -2*(w*x + y*z), 2*(x*x + y*y) - 1))
        # The deploy controller advances its 0.6 s oscillator before the observation.
        t = 2*np.pi*(frame + 1)*DT/.6
        moving = np.linalg.norm(commands[:, :2], axis=1) + np.abs(commands[:, 2]) > .1
        phase = moving[:, None]*np.array([np.sin(t), np.cos(t)])
        obs = np.column_stack((qvel[:, 3:6], gravity, commands, phase,
                               qpos[:, course.qpos_ids[self.joints]] - self.rest,
                               qvel[:, course.qvel_ids[self.joints]], self.last)).astype(np.float32)
        # The original ONNX export has a fixed batch dimension of one.
        self.last = np.vstack([self.network.run(["actions"], {"obs": row[None]})[0] for row in obs])
        targets = np.empty_like(self.last)
        targets[:, self.joints] = self.rest + self.scale*self.last
        return targets


def load_policy(name):
    if name == "stock":
        return None
    directory = fetch(name)
    return MjlabVelocity(directory) if name == "mjlab" else ZealotV28(directory)
