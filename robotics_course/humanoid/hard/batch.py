"""Continuously dispatch a bounded batch of reset-origin hard-course searches."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from contextlib import redirect_stderr, redirect_stdout
import json
import multiprocessing
from pathlib import Path
import sys
import time
import traceback

from .course import STAGES


def run_trial(seed, args):
    stem = f"seed_{seed}"
    replay = args.output / f"{stem}.json"
    log = args.output / f"{stem}.log"
    command = [
        "--transfer-rank", "--target-stage", str(args.target_stage),
        "--seed", str(seed), "--population", str(args.population),
        "--generations", str(args.generations),
        "--window-size", str(args.window_size), "--window-min-frames", str(args.window_min_frames),
        "--seconds", str(args.seconds), "--expansions", str(args.expansions),
        "--pink-noise", str(args.pink_noise),
        "--noise-knots", str(args.noise_knots),
        "--immigrant-fraction",str(args.immigrant_fraction),
        "--output", str(replay),
    ]
    if args.diverse_handoffs:
        command.append("--diverse-handoffs")
    if args.approach_population is not None:
        command.extend(("--approach-population",str(args.approach_population)))
    if args.window_back_frames is not None:
        command.extend(("--window-back-frames",str(args.window_back_frames)))
    if args.coupled_noise:
        command.append("--coupled-noise")
    if args.sample_goals:
        command.append("--sample-goals")
    command.append("--spline-takeoff" if args.spline_takeoff else "--no-spline-takeoff")
    for path in args.seed_replay:
        command.extend(("--seed-replay", str(path)))
    if args.random_only:
        command.append("--random-only")
    if args.rollouts is not None:
        command.extend(("--rollouts",str(args.rollouts)))
    start = time.time()
    print(f"Started seed {seed} | {log}", flush=True)
    returncode = 0
    with log.open("x") as stream:
        with redirect_stdout(stream),redirect_stderr(stream):
            try:
                from .run import main as run_search
                run_search(command)
            except SystemExit as error:
                returncode = error.code or 0
            except Exception:
                traceback.print_exc()
                returncode = 1
    result = {"seed":seed,"returncode":returncode,"log":log.name,
              "start_unix_s":start,"finish_unix_s":time.time()}
    if returncode == 0:
        payload = json.loads(replay.read_text())
        search_seconds = payload["stat"]["search_seconds"]
        result.update(replay=replay.name, stage=payload["stage"], milestones=payload["milestones"],
                      attempts=payload["stat"]["attempts"], final_xyz=payload["final_xyz"],
                      search_seconds=search_seconds,
                      overhead_seconds=max(0.,result["finish_unix_s"]-start-search_seconds))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory for replays, logs, and summary.")
    parser.add_argument("--trials", type=int, default=12)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--seconds", type=float, default=45, help="Search time per trial.")
    parser.add_argument("--expansions", type=int, default=240)
    parser.add_argument("--population", type=int, default=12)
    parser.add_argument("--generations", type=int, default=8)
    parser.add_argument("--window-size", type=int, default=3)
    parser.add_argument("--window-min-frames", type=int, default=50)
    parser.add_argument("--window-back-frames", type=int)
    parser.add_argument("--approach-population", type=int)
    parser.add_argument("--first-seed", type=int, default=300)
    parser.add_argument("--target-stage", type=int, default=len(STAGES))
    parser.add_argument("--diverse-handoffs", action="store_true")
    parser.add_argument("--pink-noise", type=float, default=0.)
    parser.add_argument("--coupled-noise", action="store_true")
    parser.add_argument("--noise-knots", type=int, default=0)
    parser.add_argument("--sample-goals", action="store_true")
    parser.add_argument("--spline-takeoff", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--seed-replay", type=Path, action="append", default=[],
                        help="Seed each worker from this replay after playing it from reset.")
    parser.add_argument("--random-only", action="store_true")
    parser.add_argument("--rollouts", type=int)
    parser.add_argument("--immigrant-fraction", type=float, default=0.)
    args = parser.parse_args()
    if min(args.trials,args.workers,args.seconds,args.expansions,args.generations) <= 0 or args.population < 2:
        parser.error("trials, workers, search time, and expansions must be positive, and population at least 2")
    if not 1 <= args.target_stage <= len(STAGES):
        parser.error("target stage is outside the atlas")
    if min(args.window_size, args.window_min_frames) < 1 or (args.window_back_frames is not None and args.window_back_frames < 0):
        parser.error("window size and minimum frames must be positive; history must be nonnegative")
    args.output.mkdir(parents=True,exist_ok=False)
    seeds = range(args.first_seed,args.first_seed+args.trials)
    summary = {"trials":args.trials,"workers":min(args.trials,args.workers),"completed":[]}
    with ProcessPoolExecutor(max_workers=summary["workers"],
                             mp_context=multiprocessing.get_context("spawn")) as pool:
        pending = [pool.submit(run_trial,seed,args) for seed in seeds]
        for future in as_completed(pending):
            result = future.result()
            summary["completed"].append(result)
            scratch = args.output / ".summary.pending"
            scratch.write_text(json.dumps(summary,indent=2)+"\n")
            scratch.replace(args.output / "summary.json")
            print(f"Finished seed {result['seed']} | gate {result.get('stage','error')}",flush=True)
    if any(result["returncode"] for result in summary["completed"]):
        sys.exit(1)


if __name__ == "__main__":
    main()
