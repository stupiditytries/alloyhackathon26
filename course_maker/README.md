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
