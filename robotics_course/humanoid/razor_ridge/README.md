# Razor Ridge right bank

A path search moved the G1 **5.72 m farther along the bank while a foot still touched the slope**. Both runs reached four of the six course gates and fell before touching the bank exit pad. The fifth gate is on the junction beyond that pad.

| Same reset, fifth fork | Furthest pelvis X during bank foot contact | Last bank foot contact | Fall | Gates |
| --- | ---: | ---: | ---: | ---: |
| Centerline with existing uphill steering | 55.800 m | Frame 7931 | Frame 7934 · 158.68 s | 4/6 |
| Searched lateral waypoints | 61.522 m | Frame 8099 | Frame 8102 · 162.04 s | 4/6 |

The rolled deck spans world X 54.30–61.50 m. The pelvis can extend past the edge while the supporting foot is still on the bank. The runner checked foot contacts on the entry, rolled deck and exit separately at 50 Hz. Both runs first touched the rolled deck at frame 7875. The observed limit is the transition onto the flat exit pad on this one deterministic reset.

## Path decision

Both paths use the same pretrained Unitree G1 ONNX velocity policy, PD controller, stock joint targets and uphill steering gains. The planner supplies lateral targets in meters. Every recorded command consists of forward velocity, lateral velocity and yaw rate. The two tapes match through command index 7872, including all four approach gates. The scene SHA-256 is `bc0983127f89ff13c20716c33406ca055ca3ef090600c659cc749ec2928d6989`.

The search branches the simulator and policy history at successive X positions on the slope. At each position it tries eight lateral targets and retains up to 40 prefixes using upright posture, lateral position and velocity, and roll rate. It continues the surviving paths to the physical gate or fall. Gate arrival ranks first and terminal pelvis X breaks ties. The table reports progress only while the rolled deck has foot contact. The selected path was verified again from reset. This fixture measures a single approach and provides no estimate of completion probability.

## Reproduce

From the repository root, use the map runner's Python 3.12 environment. Set `ALLOY_G1_ASSETS` to the directory containing the two pinned Unitree checkouts if they are already available. The fetch script checks their revisions.

```sh
runner=robotics_course/map_pack/runner
case_dir=robotics_course/humanoid/razor_ridge
maps_dir=$(mktemp -d)
python3 "$runner/robotics_course/humanoid/fetch_assets.py"
python3 course_maker/build_pack.py --map razor_ridge --out "$maps_dir"
export PYTHONPATH="$PWD/$runner:$PWD" MUJOCO_GL=disable
run_g1() {
  uv run --no-project --python 3.12 --with-requirements "$runner/requirements.txt" python "$@"
}
run_g1 "$case_dir/test_replay.py"
run_g1 "$case_dir/replay.py" "$maps_dir/razor_ridge.run.json" candidate --tape
run_g1 "$case_dir/search.py" "$maps_dir/razor_ridge.run.json"
```

Use `baseline` or `candidate` for replay. The default recomputes the feedback commands. The `--tape` option feeds the recorded commands into the pretrained walking policy from a fresh reset. A successful verification exits zero for either recorded fall. Verification checks exact commands, gate and fall frames, platform contact boundaries, and final state hashes. The reference runtime was macOS arm64, Python 3.12.14, NumPy 2.5.5, MuJoCo 4.1.0 and ONNX Runtime 1.32.0.

[Plan and asset hashes](plan.json) · [Measured gate and contact frames](measured.json) · [50 Hz command tapes](commands.npz)
