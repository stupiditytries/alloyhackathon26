"""Simulator-independent observations and joint targets for the G1 motion tracker."""
from dataclasses import dataclass
import json
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import onnxruntime as ort


@dataclass(frozen=True)
class TrackerFrame:
    joint_position: np.ndarray
    joint_velocity: np.ndarray
    anchor_rotation_xyzw: np.ndarray


class TrackerPolicy:
    """Adapt the ProtoMotions tracker to an explicit G1 motor-order contract."""

    def __init__(self, model_path: Path, config_path: Path, xml_path: Path, motor_names):
        config = json.loads(config_path.read_text())["configs"]
        robot = config["robot"]
        self.anchor_body = robot["anchor_body_name"]
        self.control_hz = robot["control_hz"]
        self.future_steps = tuple(config["env"]["control_components"]["mimic"]["future_steps"])
        joints = ElementTree.parse(xml_path).findall("./worldbody//joint")
        names = [joint.attrib["name"] for joint in joints if joint.get("type", "hinge") == "hinge"]
        motor_names = tuple(motor_names)
        if len(names) != 29 or len(motor_names) != 29 or set(names) != set(motor_names):
            raise ValueError("tracker and target model must have the same 29 named joints")
        if self.control_hz != 50 or len(self.future_steps) != 4:
            raise ValueError("tracker must use 50 Hz control with four reference samples")
        self.to_tracker = np.array([motor_names.index(name) for name in names])
        self.to_motor = np.argsort(self.to_tracker)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        self.policy = ort.InferenceSession(str(model_path), options, providers=["CPUExecutionProvider"])

    def targets(self, current, future, root_local_angular_velocity, action_history):
        """Return motor-ordered targets and the next tracker-ordered action history."""
        if len(future) != len(self.future_steps):
            raise ValueError("supply one reference frame for each future step")
        observations = {
            "mimic_future_anchor_rot": np.stack([frame.anchor_rotation_xyzw for frame in future])[None],
            "mimic_future_dof_pos": np.stack([frame.joint_position[self.to_tracker] for frame in future])[None],
            "mimic_future_dof_vel": np.stack([frame.joint_velocity[self.to_tracker] for frame in future])[None],
            "current_anchor_rot": current.anchor_rotation_xyzw[None],
            "current_dof_pos": current.joint_position[self.to_tracker][None],
            "current_dof_vel": current.joint_velocity[self.to_tracker][None],
            "current_root_local_ang_vel": root_local_angular_velocity[None],
            "processed_action_history": action_history.reshape(1,1,29),
        }
        outputs = self.policy.run(
            ["joint_pos_targets", "actions"],
            {name: np.asarray(value,dtype=np.float32) for name,value in observations.items()},
        )
        targets, action = outputs
        if not np.isfinite(targets).all() or not np.isfinite(action).all():
            raise ValueError("motion tracker returned a non-finite target or action")
        return targets[0,self.to_motor], action[0]
