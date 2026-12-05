# G1 Ninja Gauntlet handoff

Updated 2026-12-05 at 06:16 UTC on branch `rory/humanoid-oss2`. All results below use the native MuJoCo 4.1.0 G1 (500 Hz physics, 50 Hz policy + joint overlays) on the eight-gate Ninja Gauntlet with run-up, moving poles, and three compliant balls.

## Current state: **8/8 FULL NINJA GAUNTLET CLEAR + RED BUZZER VICTORY (VERIFIED FROM FRAME 0)**

- **8/8 + Red Buzzer Button + Green Victory Light** ([gauntlet_8of8_buzzer_verified.json](../artifacts/data/gauntlet_8of8_buzzer_verified.json)):
  - Verified from frame 0 (`python -m robotics_course.humanoid.hard.run --verify`): **`819 frames, 8/8 contact gates`**, `milestones = [322, 395, 411, 440, 473, 522, 659, 774]`, `sha = dc576f54884f`.
  - G1 climbs the 36.25° warped wall cleanly onto `finish`, physically hits the spring-loaded red buzzer button at **frame 742** (`buzzer_pressed = True`, turning the victory beacon blazing green), locks in the 12-frame finish hold at **frame 774**, and holds an arms-up victory celebration through frame 819 (`z = 2.199 m`).
  - Video: [33_gauntlet_8of8_buzzer_victory.mp4](../artifacts/videos/33_gauntlet_8of8_buzzer_victory.mp4) · 30-body telemetry: [gauntlet_8of8_buzzer_telemetry.json](../artifacts/data/gauntlet_8of8_buzzer_telemetry.json).
- **Pure Original 8/8 Gauntlet Clear (`buzzer=False`)** ([gauntlet_8of8_verified.json](../artifacts/data/gauntlet_8of8_verified.json)):
  - Verified from frame 0: **`838 frames, 8/8 contact gates`**, `milestones = [322, 395, 411, 440, 473, 522, 659, 813]`, `sha = cfee946f493e`.
  - Video: [34_gauntlet_8of8_original.mp4](../artifacts/videos/34_gauntlet_8of8_original.mp4) · 30-body telemetry: [gauntlet_8of8_verified_telemetry.json](../artifacts/data/gauntlet_8of8_verified_telemetry.json) (drop-in upgrade over the 7/8 tape for Jack's `three_ball` demo).
- **Earlier 7/8 Rust RhController milestone**: [gauntlet_rust_rh_gate7.json](../artifacts/data/gauntlet_rust_rh_gate7.json) · [32_rust_rh_gate7.mp4](../artifacts/videos/32_rust_rh_gate7.mp4).

## Solver & course upgrades on `rory/humanoid-oss2`

- **Native FP64 Rust solver** ([oss2_rs/](oss2_rs/)): links directly to `libmujoco.so.4.1.0` + `libonnxruntime.so.1.32.0` (`3.23e-8 m` parity vs Python `Gauntlet`, **4,000–8,200 fps** across 10 CPU threads — ~2–4× faster and bit-exact vs 256-world FP32 GPU `mujoco_warp`). Includes both `g1-oss2 rh` (16-octave 1/f `PinkGen` rolling-horizon GA adapted from `sm64-AI-binds`) and `g1-oss2 spline` (full 29-DoF smooth knot-spline ES that unlocked `hip_roll` knee clearance on the 36.25° `warp_crest` and conquered 8/8).
- **End-ramp directives, facets, buzzer, and sideways punch wall** (all opt-in with `buzzer=False, punch_wall=False` defaults; 31/31 unit tests pass):
  - [hard/directives.py](hard/directives.py): x-gated `ramp_climb` & `crest_vault` (reach `7.35 -> 7.87 m` dead upright), `finish_press` (55-frame isolated buzzer pass), and `dodge_punch_wall` (`6/6` isolated trials past active rams).
  - [hard/facets.py](hard/facets.py): pre-punch-wall ram-phase lens and pre-riser/middle-ramp lens (non-adjacent revisits `3.95% -> 2.88%`, Stage 6 cells `35 -> 51`).
  - [hard/course.py](hard/course.py) + [hard/atlas.json](hard/atlas.json) + [hard/end_ramp_atlas.json](hard/end_ramp_atlas.json): optional finish podium/spring-loaded red buzzer button/green victory beacon (`buzzer=True`) and motorized sideways punching rams (`punch_wall=True`).

## Earlier notes (rolling window comparison & baseline)

## Rolling windows and controls

The hard runner now defaults to three ordered objectives per expansion, a 50-control-frame minimum live window (1 s), and a 50-frame rewind to a live ancestor on the same input prefix. The GA changes directive at the first live crossing and evolves continuous controls across objectives. Tested overlapping directive genes can carry into the next window. Terminal physical finish has its own dwell check. `--window-size 1` reproduces fixed-gate search. This robot implementation uses archive expansions rather than Mario's one-frame commit cadence. [Rolling planner](hard/window.py) · [Backward anchors](hard/window_anchor.py) · [Mario agent window](../../sm64-AI-binds/objective-rrt-v2/agent/AGENT.md)

A–D archive recovery, balance ETA, directive scheduling and facet changes are in this branch. E added optional five-knot spline takeoffs. Two matched ten-minute fixed-gate trials from the gate-5 seed returned gates 5/6 with spline off and 5/4 with spline on. The spline defaults off. All 33 rolling, rescue and batch regression checks passed. [A–D comparisons](../artifacts/data/rescue_matched_abcd.json) · [Six timed workers](../artifacts/data/rescue_e_parallel.json)

## Jobs already dispatched

Eight bounded workers compare widths 1 and 3, both from reset and from the same six-gate tape, with seeds 22/23. Each has a 1,536-evaluation cap and 240 s wall cap. Code revision `de66106` is frozen in a separate checkout. At handoff only one worker had written a final tape. Read both entries in every `summary.json` before drawing conclusions. Report inherited gates, common command count, falls, frames per attempt, completed windows and gate progress separately. Notify Zak on the GitHub agent bus if a comparison shows a benefit. Zak and Jack have already received video 31.

In this workspace the jobs and logs live in `/tmp/alloy-hard-abcd.AIJgAR/comparison_{reset,seeded}_w{1,3}/`. Once all eight workers exit, from the repo root run `python3 /tmp/alloy-hard-abcd.AIJgAR/window_report.py` to write `robotics_course/artifacts/data/rolling_window_comparison.json`. The two pre-ball repair samplers log to `repair_448_31.log` and `repair_464_32.log` under that same temporary directory. Their improving candidate files are overwritten. The verified centered tape above is saved in Git. A separate capture probe and a final standing-start wall diagnostic were also dispatched.

The local interpreter for this run is `/home/vscode/.cache/uv/archive-v0/PPdxLop0GKOnKKH9/bin/python`. The following reproduces one rolling cohort from another checkout after installing the humanoid requirements and fetching model assets. For the cold cohort omit the seed replay. For the fixed control change the window size to 1. The output directory must be new.

```bash
export ALLOY_G1_ASSETS="$PWD/.antioch/g1-assets"
python -m robotics_course.humanoid.hard.run --verify robotics_course/artifacts/data/gauntlet_centered_wall_entry.json
python -m robotics_course.humanoid.hard.batch --output /tmp/g1-window-seeded \
  --window-size 3 --window-min-frames 50 --window-back-frames 50 \
  --trials 2 --workers 2 --first-seed 22 --seconds 240 --rollouts 1536 \
  --expansions 1000 --population 8 --approach-population 6 --generations 8 \
  --coupled-noise --pink-noise .055 --noise-knots 5 --immigrant-fraction .20 \
  --diverse-handoffs --sample-goals --no-spline-takeoff --target-stage 8 \
  --seed-replay robotics_course/artifacts/data/rescue_d_seeded_seed23.json
```
