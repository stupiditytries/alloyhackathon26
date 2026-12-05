# FPV racing, rescue and checkpoint tracks

Run these commands from the repository root with Python 3.12. The four rescue maps are native MuJoCo MJCF. Each map includes the same free-joint quadrotor, a forward-facing camera named `fpv`, solid floors, ceilings, walls and obstacles. The starting body position is (0, 0, 0.18) metres, facing +X. The reference flights add up to 0.10 m of seeded lateral spawn variation.

```sh
python3.12 -m venv /tmp/fpv-env
/tmp/fpv-env/bin/python -m pip install -r fpv/requirements.txt
/tmp/fpv-env/bin/python -m fpv.run fly stairwell --seed 7
/tmp/fpv-env/bin/python -m unittest fpv.test_dynamics fpv.test_track
/tmp/fpv-env/bin/python -m fpv.run train interior --seed 7 --policy /tmp/interior-policy.json
/tmp/fpv-env/bin/python -m fpv.run fly interior --seed 8 --policy /tmp/interior-policy.json
/tmp/fpv-env/bin/python -m fpv.run train first_footing --seed 7 --policy /tmp/gate-policy.json
```

For a camera image, add `--frame /tmp/fpv.ppm` to a flight. This writes a 320 × 240 RGB view at the first marker observation or scored gate and requires an offscreen OpenGL context. The flight, scoring and training commands otherwise run headless on CPU.

## Switchback Circuit

![Switchback Circuit plan with numbered gates, the flown line, a view of the elevated gate and an altitude profile](maps/switchback.png)

Fly a lap with `python -m fpv.run fly switchback --seed 7`. To explore the geometry in MuJoCo, run `python -m mujoco.viewer --mjcf=fpv/maps/switchback.xml`. The scene includes an `overhead` camera and the quadrotor’s `fpv` camera.

The original 34 × 18 m course takes its timing-gate and flag-turn conventions from the [MultiGP collegiate qualification track diagram](https://www.multigp.com/wp-content/uploads/2025/08/2026-CDRA-Track-Diagram.pdf). Cross the lime timing arch heading east, weave through gates 02–04, then round the orange flag and climb to gate 05 at 2.30 m. Gates 06 and 07 lead into the sweeping return to the timing arch. Fly each gate in the arrow direction.

The plan and profile trace the seed-7 reference flight. The drone flew 76.2 m between its two timing-gate crossings. The lap took 61.45 simulated seconds, from 3.90 s to 65.35 s in `gate_times_s`. The full run took 66.15 s including takeoff and the exit waypoint.

## Flight model

The simulated airframe uses RotorPy's AscTec Hummingbird parameters. Its mass is 0.50 kg, principal inertias are (0.00365, 0.00368, 0.00703) kg m², and each of the four 0.10 m radius rotors sits 0.17 m from the center of mass. The canopy, camera housing and landing gear are approximate visual geometry. The swept propeller disks participate in collisions. [RotorPy Hummingbird parameters](https://raw.githubusercontent.com/spencerfolk/rotorpy/main/rotorpy/vehicles/hummingbird_params.py)

Each motor has a 5 ms first-order speed response and a 1,500 rad/s limit. Hub thrust is proportional to squared rotor speed. Opposite spin directions produce opposing yaw moments. MuJoCo applies each thrust at its hub and integrates the free rigid body. The Python plant integrates squared speed over each physics interval, applies airspeed-dependent hub and frame drag, and stores all four motor speeds in MuJoCo userdata. At stationary hover each motor contributes 1.226 N at 469.2 rad/s (4,481 RPM). [RotorPy dynamics paper](https://arxiv.org/abs/2306.04485)

Open the standalone [vehicle scene](maps/hummingbird.xml) with `python -m mujoco.viewer --mjcf=fpv/maps/hummingbird.xml`. In the native viewer the motor sliders set hub thrust in newtons. For flight with motor lag and aerodynamics use `python -m fpv.run fly first_footing`. Results identify the model as `hummingbird_rotors_v1`. The reference controller assumes a level heading and known pose. The model covers low-speed, still-air flight. Battery sag, near-wall flow and ground effect are unmodeled. Course and analytical checks establish simulation behavior only; hardware validation would require flight measurements.

## Rescue maps

The following measurements use the default reference pilot and seed 7. Times are simulated seconds.

| Native map | Search task | Observation waypoints | Flight | Located |
| --- | --- | --- | ---: | ---: |
| [Damaged ground floor](maps/ground_floor.xml) | Pass under a fallen lintel and turn around a partition to inspect an office. | wp_05 | 9.65 s | 1/1 |
| [Collapsed stairwell](maps/stairwell.xml) | Inspect the lower floor, backtrack to the void and climb to the upper landing. | wp_04, wp_09 | 18.15 s | 2/2 |
| [Parking structure](maps/parking.xml) | Navigate around a van, piers and a broken ramp. Inspect the jacket at the far end. | wp_08 | 15.30 s | 0/0, one decoy observed |
| [Dense interior](maps/interior.xml) | Search a blind corridor and two rooms, backtracking from the first alcove around the wall. | wp_05, wp_09 (decoy), wp_13 | 25.75 s | 2/2, one decoy observed |

Each invisible `wp_*` site is a reachable reference waypoint. A turquoise `survivor_*` site represents a survivor marker and an amber `decoy_*` site represents clutter. The synthetic detector projects the center of each marker into the onboard camera, checks a 2.3 m range and raycasts against scene geometry for occlusion. It estimates world XYZ from pixel coordinates rounded to the nearest pixel and camera depth rounded to 5 cm, using the simulated camera pose. Discovery counts once. A survivor is located when the first estimate is within 20 cm. The JSON output includes the observed IDs, timestamps, XYZ estimates, localization errors and located survivors. A successful run completes the inspection route and locates every survivor. A collision or 120 s deadline ends the flight early.

## First Footing and training

The `first_footing` track builds its collision geometry from the shared course catalog at runtime. It adds one gate over each selected lane (walkway, climb, zigzag jump) and another over the following deck. The scorer requires six ordered forward plane crossings with the vehicle center inside the aperture margin. The seed-7 reference flight scored all six in 28.40 s.

The reference pilot uses simulator pose and authored waypoints to command four motor speeds. Training uses two rounds of six cross-entropy samples to fit the reference pilot's speed limit and position gain. Candidates share a spawn seed. The CLI writes the best policy, reloads it and evaluates on the next seed. The seed-8 evaluation located both interior markers in 23.00 s and crossed all six First Footing gates in 24.75 s in separate training runs.
