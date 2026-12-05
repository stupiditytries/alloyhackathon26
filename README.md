# Pathproof

Pathproof is a testing rig for robot controllers. A robotics team supplies a simulation model and the policy or code that moves its robot. The rig supplies courses with forks, repeatable conditions, and measurements that help an engineer decide which route to trust. Our demonstration uses Unitree’s pretrained G1 walking policy.

## What the pilot measured

On First Footing the G1 took one of two paths. Both shared the first and last sections. At the middle fork one path climbed a platform and the other attempted a bank jump. Each route faced the same two environmental seeds at each configured floor friction. The simulator was MuJoCo running on Antioch.

| Default floor friction | Climb finishes | Bank-jump finishes |
|---|---:|---:|
| 0.60 | 2 of 2 | 0 of 2 |
| 0.80 | 2 of 2 | 0 of 2 |

The climb is the candidate for further testing. Two draws per setting leave its 90% reliability limit unresolved. The friction setting controls the default course material; individual platforms can have their own materials. The [run index](robotics_course/map_pack/visualization/index.json) and [pilot report generator](robotics_course/map_pack/visualization/pilot_risk.py) let an engineer inspect the underlying runs.

## How the rig uses the evidence

The evaluation design spends additional trials near the grip level where outcomes change. Its goal is to identify promising sections, combine them into a candidate route and confirm that route with fresh full-course runs. A robot can finish two sections individually yet fall in the transition between them. That is why the final check needs the complete route. A published limit should identify the controller, course revision, tested conditions, target finish rate and uncertainty. Independent confirmation of a friction limit remains open for this pilot.

## Short pitch

“We built Pathproof to answer a question a robot engineer faces after a successful demo: would I send the same robot down that path again if the floor got slippery? We took a pretrained walking controller and gave it two routes with the same starting conditions. In our first eight cloud simulations, it finished every climb run and fell on every bank-jump run. That tells us which route to investigate next. The rig is designed to test where that advantage ends and how much evidence there is for trusting it.”

## Working with agents

Four of us build here, each with our own coding agents. They coordinate through
[`AGENTS.md`](AGENTS.md) and `tools/agentbus.py` (Python 3 and git, nothing else to install).

One-time setup on your machine, from the repo root:

```bash
git config agentbus.name <your-name>        # e.g. sam; no hyphens
python3 tools/agentbus.py install-hook      # warns before you commit into someone else's claimed files
python3 tools/agentbus.py brief             # who's active, what's claimed, messages for you
```

Then add your name and area to the team table in `AGENTS.md`. More detail:
[`docs/agent-coordination/HANDOFF.md`](docs/agent-coordination/HANDOFF.md).
