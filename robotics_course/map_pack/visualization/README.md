# OSS2 map-pack runs

Load `index.json` to discover the per-run version 2 manifests. Each manifest links its scene metadata, trajectory, and events relative to its own directory. The scene file uses the course maker’s existing `.run.json` schema and is keyed by the exact exported scene SHA-256. Use the scene hash with the course ID when choosing geometry.

The trajectories record the G1 pelvis at 10 Hz in world metres, Z up and +X toward the finish. Quaternion order is WXYZ. A missing gate count means the run captured a verified gate list and did not record when the individual gate fired. The event time is exact for the finish and for the terminal outcome. Intermediate events with a sampled time use the first 10 Hz frame after confirmation. Moving obstacle poses and joint angles are unavailable in these traces. The scene metadata includes their authored starting state.

`planned_route_ids` gives the ordered lanes chosen by the runner. A null `actual_route_ids` means that per-lane contact was not recorded. An empty list indicates that the robot made no recorded lane contact. Read `last_contact_gate` for the official gate progress.

The baseline cohort covers all 20 maps. The checkpoint search cohort includes a fresh reset replay and the attempted branches in `search.json`. `search_exhausted` indicates that the search did not find a finishing route within its budget. The Orchard Switch precision replay adds contact windows and the actual launch and landing search data for both gaps.

The matched friction cohort is a separate First Footing pilot. Matched `draw_id` values identify the same gust phase across routes and coefficients. The raw coefficient and observed effective default contact values are recorded separately. The pilot has two draws per route and setting. It does not establish a reliability threshold.

An empty frame list in a checkpoint-search run means the search had no contact-confirmed prefix to replay. Read that run’s search log for the attempted motions. The aggregate counts are available in `summary.json`.

The precision-transfer cohort includes fresh reset replays for Kite Yard, Sleet Switchbacks, Terrace Break, and Cloudbreak. The original Needle and Sail tape fell after the wind lane on Antioch. The native precision cohort preserves the successful replacement found and reverified in the cloud simulator, including optional full MuJoCo qpos samples ordered by the pinned G1 model. The bank comparison uses one Kite Yard lane plan with and without the separate bank controller.

## First Footing risk report

From the repository root, generate the report from the eight measured pilot runs:

```sh
python3 -m robotics_course.map_pack.visualization.pilot_risk --out /tmp/first-footing-risk.json
```

Open `robotics_course/viewer/route-risk.html` and load the JSON file. The report shows the observed climb and bank results at each friction setting. The paired pilot has two gust draws per setting, so its qualified margins stay unknown.
