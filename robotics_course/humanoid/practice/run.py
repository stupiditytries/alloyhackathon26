"""Run a reset-origin practice search and verify the selected command tape in Warp."""
import argparse
import json
from pathlib import Path

import numpy as np

from .controller import PracticeController, proposals
from .course import PracticeCourse
from .pretrained import MODELS, load_policy
from .transfers import transfer_events
from .warp_run import replay_practice, run_practice


def quality(trial):
    tie = -trial["end_frame"] if trial["finished"] else trial["final_qpos"][0]
    return trial["gate"], not trial["fell"], tie


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("course", choices=("winding", "tilted"))
    parser.add_argument("--angle", type=float)
    parser.add_argument("--gap", type=float, help="Horizontal edge-to-edge gap in metres on the tile course.")
    parser.add_argument("--device", default="cuda:0")
    parser.add_argument("--mode", choices=("straight", "fresh", "hybrid"), default="hybrid")
    parser.add_argument("--policy", choices=("stock", *MODELS), default="stock",
                        help="Low-level velocity actor used for search and independent replay.")
    parser.add_argument("--plant-turn", action="store_true",
                        help="Face the receiving foothold and brake overspeed before contact.")
    parser.add_argument("--bank-step", action="store_true",
                        help="Orient each ankle to its support or upcoming tile and flex the swing leg.")
    parser.add_argument("--population", type=int, default=16)
    parser.add_argument("--generations", type=int, default=2)
    parser.add_argument("--frames", type=int, default=1250)
    parser.add_argument("--seed", type=int, default=26)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(args.population, args.generations, args.frames) < 1:
        parser.error("population, generations and frames must be positive")
    if args.bank_step and (args.course != "tilted" or args.mode == "straight"):
        parser.error("--bank-step requires a tilted course with fresh or hybrid proposals")
    if args.plant_turn and args.mode == "straight":
        parser.error("--plant-turn requires a goal-directed search")
    course = PracticeCourse(args.course, args.angle, tile_gap=args.gap)
    policy = load_policy(args.policy)
    rng = np.random.default_rng(args.seed)
    archive = {}
    history = []
    best = None
    for generation in range(args.generations):
        pop, prefixes = proposals(rng, args.population, archive, args.mode == "hybrid", args.bank_step)
        if args.mode == "straight":
            pop[:, 0] = np.linspace(.4, 1., args.population)
        controller = PracticeController(course, prefixes, archive if args.mode != "straight" else None,
                                        straight=args.mode == "straight", bank_step=args.bank_step,
                                        plant_turn=args.plant_turn)
        results = run_practice(course, pop, args.frames, controller, device=args.device, source=args.mode,
                               track_foot_quat=args.bank_step, policy_adapter=policy)
        trial = results["best"]
        if best is None or quality(trial) > quality(best):
            best = trial
        counts = np.bincount([r["gate"] for r in results["trials"]], minlength=len(course.stages)+1)
        history.append({"gate_counts": counts.tolist(), "archive_cells": len(archive),
                        "replayed_prefix_lengths": [len(p) for p in prefixes],
                        "wall_s": results["wall_s"], "live_world_frames": results["live_world_control_frames"],
                        "trials": [{k: row[k] for k in ("world","gate_frames","end_frame","finished","fell")}
                                   for row in results["trials"]]})
        print(f"{args.course} {args.angle} {args.mode} generation {generation+1}: "
              f"{counts.tolist()}, {len(archive)} cells", flush=True)
    replay = replay_practice(course, best, device=args.device, sample_every=2, worlds=args.population,
                             policy_adapter=policy)["best"]
    for field in ("gate_frames", "contact_masks", "foot_contact_masks", "gate_contacts",
                  "finished", "fell", "end_frame"):
        if best[field] != replay[field]:
            raise ValueError(f"Independent reset replay disagreed on {field}")
    errors = {k: float(np.max(np.abs(np.subtract(replay[k], best[k])))) for k in ("final_qpos","final_qvel")}
    if errors["final_qpos"] > 1e-4 or errors["final_qvel"] > 1e-3:
        raise ValueError(f"Independent reset replay diverged: {errors}")
    report = {"course": args.course, "tilt_degrees": args.angle, "atlas": course.atlas,
              "backend": f"warp:{args.device}", "source": args.mode, "bank_step": args.bank_step, "seed": args.seed,
              "population": args.population, "policy": args.policy, "plant_turn": args.plant_turn,
              "horizon_frames": args.frames, "control_hz": 50,
              "generations": history, "verified": True, "max_replay_errors": errors, **replay}
    report["sampled_air_transfers"] = transfer_events(course.atlas["surfaces"], replay["contact_masks"],
                                                      fell=replay["fell"])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, separators=(",", ":")) + "\n")
    print(args.output, replay["gate_frames"], "finish" if replay["finished"] else "partial", flush=True)


if __name__ == "__main__":
    main()
