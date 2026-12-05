"""Estimate route success by tested friction, with optional matched physical trials."""

import argparse
import csv
from collections import defaultdict
from itertools import product
import json
import math
from pathlib import Path
import sys
from typing import NamedTuple

from robotics_course.route_risk import lower_bound


DEFAULT_SIM = Path(__file__).resolve().parents[1] / "robotics_course/artifacts/data/gauntlet_success_trials.csv"
KEY_FIELDS = ("experiment", "route", "friction", "seed")


class Trial(NamedTuple):
    experiment: str
    route: str
    friction: float
    seed: int


def read_trials(path, column, reference=None):
    """Key both sources by the same experiment, treatment and environmental draw."""
    trials = {}
    allowed = {"0": False, "1": True}
    if column == "hardware_success":
        allowed.update({"": None, "invalid": "invalid"})
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream, strict=True)
        header = reader.fieldnames or []
        if len(set(header)) != len(header) or not {*KEY_FIELDS, column}.issubset(header):
            raise ValueError(f"{path}: expected distinct columns including {', '.join((*KEY_FIELDS, column))}")
        for row in reader:
            try:
                if None in row or None in row.values():
                    raise ValueError("wrong number of columns")
                key = Trial(row["experiment"].strip(), row["route"].strip(),
                            float(row["friction"]), int(row["seed"]))
                if not (key.experiment and key.route and math.isfinite(key.friction) and key.friction >= 0):
                    raise ValueError("expected experiment, route and finite nonnegative friction")
                if key in trials:
                    raise ValueError(f"duplicate trial {key}")
                if reference is not None:
                    if key not in reference:
                        raise ValueError(f"unmatched hardware trial {key}")
                    if "sim_success" in row and row["sim_success"].strip() != str(int(reference[key])):
                        raise ValueError("template sim_success differs from the simulation record")
                value = row[column].strip()
                if value not in allowed:
                    raise ValueError(f"invalid {column} value {value!r}")
                trials[key] = allowed[value]
            except ValueError as exc:
                raise ValueError(f"{path}:{reader.line_num}: {exc}") from exc
    return trials


def interval(successes, total, alpha=.05):
    """Two-sided Clopper-Pearson interval. An unobserved probability is unrestricted."""
    if not total:
        return (0., 1.)
    return (lower_bound(successes, total, alpha=alpha / 2),
            1. - lower_bound(total - successes, total, alpha=alpha / 2))


def mix(weight, if_pass, if_fail):
    return weight * if_pass + (1. - weight) * if_fail


def calibration(sim_passes, n_sim, passed, failed, invalid):
    # Each list contains hardware outcomes within one simulated outcome stratum.
    counts = {"given_sim_pass": {"successes": sum(passed), "trials": len(passed)},
              "given_sim_fail": {"successes": sum(failed), "trials": len(failed)},
              "invalid": invalid, "rate": None, "interval_95": None}
    if invalid:
        counts["status"] = "unresolved hardware trial"
    elif not (passed or failed):
        counts["status"] = "no hardware trials"
    else:
        # Sim pass probability and both conditional hardware probabilities enter the estimate.
        # Bonferroni gives at least 95% joint coverage, including for small strata.
        bounds = (interval(s, n, .05 / 3) for s, n in
                  [(sim_passes, n_sim), (sum(passed), len(passed)), (sum(failed), len(failed))])
        corners = [mix(*point) for point in product(*bounds)]
        counts["interval_95"] = [min(corners), max(corners)]
        if (sim_passes and not passed) or (sim_passes < n_sim and not failed):
            counts["status"] = "missing hardware for a simulated outcome"
        else:
            counts["rate"] = mix(sim_passes / n_sim, sum(passed) / len(passed) if passed else 0.,
                                 sum(failed) / len(failed) if failed else 0.)
            counts["status"] = "calibrated"
    return counts


def analyze(sim, hardware, disagreement=None):
    groups = defaultdict(list)
    for key, outcome in sim.items():
        groups[key[:3]].append((outcome, hardware.get(key)))

    results = []
    for (experiment, route, friction), trials in sorted(groups.items()):
        total = len(trials)
        successes = sum(simulated for simulated, _ in trials)
        low, high = interval(successes, total)
        paired = [(simulated, real) for simulated, real in trials if type(real) is bool]
        passed = [real for simulated, real in paired if simulated]
        failed = [real for simulated, real in paired if not simulated]
        invalid = sum(real == "invalid" for _, real in trials)
        results.append({
            "experiment": experiment, "route": route, "friction": friction,
            "simulation": {"successes": successes, "trials": total, "rate": successes / total,
                           "interval_95": [low, high]},
            "hardware": calibration(successes, total, passed, failed, invalid),
            "assumed_disagreement": None if disagreement is None else {
                "maximum": disagreement,
                "conditional_interval_95": [max(0., low - disagreement), min(1., high + disagreement)],
            },
        })
    return results


def percent_interval(bounds):
    return f"{100 * bounds[0]:.1f}–{100 * bounds[1]:.1f}%"


def show_results(results):
    for row in results:
        sim, hw = row["simulation"], row["hardware"]
        print(f"{row['experiment']}  {row['route']}  friction {row['friction']:g}")
        print(f"  Simulation  {sim['successes']}/{sim['trials']} = {100 * sim['rate']:.1f}%"
              f"  (95% interval {percent_interval(sim['interval_95'])})")
        physical = hw["status"] if hw["rate"] is None else f"{100 * hw['rate']:.1f}%"
        if hw["interval_95"] is not None:
            physical += f"  (95% interval {percent_interval(hw['interval_95'])})"
        print(f"  Hardware    {physical}")
        strata = [hw["given_sim_pass"], hw["given_sim_fail"]]
        if hw["invalid"] or any(s["trials"] for s in strata):
            ratios = [f"{s['successes']}/{s['trials']}" for s in strata]
            print(f"  Physical passes after sim pass / sim fail  {ratios[0]} / {ratios[1]}"
                  f"    Unresolved  {hw['invalid']}")
        scenario = row["assumed_disagreement"]
        if scenario:
            print(f"  What-if     {percent_interval(scenario['conditional_interval_95'])}"
                  f"  assuming at most {100 * scenario['maximum']:g}% sim/hardware disagreement")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sim", type=Path, default=DEFAULT_SIM, help="simulation CSV (default: G1 Gauntlet)")
    parser.add_argument("--hardware", type=Path, help="matched physical outcomes CSV")
    parser.add_argument("--route", help="show one route")
    parser.add_argument("--friction", type=float, nargs="+", help="one or more exact tested coefficients")
    parser.add_argument("--max-disagreement", type=float, metavar="FRACTION",
                        help="what-if upper bound on how often the simulator and hardware disagree")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="print machine-readable results")
    output.add_argument("--hardware-template", action="store_true", help="print a blank matched-trial CSV")
    args = parser.parse_args(argv)
    try:
        if args.max_disagreement is not None and not 0 <= args.max_disagreement <= 1:
            raise ValueError("--max-disagreement must be a fraction from 0 to 1")
        sim = read_trials(args.sim, "sim_success")
        hardware = read_trials(args.hardware, "hardware_success", reference=sim) if args.hardware else {}
        relevant = {key: value for key, value in sim.items() if args.route is None or key.route == args.route}
        if args.friction:
            missing = set(args.friction) - {key.friction for key in relevant}
            if missing:
                raise ValueError(f"no simulation trials for requested friction {sorted(missing)}")
            relevant = {key: value for key, value in relevant.items() if key.friction in args.friction}
        if not relevant:
            raise ValueError("no matching simulation trials")
        if args.hardware_template:
            writer = csv.writer(sys.stdout, lineterminator="\n")
            writer.writerow((*KEY_FIELDS, "sim_success", "hardware_success"))
            writer.writerows((*key, int(relevant[key]), "") for key in sorted(relevant))
        else:
            results = analyze(relevant, hardware, args.max_disagreement)
            if args.json:
                print(json.dumps(results, indent=2, allow_nan=False))
            else:
                if args.sim == DEFAULT_SIM:
                    print("G1 fork (fast, safe) = stop at the junction within 30 s. "
                          "G1 balls (gauntlet) = reach the precision landing from its own reset.")
                show_results(results)
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
