# Search and rescue

Open **Search and rescue** in the Pathproof viewer. Three scouts explore different frontiers and share a grid of observed terrain. Solid obstacles stop their scans. **Jump to search result** advances to the survivor sighting or the end of an unsuccessful search.

The route selector takes the scouts’ map, base, sighting and tested conditions. It proposes the shortest-distance and lowest estimated-time paths, counting identical waypoint sequences once. It returns an ordered path or a hold decision. The supplied grid waypoint follower executes the selected path in the replay.

## What qualifies a path

The demonstration assumes 60 seconds of endurance at dispatch and reserves 15 seconds. A successful simulated transit reaches the survivor within the remaining 45 seconds. Each of the 2,048 full-route trials per candidate samples a dust field. Every route in a comparison encounters the same fields. The replay animates nominal cell times, and the route card shows the separate trial evidence.

Each candidate must reach a 90% lower confidence bound for on-time arrival. The selector uses one-sided exact binomial bounds and adjusts for the number of candidate routes in that sector and dust setting to give 95% simultaneous coverage. Among eligible routes it chooses the lowest nominal travel time. Evidence must match the controller revision, observed map, path, condition and deadline. A missing sighting, unreachable target or insufficient evidence keeps the rescue drone at base.

## Presenting the demo

- **Pine Ridge** at a 3-second dust delay shows the trade-off. The 155 m detour takes 34 nominal seconds and finished on time in 2,048 of 2,048 trials. The 145 m shortcut took 59 nominal seconds and finished on time in 216 trials.
- **Quarry Pass** dispatches at a 2-second dust delay and holds at 3 seconds. Changing the setting reuses the same scout observations.
- **Cutoff Valley** ends the search without a survivor sighting. The rescue drone stays at base.

## Reproducing the evidence

Run from the repository root with Node.js. The first command verifies the checked-in confirmation records. The second runs a fresh, named replication on disjoint draws.

```sh
node tools/rescue_route_evidence.mjs
node tools/rescue_route_evidence.mjs --validation independent-demo --summary /tmp/rescue-replication.json
node --test search_rescue/mission.test.mjs web/public/search-rescue/path-decision.test.mjs
```

The model measures grid travel under a synthetic dust field. Aircraft dynamics, visual perception and pretrained flight-policy execution require their own simulator integration.
