# Pathproof web viewer

The web viewer compares the beam, walkway, and offset crossing under dry, wet, calm, and gusty conditions. Select a route and trial to play or scrub its schematic replay. Drag to orbit, scroll to zoom, or choose Top for an overhead view.

## Run locally

Run from the repository root with a Node.js version supported by Vite.

```sh
cd web
npm ci
npm run dev
```

Open the local address Vite prints. To deploy, run `npm run build` and serve `dist/` from any static host.

## Load simulator results

The bundled `public/runs.json` contains 120 synthetic trials across the three routes and four conditions. Use **Import JSON** to open a simulator export in the current tab, or replace `public/runs.json` before building the dashboard. The source label comes from the bundle.

```json
{
  "version": 1,
  "source": "Isaac Sim trial export",
  "runs": [
    {
      "id": "wet-gusty-beam-01",
      "route": "beam",
      "surface": "wet",
      "wind": "gusty",
      "finished": false,
      "time_s": 3.8,
      "fail_point": 0.61
    }
  ]
}
```

- IDs must be unique strings within the bundle. Route IDs are `beam`, `walkway`, and `offset`.
- Surface is `dry` or `wet`. Wind is `calm` or `gusty`.
- `time_s` is the nonnegative elapsed time until the finish or termination.
- `fail_point` is the fraction of the route between 0 and 1 where an incomplete trial stopped. Use `null` when the trial finished or the stop is unknown.
- Partial result bundles and additional logging fields are supported. Finish rate and finish-time median use the trials present for each selected condition.
- The replay depicts progress at a constant rate between start and finish or stop. It uses the trial summary and the schematic course geometry. The 3D course and robot model are placeholders for simulator assets.

## Open an authored course

Use **Import JSON** to open a `.run.json` exported by `course_maker/build_pack.py`. The viewer draws the authored platforms, initial ball positions, wind directions and checkpoint markers from the export. Select a route on the map or from the route list. The browser applies a display palette based on obstacle type. Use **Demo course** to return to the trial comparison.

Course geometry and trial results use separate formats. The authored course view shows the starting configuration. Playback for that course needs a measured robot trajectory.

### Load the full course pack

With the course-maker branch available, generate the pack into a scratch directory and copy its browser metadata into the web app. From the repository root:

```sh
course_export=$(mktemp -d)
python3 course_maker/build_pack.py --out "$course_export"
mkdir -p web/public/courses
cp "$course_export/index.json" "$course_export"/*.run.json web/public/courses/
```

The picker opens on First Footing when that course is present. The generated files stay local. Individual `.run.json` imports also work without the pack.
