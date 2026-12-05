"""Search or verify command replays of the Unitree G1 obstacle course."""
from ..artifact_paths import DATA

import argparse
import hashlib
import json
import math
from pathlib import Path

import mujoco as mj

from ..search import Cell, search
from .course import ATLAS, STAGES, Course, control
from .sim import DT, MODEL, POLICY

REFERENCE = (.48, 1.6, 1.92, 5.28)
BOUNDS = ((.42, 1.0), (.8, 3.2), (1.75, 2.20), (5.18, 5.48))


def facet(state):
    x, y, z = state.xyz
    vx, vy, _ = state.velocity
    return (state.stage, state.support, state.stance, round(x/.10), round(y/.08),
            round(z/.07), round(vx/.18), round(vy/.15), round(state.yaw/.15))


def eta(state, stage):
    if state.fallen:
        return math.inf
    if state.stage > stage:
        return 0.0
    goal = STAGES[stage]
    return (.18 + max(0.0, goal["gate_x"] - state.xyz[0])
            + .7*abs(goal["target_y"]-state.xyz[1])
            + (.35*math.hypot(*state.velocity[:2]) if goal["directive"] == "brake" else 0))


def mutate(rng, genes):
    return tuple(max(lo, min(hi, rng.gauss(g, (hi-lo)*.26))) for g, (lo, hi) in zip(genes, BOUNDS))


def rollout(sim, cell, genes):
    sim.restore(cell.snapshot)
    state = cell.state
    stage = state.stage
    trace = []
    score = best = 0.0
    previous = eta(state, stage)
    for tick in range(70):
        command = control(state, genes)
        state = sim.step(command)
        current = eta(state, stage)
        if not math.isfinite(current):
            return (False, best), trace, True
        score += .99**tick * (previous-current)
        best = max(best, score)
        previous = current
        trace.append((command, sim.snapshot(), state))
        if state.stage > stage:
            return (True, score), trace, False
    return (False, best), trace, False


def baseline(sim):
    sim.reset()
    commands, anchors = [], []
    for frame in range(1800):
        before = sim.read()
        command = (0, 0, 0) if frame < 33 else control(before, REFERENCE)
        state = sim.step(command)
        commands.append(command)
        if state.fallen:
            raise ValueError(f"reference fell at frame {frame+1}, position {state.xyz}")
        if state.stage == len(STAGES):
            return Cell(sim.snapshot(), tuple(commands), state), anchors
        if (frame+1) % 24 == 0 or state.stage != before.stage:
            anchors.append(Cell(sim.snapshot(), tuple(commands), state))
    raise ValueError(f"reference ran out of frames at {state.xyz}, stage {state.stage}")


def digest(snapshot):
    (physics, action, history), stage, dwell, fallen = snapshot
    checksum = hashlib.sha256()
    checksum.update(physics.tobytes())
    checksum.update(action.tobytes())
    for term in history:
        for value in term:
            checksum.update(value.tobytes())
    checksum.update(bytes((stage, dwell, int(fallen))))
    return checksum.hexdigest()


def fingerprint():
    checksum = hashlib.sha256((mj.__version__ + json.dumps(ATLAS, sort_keys=True)).encode())
    for path in [MODEL / "g1_29dof.xml", *(sorted((MODEL / "meshes").glob("*.STL"))),
                 POLICY / "exported/policy.onnx", POLICY / "params/deploy.yaml"]:
        checksum.update(path.read_bytes())
    return checksum.hexdigest()


def verify(sim, commands, on_frame=None):
    sim.reset()
    milestones = []
    split = len(commands)//2
    for tick, command in enumerate(commands, 1):
        prior = sim.stage
        state = sim.step(command)
        if on_frame:
            on_frame(tick, state)
        if state.fallen:
            raise ValueError(f"fell at frame {tick}")
        if state.stage > prior:
            milestones.append(tick)
        if tick == split:
            checkpoint = sim.snapshot()
    if len(milestones) != len(STAGES) or milestones[-1] != len(commands):
        raise ValueError("run must finish all contact gates and settle on the finish pad")
    expected = digest(sim.snapshot())
    sim.restore(checkpoint)
    for command in commands[split:]:
        sim.step(command)
    if digest(sim.snapshot()) != expected:
        raise ValueError("branching replay diverged")
    return milestones, expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--expansions", type=int, default=24)
    parser.add_argument("--output", type=Path, default=DATA / "balance.json")
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if args.expansions < 1:
        parser.error("--expansions must be positive")
    sim = Course()
    if args.verify:
        replay = json.loads(args.verify.read_text())
        milestones, verified = verify(sim, replay["commands"])
        if (fingerprint() != replay["model_sha256"] or milestones != replay["milestones"]
                or verified != replay["final_state_sha256"]):
            raise ValueError("exported replay differs")
        print(f"Verified {len(replay['commands'])} frames, gates {milestones}, hash {verified}")
        return
    reference, anchors = baseline(sim)
    print(f"Reference cleared all gates in {len(reference.controls)} frames", flush=True)
    winner, stats, _ = search(sim, reference, args.seed, args.expansions, key=facet, rollout=rollout,
                              mutation=mutate, reference_genes=REFERENCE, stage_count=len(STAGES),
                              seed_cells=anchors)
    milestones, verified = verify(Course(), winner.controls)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    payload = {"model_sha256": fingerprint(), "final_state_sha256": verified, "dt": DT, "seed": args.seed,
               "milestones": milestones, "baseline_frames": len(reference.controls),
               "commands": winner.controls, "stats": stats}
    args.output.write_text(json.dumps(payload, separators=(",", ":")) + "\n")
    print(json.dumps({"best_frames": len(winner.controls), "gates": milestones, **stats}, indent=2))


if __name__ == "__main__":
    main()
