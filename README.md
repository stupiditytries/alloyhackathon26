# Pathproof

**Second place · US$10,000 in OpenAI API credits · Alloy Robotics | OpenAI Physical AI Hackathon · 5 December 2026**

Can a humanoid still take the shortcut when the floor gets slippery? Pathproof helps a robot quickly and deterministically decide when to take a route and when to hold. It predicts route failure rates from earlier simulation trials and shows where the robot finished, fell or timed out under the same conditions.

| Banked shortcut · fall | Outer detour · finish |
| --- | --- |
| ![The G1 slips off the banked shortcut](docs/media/shortcut-fall.gif) | ![The G1 follows the outer arc and stops upright at the junction](docs/media/detour-finish.gif) |

Both runs use grip 0.35. The shortcut falls at 4.24 s (seed 101). The detour reaches the junction upright at 14.72 s (seed 102), shown at 2× speed.

## Route risk

On the same low-grip starts, the shortcut failed six times as often as the detour. The banked lane was the last surface the robot touched before every shortcut fall. Replay the approach to check the robot’s foot placement, then test the adjustment on fresh starts. [Ghost trial records](web/public/measured/claude-gauntlet-3/three_ball_ghosts.json)

## Controller

We ran our own course controller on the simulated Unitree G1. It adapts a search technique from ML speedrunning to a robot with 29 actuated joints. Unitree’s walking model supplies joint targets at 50 Hz. Our controller varies speed, steering, timing and joint offsets to find a sequence that clears the next obstacle. Pathproof reads the resulting trajectories and contact events, so the same evaluation workflow can be used with another controller that exports those records. [G1 controller and search design](robotics_course/humanoid/OSS2_NOTES.md)

During controller development, a failed landing gives us a place to branch. We restore a checkpoint before the obstacle, including the simulator state and the walking policy’s observation history, then try different approaches from that same state. The team’s segment library records entry and exit state hashes for verified maneuvers. To reuse a maneuver in a new sequence, replay the proposed splice from reset and check the gate contacts. A small change in entry speed or stance can decide whether the next foot lands on a moving ball. [Checkpoint and segment verification](robotics_course/humanoid/portfolio.py)

## Hackathon build

The challenge was to fix one bottleneck in building, testing or running physical AI in a single day. We chose the decision that comes after training a walking policy. An operator needs to know which path that policy can complete as conditions change.

We built a shared message board into the repository so an agent could see who owned a file or tell another teammate that a data format had changed. The board stores messages, status updates and expiring path claims on the dedicated `agent-bus` Git branch. A Python CLI syncs it in a separate worktree. Any agent with Python and Git can participate.

A typical session between agents starts with a briefing, claims a set of files, then sends a handoff. For example, these commands show how a viewer contributor could coordinate a replay change.

```sh
git config agentbus.name jack
python3 tools/agentbus.py brief
python3 tools/agentbus.py claim "viewer replay" --paths 'web/**'
python3 tools/agentbus.py send "The replay now reads path_time_s. Please include timestamps in the next export." --to all
python3 tools/agentbus.py release "viewer replay"
```

[Team workflow](AGENTS.md) · [Message board implementation](tools/agentbus.py) · [Design and four-machine tests](docs/agent-coordination/HANDOFF.md)

## Replays

![All 732 Ghost Data trials playing together, with ragdolls falling away as the camera follows the fork](docs/media/ghost-crowd.gif)

**Ghost Data · all 732 trials.** Each ghost replays one recorded run. The camera follows the fork with every friction level and starting seed selected. Turn on **Ragdoll** to see what happens after a run registers a fall. The overview plays at 1.6× speed.

### Solo Gauntlet

![A single articulated G1 takes the shortcut, crosses the junction, navigates the poles and balls, and reaches the buzzer](docs/media/ninja-gauntlet.gif)

**Full solo replay · 25.82 seconds at simulation speed.** [Replay and checkpoint data](web/public/measured/claude-gauntlet-3/manifest.json) · [Splice implementation](web/demo-variables.js) · [Unitree model credit](web/public/measured/robot/LICENSE.txt)
