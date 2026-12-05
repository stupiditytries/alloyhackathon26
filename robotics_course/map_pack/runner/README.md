# G1 map replays

This runner loads the obstacle geometry, collision coefficients, wind profiles, and checkpoints from the course maker's `.run.json` exports. It runs the pinned Unitree G1 velocity policy in MuJoCo and checks physical foot contact at each checkpoint.

Work from the repository root. Fetch the pinned controller assets and export the courses with these commands:

```sh
runner=robotics_course/map_pack/runner
python3 "$runner/robotics_course/humanoid/fetch_assets.py"
python3 course_maker/build_pack.py --out /tmp/pathproof-g1-maps
```

Run an exact reset replay using Python 3.12 and the pinned dependencies:

```sh
PYTHONPATH="$runner:$PWD" MUJOCO_GL=disable uv run --no-project --python 3.12 \
  --with-requirements "$runner/requirements.txt" python "$runner/transfer_replay.py" \
  /tmp/pathproof-g1-maps/kite_yard.run.json "$runner/replays/kite_yard.json"
```

The replay returns an error if the exported course hash differs. It checks foot contact on the selected approach and departure lanes, the ordered platform contacts in the precision lane, and the finish gate. Elapsed time is simulated time at 50 Hz. The replay plans are tied to map revision `e1b559e`. To use another map revision, export it separately and use a replay recorded for that revision.

For a new search, replace the replay command with `python "$runner/stage_search.py" MAP.run.json --width 2 --write PLAN.json`. This searches velocity and steering settings from retained states at course checkpoints. The precision plans contain command sequences found in separate gap-transfer experiments.

External controllers can import `MapTrial` from `map_trial` and `Controls`, `course_state`, and `traverse` from `stage_search` with the same Python path. This is the interface used by the separate bank steering trial. Set `ALLOY_G1_ASSETS` to reuse an existing checkout of the pinned Unitree files. The MuJoCo G1 adapter derives from Rory's `97faf88` runner revision, and the Unitree policy is pinned to `4960b84` in the fetch script.
