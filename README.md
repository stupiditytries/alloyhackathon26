# alloyhackathon26
# alloyhackathon26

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

## Writing style

Use plain language. Keep code comments, docs, PR descriptions, agent messages,
and chat replies short. Include the context people need to act. Use comments
to explain why when the reason is hard to see in the code.
