"""Robotics port of OSS2's first-or-faster archive and directive ETA expansion.

The reference implementations are oss2/src/archive.rs and search/src/ga.rs
in the pinned sm64-AI-binds submodule. This runner uses MuJoCo snapshots
and actuator inputs in place of SM64 savestates and controller inputs.
"""
from artifact_paths import DATA

from collections import Counter
import argparse
import hashlib
import json
import math
from pathlib import Path

from course import ATLAS, DT, PADS, Course, eta, facet
from directives import Directive
from search import Cell, search


REFERENCE = (13, 0.11, 2.7, 225.0)
BOUNDS = ((0, 20), (0.04, 0.29), (1.7, 4.0), (143, 230))


def validate_atlas():
    ids = set()
    for pad in PADS:
        if len(pad["center"]) != 2 or len(pad["size"]) != 2 or min(*pad["size"], pad["top"]) <= 0:
            raise ValueError("invalid platform")
    for stage in ATLAS["stages"]:
        if stage["id"] in ids or tuple(stage["directives"]) != ("runup", "vault", "settle"):
            raise ValueError("invalid stage id or directive sequence")
        ids.add(stage["id"])
    if not ids or min(ATLAS["facets"].values()) <= 0:
        raise ValueError("atlas needs stages and positive facet widths")


def expand(sim, cell, genes):
    sim.restore(cell.snapshot)
    stage = cell.state.stage
    runup, lead, speed, impulse = genes
    trace = []
    previous = eta(cell.state, stage)
    score = 0.0
    best_score = 0.0
    state = cell.state
    for name in ATLAS["stages"][stage]["directives"]:
        directive = Directive(name, speed, impulse, lead)
        limit = runup + 10 if name == "runup" else directive.limit
        for tick in range(limit):
            if name == "runup" and tick >= runup and state.support == stage:
                break
            action = directive.controls(state, stage, tick)
            state = sim.step(action)
            remaining = eta(state, stage)
            if not math.isfinite(remaining):
                return (False, best_score), trace, True
            score += 0.99 ** len(trace) * (previous - remaining)
            best_score = max(best_score, score)
            previous = remaining
            trace.append((action, sim.snapshot(), state))
            if state.stage > stage:
                return (True, score), trace, False
    return (False, best_score), trace, False


def last_cell(cell, trace):
    _, snapshot, state = trace[-1]
    return Cell(snapshot, cell.controls + tuple(step[0] for step in trace), state)


def baseline(sim):
    sim.reset()
    cell = Cell(sim.snapshot(), (), sim.read())
    while cell.state.stage < len(PADS) - 1:
        score, trace, _ = expand(sim, cell, REFERENCE)
        if not score[0]:
            raise RuntimeError(f"reference failed at stage {cell.state.stage}")
        cell = last_cell(cell, trace)
    return cell


def verify(sim, controls):
    milestones = []
    frames = []
    sim.reset()
    split = len(controls) // 2
    checkpoint = sim.snapshot()
    previous = sim.read()
    for tick, control in enumerate(controls, 1):
        state = sim.step(control)
        if state.fallen:
            raise ValueError(f"pit contact at frame {tick}")
        if state.stage != previous.stage:
            milestones.append(tick)
        frames.append({"xyz": state.xyz, "velocity": state.velocity, "support": state.support,
                       "stage": state.stage, "control": control})
        previous = state
        if tick == split:
            checkpoint = sim.snapshot()
    cold = sim.snapshot()
    sim.restore(checkpoint)
    for control in controls[split:]:
        sim.step(control)
    branched = sim.snapshot()
    if cold[0].tobytes() != branched[0].tobytes() or cold[1:] != branched[1:]:
        raise ValueError("snapshot replay diverged")
    if len(milestones) != len(ATLAS["stages"]) or milestones[-1] != len(controls):
        raise ValueError("replay must end at first finish contact with settled velocity")
    return frames, milestones, hashlib.sha256(cold[0].tobytes()).hexdigest()


def audit(frames):
    counts = Counter()
    for frame in frames:
        stage = frame["stage"]
        if not 0 <= stage <= len(ATLAS["stages"]):
            raise ValueError("reference fell through atlas")
        counts[stage] += 1
    return {"root_fallthrough_frames": 0, "frames_by_stage": dict(counts)}


def mutate(rng, genes):
    values = []
    for value, (low, high) in zip(genes, BOUNDS):
        values.append(max(low, min(high, rng.gauss(value, (high - low) * 0.18))))
    values[0] = round(values[0])
    return tuple(values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--expansions", type=int, default=100)
    parser.add_argument("--output", type=Path, default=DATA / "ninja_steps.json")
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if args.expansions < 1:
        parser.error("--expansions must be positive")
    validate_atlas()
    sim = Course()
    if args.verify:
        replay = json.loads(args.verify.read_text())
        if replay["model_sha256"] != sim.fingerprint:
            raise ValueError("replay model fingerprint differs")
        frames, milestones, digest = verify(sim, [frame["control"] for frame in replay["frames"]])
        if digest != replay["final_state_sha256"] or milestones != replay["milestones"]:
            raise ValueError("replay fingerprint or milestones differ")
        print(f"Verified {len(frames)} frames, checkpoints {milestones}, state {digest}")
        return
    reference = baseline(sim)
    baseline_frames, _, _ = verify(Course(), reference.controls)
    winner, stats, archive = search(
        sim, reference, args.seed, args.expansions, key=facet, rollout=expand,
        mutation=mutate, reference_genes=REFERENCE, stage_count=len(ATLAS["stages"]),
    )
    frames, milestones, digest = verify(Course(), winner.controls)
    payload = {"model_sha256": sim.fingerprint, "final_state_sha256": digest,
               "dt": DT, "seed": args.seed, "baseline_frames": len(baseline_frames),
               "milestones": milestones, "audit": audit(baseline_frames), "stats": stats,
               "atlas": ATLAS, "frames": frames, "archive": archive}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, separators=(",", ":")) + "\n")
    print(json.dumps({"baseline_frames": len(baseline_frames), "best_frames": len(frames),
                      "milestones": milestones, **stats}, indent=2))


if __name__ == "__main__":
    main()
