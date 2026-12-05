# Breakwater branching FPV race

Breakwater has three successive forks with an exposed sprint and a sheltered technical line at each fork. Eight routes connect the start and finish. A route ID gives the choices in course order, with `0` for exposed and `1` for sheltered. Published batch headlines, sample counts and links to the recorded runs appear in the visualiser’s **Recorded simulation batches** panel. Its checked-in evidence source is [race-evidence.json](../web/public/race-evidence.json).

## Local planner, chart and sweeps

Run these commands at the repository root with Node 22. The planner opens at the development server’s `/race.html` path. A standalone build embeds its worker and recorded evidence in one HTML file.

```sh
npm --prefix web ci
npm --prefix web run dev
# In another terminal, build the standalone visualiser
node web/build-race-offline.mjs /tmp/race-planner.html
```

The two batch commands use the same model and evaluator as the live planner. The named sweep returns full route statistics for four treatments. The factorial sweep varies rain, wind, damage and five control-error regimes across 180 treatments. These commands generate 2,097,152 and 1,474,560 route outcomes, respectively. Each treatment pairs all routes on the same scenario seeds.

```sh
node fpv/race_sweep.mjs --trials 65536 --seed 1 --label local > /tmp/race-sweep.json
node fpv/race_grid.mjs --trials 1024 --seed 300000 --label local > /tmp/race-grid.json
node fpv/race_sweep.mjs --scenario wind --trials 2048 --seed 250000 \
  --conditions '{"wind":14,"rain":25,"damage":20}' > /tmp/race-treatment.json
```

## Headless rotor cross-check

The native MuJoCo runner imports the selected gate geometry directly from the browser’s `COURSE` export. It flies the Hummingbird with the existing 1.55 m/s reference controller and 10 ms physics steps. The centre of the vehicle must cross all 18 gate planes in order inside their effective elliptical apertures. Contact with a physical gate frame or the floor, a missed aperture, or a 180-second timeout ends the trial.

```sh
python3.12 -m venv /tmp/race-physics-env
/tmp/race-physics-env/bin/python -m pip install -r fpv/requirements.txt
/tmp/race-physics-env/bin/python -m fpv.branching_physics --routes 000 111 \
  --presets calm shower squall --seed-start 0 --count 16 --workers 4 --output /tmp/race-rotors.json
```

The presets use the following simulated conditions. Each native run records its seed, outcome, gate times and elapsed time. The plant applies changing wind loads and reduces rotor-zero thrust. Rain slows the reference pilot and perturbs its aim. The pilot uses simulator pose and synthetic guidance error. Its low-speed flight envelope and weather response differ from the browser model, so native finish rates and times describe a separate experiment.

| Native preset | Rain | Wind | Rotor-zero thrust loss |
|---|---:|---:|---:|
| `calm` | 0% | 0 m/s | 0% |
| `shower` | 20% | 5 m/s | 4% |
| `squall` | 35% | 15 m/s | 20% |

## Stage and run on Antioch

From the repository root, this command enters a fresh temporary project. The script runs `antioch init --engine base`, then copies the race modules, native plant, two airframe XML files and scenario entry points. The staged Dockerfile pins MuJoCo 4.1.0 and Node 22.14.0. These workloads execute on the CPU.

```sh
cd "$(python3 fpv/antioch_race/stage.py)"
```

Collect to inspect parameters. Run any scenario below using an authenticated Antioch CLI. Each submission returns a run ID. Use that ID to inspect the run and download its JSON artifact after completion.

```sh
antioch scenario collect
antioch scenario collect branching_rotor_check --set 'presets=shower squall'
antioch scenario run branching_race_sweep --set trials=65536 --set seed=500000
antioch scenario run branching_factorial --set trials=1024 --set seed=650000
antioch scenario run branching_rotor_check --set count=16 --set first_seed=70000 --set 'presets=calm shower squall'
antioch scenario show RUN_ID
antioch scenario download RUN_ID --output /tmp/race-downloads
```

The sweep artifact includes the model, evaluator and runner source hashes and the inclusive seed range. Reuse seeds to test reproducibility across platforms. Choose disjoint seed ranges to compare independent samples.

## Reading the forecast

The planner ranks routes by the lowest median remaining time among simulated finishes. Finish count, then route ID, breaks ties. Routes with zero finishes have no median. A fast median can coexist with a low finish rate. The 95% Wilson interval describes finite-sample uncertainty in the modeled finish rate. The thrust-vector, turning and correction percentages change the simulated pilot’s inputs and therefore the trajectories.

A separate seed drives the animated lap. While racing, the planner repeatedly samples the remaining distance at the observed speed and arc-length position. Completed choices and the current line stay committed. Each future fork can use a new recommendation. The forecast assumes centred tracking when it restarts mid-line or at a junction. The live map uses interpolated gate-crossing samples and exaggerates lateral spacing and height for readability.
