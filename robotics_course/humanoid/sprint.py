"""Build and verify a portfolio of sprint-to-balance command routes."""
from ..artifact_paths import DATA

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import random

import mujoco as mj

from .course import Course, STAGES
from .directives import Directive
from .run import fingerprint, verify

PROFILE = "sprint_balance_v1"


@dataclass(frozen=True)
class SprintFeedback:
    lookahead_s: float
    lateral_lookahead_s: float
    yaw_rate_gain: float
    speed_step_mps: float


class SprintCourse(Course):
    def __init__(self, lateral_offset_m=0.0):
        self.lateral_offset_m = lateral_offset_m
        super().__init__(long_approach=True)

    def reset(self):
        super().reset()
        if self.lateral_offset_m:
            self.data.qpos[1] += self.lateral_offset_m
            mj.mj_forward(self.model, self.data)


def stabilize(sim, before, command, previous_speed, feedback):
    # Transform lateral drift back into the robot frame before correcting it.
    vx, vy, yaw, *overlay = command
    shift = -feedback.lateral_lookahead_s * before.velocity[1]
    vx += math.sin(before.yaw) * shift
    vy += math.cos(before.yaw) * shift
    step = feedback.speed_step_mps
    vx = min(previous_speed + step, max(previous_speed - step, vx))
    yaw -= feedback.yaw_rate_gain * sim.data.qvel[5]
    return (max(0.0, vx), max(-.3, min(.3, vy)), max(-.2, min(.2, yaw)), *overlay)


def trial(sim, sprint, transition, traverse, finish, brace, recovery=0, *, feedback=None):
    sim.reset()
    commands = []
    peak = 0.0
    entry_speed = None
    streak = 0
    flights = []
    prebeam = True
    recovery_until = 0
    forward = 0.0
    for tick in range(1000):
        before = sim.read()
        x = before.xyz[0]
        handoff_x = x + max(0.0, before.velocity[0] - traverse) * feedback.lookahead_s if feedback else x
        if tick < 28:
            command = (0, 0, 0)
        elif handoff_x < transition and prebeam and not (recovery and flights):
            command = Directive("sprint", sprint, 1.4).command(sim, before, 0, tick)
        else:
            if prebeam:
                entry_speed = float(before.velocity[0])
                recovery_until = tick + recovery
            prebeam = False
            stage = STAGES[before.stage]
            speed = traverse * (.92 if stage["directive"] == "ascend" else 1.0)
            if tick < recovery_until:
                speed = max(.58, forward - .055)
            stop = finish if stage["directive"] == "brake" else None
            name = "arm_brace" if brace and before.stage <= 1 else "plant"
            command = Directive(name, speed, 1.7, overlay=brace).command(
                sim, before, stage["target_y"], tick, stop)
        if feedback and tick >= 28:
            command = stabilize(sim, before, command, forward, feedback)
        forward = command[0]
        state = sim.step(command)
        commands.append(command)
        peak = max(peak,float(state.velocity[0]))
        if not state.stance and state.velocity[0] > 1.2 and not state.fallen:
            streak += 1
        else:
            if streak >= 2:
                flights.append((tick-streak+1, streak))
            streak = 0
        if state.fallen or state.stage == len(STAGES):
            break
    return {"commands": commands, "completed": not state.fallen and state.stage == len(STAGES),
            "stage": state.stage, "x": float(state.xyz[0]), "peak_speed_mps": peak,
            "handoff_speed_mps": entry_speed, "flights": flights}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=32)
    parser.add_argument("--verify", type=Path, help="Replay a saved sprint using its recorded start offset")
    parser.add_argument("--feedback", action="store_true", help="Screen predicted handoffs and IMU yaw damping")
    parser.add_argument("--lateral-offset-m", type=float, default=0.0)
    parser.add_argument("--output", type=Path, default=DATA / "fast_balance.json")
    args = parser.parse_args()
    if args.verify:
        recorded = json.loads(args.verify.read_text())
        offset = recorded.get("lateral_offset_m", 0.0)
        marks, digest = verify(SprintCourse(offset), recorded["commands"])
        if (fingerprint() != recorded["model_sha256"] or marks != recorded["milestones"]
                or digest != recorded["final_state_sha256"]):
            raise ValueError("Sprint replay differs from the saved result")
        print(f"Verified {len(recorded['commands'])} frames, gates {marks}, hash {digest}")
        return
    if args.count < 1 or not math.isfinite(args.lateral_offset_m):
        parser.error("count must be positive and lateral offset must be finite")
    sim = SprintCourse(args.lateral_offset_m)
    rng = random.Random(31)
    portfolio = [(s, x, .92, 5.25, 0) for s in (1.55, 1.7, 1.8, 1.9) for x in (-1.0,-.65,-.3,0)]
    portfolio += [(1.61,-.26,1.03,5.33,0)]
    portfolio += [(rng.uniform(1.62,1.92), rng.uniform(-.60,.30), rng.uniform(.78,1.04),
                   rng.uniform(5.18,5.38), rng.choice((0,.06,.12)), rng.randint(14,45))
                  for _ in range(max(0,args.count-17))]
    best = None
    candidates = [(genome, None) for genome in portfolio[:args.count]]
    if args.feedback:
        candidates += [(genome, SprintFeedback(rng.uniform(.05, .28), rng.uniform(.06, .32),
                                               rng.uniform(.025, .16), rng.uniform(.055, .18)))
                       for genome in portfolio[:args.count]]
    for idx, (genome, feedback) in enumerate(candidates, 1):
        run = trial(sim, *genome, feedback=feedback)
        run['sprint_parameters'] = genome
        run['feedback_parameters'] = vars(feedback) if feedback else None
        run['lateral_offset_m'] = args.lateral_offset_m
        key = (run["completed"], bool(run["flights"]), run["stage"], -len(run["commands"]))
        print(idx, tuple(round(v,2) for v in genome), key, "flights=",run["flights"],
              "peak=",round(run["peak_speed_mps"],2),flush=True)
        if best is None or key > best[0]:
            best = key, run
    if best is None or not best[1]["completed"]:
        raise RuntimeError("No portfolio candidate finished the balance course")
    run = best[1]
    milestones, digest = verify(SprintCourse(args.lateral_offset_m), run["commands"])
    run.update(profile=PROFILE, model_sha256=fingerprint(), milestones=milestones, final_state_sha256=digest)
    args.output.write_text(json.dumps(run, separators=(",",":"))+"\n")
    print("Verified finish", len(run["commands"]), milestones, "flights", run["flights"], flush=True)


if __name__ == "__main__":
    main()
