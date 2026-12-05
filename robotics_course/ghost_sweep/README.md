# Three-ball Gauntlet fork trials

840 measured Unitree G1 paths on the fork of Jack’s three-ball demo. The endpoint is an upright stop at the junction before the ball obstacles. The scene, steering and endpoint come from [the course at fa28486](https://github.com/stupiditytries/alloyhackathon26/tree/fa2848627d8d7dde6bc4747622706b38e0e2d91e). The experiment uses MuJoCo 4.1.0, ONNX Runtime 1.32.0 and the stock G1 walking policy pinned by that checkout.

## Trial design

The 12 lane friction values are 1.00, 0.80, 0.70, 0.60, 0.55, 0.50, 0.45, 0.40, 0.35, 0.30, 0.25 and 0.20. Each route at each friction has five matched starts (62001 through 62005) in seven settings. A seed draws a lateral offset uniformly within ±4 cm and a yaw uniformly within ±0.04 rad. Both routes, all settings and every friction share those exact five draws. Each trial starts from reset. The controller steers at 50 Hz and MuJoCo integrates at 500 Hz.

| Profile | Applied setting |
| --- | --- |
| control | Earth gravity, −9.81 m/s² in Z, zero external gust |
| gust_left / gust_right | +15 / −15 N in world Y, uphill / downhill relative to the bank |
| gust_forward / gust_backward | +15 / −15 N in world X |
| gravity_low / gravity_high | 0.95 / 1.05 times Earth gravity, zero external gust |

Each gust acts on the pelvis for 125 physics steps from 2.00 to 2.25 s. All profiles replace the original random shove. The numeric force represents a gust through an external load. The model uses the lane’s sliding friction at foot contact. All 840 exported trials had that contact and matched its requested value.

## Viewer handoff

- [fork_ghosts.json](fork_ghosts.json) contains all 840 unique records in `runs` and all 168 route × friction × profile counts in `summary`. Index each run by `id` or by `(route, friction, profile, seed)`. A friction-and-seed-only index would overwrite profiles. Use `scene_revision` and `course_id` to load the matching three-ball scene.
- `path` holds world XYZ pelvis positions in metres. The matching `path_time_s` values start at zero, sample every 0.1 s and include the exact terminal control frame. Use those timestamps to animate. `outcome` is `finish`, `fell` or `timeout`. Cross marks belong at `fall_xyz` on falls. The per-run record includes the realized draw, gravity, force vector, applied duration, observed contact friction and last support.
- [fork_rates.csv](fork_rates.csv) contains finish, fall and timeout counts. Failure rate is (falls + timeouts) / all starts in that cell. Intervals are pointwise 95% Wilson score intervals for each group of five. Paired columns report the number of starts helped or hurt relative to the control at the same route and friction. The seven profiles reuse five starts, so a 35-run panel represents five starts in seven settings.
- [All paths](all_840_paths.png), [paired conditions at 0.50](factors_at_050.png), [downhill gust at 0.35](gust_at_035.png) and [real-time clip](gust_at_035.mp4) are 1920 × 1080. The clip linearly interpolates recorded positions between samples, freezes paths when each trial ends, and holds the last frame.

## Results

At lane friction 0.35, the detour reached the junction in 35/35 runs and the shortcut fell in 35/35. At friction 0.50 the shortcut reached in 2/5 control runs, 5/5 uphill-gust runs and 0/5 downhill-gust runs. Across the full design, 552 runs reached and 288 fell. Every trial produced a usable trajectory. Report these as observed simulation outcomes for the five matched starts.

## Reproduce

In a checkout of the three-ball course at fa2848627d8d7dde6bc4747622706b38e0e2d91e, install the dependencies in `robotics_course/humanoid/requirements.txt` and use `python -m robotics_course.humanoid.fetch_assets` for the pinned Unitree repositories. From the checkout containing this handoff, point the runner at that course and the downloaded assets.

```sh
export GHOST_COURSE_ROOT=/path/to/three-ball-course
export ALLOY_G1_ASSETS="$GHOST_COURSE_ROOT/.antioch/g1-assets"
python robotics_course/ghost_sweep/run.py --output /tmp/three-ball-study/fork_ghosts.json --workers 8
```

The runner writes each completed trial to a sibling JSONL checkpoint, then assembles the export in a deterministic order. Use a new output directory for a new experiment.
