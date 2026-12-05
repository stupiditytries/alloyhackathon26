"""Antioch scenarios for the branching FPV race. See fpv/branching_race.md."""
import json
from pathlib import Path
import subprocess
import sys

import antioch


def run_sweep(run, script, output, trials, seed, report_key):
    path = Path(output)
    with path.open("w") as destination:
        subprocess.run(["node", script, "--trials", str(trials), "--seed", str(seed),
                        "--label", "antioch"], stdout=destination, check=True)
    report = json.loads(path.read_text())
    groups = report[report_key]
    routes = [route for group in groups for route in group["routes"]]
    run.add_artifact(path, description="Paired route results, treatments, seeds and source hashes")
    run.add_result("route_outcomes", sum(route["trials"] for route in routes))
    run.add_result("first_seed", seed)
    run.check("All routes recorded the requested trial count",
              bool(routes) and all(route["trials"] == trials for route in routes))


@antioch.scenario(config=None, tags=["fpv", "race", "sweep"])
def branching_race_sweep(run: antioch.ScenarioRun, trials: int = 16384, seed: int = 500000):
    run_sweep(run, "fpv/race_sweep.mjs", "antioch-race-sweep.json", trials, seed, "scenarios")


@antioch.scenario(config=None, tags=["fpv", "race", "factorial"])
def branching_factorial(run: antioch.ScenarioRun, trials: int = 1024, seed: int = 650000):
    run_sweep(run, "fpv/race_grid.mjs", "antioch-race-grid.json", trials, seed, "treatments")


@antioch.scenario(config=None, tags=["fpv", "race", "physics"])
def branching_rotor_check(run: antioch.ScenarioRun, count: int = 8, first_seed: int = 70000,
                          presets: str = "calm shower squall"):
    selected = presets.split()
    if not selected or len(set(selected)) != len(selected):
        raise ValueError("Choose one or more distinct space-separated presets")
    path = Path("branching-rotor-flights.json")
    routes = ["000", "111"]
    subprocess.run([sys.executable, "-m", "fpv.branching_physics", "--routes", *routes,
                    "--presets", *selected, "--seed-start", str(first_seed),
                    "--count", str(count), "--workers", "2", "--output", str(path)], check=True)
    rows = json.loads(path.read_text())["runs"]
    expected = {(seed, route, preset) for seed in range(first_seed, first_seed + count)
                for route in routes for preset in selected}
    observed = {(row["seed"], row["route"], row["preset"]) for row in rows}
    run.add_result("rows", len(rows))
    run.add_result("finished", sum(row["outcome"] == "finish" for row in rows))
    run.add_artifact(path, description="Native Hummingbird flight outcomes, gate times and course digest")
    run.check("Every declared physical flight recorded once", expected == observed and len(rows) == len(expected))
