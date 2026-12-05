# Forked two-ball Ninja Gauntlet (`two_ball_ninja_gauntlet`)

Course file: [`two_ball.json`](two_ball.json). Select it with `GAUNTLET_ATLAS=robotics_course/humanoid/hard/variants/two_ball.json`.

It is Rory's hard Gauntlet ([`../atlas.json`](../atlas.json)) with two changes:

1. **Two balls instead of three.** `red_ball_three` is removed; the landing, warped wall and finish move back 0.78 m
   (one ball pitch), so the landing keeps its 0.20 m gap from the last ball.
2. **A route fork before the run-up.** From `fork.start` (x = -12.0) the robot takes one of two lanes to
   `fork.junction` (x = -4.8, where the Gauntlet run-up starts) and stops there:
   - `fast`: `fast_lane`, straight, 0.7 m wide, banked 5 degrees toward the pit.
   - `safe`: `safe_00`..`safe_47`, a flat 0.9 m curved detour of 48 overlapping pieces (cubic Bezier in `fork.safe_curve`).

   Only `fork.test_lanes` take the test friction (they get contact priority over the feet, so their friction is
   the one MuJoCo uses). Fork lanes are added after every original geom, so the original Gauntlet replays unchanged.

## Runs

| File | What |
|------|------|
| `artifacts/data/two_ball_fork_screen.jsonl` | Fork screen: both routes x friction 1.0/.6/.45/.35/.25 x seeds 1-3, matched draws, with command tapes |
| `artifacts/data/two_ball_gauntlet.json` | Gauntlet from its reset: Rory's verified tape to ball two (frames 1-440), then a new search. 505 frames, 5/7 gates (landing reached; warped wall not yet) |
| `artifacts/data/two_ball_ghosts.json` | Ghost map: 732 runs. Fork: both routes x 12 lane frictions (1.0-0.2) x 20 matched seeds (101-120). Balls: the Gauntlet tape x 12 ball frictions (1.2-0.25) x 21 seeds (0 = no shove). Per run: outcome, fall point, last surface stood on, pelvis path every 0.1 s |
| `artifacts/data/two_ball_telemetry/spliced_*.json` | Fork replay + Gauntlet replay in one frame list, `splice` marks the join |
| `artifacts/data/two_ball_telemetry/` | Frame-by-frame replays for viewers (pelvis, body poses, joints): `fork_fast_mu0.60_seed1` (finish), `fork_fast_mu0.35_seed1` (falls), `fork_safe_mu0.35_seed1` (finish), `gauntlet_two_ball` |

Fork screen (successes/3, matched draws; a screen, not a published limit):

| lane friction | fast | safe |
|---|---|---|
| 1.00 | 3/3, 9.4 s | 3/3, 14.8 s |
| 0.60 | 3/3 | 3/3 |
| 0.45 | 2/3 | 3/3 |
| 0.35 | 0/3 | 3/3 |
| 0.25 | 0/3 | 3/3, 15.1 s |

**Splice:** Rory's Gauntlet tape is open-loop and does not survive starting from the robot's stopped state at the
junction (it falls before ball two), so a full start-to-landing run is the fork run plus the Gauntlet run from its
own reset, joined where the robot stands still at the junction. Poles and balls stay at their reset state during
the fork and start their cycle at the junction. Label the join in any video.

```sh
export GAUNTLET_ATLAS=robotics_course/humanoid/hard/variants/two_ball.json
python -m robotics_course.humanoid.hard.fork --friction 1.0 .6 .45 .35 .25 --seeds 1 2 3 --output /tmp/fork.jsonl
python -m robotics_course.humanoid.hard.fork --telemetry --routes fast --friction .6 --seeds 1 --output /tmp/telemetry
python -m robotics_course.humanoid.hard.run --verify robotics_course/artifacts/data/two_ball_gauntlet.json
```

## Ghost-map results (20 matched seeds per cell, sideways shove 15-40 N)

| lane friction | fast | safe |
|---|---|---|
| 1.0-0.55 | 9/20 | 20/20 |
| 0.50 | 8/20 | 20/20 |
| 0.45 | 8/20 | 18/20 |
| 0.40 | 2/20 | 18/20 |
| 0.35-0.30 | 1/20 | 17/20 |
| 0.25 | 0/20 | 15/20 |
| 0.20 | 0/20 | 2/20 |

With shoves the fast lane is about a coin flip even when dry; the 3-seed screen above was lucky. The trained
Gauntlet tape lands 5/21 at its own ball friction (1.0) with 4-14 N shoves and falls earlier as grip drops: on ball
two around 0.6-0.9, on ball one at 0.35-0.5, before the balls (sweeper beam) at 0.25-0.3.
