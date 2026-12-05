# Ninja Warrior course maker

Edit `split_beam.json` or copy it to make another course. The starter course has a narrow beam, a wide walkway and an offset crossing. OSS2 can search the geometry for its own routes.

Open `ninja-warrior.usda` directly in Isaac Sim and select the **Overview** camera. The standalone map includes gravity, colliders and the markers under `/World/CourseMarkers`.

From the repo root with Python 3.9 or later:

```sh
python3 course_maker/build_course.py course_maker/split_beam.json --out /tmp/ninja-course/nominal.usda
python3 course_maker/build_course.py course_maker/split_beam.json --out /tmp/ninja-course/slippery.usda --friction 0.4
```

Each export writes collidable geometry and a `.run.json` file with the spawn, ordered checkpoint volumes, finish volume and fall cutoff. Positions and box sizes use metres with Z up. The spawn is at foot level and a heading of zero points along +X. Checkpoint and finish sizes are full extents. Use the robot state to evaluate checkpoints in order and terminate a run if the robot's root drops below the fall cutoff.

Reference the USDA into a metre-scale, Z-up Isaac Sim scene at the origin. On Antioch, make the file available in the remote run and reference it there. The host scene supplies the physics scene and robot. Set the robot's start height using its controller's usual foot-to-root offset.

For matched friction trials, use the same course, controller and starts. The override changes the static and dynamic coefficients on the course material. The robot's contact material also affects traction. The run metadata includes the scene hash so trial logs can identify the exact export.

## 20-map pack

Run these commands from the repo root. The first exports all maps and an index.
The second exports just one scene and its matching run metadata.

```sh
python3 course_maker/build_pack.py --out /tmp/ninja-maps
python3 course_maker/build_pack.py --map summit_gauntlet --out /tmp/ninja-maps
python3 -m unittest course_maker.test_map_pack
```

[map_pack.json](map_pack.json) holds the authored layouts. Each stage lists the
span in metres, the centreline shift to the next deck, the obstacle on the
right, and the obstacle on the left. Left is +Y facing forward. Every shared deck
before the finish leads into two separate lanes. You can change sides at each
junction. A narrow landing inside a jump belongs to that lane.

| Difficulty | Maps |
| --- | --- |
| Beginner | First Footing, Frost Fork, Pinball Promenade, Kite Yard, Orchard Switch |
| Intermediate | Sleet Switchbacks, Bowling Alley, Terrace Break, Needle and Sail, Thaw Line |
| Advanced | Cloudbreak, River of Glass, Ridge Relay, Cannon Run, Fault Steps |
| Expert | Black Ice Col, Storm Chute, Marble Maw, Razor Ridge, Summit Gauntlet |

The eleven lane types include flat walkways, balance beams, ice, continuous
side banks, 45° bank jumps, 45° zigzag jumps, climbs, precision jumps, long
jumps, crosswind, and rolling balls. Take the right lane at the second fork in
**First Footing**. Every map has one bank-jump lane with three separate
pads that tilt 45° in alternating directions. The four edge-to-edge gaps
range from 0.32 m in beginner maps to 0.65 m in expert maps. The pads have
1.2 surface friction and flat launch and landing decks at either end. The
long jumps range from 0.86 m to 1.82 m edge to edge. Precision jumps
include two gaps around a 0.56–1.12 m wide landing. Angled lanes use rotated
colliders, and ice has its own contact material. Rolling balls are dynamic
colliders with deterministic starting poses and velocities. Reload or reset
the scene between trials to restore their initial state. The tiers describe
the authored geometry and hazards. Calibrate them against the selected robot
and controller before treating them as measured difficulty.

The zigzag lane has four alternating left/right pads banked at 45°. The
collider footprints are separated in both X and Y between successive pads.
The forward gaps are 0.30–0.52 m by tier, and the lateral gaps between the
tilted pads are 0.51–0.93 m. Skipping a pad takes a forward jump longer
than the longest designed leap in the pack. Each fork also has a ground route.

| Map | Zigzag lane |
| --- | --- |
| First Footing | Third fork, right |
| Needle and Sail | First fork, left |
| Cannon Run | Fifth fork, right |
| Summit Gauntlet | Fourth fork, left |

### Isaac Sim and Antioch

Reference the exported scene at the host origin. The exported default prim
is `/Course`. Here is the setup inside an already-started Antioch Isaac Sim
scenario, with the export included in the files synced to that run.

```python
import json
from pathlib import Path

from pxr import UsdGeom
from course_maker.wind import IsaacWind

asset = Path("maps/summit_gauntlet.usda")
metadata = json.loads(asset.with_suffix(".run.json").read_text())
UsdGeom.Xform.Define(stage, "/World/Course").GetPrim().GetReferences().AddReference(
    str(asset.resolve())
)
wind = IsaacWind(torso_prim, metadata)
```

Use the host's Z-up, metre-scale physics scene. Spawn the robot at
`start.position`, adding its usual foot-to-root offset. Before each physics step
call `wind.update(torso_world_position, elapsed_sim_seconds)` with that trial's
elapsed time and the torso or base link's world position. Wind acceleration is
zero outside the specified zones. It uses a steady crosswind with repeatable
ramp-up, hold, and ramp-down gusts. Reset the elapsed clock at the start of
each trial. In a local Isaac Sim run the same host setup applies.

Resolve the ordered `checkpoints` and then `finish` using the robot state. A
root below `fall_below_z` ends a failed run. The `route_graph` identifies
the junctions and lanes, including stage-specific route IDs, entry and exit
points, obstacle types, and links to the associated geometry and hazards.
For a viewer, `geometry` provides the platform and ball shapes, world positions
and rotations. All lengths and coordinates are metres with Z up, +X forward,
and the origin at the start deck's walkable centre. Euler angles are in degrees,
and ball angular velocities are in degrees per second.
Region and zone sizes are full extents. Map metadata describes the input scene.
Keep trial results and trajectories in their existing result schema.
