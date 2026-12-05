"""Matched gust and gravity experiment on the fork of the three-ball course."""
import argparse
from collections import Counter, defaultdict
import csv
from functools import cache
import hashlib
from itertools import product
import json
import math
from multiprocessing import get_context
import os
from pathlib import Path
import random
import sys

import mujoco
import numpy as np

REPO = Path(__file__).resolve().parents[2]
COURSE_ROOT = Path(os.environ.get("GHOST_COURSE_ROOT", REPO)).resolve()
SCENE = COURSE_ROOT / "robotics_course/humanoid/hard/variants/three_ball.json"
SCENE_SHA256 = "54affea5a1db7c4805c42d4c4c7761e8a84fe5cc2f0a41ea2871d4440bfe4a6e"
if not SCENE.is_file() or hashlib.sha256(SCENE.read_bytes()).hexdigest() != SCENE_SHA256:
    raise SystemExit("Set GHOST_COURSE_ROOT to a checkout of jack/three-ball-gauntlet at fa28486.")
sys.path.insert(0, str(COURSE_ROOT))
os.environ["GAUNTLET_ATLAS"] = str(SCENE)

from robotics_course.humanoid.hard import fork
from robotics_course.humanoid.hard.ghosts import support_names
from robotics_course.humanoid.sim import DT

FRICTIONS = (1.0, .8, .7, .6, .55, .5, .45, .4, .35, .3, .25, .2)
SEEDS = range(62001, 62006)
PROFILES = {
    "control": (1.0, (0, 0, 0)),
    "gust_left": (1.0, (0, 15, 0)),
    "gust_right": (1.0, (0, -15, 0)),
    "gust_forward": (1.0, (15, 0, 0)),
    "gust_backward": (1.0, (-15, 0, 0)),
    "gravity_low": (.95, (0, 0, 0)),
    "gravity_high": (1.05, (0, 0, 0)),
}
SOURCE = "fa2848627d8d7dde6bc4747622706b38e0e2d91e"


class Experiment(fork.ForkGauntlet):
    """Use the original obstacle dynamics and apply the force on physics substeps."""
    def __init__(self):
        super().__init__()
        self.fixed_dofs = super().obstacle_dofs()
        self.lanes = {self.model.geom(name).id for name in fork.FORK["test_lanes"]}
        self.foot_geoms = {g for g in range(self.model.ngeom)
                          if self.model.geom_bodyid[g] in self.foot_bodies and self.model.geom_contype[g]}
        self.earth = self.model.opt.gravity.copy()

    def configure(self, friction, seed, profile):
        rng = random.Random(seed)
        self.draw = {"dy": rng.uniform(-.04, .04), "yaw": rng.uniform(-.04, .04)}
        scale, self.force = PROFILES[profile]
        self.model.opt.gravity[:] = self.earth * scale
        for geom in self.lanes:
            self.model.geom_friction[geom, 0] = friction
            self.model.geom_priority[geom] = 1
        self.force_steps = 0
        self.contact_mu = None
        self.reset()

    def obstacle_dofs(self):
        return self.fixed_dofs

    def advance_obstacles(self):
        super().advance_obstacles()
        # Integer ticks make the pulse exactly 125 steps at the 2 ms physics rate.
        timestep = self.model.opt.timestep
        tick = round(self.data.time / timestep)
        active = any(self.force) and round(2.0 / timestep) <= tick < round(2.25 / timestep)
        self.data.xfrc_applied[self.pelvis, :3] = self.force if active else 0
        self.force_steps += int(active)

    def observe_substep(self):
        if self.contact_mu is None:
            for contact in self.data.contact:
                a, b = map(int, contact.geom)
                if ((a in self.foot_geoms and b in self.lanes)
                    or (b in self.foot_geoms and a in self.lanes)):
                    self.contact_mu = float(contact.friction[0])
                    break


@cache
def simulator():
    # Each worker owns one compiled model. configure() resets all per-trial state.
    return Experiment()


def run_trial(job):
    route, friction, profile, seed = job
    sim = simulator()
    sim.configure(friction, seed, profile)
    waypoints = fork.FORK["routes"][route]["waypoints"]
    state = sim.read()
    path = [list(np.round(state.xyz, 4))]
    times = [0.]
    index = hold = last_support = 0
    outcome = "timeout"
    for frame in range(1, fork.MAX_FRAMES + 1):
        command, index = fork.steer(state, waypoints, index)
        state = sim.step(command)
        if not np.isfinite(state.xyz).all():
            raise ValueError(f"Invalid position in {job}")
        if state.support:
            last_support = state.support
        at_junction = math.dist(state.xyz[:2], fork.FORK["junction"]) < .08 and abs(state.yaw) < .04
        hold = hold + 1 if at_junction and math.hypot(*state.velocity[:2]) < .17 else 0
        if state.fallen:
            outcome = "fell"
        elif hold >= fork.HOLD_FRAMES:
            outcome = "finish"
        if frame % 5 == 0 or outcome != "timeout" or frame == fork.MAX_FRAMES:
            path.append(list(np.round(state.xyz, 4)))
            times.append(round(frame * DT, 3))
        if outcome != "timeout":
            break
    if sim.contact_mu is not None and not math.isclose(sim.contact_mu, friction):
        raise ValueError(f"Effective friction {sim.contact_mu} differs from {friction}")
    expected_steps = round(max(0, min(2.25, times[-1]) - 2.0) / sim.model.opt.timestep) if any(sim.force) else 0
    if sim.force_steps != expected_steps:
        raise ValueError(f"Gust duration mismatch in {job}")
    return dict(id=f"{route}-{friction:.2f}-{profile}-{seed}", section="fork", route=route,
                friction=friction, profile=profile, seed=seed, draw=sim.draw,
                gravity_z_m_s2=float(sim.model.opt.gravity[2]), gust_force_xyz_n=sim.force,
                applied_gust_s=round(sim.force_steps * sim.model.opt.timestep, 3),
                measured_foot_lane_mu=sim.contact_mu, outcome=outcome, time_s=times[-1],
                last_support=support_names(last_support), fall_frame=frame if state.fallen else None,
                fall_xyz=path[-1] if state.fallen else None, path=path, path_time_s=times)


def write_rates(path, summary, trials):
    fields = ["profile", "route", "friction", "runs", "finish", "fell", "timeout",
              "failure_rate", "wilson95_low", "wilson95_high",
              "failures_prevented_vs_control", "extra_failures_vs_control"]
    z = 1.959963984540054
    with path.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for cell in summary:
            route, friction, profile = cell["route"], cell["friction"], cell["profile"]
            n = cell["runs"]
            failure_rate = (cell["fell"] + cell["timeout"]) / n
            denominator = 1 + z*z/n
            middle = (failure_rate + z*z/(2*n)) / denominator
            half = z * math.sqrt(failure_rate*(1-failure_rate)/n + z*z/(4*n*n)) / denominator
            paired = [(trials[route, friction, "control", seed]["outcome"] == "finish",
                       trials[route, friction, profile, seed]["outcome"] == "finish") for seed in SEEDS]
            writer.writerow({**cell, "failure_rate": failure_rate,
                             "wilson95_low": round(max(0, middle-half), 4),
                             "wilson95_high": round(min(1, middle+half), 4),
                             "failures_prevented_vs_control": sum(new and not old for old, new in paired),
                             "extra_failures_vs_control": sum(old and not new for old, new in paired)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    checkpoint = args.output.with_suffix(".jsonl")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    jobs = list(product(("fast", "safe"), FRICTIONS, PROFILES, SEEDS))
    # Interleave both routes and all conditions, even for partial batches.
    random.Random(840).shuffle(jobs)
    existing = {}
    if checkpoint.exists():
        for line in checkpoint.read_text().splitlines():
            row = json.loads(line)
            key = (row["route"], row["friction"], row["profile"], row["seed"])
            if key in existing or key not in jobs:
                raise ValueError(f"Unexpected checkpoint key {key}")
            existing[key] = row
    pending = [job for job in jobs if job not in existing]
    with checkpoint.open("a") as log, get_context("spawn").Pool(args.workers) as pool:
        for row in pool.imap_unordered(run_trial, pending):
            json.dump(row, log, separators=(",", ":"), allow_nan=False)
            log.write("\n")
            log.flush()
            existing[row["route"], row["friction"], row["profile"], row["seed"]] = row
            if len(existing) % 50 == 0:
                print(f"{len(existing)}/{len(jobs)}", flush=True)
    rows = [existing[key] for key in sorted(jobs)]
    counts = defaultdict(Counter)
    for row in rows:
        counts[row["profile"], row["route"], row["friction"]][row["outcome"]] += 1
    summary = [dict(profile=p, route=r, friction=f, runs=c.total(),
                    finish=c["finish"], fell=c["fell"], timeout=c["timeout"])
               for (p, r, f), c in sorted(counts.items())]
    output = dict(course_id="three_ball_ninja_gauntlet", section="fork", scene_revision=SOURCE,
                  frame="world XYZ metres; +X forward, +Y left/uphill, +Z up",
                  control_hz=50, physics_hz=500, path_every_frames=5,
                  gust_window_s=[2, 2.25], friction_levels=FRICTIONS, seeds=list(SEEDS),
                  profiles={k:dict(gravity_scale=v[0], force_xyz_n=v[1]) for k,v in PROFILES.items()},
                  summary=summary, runs=rows)
    write_rates(args.output.with_name("fork_rates.csv"), summary, existing)
    temp = args.output.with_suffix(".tmp")
    temp.write_text(json.dumps(output, separators=(",", ":"), allow_nan=False) + "\n")
    temp.replace(args.output)
    print(f"Exported {len(rows)} trials to {args.output}", flush=True)


if __name__ == "__main__":
    main()
