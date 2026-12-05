# G1 Ninja Gauntlet handoff

Updated 2026-12-05 at 04:19 UTC on branch `rory/humanoid-oss2`. All results below use the original eight-gate Gauntlet with run-up, moving poles, three compliant balls and the native MuJoCo 4.1.0 G1. Simulation runs at 500 Hz and policy controls at 50 Hz.

## Resume here

**The best verified gate count is 6/8.** Gate 7 requires foot contact on the warped-wall crest beyond x=8.33 m. Gate 8 requires settling on the finish. The most promising continuation is the [centered wall-entry tape](../artifacts/data/gauntlet_centered_wall_entry.json). Smooth perturbations beginning at frame 448 of the six-gate route carried the G1 to x=7.099 m, y=−0.043 m by frame 590. This tape was replayed from reset and matched through a midpoint snapshot. It ends approaching the first rise.

[Watch the six-gate G1 run](../artifacts/videos/31_rescue_d_seeded_seed23.mp4). In that earlier run both feet contacted the precision landing at frame 518 (10.36 s), but the pelvis was 21 cm beyond the platform edge and moving outward at 0.87 m/s. The repaired tape above reaches gate 6 at frame 522 and leaves a better approach to the wall. [Foot contacts and video provenance](../artifacts/data/rescue_e_d_video_provenance.json) · [Landing capture trials](../artifacts/data/gauntlet_landing_capture_assay.json)

**Next physics experiment:** replay the centered wall-entry tape and start expansions before the foot reaches the first 12 cm rise at x=7.17 m. Score swing-foot clearance, actual named-surface support, lateral capture margin and survival on the grade. Verify any improvement by replaying its full commands from reset. A standalone section test started on the precision platform found zero crest-gate crossings across 40 stock speed/ramp trials. The furthest pelvis reached x=7.926 m before the left knee hit the middle ramp. One trial touched the crest with a foot before the pelvis crossed the gate. [Synthetic-start wall diagnostic](../artifacts/data/gauntlet_wall_section_diagnostic.json)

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
