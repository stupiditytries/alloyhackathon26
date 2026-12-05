# G1 bank steering on Kite Yard

The Unitree G1 crosses the continuous six-degree bank by steering uphill. The controller combines the signed deck roll, the pelvis offset from the lane center and its lateral velocity. It starts turning 25 cm before the bank and hands control back 10 cm after the exit. A stage opts in with `"bank_steering": true`.

## Replay

The saved route takes the left walkway, the right bank and the left wind lane. Each stage requires measured foot contact with the selected lane and its destination gate. The bundled plan pins the exported scene hash.

To reproduce the 0.72 m/s approach in the team’s Antioch project, rerun either pinned scenario.

```sh
# Bank steering
antioch scenario rerun 5a3758bcfde54cf9ad3d1788e24c0483
# Original steering
antioch scenario rerun 982a5446191d483a926d2aa60d2ecf5c
```

The [map runner at 2d54f90](https://github.com/stupiditytries/alloyhackathon26/tree/2d54f90b607c062396c26087f27e0512a87cec99/robotics_course/map_pack/runner) supplies the MuJoCo adapter and pinned dependencies. The following commands run from the bank controller checkout. Set `ALLOY_G1_ASSETS` to reuse an existing pinned Unitree checkout.

```sh
git fetch origin zak/g1-map-runner
run_dir=$(mktemp -d)
git archive 2d54f90b607c062396c26087f27e0512a87cec99 robotics_course/map_pack/runner | tar -x -C "$run_dir"
runner="$run_dir/robotics_course/map_pack/runner"
python3 "$runner/robotics_course/humanoid/fetch_assets.py"
python3 course_maker/build_pack.py --map kite_yard --out "$run_dir/maps"
PYTHONPATH="$runner:$PWD" MUJOCO_GL=disable uv run --no-project --python 3.12 \
  --with-requirements "$runner/requirements.txt" python robotics_course/humanoid/bank_replay.py \
  "$run_dir/maps/kite_yard.run.json" robotics_course/humanoid/bank_kite_yard.json
```

Add `--baseline` to use the original steering on the same route. The command writes the result to stdout, or to a file with `--output FILE`, and exits with status 1 on a failed run.

## Local reset comparisons

Only the first stage’s commanded walkway speed changes between rows. Within each row, the bank controller is the only difference. Times are simulated seconds from a fresh reset.

| Walkway speed | Original steering | Bank steering |
| --- | --- | --- |
| 0.45 m/s | Fell at 60.68 s | Finished at 100.80 s |
| 0.55 m/s | Fell at 55.94 s | Finished at 95.66 s |
| 0.72 m/s | Fell at 46.32 s | Finished at 90.60 s |

These are three fixed approach states. Transfer attempts on the 10-degree Terrace Break bank and the 18-degree Razor Ridge bank still fell during entry.
