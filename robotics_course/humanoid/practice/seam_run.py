"""Fresh command search for equal-height landings on the banked practice tiles."""

import argparse
import json
from pathlib import Path

import numpy as np

from .course import PracticeCourse
from .pretrained import MODELS, load_policy
from .warp_run import replay_practice, run_practice


# Forward command, lateral gain, lateral damping, yaw gain, uphill offset,
# planted ankle correction, swing lift, swing ankle pre-alignment.
BOUNDS = np.array([
    [.55, 1.05], [.65, 2.6], [.14, .68], [.65, 1.8],
    [0., .035], [.0, .42], [.0, .30], [.0, .18],
])


class SeamController:
    """Traverse the equal-height line between adjacent surfaces."""

    def __init__(self, course, balance=False, swing_offset=None, swing_joint=False):
        self.course = course
        self.balance = balance
        self.swing_offset = swing_offset
        self.swing_joint = swing_joint
        surfaces = course.atlas["surfaces"]
        if course.atlas["profile"] != "tilted" or any(s["yaw_degrees"] for s in surfaces):
            raise ValueError("SeamController requires banked tiles aligned with the x axis")
        centers = np.array([s["center"] for s in surfaces])
        radii = np.array([s["size"][:2] for s in surfaces]) / 2
        self.roll = np.radians([s["roll_degrees"] for s in surfaces])
        radii[:, 1] *= np.cos(self.roll)
        slopes = np.tan(self.roll)
        self.seam_x = (centers[:-1, 0] + radii[:-1, 0] + centers[1:, 0] - radii[1:, 0]) / 2
        # On each surface z = z0 + tan(roll)*(y - y0). Solve for
        # equal z and keep the target in the shared walkable y interval.
        delta = slopes[:-1] - slopes[1:]
        numerator = (centers[1:, 2] - centers[:-1, 2]
                     + slopes[:-1]*centers[:-1, 1] - slopes[1:]*centers[1:, 1])
        overlap_low = np.maximum((centers[:, 1]-radii[:, 1])[:-1], (centers[:, 1]-radii[:, 1])[1:])
        overlap_high = np.minimum((centers[:, 1]+radii[:, 1])[:-1], (centers[:, 1]+radii[:, 1])[1:])
        if np.any(overlap_high - overlap_low < .16):
            raise ValueError("Adjacent surfaces need at least 16 cm of lateral overlap")
        seam_y = (overlap_low + overlap_high) / 2
        np.divide(numerator, delta, out=seam_y, where=np.abs(delta) > 1e-6)
        self.seam_y = np.clip(seam_y, overlap_low + .08, overlap_high - .08)
        self.seam_half_width = np.minimum(self.seam_y - overlap_low, overlap_high - self.seam_y)
        self.path_x = np.r_[course.data.qpos[0], self.seam_x, centers[-1, 0]]
        self.path_y = np.r_[course.data.qpos[1], self.seam_y, centers[-1, 1]]
        self.finish_x = course.stages[-1]["gate_x"] + .14
        self.masks = np.array([1 << course.supports[course.model.geom(s["id"]).id]
                               for s in surfaces])
        self.leg = {joint: [course.joint_index[f"{side}_{joint}_joint"] for side in ("left", "right")]
                    for joint in ("hip_pitch", "hip_roll", "knee", "ankle_pitch", "ankle_roll")}

    def __call__(self, obs, genes, frame):
        q, velocity, contact = obs["qpos"], obs["qvel"], obs["foot_support"]
        speed, gain, damping, turn, uphill, ankle, lift, prealign = genes.T
        x, y = q[:, :2].T
        projection = x + .18
        seam = np.minimum(obs["stage"], len(self.seam_x) - 1)
        receiving = seam + 1
        plant = (contact & self.masks[receiving, None]) != 0
        # Bias the center of mass uphill only once the destination supports a
        # foot and only during early load transfer. Return to the seam line
        # before the next seam.
        progress = x - self.seam_x[seam]
        load_transfer = np.clip(1 - np.abs(progress - .18) / .30, 0., 1.)
        target_y = np.interp(projection, self.path_x, self.path_y)
        target_y += plant.any(axis=1) * np.sign(self.roll[receiving]) * uphill * load_transfer
        if self.swing_offset:
            # A left stance implies a right swing, so the pelvis must be
            # above the seam in y to put the right sole on the seam line.
            stance = (contact[:, 0] != 0).astype(float) - (contact[:, 1] != 0)
            approach = np.clip((progress + .45) / .25, 0., 1.)
            approach *= np.clip((.15 - progress) / .16, 0., 1.)
            correction = .065 * stance
            if self.swing_offset == "measured":
                swing_foot = (stance > 0).astype(int)
                ankle_y = obs["foot_pos"][np.arange(len(q)), swing_foot, 1]
                correction = np.clip(y - ankle_y, -.11, .11) * (stance != 0)
            target_y += correction * approach * ~plant.any(axis=1)

        w, a, b, c = q[:, 3:7].T
        yaw = np.arctan2(2*(w*c + a*b), 1 - 2*(b*b + c*c))
        cosine, sine = np.cos(yaw), np.sin(yaw)
        vx = np.clip(1.5*(self.finish_x - x), -.10, speed)
        vy = np.clip(gain*(target_y - y) - damping*velocity[:, 1], -.14, .14)
        omega = np.clip(-turn*yaw - .20*velocity[:, 5], -.26, .26)
        body_lateral_limit = .16
        if self.balance:
            # The lateral velocity matters before the pelvis exits the
            # overlap. Brake forward progression as projected support
            # margin shrinks and let the next step recover toward center.
            projected_y = y + .18*velocity[:, 1]
            margin = self.seam_half_width[seam] - np.abs(projected_y - target_y)
            brake = np.clip((margin - .025) / .14, .35, 1.)
            vx *= brake
            vy = np.clip(gain*(target_y - projected_y) - damping*velocity[:, 1], -.27, .27)
            body_lateral_limit = .28
        command = np.column_stack((vx*cosine + vy*sine,
                                   np.clip(vy*cosine - vx*sine,
                                           -body_lateral_limit, body_lateral_limit), omega))

        # A trailing contact keeps its own plane. The airborne leg gets a
        # small receiving-plane adjustment only during approach to the seam.
        close = np.clip(1 - np.abs(progress + .16) / .36, 0., 1.)[:, None]
        target_roll = np.broadcast_to(self.roll[receiving, None], contact.shape).copy()
        for bit, angle in zip(self.masks, self.roll, strict=True):
            target_roll = np.where(contact & bit, angle, target_roll)
        fully_airborne = contact == 0
        scale = np.where(fully_airborne, prealign[:, None] * close, ankle[:, None])
        w, a, b, c = np.moveaxis(obs["foot_quat"], 2, 0)
        foot_roll = np.arctan2(2*(w*a + b*c), 1 - 2*(a*a + b*b))
        error = (target_roll - foot_roll + np.pi) % (2*np.pi) - np.pi
        residual = np.zeros((len(q), self.course.model.nu))
        residual[:, self.leg["ankle_roll"]] = np.clip(scale*error, -.16, .16)
        if self.swing_joint:
            ankle_y = obs["foot_pos"][:, :, 1]
            goal_y = self.seam_y[seam]
            # Preserve stance width even when matching terrain would put
            # the swing foot on the wrong side of its support foot.
            foot_goal = np.column_stack((np.maximum(goal_y, ankle_y[:, 1] + .08),
                                         np.minimum(goal_y, ankle_y[:, 0] - .08)))
            single_support = (contact != 0).sum(axis=1) == 1
            steering = fully_airborne * single_support[:, None] * close
            hip_roll = steering * np.clip(.9*(foot_goal - ankle_y)*cosine[:, None], -.10, .10)
            residual[:, self.leg["hip_roll"]] = hip_roll
            residual[:, self.leg["ankle_roll"]] -= .5*hip_roll
        flex = close * fully_airborne * lift[:, None] * np.abs(np.sin(target_roll))
        residual[:, self.leg["knee"]] = flex
        residual[:, self.leg["hip_pitch"]] = -.50*flex
        residual[:, self.leg["ankle_pitch"]] = -.40*flex
        return np.column_stack((command, residual))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--angle", type=float, default=5)
    parser.add_argument("--gap", type=float, default=.03)
    parser.add_argument("--worlds", type=int, default=16)
    parser.add_argument("--frames", type=int, default=540)
    parser.add_argument("--seed", type=int, default=22)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--policy", choices=("stock", *MODELS), default="stock")
    parser.add_argument("--balance", action="store_true", help="Brake on predicted low seam margin.")
    parser.add_argument("--swing-offset", choices=("static", "measured"),
                        help="Aim the swing foot at the seam with a stance-relative pelvis offset.")
    parser.add_argument("--swing-joint", action="store_true",
                        help="Use swing hip roll to move the ankle toward the seam.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rng = np.random.default_rng(args.seed)
    population = rng.uniform(*BOUNDS.T, size=(args.worlds, len(BOUNDS)))
    population[0] = [.85, 1.75, .4, 1.15, .015, .13, .14, .08]
    course = PracticeCourse("tilted", tilt_degrees=args.angle, tile_gap=args.gap)
    controller = SeamController(course, balance=args.balance, swing_offset=args.swing_offset,
                                swing_joint=args.swing_joint)
    policy = load_policy(args.policy)
    run = run_practice(course, population, args.frames, controller, device=args.device,
                       source="fresh_seam", track_foot_quat=True,
                       track_foot_pos=args.swing_offset == "measured" or args.swing_joint,
                       policy_adapter=policy)
    best = run["best"]
    print(f"Gate counts: {np.bincount([t['gate'] for t in run['trials']]).tolist()}"
          f" best frames: {best['gate_frames']} end: {best['end_frame']}", flush=True)
    report = {"angle": args.angle, "tile_gap": args.gap, "seed": args.seed, "horizon": args.frames,
              "balance": args.balance, "swing_offset": args.swing_offset,
              "swing_joint": args.swing_joint, "policy": args.policy,
              "seam_x": controller.seam_x.tolist(), "seam_y": controller.seam_y.tolist(),
              "population": population.tolist(), "run": run}
    args.output.write_text(json.dumps(report))
    replay = replay_practice(PracticeCourse("tilted", tilt_degrees=args.angle, tile_gap=args.gap),
                             best, device=args.device, sample_every=2, worlds=args.worlds,
                             policy_adapter=policy)
    actual = replay["best"]
    fields = ("gate_frames", "contact_masks", "foot_contact_masks", "gate_contacts",
              "finished", "fell", "end_frame")
    mismatch = [key for key in fields if actual[key] != best[key]]
    errors = {key: float(np.max(np.abs(np.subtract(actual[key], best[key]))))
              for key in ("final_qpos", "final_qvel")}
    verified = not mismatch and errors["final_qpos"] <= 1e-4 and errors["final_qvel"] <= 1e-3
    report.update({"replay": replay, "verified": verified, "replay_disagreements": mismatch,
                   "max_replay_errors": errors})
    args.output.write_text(json.dumps(report))
    print(f"Verified {verified}, disagreements {mismatch}, max replay errors {errors}", flush=True)
    if not verified:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
