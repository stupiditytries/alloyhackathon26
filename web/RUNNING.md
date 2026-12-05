# Running the Pathproof website

Pathproof is a Vite + three.js viewer for the Unitree G1 humanoid on the Ninja Gauntlet. It needs no backend: everything it shows is static JSON and a GLB model in `web/public/`.

## Requirements

- Node.js `^20.19` or `>=22.12` (required by Vite 8)
- npm

## Run locally

From the repository root:

```sh
cd web
npm ci
npm run dev -- --host 127.0.0.1 --port 4176
```

Open http://127.0.0.1:4176. Vite reloads the page when you edit a `.js`, `.css` or `.html` file or anything in `public/`.

## Build and deploy

```sh
cd web
npm run build
npm run preview -- --host 127.0.0.1 --port 4177
```

`npm run build` writes a self-contained static site to `web/dist/` with relative paths (`--base ./`), so you can serve it from any static host or subfolder. `npm run preview` serves that build locally to check it. Expect a warning that a chunk is over 500 kB; it's harmless.

## What the page loads

| File | What it is |
| --- | --- |
| `public/demo-course.run.json` | The main scene: the three-ball Ninja Gauntlet with its route fork (`course.atlas`), its `courseRevision` and `runManifest` |
| `public/measured/claude-gauntlet-3/manifest.json` | Replays for the main scene: fast and safe lanes spliced onto Rory's Gauntlet run, and Rory's Gauntlet run on its own |
| `public/measured/robot/g1-source.glb` | The G1 model used for articulated replays (licence in the same folder) |
| `public/measured/index.json` | Every run manifest shown when **Debug** is ticked |
| `public/courses/index.json` | Extra courses for the Debug course picker. Git ignores this folder; generate it with `course_maker/build_pack.py` (see `README.md`) |

The fork is drawn from `course.atlas.fork.viewer`:
- `deck_outline` is the top-view outline of the flat decks: the smooth safe arc unioned with the start deck, merge deck and runway.
- `fast_lane` is the open strip between the decks, banked 5°.

The course source is `robotics_course/humanoid/hard/variants/three_ball.json`.

## Using it

- **Orbit / Top** switch the camera. Drag to orbit and scroll to zoom.
- Hover over the fast lane to open the 5° cross-section magnifier. It also opens while a replayed robot walks across the lane.
- **Measured runs** picks a replay. On spliced runs, the black **Join** marker on the timeline is where the fork recording ends and the separately reset Gauntlet recording begins.
- **Debug** adds every bundled course and run manifest.

## Code map

- `app.js`: page wiring, the course picker and the 5° magnifier (`drawBankSection`, `drawBankLeader`)
- `scene.js`: the map's three.js scene and camera, and hit-testing the fast lane on hover
- `gauntlet.js`: builds Gauntlet scenes, including the merged fork (`buildMergedFork`)
- `course-outline.js`: black outline strokes and silhouettes
- `trajectory.js`, `measured.js`, `measured-index.js`: replay loading, validation and playback
