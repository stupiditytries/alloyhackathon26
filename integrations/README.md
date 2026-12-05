# Optional per-tool integrations

You don't need anything in this folder. The core of the kit works with any agent, model or editor
that can run a shell command:

- `AGENTS.md` at the repo root: the instructions.
- `tools/agentbus.py`: the coordination tool.
- `agentbus.py install-hook`: a plain git pre-commit hook. It runs for every commit, whoever or
  whatever makes it.

Two optional extras each person can add for their own tool:

1. **Point the tool at AGENTS.md.** Many coding agents read `AGENTS.md` on their own. If yours
   reads a different file instead, make that file a one-line pointer to `AGENTS.md` (or a symlink
   to it) rather than a copy, so there is still only one file to keep current. Check your tool's
   docs for which file it reads.
2. **Run the brief automatically at startup.** If your tool has session-start hooks, have one run
   `python3 tools/agentbus.py brief` and add its output to the context. Without a hook, the agent
   runs the brief itself, because `AGENTS.md` tells it to.

`claude-code/` is a worked example for one tool: a one-line `CLAUDE.md` pointing to `AGENTS.md`,
and a `.claude/settings.json` session-start hook. Copy it to the repo root only if someone on the
team uses that tool. Add similar folders for other tools as people need them.
