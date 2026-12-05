"""Fly a measured route or train a waypoint follower in the simulator."""
import argparse
import json
from pathlib import Path

import numpy as np

from .sim import BASELINE, TRACKS, fly, load_model


def fitness(result):
    return (100 * (result["outcome"] == "finish") + 5 * result["waypoints"]
            + 5 * len(result["gate_times_s"]) + 10 * len(result["located_survivors"]) - .1 * result["time_s"])


def train(model, seed):
    rng = np.random.default_rng(seed)
    center = np.log(BASELINE)
    spread = np.array([.30, .25])
    best = np.array(BASELINE)
    best_score = fitness(fly(model, best, seed))
    history = [round(best_score, 3)]
    for _ in range(2):
        samples = np.clip(np.exp(rng.normal(center, spread, (6, 2))), [.65, 1.0], [3.2, 3.5])
        scores = np.array([fitness(fly(model, policy, seed)) for policy in samples])
        elite_ids = np.argsort(scores)[-2:]
        elites = np.log(samples[elite_ids])
        center, spread = elites.mean(axis=0), np.maximum(elites.std(axis=0), .08)
        if scores[elite_ids[-1]] > best_score:
            best_score = scores[elite_ids[-1]]
            best = samples[elite_ids[-1]]
        history.append(round(float(best_score), 3))
    return dict(speed_m_s=float(best[0]), position_gain=float(best[1]), training_seed=seed,
                best_fitness=history, candidate_rollouts=12)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("fly", "train"))
    parser.add_argument("track", choices=TRACKS)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--policy", type=Path, help="JSON policy output for train, optional input for fly")
    parser.add_argument("--frame", type=Path, help="write the first observed marker or gate FPV image as PPM")
    args = parser.parse_args()
    model = load_model(args.track)
    policy = BASELINE
    evaluation_seed = args.seed
    if args.command == "train":
        if not args.policy:
            parser.error("train requires --policy PATH")
        trained = train(model, args.seed)
        args.policy.write_text(json.dumps(trained, indent=2) + "\n")
        evaluation_seed += 1
    if args.policy:
        stored = json.loads(args.policy.read_text())
        policy = (stored["speed_m_s"], stored["position_gain"])
        if not all(np.isfinite(policy)) or min(policy) <= 0:
            parser.error("policy speed and position gain must be finite and positive")
    result = fly(model, policy, evaluation_seed, args.frame)
    print(json.dumps({"track": args.track, **result}, indent=2))
    return int(result["outcome"] != "finish")


if __name__ == "__main__":
    raise SystemExit(main())
