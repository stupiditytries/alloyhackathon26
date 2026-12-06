"""Run the Pathproof friction sweep with an explicitly simulated test fixture."""
import argparse
import json
import math
from pathlib import Path
from statistics import median

GRID = tuple(i / 100 for i in range(40, 101, 5))


def mock_trial(map_id, route_id, friction, seed):
    edge, duration = {"beam": (0.65, 6), "walkway": (0.45, 9)}[route_id]
    return friction >= edge + (seed % 10 - 4) * 0.005, duration + seed % 3 / 10


def wilson(k, n):
    """Pointwise 95% Wilson interval for a single binomial proportion."""
    p, z = k / n, 1.95996398454
    center = p + z*z / (2*n)
    half = z * math.sqrt(p*(1-p)/n + z*z/(4*n*n))
    divisor = 1 + z*z/n
    return [max(0, (center-half)/divisor), min(1, (center+half)/divisor)]


def evaluate(map_id, route_id, today, runner, runs, required=9):
    tested = {}

    def probe(friction):
        if friction not in tested:
            times = []
            for seed in range(10):
                finished, elapsed = runner(map_id, route_id, friction, seed)
                if type(finished) is not bool or not math.isfinite(elapsed) or elapsed < 0:
                    raise ValueError("Invalid runner result")
                runs.append(dict(id=f"{map_id}/{route_id}/{friction!r}/{seed}", route=route_id,
                                 map_id=map_id, friction=friction, seed=seed, finished=finished,
                                 time_s=elapsed, fail_point=None, wind="calm",
                                 surface="dry" if friction >= 0.8 else "wet"))
                if finished:
                    times.append(elapsed)
            tested[friction] = dict(finishes=len(times), trials=10, interval95=wilson(len(times),10),
                                    median_finish_s=median(times) if times else None)
        return tested[friction]["finishes"] >= required

    probe(today)
    lo, hi = 0, len(GRID)-1
    if probe(GRID[hi]) and not probe(GRID[lo]):
        while hi-lo > 1:
            mid = (lo+hi)//2
            if probe(GRID[mid]):
                hi = mid
            else:
                lo = mid
    limit = None
    for friction in sorted(tested, reverse=True):
        if tested[friction]["finishes"] < required:
            break
        limit = friction
    return dict(route=route_id, min_passing_friction=limit, tested=tested)


def sweep(today):
    if not GRID[0] <= today <= GRID[-1]:
        raise ValueError("Today's friction must be within 0.40–1.00")
    runs = []
    routes = [evaluate("mock-course", route, today, mock_trial, runs) for route in ("beam","walkway")]
    covered = [r for r in routes if r["min_passing_friction"] is not None and r["min_passing_friction"] <= today]
    pick = min(covered, key=lambda r:r["tested"][today]["median_finish_s"], default=None)
    limits = {r["route"]:r["min_passing_friction"] for r in routes}
    for run in runs:
        run["min_passing_friction"] = limits[run["route"]]
    return dict(version=1, source="Synthetic Pathproof mock runner", runs=runs,
                route_eval=dict(today=today, required_finishes=9, trials_per_setting=10,
                               selected_route=pick["route"] if pick else None, routes=routes))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--today", type=float, default=0.6)
    parser.add_argument("--method", choices=["empirical","statistical"], default="statistical")
    parser.add_argument("--target", type=float, default=.90)
    parser.add_argument("--margin", type=float, default=.05)
    parser.add_argument("--budget", type=int, default=60, help="Statistical trial cap per route")
    args = parser.parse_args()
    if args.method == "statistical":
        if __package__:
            from .reliability import statistical_sweep
        else:
            from reliability import statistical_sweep
        result = statistical_sweep(args.today,args.target,args.margin,args.budget)
    else:
        result = sweep(args.today)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False)+"\n")
