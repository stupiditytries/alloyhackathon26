# First Footing flight telemetry

Run these commands from the repository root with Python 3.12 and the versions in `fpv/requirements.txt`. Two measured bundles are in `fpv/fixtures/first_footing/`. Each is self-contained and can be passed to the route-risk checker.

```sh
for flight in fpv/fixtures/first_footing/finish fpv/fixtures/first_footing/collision
do
    python -m fpv.flight_bundle replay "$flight"
    python -m robotics_course.route_risk "$flight/course.run.json" \
        --trials "$flight/trials.json" --out "/tmp/first-footing-${flight##*/}-risk.json"
done
```

To record fresh flights into new directories, use the default reference policy or supply its speed and position gain.

```sh
python -m fpv.flight_bundle record /tmp/first-footing-reference --seed 7
python -m fpv.flight_bundle record /tmp/first-footing-fast --seed 7 --speed-m-s 7 --position-gain 4
```

| Measured case | Seed | Speed limit (m/s) | Position gain | Scored gates | Terminal time | Verified lane exits |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Reference finish | 7 | 1.55 | 1.9 | 6 of 6 | 28.40 s | Walkway, climb, zigzag jump |
| Alternate-policy collision | 7 | 7.00 | 4.0 | 3 of 6 | 7.38 s | Walkway |

Both flights used the same lateral spawn draw and the same MJCF. The collision occurred after the climb lane gate and before its downstream deck gate. The checker counts one walkway pass, one failed climb attempt and zero zigzag observations for that controller.

## Reading the files

- `first_footing.xml` contains the complete MJCF passed to MuJoCo, including the gates, airframe and actuators. Its bytewise SHA-256 is the course revision.
- `course.run.json` carries the authored route graph, platform geometry and flight gate mapping. The gates follow the walkway, climb and zigzag jump branches in that order. Each lane has a midpoint gate followed by an exit gate on the downstream deck.
- `trials.json` contains one measured run with inline events. Crossing a midpoint gate adds the lane to `actual_route_ids`. Crossing its deck gate supplies the checker’s `gate_exit` with the downstream node ID. Each event names the physical site in `flight_gate_id`. The final event records the simulator’s terminal outcome and time.
- `trajectory.npz` stores reset, each control tick at 20 Hz and the terminal sample, including a shortened collision tick. Arrays are `time_s`, `qpos` (XYZ metres and WXYZ quaternion), `qvel` (linear m/s and angular rad/s), and `motor_speed_rad_s` (four rotors). Gate events carry the native score time and the interpolated crossing time, lateral error and altitude error of the vehicle center.

Replay runs the archived scene from the recorded spawn seed with the stored policy. Use the recording source revision when the controller or vehicle code has since changed. Replay checks the recorded gates, outcome, scene, engine, vehicle and controller, then compares each state channel within an absolute tolerance of 1e-8. The manifest records the MuJoCo and NumPy versions. The vehicle revision hashes the airframe, propulsion XML and dynamics code. The controller revision hashes the pilot implementation and its two parameters. The source revision identifies the recording checkout, or hashes the flight inputs when those files have local changes.

Each policy has its own sweep. The spawn displacement is recorded as a realized draw. Friction, wind, assigned pose offsets, gyro faults and recovery treatments stay null. Physical envelope clearance, thrust headroom and battery reserve have no reported measurements. These two fixed-seed controller regressions supply descriptive counts. Qualification and margins require independent trials.
