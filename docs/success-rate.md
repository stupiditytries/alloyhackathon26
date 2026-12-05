# Estimate route success at a given grip

Run the estimator from the repository root with Python 3. It includes 480 simulated G1 fork crossings and 240 perturbed trials of the three-ball landing. At the fork, success means stopping at the junction within 30 seconds. On the ball section, success means reaching the precision landing using the frozen command tape. Each section has 20 starts per route and tested friction. Each starts from its own reset, so a full-course rate requires continuous end-to-end trials. [Three-ball course](https://github.com/stupiditytries/alloyhackathon26/blob/fa2848627d8d7dde6bc4747622706b38e0e2d91e/robotics_course/humanoid/hard/variants/three_ball.json)

```sh
python3 -m tools.success_rate --friction .35
```

| Route at friction 0.35 | Section successes in simulation | Exact 95% interval for simulated success |
| --- | ---: | ---: |
| Banked shortcut (`fast`) | 1/20 (5%) | 0.1–24.9% |
| Flat detour (`safe`) | 17/20 (85%) | 62.1–96.8% |
| Three-ball landing (`gauntlet`) | 0/20 (0%) | 0–16.8% |

Hardware success remains unknown until you add physical trials. Each interval describes sampling uncertainty for a fixed route and friction under the simulated distribution of starts and disturbances. The two routes share seeds, as do the different friction settings. Treat each row as a separate condition.

## Estimate the effect of uncertain physics

If grip measurements span several tested settings, pass them together. Each result shows what happened at that coefficient. The sweep makes no assumption about how frequently each surface occurs. Use a new experiment with draws from the measured distribution to estimate a deployment-wide rate.

```sh
python3 -m tools.success_rate --route safe --friction .30 .35 .40
python3 -m tools.success_rate --route safe --friction .35 --max-disagreement .10
```

The second command asks a conditional question. If at most 10% of matched sim and physical trials would disagree, the physical success rate can differ from the simulated rate by at most 10 percentage points. Expanding the simulation interval by that amount gives **52.1–100%** for the flat detour. The 10% is an illustrative assumption supplied on the command line. The tool supplies no default allowance and keeps the measured hardware estimate empty.

For a narrow lane, measure the as-built deck width and cross-slope, shoe-to-deck grip, and lateral starting error in the same units as the simulation. Compare the error in edge position with the clearance left under the foot. For a sprung landing, measure deflection and rebound under representative loads. Use those measurements to vary geometry, friction and contact response in fresh simulated trials. The bundled fork varies starting offset, yaw, and the timing, strength and direction of a lateral force. It holds geometry and contact softness fixed. MuJoCo models contact deformation through stiffness, damping and impedance, and its contact response depends on the simulation timestep. [Fork draw generator](https://github.com/stupiditytries/alloyhackathon26/blob/fa2848627d8d7dde6bc4747622706b38e0e2d91e/robotics_course/humanoid/hard/fork.py) · [MuJoCo contact model](https://mujoco.readthedocs.io/en/stable/modeling.html#solver-parameters) · [Peng et al. on dynamics randomization](https://arxiv.org/abs/1710.06537)

## Calibrate with matched hardware trials

1. Freeze the route, geometry and physical scale, robot and controller revision, success rule, deadline and disturbance distribution. Give that combination an experiment ID. To calibrate a deployment rate, the simulated draws must represent the starts and disturbances that occur there. If the physical conditions differ from the bundled sweep, supply your own simulation CSV.
2. Generate a trial sheet. Before observing hardware outcomes, randomly select seeds within each simulated outcome group (pass and fail). Fix the sample size in advance. Reproduce the selected initial conditions and disturbances on hardware and apply the same terminal rule. Keep the measurements for tuning separate from these calibration runs. Paired physical and simulated experiments have exposed large differences in robot behavior from contact modeling alone. [Kadian et al. on sim-to-real predictivity](https://arxiv.org/abs/1912.06321)
3. Enter `1` for a physical success and `0` for a physical failure, including a fall or timeout. Leave unselected rows blank. Mark selected trials with missing telemetry or an unresolved setup problem as `invalid`. The tool withholds the estimate for that setting until those outcomes are resolved.

```sh
python3 -m tools.success_rate --route safe --friction .35 --hardware-template > hardware.csv
# Record the observed physical outcomes in hardware.csv, then run
python3 -m tools.success_rate --route safe --friction .35 --hardware hardware.csv
```

The template includes the four join keys. For your own sim, use `--sim your-sim.csv` with the header `experiment,route,friction,seed,sim_success` and one 0/1 outcome per independent environmental draw. The hardware sheet uses `hardware_success` as its last column. The seed identifies the physical conditions to reproduce. Replaying a tape or relabeling the same draw does not add an independent trial. Update the experiment ID when changing the robot, scale, or course. Use `--json` for machine-readable counts, rates, intervals, and missing-data status.

## How the hardware estimate works

Let `s` be the simulated pass rate. In the paired trials, let `a` be the fraction of hardware successes among sim passes and `b` the fraction among sim failures. The hardware estimate is `s × a + (1 − s) × b`. Weighting by the full simulation sample accommodates deliberate oversampling of rare simulated failures. For example, with 75% sim passes, hardware success on 2/2 simulated passes and 1/2 simulated failures yields 87.5%. Those four hypothetical hardware observations illustrate the calculation. [Stratified estimation using reference observations](https://doi.org/10.1016/j.rse.2014.02.015)

For the hardware interval, the tool takes exact binomial intervals for all three probabilities, allocates one third of the 5% error budget to each, and evaluates the weighted rate at all eight endpoint combinations. The resulting interval is conservative for one preselected route and setting under the sampling plan above. With no paired trials in one group its probability spans 0–1. A missing group with positive observed simulation weight leaves the point estimate unknown. Choosing the best route after inspecting the sweep calls for a fresh holdout to assess that choice. [NIST on exact binomial intervals](https://www.itl.nist.gov/div898/handbook/prc/section2/prc241.htm) · [NIST on simultaneous coverage](https://www.itl.nist.gov/div898/handbook/prc/section4/prc473.htm)

The bundled CSV retains route, friction, seed and terminal success from the pinned ghost-map artifact. The fork uses lane friction and seeds 101–120. The ball section uses ball friction and seeds 1–20, with a sideways shove drawn from 4–14 N. The twelve no-shove seed-0 control runs belong to a different disturbance condition and are excluded. A fork `finish` or ball-section `landed` maps to 1. Falls and timeouts map to 0. [Source trial records](https://github.com/stupiditytries/alloyhackathon26/blob/fa2848627d8d7dde6bc4747622706b38e0e2d91e/robotics_course/artifacts/data/three_ball_ghosts.json)
