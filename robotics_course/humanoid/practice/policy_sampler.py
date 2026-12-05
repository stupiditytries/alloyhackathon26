"""Matched reset-origin Unitree and ProtoMotions trials on narrow-gap tiles."""
import argparse
import hashlib
import json
from pathlib import Path

import mujoco as mj
import numpy as np

from ..sim import DT
from ..tracker import TrackerFrame, TrackerPolicy
from .course import PracticeCourse
from .warp_run import replay_practice, run_practice


def heading(quaternion):
    w, x, y, z = np.moveaxis(quaternion, -1, 0)
    return np.arctan2(2*(w*z + x*y), 1 - 2*(y*y + z*z))


def landing_commands(obs, goals, speeds):
    q, v = obs["qpos"], obs["qvel"]
    rows = np.arange(len(q))
    stage = np.minimum(obs["stage"], goals.shape[1]-1)
    target = goals[rows, stage]
    yaw = heading(q[:, 3:7])
    dx, dy = (target - q[:, :2]).T
    goal_heading = np.clip(np.arctan2(dy, np.maximum(.40, dx)), -.45, .45)
    ending = stage == goals.shape[1]-1
    vx = np.where(ending, np.clip(1.7*dx, -.16, speeds[:, 0]), speeds[:, 0])
    vy = np.clip(2.1*dy - .32*v[:, 1], -.35, .35)
    heading_error = (goal_heading - yaw + np.pi) % (2*np.pi) - np.pi
    command = np.column_stack((
        vx*np.cos(yaw) + vy*np.sin(yaw),
        np.clip(-vx*np.sin(yaw) + vy*np.cos(yaw), -.32, .32),
        np.clip(1.35*heading_error - .18*v[:, 5], -.48, .48),
    ))
    return command, dx, goal_heading, ending


class LandingSampler:
    def __init__(self, course, policy_directory, reference, goals, weights):
        self.course = course
        self.goals = goals
        self.weights = weights
        self.tracker = TrackerPolicy(
            policy_directory / "protomotions-g1-model.onnx",
            policy_directory / "protomotions-g1-config.json",
            policy_directory / "protomotions-g1.xml",
            course.joint_index,
        )
        self.data = mj.MjData(course.model)
        self.anchor = course.model.body(self.tracker.anchor_body).id
        self.history = np.zeros((len(weights), course.model.nu))
        self.frames = self.load_reference(reference)

    def anchor_rotation(self, qpos):
        self.data.qpos[:] = qpos
        mj.mj_kinematics(self.course.model, self.data)
        return self.data.xquat[self.anchor].copy()

    def load_reference(self, path):
        payload = json.loads(path.read_text())
        if not payload["verified"]:
            raise ValueError("Motion reference must come from a verified pose recording")
        poses = payload["poses"]
        clock = [pose["frame"] for pose in poses]
        recorded = np.array([pose["qpos"] for pose in poses])
        q = np.stack([np.interp(np.arange(clock[-1]+1), clock, signal)
                      for signal in recorded.T], axis=1)
        q[:, 3:7] /= np.linalg.norm(q[:, 3:7], axis=1, keepdims=True)
        joint_positions = q[:, self.course.qpos_ids]
        joint_velocities = np.gradient(joint_positions, DT, axis=0)
        rotations = [self.anchor_rotation(pose) for pose in q]
        return joint_positions, joint_velocities, rotations, heading(q[:, 3:7])

    def __call__(self, obs, speeds, frame):
        q, v = obs["qpos"], obs["qvel"]
        command, dx, goal_heading, ending = landing_commands(obs, self.goals, speeds)
        joint_reference = np.zeros((len(q), self.course.model.nu))
        joint_weight = np.zeros_like(joint_reference)
        joints, joint_velocities, rotations, headings = self.frames
        for row in np.flatnonzero((self.weights > 0) & obs["alive"] & ~obs["finished"]):
            current = TrackerFrame(q[row, self.course.qpos_ids], v[row, self.course.qvel_ids],
                                   self.anchor_rotation(q[row])[[1, 2, 3, 0]])
            future = []
            for step in self.tracker.future_steps:
                t = min(len(joints)-1, frame + step)
                half_angle = .5*(goal_heading[row] - headings[t])
                turn = np.array([np.cos(half_angle), 0., 0., np.sin(half_angle)])
                aligned = np.empty(4)
                mj.mju_mulQuat(aligned, turn, rotations[t])
                future.append(TrackerFrame(joints[t], joint_velocities[t], aligned[[1, 2, 3, 0]]))
            targets, self.history[row] = self.tracker.targets(
                current, future, v[row, 3:6], self.history[row]
            )
            joint_reference[row] = targets
            # Gradually introduce the reference after reset and fade it during braking.
            blend = min(1., frame/20)
            if ending[row]:
                blend *= np.clip(abs(dx[row])/.45, 0, 1)
            joint_weight[row] = self.weights[row]*blend
        return np.column_stack((command, joint_reference, joint_weight))


def candidates(course, seed, draws, blend):
    rng = np.random.default_rng(seed)
    goals, speeds, weights, labels = [], [], [], []
    surfaces = {surface["id"]: surface for surface in course.atlas["surfaces"]}
    for draw in range(draws):
        speed = float(rng.uniform(.62, .70))
        targets = []
        for stage in course.stages:
            surface = surfaces[stage["surface"]]
            center = surface["center"]
            length, width, _ = surface["size"]
            # Goal coordinates are well inside the top face in its local XY plane.
            local_x = min(.20, length/4)
            local_y = rng.uniform(-.105, .105)*width
            x = stage["gate_x"] + (.10 if stage["id"] == "finish" else local_x)
            y = center[1] + local_y*np.cos(np.radians(stage["roll_degrees"]))
            targets.append((x, y))
        for weight in (0., blend):
            goals.append(targets)
            speeds.append([speed])
            weights.append(weight)
            labels.append({"draw": draw, "stock_speed": speed, "tracker_weight": weight,
                           "landing_targets_xy": targets})
    return np.array(goals), np.array(speeds), np.array(weights), labels


def write_trial(args, angle):
    course = PracticeCourse("tilted", angle, tile_gap=.03)
    goals, speeds, weights, labels = candidates(course, args.seed, args.draws, args.blend)
    controller = LandingSampler(course, args.policy_directory, args.reference, goals, weights)
    print(f"Searching {len(weights)} reset-origin worlds at {angle:g} degrees", flush=True)
    result = run_practice(course, speeds, args.frames, controller, device=args.device,
                          source="reset_policy_sampler")
    best = result["best"]
    print(f"Search {angle:g} degrees: {[trial['gate'] for trial in result['trials']]}; verifying winner",
          flush=True)
    repeat = replay_practice(course, best, device=args.device, sample_every=2,
                             worlds=len(weights))["best"]
    for field in ("gate_frames", "contact_masks", "foot_contact_masks", "gate_contacts",
                  "fell", "finished", "end_frame"):
        if best[field] != repeat[field]:
            raise RuntimeError(f"Independent reset replay differs in {field}")
    errors = {field: float(np.max(np.abs(np.subtract(best[field], repeat[field]))))
              for field in ("final_qpos", "final_qvel")}
    if errors["final_qpos"] > 1e-4 or errors["final_qvel"] > 1e-3:
        raise RuntimeError(f"Independent reset replay differs in physics: {errors}")
    trials = [{**label, **trial} for label, trial in zip(labels, result["trials"], strict=True)]
    model = args.policy_directory / "protomotions-g1-model.onnx"
    evidence = {
        **repeat, "verified": True, "max_replay_errors": errors, "source": result["source"],
        "backend": result["backend"], "atlas": course.atlas, "course": "tilted",
        "tilt_degrees": angle, "tile_gap": .03, "control_hz": round(1/DT),
        "tracker_onnx_sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
        "reference_pose_file": args.reference.name, "seed": args.seed,
        "winner_policy": labels[best["world"]], "matched_trials": trials,
    }
    destination = args.output / f"policy_sampler_tilted_{angle:g}.json"
    temporary = destination.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(evidence, separators=(",", ":")) + "\n")
    temporary.replace(destination)
    print(f"{destination}: {repeat['gate']}/{len(course.stages)}, finished={repeat['finished']}, "
          f"weight={labels[best['world']]['tracker_weight']:.2f}, replay={errors}", flush=True)
    return repeat["finished"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy-directory", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--frames", default=520, type=int)
    parser.add_argument("--seed", default=57, type=int)
    parser.add_argument("--draws", default=2, type=int)
    parser.add_argument("--blend", default=.18, type=float)
    parser.add_argument("--next-angle", default=5., type=float)
    args = parser.parse_args()
    if args.frames <= 0 or args.draws <= 0 or not (0 < args.blend <= .5):
        parser.error("Use positive frames and draws and a blend in (0, 0.5].")
    args.output.mkdir(parents=True, exist_ok=True)
    if write_trial(args, 0.) and args.next_angle > 0:
        write_trial(args, args.next_angle)


if __name__ == "__main__":
    main()
