# Ninja Steps

A three-stage obstacle course in CPU MuJoCo. A simplified Cartesian-actuated
hopper crosses alternating offset platforms and lands on a raised finish pad
below the terminal speed threshold. Every checkpoint requires physical contact.
Contact with the floor invalidates a branch.

The Python robotics port of OSS2 uses first-or-faster facet cells, sampled
archive expansion, and a directive genetic expansion scored by discounted ETA
decrease. The pinned SM64 Rust executable requires game-specific simulator,
action, checkpoint, and objective types. This demo runs the robotics port.
The course, contact objectives, and facet widths live in [atlas.json](atlas.json).
The three actuator directives are run-up, vault, and settle.

## Search, verify, render

From the repository root:

```sh
uv run --no-project --with-requirements robotics_course/requirements.txt python robotics_course/oss2.py --expansions 55
uv run --no-project --with-requirements robotics_course/requirements.txt python robotics_course/oss2.py --verify robotics_course/artifacts/data/ninja_steps.json
uv run --no-project --with-requirements robotics_course/requirements.txt python robotics_course/render.py
python3 -m http.server 8765 --directory robotics_course
```

Open <http://localhost:8765/viewer/> for playback, individual frame stepping,
milestone jumps, control telemetry, and a stage-filterable archive overlay. It
renders recorded MuJoCo states. The input replay verifier reruns physics from
reset and compares its final integration state with a restarted mid-run branch.
The annotation renderer produces [01_ninja_steps.mp4](artifacts/videos/01_ninja_steps.mp4) from that verified
trace.

The [videos folder](artifacts/videos/) contains the MP4s. The [data folder](artifacts/data/)
contains JSON replays, facet audits, and benchmark measurements.

The reference run takes 148 control frames (2.96 s). The seed-7 search takes
124 frames (2.48 s), with valid contacts at frames 50, 92, and 124.
