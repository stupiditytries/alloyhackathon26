"""Build and verify a portfolio of sprint-to-balance command routes."""
from ..artifact_paths import DATA

import argparse
import json
import math
from pathlib import Path
import random

from .course import Course, STAGES
from .directives import Directive
from .run import fingerprint, verify

PROFILE = "sprint_balance_v1"


def trial(sim, sprint, transition, traverse, finish, brace, recovery=0):
    sim.reset()
    commands = []
    peak = 0.0
    streak = 0
    flights = []
    prebeam = True
    recovery_until = 0
    forward = 0.0
    for tick in range(1000):
        before = sim.read()
        x = before.xyz[0]
        if tick < 28:
            command = (0, 0, 0)
        elif x < transition and prebeam and not (recovery and flights):
            command = Directive("sprint", sprint, 1.4).command(sim, before, 0, tick)
        else:
            if prebeam and recovery:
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
            "stage": state.stage, "x": float(state.xyz[0]), "peak_speed_mps": peak, "flights": flights}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=32)
    parser.add_argument("--output", type=Path, default=DATA / "fast_balance.json")
    args = parser.parse_args()
    sim = Course(long_approach=True)
    rng = random.Random(31)
    portfolio = [(s, x, .92, 5.25, 0) for s in (1.55, 1.7, 1.8, 1.9) for x in (-1.0,-.65,-.3,0)]
    portfolio += [(1.61,-.26,1.03,5.33,0)]
    portfolio += [(rng.uniform(1.62,1.92), rng.uniform(-.60,.30), rng.uniform(.78,1.04),
                   rng.uniform(5.18,5.38), rng.choice((0,.06,.12)), rng.randint(14,45))
                  for _ in range(max(0,args.count-17))]
    best = None
    for idx, genome in enumerate(portfolio[:args.count], 1):
        run = trial(sim, *genome)
        key = (run["completed"], bool(run["flights"]), run["stage"], -len(run["commands"]))
        print(idx, tuple(round(v,2) for v in genome), key, "flights=",run["flights"],
              "peak=",round(run["peak_speed_mps"],2),flush=True)
        if best is None or key > best[0]:
            best = key, run
    if best is None or not best[1]["completed"]:
        raise RuntimeError("No portfolio candidate finished the balance course")
    run = best[1]
    milestones, digest = verify(Course(long_approach=True), run["commands"])
    run.update(profile=PROFILE, model_sha256=fingerprint(), milestones=milestones, final_state_sha256=digest)
    args.output.write_text(json.dumps(run, separators=(",",":"))+"\n")
    print("Verified finish", len(run["commands"]), milestones, "flights", run["flights"], flush=True)


if __name__ == "__main__":
    main()
