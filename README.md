# alloyhackathon26
# alloyhackathon26

## Estimate route success

Run `python3 -m tools.success_rate --friction .35` to compare 20 matched simulated G1 starts on each fork route. Add paired physical outcomes to estimate hardware success. [Usage, sample results and calibration method](docs/success-rate.md)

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
