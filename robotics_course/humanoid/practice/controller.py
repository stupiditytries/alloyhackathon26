"""Goal sampling and state-dependent walking directives for G1 practice courses."""
import math

import numpy as np


# Speed, look-ahead (m), lateral position gain, lateral velocity damping,
# heading gain, and uphill landing offset (m).
BOUNDS = np.array([[.34, 1.05], [.18, .62], [1.1, 3.4], [.10, .65], [.65, 2.4], [-.045, .10]])
NOMINAL = np.array([.62, .36, 2.1, .32, 1.35, .025])
# Fraction of ankle-roll error to correct and extra flexion of the free knee, in radians.
BANK_BOUNDS = np.array([[.12, .85], [.04, .42]])


class PracticeController:
    def __init__(self, course, prefixes, archive, straight=False, bank_step=False, plant_turn=False):
        self.course = course
        self.prefixes = prefixes
        self.archive = archive
        self.straight = straight
        self.bank_step = bank_step
        self.plant_turn = plant_turn
        self.tape = []
        stages = course.stages
        self.gate_x = np.array([s["gate_x"] for s in stages])
        self.marker = np.array([s["marker"][:2] for s in stages])
        self.roll = np.radians([s["roll_degrees"] for s in stages])
        self.stage_mask = np.asarray(course.stage_mask)
        self.surface_angles = [(1 << course.supports[course.model.geom(s["id"]).id],
                                math.radians(s["roll_degrees"])) for s in course.atlas["surfaces"]]
        self.leg = {joint: [course.joint_index[f"{side}_{joint}_joint"] for side in ("left", "right")]
                    for joint in ("hip_pitch","knee","ankle_pitch","ankle_roll")}
        self.knees = course.qpos_ids[self.leg["knee"]]
        start = course.data.qpos[:2]
        self.path = np.vstack((start, self.marker))
        if np.any(np.diff(self.path[:, 0]) <= 0):
            raise ValueError("Practice path must advance in x at every gate")
        dx, dy = np.diff(self.path, axis=0).T
        self.segment_headings = np.arctan2(dy, dx)

    def __call__(self, obs, genes, frame):
        q, v = obs["qpos"], obs["qvel"]
        stages = obs["stage"]
        index = np.minimum(stages, len(self.marker) - 1)
        speed, lookahead, lateral_gain, damping, turn, uphill_offset = genes[:, :6].T
        qw, qx, qy, qz = q[:, 3:7].T
        yaw = np.arctan2(2*(qw*qz + qx*qy), 1 - 2*(qy*qy + qz*qz))
        roll = np.arctan2(2*(qw*qx + qy*qz), 1 - 2*(qx*qx + qy*qy))
        x, y = q[:, 0], q[:, 1]
        # Limit look-ahead at an uncredited foothold. Steering still has to
        # recover that contact if the pelvis passes over it.
        ahead_x = np.minimum(x + lookahead, self.gate_x[index] + .18)
        desired_y = np.interp(ahead_x, self.path[:, 0], self.path[:, 1])
        center_y = np.interp(x, self.path[:, 0], self.path[:, 1])
        tangent = np.arctan2(desired_y - center_y, np.maximum(.05, ahead_x - x))
        goal_y = desired_y + uphill_offset * np.sin(self.roll[index])
        end = index == len(self.marker) - 1
        vx = np.where(end, np.clip(1.7*(self.marker[-1, 0] + .10 - x), -.16, speed), speed)
        vy = np.clip(lateral_gain*(goal_y - y) - damping*v[:, 1], -.35, .35)
        heading_error = (tangent - yaw + math.pi) % math.tau - math.pi
        omega = np.clip(turn*heading_error - .18*v[:, 5], -.48, .48)
        if self.plant_turn:
            # Face an interior foothold. Once the receiving foot has planted,
            # the next gate can be steered towards without pivoting on a free foot.
            planted = np.any(obs["foot_support"] & self.stage_mask[index, None], axis=1)
            landing_x = self.gate_x[index] + .18
            bearing = np.arctan2(self.marker[index, 1] - y, np.maximum(.24, landing_x-x))
            yaw_error = (bearing - yaw + math.pi) % math.tau - math.pi
            # Keep lateral correction available while the feet change support.
            # qvel angular components are body-local. Project onto world up.
            vertical_spin = (2*(qx*qz - qw*qy)*v[:, 3] + 2*(qy*qz + qw*qx)*v[:, 4]
                             + (1 - 2*(qx*qx + qy*qy))*v[:, 5])
            omega = np.clip((turn+1)*yaw_error - .18*vertical_spin, -.95, .95)
            braking = ~end & ~planted & (landing_x-x < .60)
            vx = np.where(braking, vx - .5*np.maximum(v[:, 0] - speed, 0), vx)
            vx = np.maximum(vx, -.16)
        if self.straight:
            command = np.column_stack((vx, np.zeros_like(vx), np.zeros_like(vx)))
        else:
            command = np.column_stack((vx*np.cos(yaw) + vy*np.sin(yaw),
                                       np.clip(-vx*np.sin(yaw) + vy*np.cos(yaw), -.32, .32), omega))
        if self.bank_step:
            # Match each loaded foot to its own supporting surface. Airborne
            # feet instead orient towards the face they are about to meet.
            foot_support = obs["foot_support"]
            feet = obs["foot_quat"]
            w, fx, fy, fz = np.moveaxis(feet, 2, 0)
            foot_roll = np.arctan2(2*(w*fx + fy*fz), 1 - 2*(fx*fx + fy*fy))
            target_roll = np.broadcast_to(self.roll[index, None], foot_support.shape).copy()
            # A straddling foot can touch two surfaces. Prefer the intended
            # stage if that foot is already in contact with it.
            for bit, angle in self.surface_angles:
                target_roll = np.where(foot_support & bit, angle, target_roll)
            on_target = (foot_support & self.stage_mask[index, None]) != 0
            target_roll = np.where(on_target, self.roll[index, None], target_roll)
            close = np.abs(self.gate_x[index] - x) < .62
            banking = (np.abs(target_roll) > 0) & (close[:, None] | (foot_support != 0))
            offset = np.zeros((len(q), self.course.model.nu))
            roll_error = (target_roll - foot_roll + math.pi) % math.tau - math.pi
            offset[:, self.leg["ankle_roll"]] = banking*np.clip(genes[:, 6, None]*roll_error, -.34, .34)
            lift = banking*(foot_support == 0)*genes[:, 7, None]*np.abs(np.sin(target_roll))
            offset[:, self.leg["knee"]] = lift
            offset[:, self.leg["hip_pitch"]] = -.50*lift
            offset[:, self.leg["ankle_pitch"]] = -.40*lift
            command = np.column_stack((command, offset))
        for i, prefix in enumerate(self.prefixes):
            if frame < len(prefix):
                command[i] = prefix[frame]
        if self.archive is not None and frame % 4 == 0:
            # Only store controllable states after the prefix has been played.
            # Tape/index references share the commands across all cells of a rollout.
            segments = np.clip(np.searchsorted(self.path[:, 0], x, side="right") - 1,
                               0, len(self.segment_headings)-1)
            for i in np.flatnonzero(obs["alive"] & ~obs["finished"]):
                if frame < len(self.prefixes[i]):
                    continue
                # Local facets express cross-track position and velocity in path coordinates.
                # On banked tiles the trunk roll and left/right knee split matter at touchdown.
                a = self.segment_headings[segments[i]]
                cross_v = -math.sin(a)*v[i, 0] + math.cos(a)*v[i, 1]
                along_v = math.cos(a)*v[i, 0] + math.sin(a)*v[i, 1]
                relative_yaw = (a - yaw[i] + math.pi) % math.tau - math.pi
                key = (int(stages[i]), int(obs["support"][i]), round(x[i]/.20),
                       round((y[i]-center_y[i])/.09), round(cross_v/.22),
                       round(along_v/.30), round(relative_yaw/.26))
                if abs(self.roll[index[i]]) > 0:
                    key += (tuple(map(int, obs["foot_support"][i])), round(roll[i]/.16),
                            round((q[i,self.knees[0]]-q[i,self.knees[1]])/.36))
                if self.plant_turn:
                    key += (bool(planted[i]), round(yaw_error[i]/.14), round(vertical_spin[i]/.40))
                old = self.archive.get(key)
                if old is None or frame < old[0]:
                    self.archive[key] = (frame, self.tape, i, genes[i].copy())
        self.tape.append(command.copy())
        return command


def proposals(rng, width, archive, hybrid, bank_step=False):
    bounds = np.vstack((BOUNDS, BANK_BOUNDS)) if bank_step else BOUNDS
    population = rng.uniform(*bounds.T, size=(width, len(bounds)))
    prefixes = [[] for _ in range(width)]
    if not archive:
        population[0] = np.r_[NOMINAL, .45, .20] if bank_step else NOMINAL
        return population, prefixes
    frontier = max(k[0] for k in archive)
    parents = [v for k, v in archive.items() if k[0] >= max(0, frontier - 1)]
    for i in range(width):
        # Keep some independent attempts from reset, including in later batches.
        if rng.random() < .25:
            continue
        frame, tape, world, genes = parents[rng.integers(len(parents))]
        prefixes[i] = [commands[world] for commands in tape[:frame]]
        if hybrid and rng.random() < .75:
            delta = rng.normal(0., .16, size=len(genes)) * np.ptp(bounds, axis=1)
            population[i] = np.clip(genes + delta, *bounds.T)
    return population, prefixes
