# Search and rescue

Open **Search and rescue** in the Pathproof web viewer. Use the timeline to inspect what the scouts knew at each second. Adjust **Dust delay per cell** to recalculate the rescue flight from the same observations. Changing the delay during a flight returns the replay to dispatch.

The simulation runs locally. Each of three scouts picks a different frontier on a shared grid and scans up to three cells in each cardinal direction. Solid obstacles stop a scan. The rescue drone waits at base until a scout sees the survivor. If all reachable ground has been explored without a sighting, the mission ends at base.

At dispatch, Dijkstra's algorithm finds the minimum travel time through observed, passable cells. Crossing a 5 m cell takes one simulated second, plus the configured delay when entering dust. The shortest-distance comparison breaks distance ties using travel time. The cost models a fixed dust field in a grid simulation.

Run the planner checks from the repository root with Node.js.

```sh
node --test search_rescue/mission.test.mjs
```
