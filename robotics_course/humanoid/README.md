# G1 Ninja Balance Course

The Unitree G1 walks a raised 54 cm-wide beam, shifts onto an offset platform,
climbs a 5.7-degree ramp, and brakes on the finish deck. Each gate requires
foot contact with the corresponding surface. The finish requires 12 consecutive
control frames below 0.15 m/s. Pit contact, non-foot platform contact, and
large base tilt fail the run.

The model has a free-floating base and 29 torque-limited actuators. Unitree's
published ONNX velocity policy supplies joint targets at 50 Hz and the model
receives PD torques at 500 Hz. OSS2 searches stage-level velocity and steering
parameters and saves the full integration state and the policy's observation
history when branching. The course uses obstacles the walking policy can
attempt, with no jumps or hand-supported obstacles.

From the repository root:

```sh
python3 robotics_course/humanoid/fetch_assets.py
uv run --no-project --with-requirements robotics_course/humanoid/requirements.txt python -m robotics_course.humanoid.run
uv run --no-project --with-requirements robotics_course/humanoid/requirements.txt python -m robotics_course.humanoid.run --verify robotics_course/artifacts/data/balance.json
uv run --no-project --with-requirements robotics_course/humanoid/requirements.txt python -m robotics_course.humanoid.render
```

Rendering defaults to OSMesa (`libosmesa6` on Ubuntu). Set `MUJOCO_GL=egl` on
a machine with a compatible EGL setup. The [video](../artifacts/videos/02_balance.mp4) uses
the vendor meshes and a tracking camera in MuJoCo.

- [Unitree MuJoCo model](https://github.com/unitreerobotics/unitree_mujoco/tree/1eb6642e3f3fdfb7fb13a9794fd6a2dd93ea0e7d/unitree_robots/g1)
- [Unitree G1 velocity policy and deployment parameters](https://github.com/unitreerobotics/unitree_rl_lab/tree/4960b84732b0c2ec593dccbfe963fda1bcd7b1e3/deploy/robots/g1_29dof/config/policy/velocity/v0)

## Videos and replay data

### Pretrained actors on the practice courses

The practice search accepts `--policy stock`, `--policy mjlab`, and
`--policy zealot-v28`. It downloads the selected external actor at a pinned
revision, checks the SHA-256, maps its named joints onto the simulated G1,
and uses the same actor and gains for the independent replay.
[MJLab checkpoint](https://huggingface.co/kramp/unitree-g1-29dof-velocity-mjlab/tree/5f79b5520040d193b3e8471188cc8e54ccd64942)
and [Zealot checkpoint](https://huggingface.co/haixuantao/unitree-g1-velocity-v28/tree/9571d2de4aba2f423f7d732397ce695fd6a0bb35/velocity_v28_iter44000).

```sh
uv run --no-project --with-requirements robotics_course/humanoid/requirements.txt \
  --with mujoco-warp==4.1.0 --with onnx python -m robotics_course.humanoid.practice.run \
  tilted --angle 5 --gap .03 --policy mjlab --bank-step --plant-turn \
  --mode fresh --population 8 --generations 1 --frames 650 --seed 21 \
  --device cpu --output /tmp/g1-mjlab-5deg.json
```

The stock and MJLab actors control 29 joints. Zealot controls the 12 leg
joints and holds the upper body. For reference-motion experiments, see the
[matched Unitree/ProtoMotions goal sampler](practice/policy_sampler.py) and
the [Holosoma jump-reference probe](OSS2_NOTES.md#holosoma-jump-reference-probe).

### Recordings

- [Smoothed run and long jump](../artifacts/videos/08_smooth_jump.mp4)
- [Fast balance course](../artifacts/videos/03_fast_balance.mp4)
- [Second ball from a fresh portfolio search](../artifacts/videos/14_portfolio_from_reset.mp4)
- [Replay and benchmark JSON](../artifacts/data)

The verified smoothed jump spans 0.874 m from the last launch-deck foot
contact to the first mat foot contact. The actual platform gap is 0.50 m.
The course uses a 7.5 cm launch lip and a raised mat. The hard-course trial
remains at 3 of 8 contact gates. The longer run-up gives 6.44 m from the
starting position to the first obstacle.

The [directive example bank](../artifacts/data/directive-portfolio.json)
indexes exact entry and exit hashes for 11 reset-verified segments. Rebuild
it with `python -m robotics_course.humanoid.portfolio` in the same dependency
environment as the runner. The entries document verified solutions under
their recorded conditions. A different snapshot, model, or contact phase
requires replay verification of the proposed splice.

### Adding sprung-ball sequences

Add each ball to [the hard-course atlas](hard/atlas.json) with a unique
`id`, center `x/y/z`, and `radius`. Put its stage in route order and set
`surface` to the ball ID, `gate_x` to the pelvis threshold, and `target_y`
to the intended approach line. Each ball stage inherits the shared
directive portfolio. Set `directives` on a stage to override that portfolio.
Nearby ball lenses are keyed by ball ID and can overlap.

To export the verified pelvis path, orientation, and contact events for
another viewer, add `--telemetry robotics_course/artifacts/data/second_ball_telemetry.json`
to the hard-course `--verify` command.

Add `--body-transforms` to export the model's body poses and actuator joint
angles for each verified frame. The `robot` metadata lists the pinned model
revision and the order of the body and joint arrays. In each frame,
`robot_body_poses` contains MuJoCo world-space XYZ in metres followed by a
WXYZ quaternion, and `robot_joint_rad` contains joint angles in radians.
The [reset-origin body replay](../artifacts/data/portfolio_reset_body_telemetry.json)
shares the scene and run identifiers of the pelvis-only replay.
