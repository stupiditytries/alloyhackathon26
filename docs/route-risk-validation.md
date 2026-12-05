# Route risk review and validation plan

**Pilot decision.** Display the measured First Footing outcomes and keep the preferred route and qualified margins unknown for this pilot. The review reproduced four qualification errors in checker revision 4362846. The regression cases below now exercise the corrected checker and standalone viewer.

## Reproduced findings

The nine checker and map tests present at the time of review passed on 4362846. The following local checks used the existing First Footing test fixture with a 90% target, a 120 s deadline and deliberately modified records. These are software reproductions. [Reviewed checker](https://github.com/stupiditytries/alloyhackathon26/blob/4362846/robotics_course/route_risk.py) · [Fixture](https://github.com/stupiditytries/alloyhackathon26/blob/4362846/robotics_course/test_route_risk.py)

| Priority | Input | Observed result | Required regression check |
| --- | --- | --- | --- |
| P1 | Give 30 successful rows distinct run and draw IDs but reuse environmental seed 7 and identical realized conditions. | The path is recommended with a 90.50% lower bound. | Recognize one realized draw within the route and treatment. Keep the route unqualified. Preserve legitimate pairing across treatments. |
| P1 | Set every row to the same unrelated scene revision while the loaded map declares a different scene hash. | The path is recommended. | Compare the supplied hash to the expected variant in a pinned sweep manifest. A friction sweep can legitimately have several scene hashes. Bind each to its authored geometry and exact material setting. |
| P1 | Report a fall with no actual lanes in all 30 rows and mark the final lane as passed in section telemetry. | The final lane receives 30 passes and an amber rating. | Credit only verified gate exits in order by terminal time. Record a gate entry or foot contact as an attempt until the exit is confirmed. Later sections stay unobserved. |
| P1 | Omit all conditions, or collect at 0.01 rad/s gyro bias and query at 2 rad/s. | The unspecified setting is eligible, and the bias change does not change the choice. | Require the axes applicable to the mission. Match fault magnitude, axis, onset and duration or a pinned profile defining them. Unknown and explicitly inapplicable are distinct. |
| P2 | Use the string `"false"` as the finish flag with outcome `finish`. Add 30 unresolved invalid draws alongside 30 valid finishes in a separate case. | The string is treated as true. The incomplete sweep is eligible. | Require a JSON boolean and consistent outcome. Keep valid counts visible, join retries to their draws, and expose missing predeclared draws before qualification. |

Different vehicles, policies and fault profiles can share a Git revision. Pin the vehicle, model, policy artifact, engine, course variant, operating profile, deadline and evaluation cohort before grouping runs. A repeated checkpoint search or a reset replay of a selected winner is valuable for debugging. Its provenance must survive import.

## Evidence available today

The published **eight First Footing G1 matched-friction runs** used gust draws 101 and 102 on both routes and at each friction setting. The walkway–climb–wind path finished **2/2 at 0.60 and 2/2 at 0.80**. The walkway–bank-jump–wind path recorded **0/2 finishes at each setting**. All four runs ended in falls. The bank trials recorded contact in the second lane and only the first junction checkpoint. These eight runs are an end-to-end import fixture. At a single setting, even two independent successes would give a one-sided 95% exact lower bound of just 22.36%. [Pilot data and event semantics](https://github.com/stupiditytries/alloyhackathon26/tree/422a8a9/robotics_course/map_pack/visualization)

The G1 coordinator confirmed that the original Kite Yard bank controller fell at each of 0.45, 0.55 and 0.72 m/s initial walkway speed. The revised controller cleared all three matched cases. Antioch replayed the same 0.72 m/s pair from the same source bundle and scene. The baseline fell after junction 1 at 46.32 s and the revised steering finished at 90.60 s. This confirms one of the three fixed cases. The trials supplied no independent draws or injected IMU faults. [Paired replay commands in PR #10](https://github.com/stupiditytries/alloyhackathon26/blob/955538c/robotics_course/humanoid/bank.md) Keep these in a separate controller regression cohort. The FPV runner records directed gate-crossing times, collisions, incomplete missions, timeouts and the spawn seed. Its current training smoke uses a single subsequent evaluation seed. Keep its results in the flight cohort. [FPV runner](https://github.com/stupiditytries/alloyhackathon26/blob/5940d4e/fpv/sim.py)

## Checker interface and validation

The route-risk CLI writes schema version 3. The loaded course supplies `scene_sha256` and `surface_friction`. Additional material variants must be pinned on that course in `scene_variants`, each with `friction_profile`, `friction_coefficient` and `course_revision`. Freeze `vehicle_id`, `vehicle_revision` and `controller_revision` on the sweep and record them on each run. A supplied course deployment pin takes precedence. The caller can pass the five-field decision `context` to `select_path(report, conditions, context=deployment)` to check against its intended course, scene, model and controller.

Each evaluation draw supplies an integer `environment_seed` within its sweep and wind profile. A producer can also supply `environment_realization` for a consistency check. The checker collapses duplicate draws per assigned path and exact treatment and joins recovery pairs on the underlying seed. Conflicting records raise an error. A search seed is unsuitable as an environmental seed. `events` accepts an ordered list, a measured event envelope, or a JSON filename relative to the sweep file on the CLI. Each section pass requires the actual assigned lane and its downstream checkpoint before or at the first terminal event. Missing trace or deployment metadata leaves the run descriptive.

Bias and dropout treatments specify an immutable `gyro_fault_profile_id` or explicit axis, onset and duration, with `gyro_bias_rad_s` for bias. Treat a change to any supplied parameter as a distinct condition. The viewer displays raw counts from older exports and restricts recommendations and margins to a matching version 3 deployment with a complete holdout roster.

On a normalized copy of the eight published G1 trial records, the CLI reproduced the four route counts above. At each friction setting on the bank path it credited the walkway with 2/2, the bank with 0/2 and the wind lane with zero observations. Every preferred path stayed unknown.

## Freeze a candidate for confirmation

Before collecting holdout outcomes, save a versioned manifest and record its digest in the sweep configuration. This example declares two draws to illustrate the format. Replace the example revisions with the actual pins. A 90% target requires at least 29 independent successes at one exact treatment to pass the one-sided 95% test.

```json
{
  "schema_version": 1,
  "sweep_id": "confirmation-001",
  "course_id": "first_footing",
  "planned_route_ids": ["s01_right_walkway", "s02_left_climb", "s03_left_wind"],
  "vehicle_id": "G1",
  "vehicle_revision": "model-revision",
  "controller_revision": "policy-revision",
  "source_revision": "runner-revision",
  "evidence_source": "simulation",
  "simulated_deadline_s": 120,
  "success_target": 0.9,
  "draw_generator_revision": "gust-generator-revision",
  "training_environment_seeds": [101],
  "search_environment_seeds": [102],
  "treatments": [{
    "conditions": {
      "friction_profile": "default_course_surface", "friction_coefficient": 0.8,
      "wind_profile_id": "gust", "lateral_offset_m": 0, "yaw_offset_deg": 0,
      "gyro_fault": "none", "imu_recovery_enabled": true
    },
    "course_revision": "scene-hash-at-0.8",
    "expected_environment_seeds": [201, 202]
  }]
}
```

The two exclusion lists cover all environmental draws used to train or select the candidate. Use an empty array when a phase used none. Keep the planner's own RNG seed in its separate field. Each treatment may reuse the same environmental seeds for paired comparisons.

Set the sweep's `holdout_manifest_sha256` to `robotics_course.route_risk.manifest_sha256(manifest)`, which hashes UTF-8 from Python's `json.dumps(manifest, sort_keys=True, separators=(',', ':'), allow_nan=False)`. Record `draw_generator_revision` and the existing sweep pins alongside it. Set `independent_holdout` to true for independently sampled confirmation runs. The digest ties the results to the declared plan. The versioned collection record establishes when the plan was frozen and the producer supplies the seed history and sampling provenance.

```sh
python3 -m robotics_course.route_risk course.run.json --trials sweep.json \
  --holdout-manifest holdout.json --target 0.9 --out risk.json
```

Each declared treatment appears even when it received zero attempts. Its `draw_roster` lists the expected seeds, seeds never received, observed seeds lacking a pinned terminal result, and unexpected seeds. It records which valid run counted for each duplicate and which confirmed run resolved each invalid attempt. An invalid attempt with no seed can be joined by its draw ID inside the same route and treatment. A verified failure accounts for one draw and contributes a failure. An unresolved attempt, missing draw or extra seed leaves that setting's bound and margins unknown. A completed treatment can qualify independently of another treatment. Bounds describe individual prespecified settings. The checker can validate the declared roster and detect conflicting observations, while sampling independence still requires producer evidence.

## Remaining validation work

1. **Trial producers.** Freeze and version the confirmation manifest before the first draw, persist its digest in the sweep, and export draw provenance and all attempts. The checker accepts the manifest above. The eight-run historical pilot has no prospective confirmation roster.
2. **G1 and FPV runner owners.** Supply one known pass and one known failure with gate events. On G1, normalize the published `finished` outcome to `finish`, map the producer's friction and wind keys, and establish section passes from the downstream gate. On FPV, retain collision and incomplete mission as valid failures. Export gate ID, crossing direction/time and terminal event. Record vehicle-envelope clearance, altitude and lateral error; expose thrust or battery reserve only where instrumented. Preserve the failure cause for both vehicles.
3. **Sweep and checker owners.** Use Atharv's empirical counts and fitted friction curve for screening. Freeze the shortlisted route and controller before testing fresh draws from the declared operating distribution. Use the exact one-sided lower completion bound for qualification. At a 90% target and 95% confidence, 29 successes in 29 prespecified independent trials qualify one frozen configuration. A larger prespecified trial count can accommodate failures. Testing many paths and selecting from their pointwise bounds needs fresh confirmation of the winner or simultaneous bounds. [Sweep methods](https://github.com/stupiditytries/alloyhackathon26/blob/3ad1d36/route_eval/README.md)
4. **Viewer and integration owners.** Run the eight real records through ingestion and the slider. Require the four observed counts above. Show the actual failed bank segment and leave the wind segment unobserved on those trials. Changing to an untested offset, fault profile, vehicle or scene must clear the recommendation. For the position slider, test signed offsets on each side of the nominal entry and record actual entry error and yaw. At each tested offset and fault profile, compare recovery enabled and disabled on matched draws. Report how often recovery helped and how often it hurt. Display the limiting signed physical clearance in metres at its gate when instrumented. Distinguish insufficient evidence from an observed physical failure.
5. **Release check.** Replay the five failure fixtures and the eight-run pilot through the normal exporter and viewer. Advance the selected route only after the frozen holdout meets its target, all expected draws are accounted for and the exact selected configuration can be reproduced. Show every authored path. For an eligible path, display the one-sided lower success bound minus the target in percentage points. Next to it show the raw counts, deadline, limiting section and evidence source. Leave untested slider settings unknown.
