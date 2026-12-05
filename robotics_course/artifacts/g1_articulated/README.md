# Unitree G1 articulated course replays

Both videos show new local reset reproductions of the original Antioch runs. MuJoCo renders the Unitree 29-joint G1 meshes, the course geometry and Orchard Switch’s moving rollers from model state sampled at 50 Hz. The videos play at simulation speed, with a one-second hold at the finish.

| Course | Verified route | Gates | Simulated time | Artifacts |
| --- | --- | --- | ---: | --- |
| First Footing | Right walkway, left climb, left wind | 3/3 | 87.68 s | [Video](../videos/first_footing_g1.mp4) · [Full state](first_footing.npz) · [Verification](first_footing.json) |
| Orchard Switch | Left walkway, right rollers, right wind, right precision | 4/4 | 102.98 s | [Video](../videos/orchard_switch_g1.mp4) · [Full state](orchard_switch.npz) · [Verification](orchard_switch.json) |

The runner matched the published finish times and gate order. All four Orchard Switch gates registered foot contact, and the three pad contact windows measured during the recorded precision tape matched frames 4475–4591, 4589–4687 and 4686–4704. Full-route sampling also records continued contact with the last pad during the walk to the finish. The largest position component differences from the published 10 Hz pelvis traces were 0.016 mm for First Footing and 0.064 mm for Orchard Switch. The JSON verification files include contact windows, ordered gate frames and source hashes. [First Footing historical trace](https://github.com/stupiditytries/alloyhackathon26/tree/422a8a979c387a9f7108368415c4ac4b8fe1e7f0/robotics_course/map_pack/visualization/runs/587ebc849ab740e0927cc71fda9225d6) · [Orchard Switch historical trace](https://github.com/stupiditytries/alloyhackathon26/tree/422a8a979c387a9f7108368415c4ac4b8fe1e7f0/robotics_course/map_pack/visualization/runs/e32cc676c858402f86b5369f2e97c9ff)

## Recorded arrays

Each NPZ contains reset state in row 0 and post-step state in the subsequent rows.

- `qpos` and `qvel` contain every model degree of freedom. The paired JSON lists the MuJoCo joint addresses. Each free joint stores world translation and a wxyz quaternion in `qpos`. Orchard Switch includes both rollers’ free joints. The authored wind is defined by the course’s `wind_zones` and was evaluated by the runner during every physics step.
- `time_s` is the 50 Hz controller clock. `mujoco_time_s` is the integrator’s clock.
- `foot_platform_contacts` is a boolean array whose columns match `platform_ids`. It records contact at each control frame.
- `controls[n, :control_lengths[n]]` takes the simulation from state `n` to state `n+1`. The first three command values specify desired body-frame forward velocity, lateral velocity and yaw rate. Remaining entries, where present, are joint overlays in the simulator format. Orchard Switch sets the joint overlay limit to `0.62` radians.

First Footing generated commands from feedback with route `RLL`, speed `0.55` m/s and wind gain `0.85`. Orchard Switch generated its approach and finish commands from feedback and used the [saved precision sequence](replay_inputs/orchard_switch.json) across the last gaps. The original published runs provide a 10 Hz pelvis trace. The NPZ files provide the complete command tapes and native MuJoCo poses produced by these reproductions.

## Reproduce or render

Use Python 3.12, FFmpeg, and a working MuJoCo OpenGL backend for rendering. The physics runner is pinned at [2d54f90](https://github.com/stupiditytries/alloyhackathon26/tree/2d54f90b607c062396c26087f27e0512a87cec99/robotics_course/map_pack/runner), MuJoCo at 4.1.0 and the courses at [e1b559e](https://github.com/stupiditytries/alloyhackathon26/tree/e1b559efc5cc160825674bca7f24476887f62b32). The bundled USDA files are byte-for-byte the authored revisions. The fetcher pins [Unitree’s G1 model and meshes](https://github.com/unitreerobotics/unitree_mujoco/tree/1eb6642e3f3fdfb7fb13a9794fd6a2dd93ea0e7d) and [its ONNX velocity policy](https://github.com/unitreerobotics/unitree_rl_lab/tree/4960b84732b0c2ec593dccbfe963fda1bcd7b1e3).

Run from the repository root with the pinned runner source and historical traces available in the Git object store. The `export` path variables below allow the capture scripts to import the pinned runner while reading the scene files relative to this bundle.

```sh
git fetch origin zak/g1-map-runner zak/oss2-map-traces
replay_source="$(mktemp -d)"
git archive 2d54f90 course_maker robotics_course/map_pack/runner | tar -xf - -C "$replay_source"
runner="$replay_source/robotics_course/map_pack/runner"
export PYTHONPATH="$runner:$replay_source"
export ALLOY_G1_ASSETS="$replay_source/unitree-assets"
python3 "$runner/robotics_course/humanoid/fetch_assets.py"

cd robotics_course/artifacts/g1_articulated
historical=422a8a9:robotics_course/map_pack/visualization/runs
git show "$historical/587ebc849ab740e0927cc71fda9225d6/trajectory.json" > "$replay_source/first_footing-historical.json"
git show "$historical/e32cc676c858402f86b5369f2e97c9ff/trajectory.json" > "$replay_source/orchard_switch-historical.json"

for course in first_footing orchard_switch; do
  MUJOCO_GL=disable uv run --no-project --python 3.12 --with-requirements "$runner/requirements.txt" \
    python capture_replay.py "$course" "$replay_source/$course-historical.json" "$replay_source/capture"
  MUJOCO_GL=glfw uv run --no-project --python 3.12 --with-requirements "$runner/requirements.txt" --with pillow \
    python render_replay.py "$course" "$replay_source/capture" "$replay_source/${course}_g1.mp4"
done
```
