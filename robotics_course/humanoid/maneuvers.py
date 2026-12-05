"""Branch the verified balance route and sample stance-aware running overlays."""
from ..artifact_paths import DATA

import argparse
import json
from pathlib import Path
import random
import time

from .course import Course, STAGES
from .directives import Directive
from .run import fingerprint, verify
from .sprint import PROFILE


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds",type=float,default=120)
    parser.add_argument("--replay",type=Path,default=DATA / "fast_balance.json")
    parser.add_argument("--output",type=Path,default=DATA / "running_balance.json")
    args = parser.parse_args()
    ref = json.loads(args.replay.read_text())
    rng = random.Random(169)
    sim = Course(long_approach=True)
    checkpoints = []
    for tick,cmd in enumerate(ref["commands"]):
        before = sim.read()
        if 48 <= tick <= 166 and tick%3 == 0 and before.stance in (1,2):
            checkpoints.append((tick,sim.snapshot()))
        sim.step(cmd)
    if sim.stage != len(STAGES):
        raise ValueError("running trial requires a verified approach")
    deadline = time.monotonic()+args.seconds
    attempts = flights = completed = 0
    best = None
    while time.monotonic() < deadline:
        attempts += 1
        start,checkpoint = rng.choice(checkpoints)
        sim.restore(checkpoint)
        duration = rng.randint(12,58)
        speed = rng.uniform(1.45,2.0)
        gain = rng.uniform(.03,.27)
        travel = rng.uniform(.83,1.05)
        spec = Directive(rng.choice(("ball_bound","push_off","swing_clearance","arm_brace")),
                         speed,rng.uniform(.9,2.4),overlay=gain)
        commands = list(ref["commands"][:start])
        airborne = 0
        episodes = []
        for tick in range(start,760):
            before = sim.read()
            x = before.xyz[0]
            if tick < start+duration:
                command = spec.command(sim,before,0,tick-start)
            else:
                goal = STAGES[before.stage]
                target = (max(travel,min(speed,1.4)-.04*(tick-start-duration))
                          if x < .15 else travel)
                if goal["directive"] == "ascend":
                    target *= .92
                command = Directive("plant",target,1.7).command(
                    sim,before,goal["target_y"],tick,5.28 if before.stage==3 else None)
            state = sim.step(command)
            commands.append(command)
            airborne = airborne+1 if not state.stance and state.velocity[0]>1.2 and not state.fallen else 0
            if airborne == 2 and state.xyz[0] < .85:
                episodes.append(tick)
            if state.fallen or state.stage==len(STAGES):
                break
        flights += bool(episodes)
        completed += state.stage==len(STAGES)
        if episodes and state.stage==len(STAGES):
            quality = (len(episodes),-len(commands))
            if best is None or quality > best:
                marks,digest = verify(Course(long_approach=True),commands)
                payload = {"profile":PROFILE,"completed":True,"milestones":marks,"flight_frames":episodes,
                           "overlay":{"name":spec.name,"speed":speed,"gain":gain,"duration":duration,"start":start},
                           "model_sha256":fingerprint(),"final_state_sha256":digest,"commands":commands}
                args.output.write_text(json.dumps(payload,separators=(",",":"))+"\n")
                best = quality
                print("VERIFIED RUN",quality,marks,payload["overlay"],flush=True)
        if attempts%20==0:
            print("attempts",attempts,"flight candidates",flights,"finished",completed,"best",best,flush=True)
    print("DONE",attempts,flights,completed,best,flush=True)


if __name__ == "__main__":
    main()
