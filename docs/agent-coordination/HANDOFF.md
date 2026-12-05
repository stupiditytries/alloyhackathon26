# Handoff: multi-agent coordination kit

Context for whichever coding agent picks this up next. It summarises a chat from 2026-12-05
(Sydney time), reconstructed by the assistant that did the work. It is not a verbatim transcript.

## What the user asked for, in order

1. A `.md` file so agents on different computers can coordinate. Four people build in one GitHub
   repo, and their agents need to communicate and coordinate with each other.
2. Research into an Anthropic talk in which an engineer said piling up rules and `.md`
   instructions is bad and makes the model over-adjust. Explain it, then build something.
3. Zip the whole chat and everything related, for handing to another coding agent.
4. **Don't make it Claude-specific.** The team uses many different models and tools. The core
   must work for any agent that can run a shell command.

## What's in this folder

| Path | Purpose | Tool-specific? |
|------|---------|----------------|
| `AGENTS.md` | The coordination instructions (57 lines). Goes at the repo root. | No |
| `tools/agentbus.py` | Coordination CLI: Python standard library only, git ≥ 2.20. | No |
| `tests/simulate_four_machines.sh` | 16 end-to-end checks with 4 simulated clones. All pass. | No |
| `RESEARCH.md` | Findings from the talk and related sources, with links. | No |
| `integrations/README.md` | How to wire the kit into any tool (optional). | No |
| `integrations/claude-code/` | One worked example (`CLAUDE.md` pointer + startup hook). | Yes, optional |

## How agentbus works

- State lives on an orphan branch, `agent-bus`, in the team's existing GitHub repo, so there is no
  server. The tool keeps a detached worktree at `.git/agentbus-wt`, which never touches the
  user's checkout.
- Data layout on that branch:
  - `agents/<name>.json`: heartbeat and status.
  - `claims/<task-slug>.json`: owner, path globs, expiry.
  - `messages/<UTC timestamp>-<from>-<rand>.json`: one file per message, so writes never conflict.
- Every write runs fetch → reset to remote → apply change → commit → push, and retries on
  rejection. The change re-runs against fresh state on each retry. GitHub's push ordering
  therefore makes claims atomic: in the 4-way race, exactly one wins.
- Bus commits run with `core.hooksPath=/dev/null` and `--no-verify`, so the project's own hooks
  (husky etc.) don't fire on them.
- The `check --staged` pre-commit hook blocks commits to files inside someone else's live claim.
  It fails open (allows the commit) when offline.
- Read state for the inbox is local, in `.git/agentbus-state.json`: the ids of messages each
  agent name has seen.
- Every bus command takes a lock (`.git/agentbus.lock`) because all worktrees of one repo share
  the one bus worktree.
- Identity comes from `$AGENTBUS_NAME`, then `git config agentbus.name`, then `user.name`, turned
  into a slug. `sam-web` matches messages sent `--to sam`.

## Design decisions (from the research)

- Keep `AGENTS.md` short. Include only what an agent can't learn from the code.
- Hard rules only for actions that can't be undone: pushing to main or force-pushing, committing
  secrets, editing someone else's claimed files. Each rule states its reason. No ALL-CAPS or
  MUST language.
- Enforce what matters with tooling (git hook, branch protection), not more prose.
- Name the file `AGENTS.md` because many tools read it. Tool-specific files are optional pointers
  to it.

## Bugs found and fixed during testing

- Inside a git hook, git sets `GIT_INDEX_FILE=.git/index` (relative). That broke worktree
  commands. The fix: `git()` strips `GIT_DIR`, `GIT_INDEX_FILE`, `GIT_WORK_TREE`, `GIT_PREFIX`
  and `GIT_OBJECT_DIRECTORY` for calls with `cwd=`, and `check` drops them after reading the
  staged files.
- In the build sandbox, global git config (`push.negotiate=true`, commit signing) broke pushes to
  a local bare repo. The test script now uses a throwaway `GIT_CONFIG_GLOBAL`. This wasn't a bug
  in the tool.
- (2026-12-05, second pass) Two agents in one repo (e.g. main checkout plus a `git worktree`)
  collided on the shared bus worktree: git lock errors, and 6 of 10 concurrent messages lost.
  Fixed with a per-repo file lock held for the whole command.
- Unread messages were tracked by the sender's timestamp, so a sender with a slow clock, or a
  message landing after a read in the same second, was never shown. Now tracked by message id.
- `--paths src/api` (a plain folder) didn't cover the files under it. Now it does.
- Each of these three has a test in `tests/simulate_four_machines.sh`.

## Not done yet / ideas

- Fill in the team table in `AGENTS.md` (4 × TODO).
- Message pruning: messages accumulate forever. Add `agentbus.py prune --days N`.
- The Claude Code startup hook (now active at `.claude/settings.json`) is untested inside a real
  session; it was only tested by running its command directly. Check that its output shows up.
- A name with a hyphen counts the part before it as the person: `mary-jane` also gets messages
  sent `--to mary`. Avoid hyphens in base names.
- Other tools' startup hooks aren't written. Add folders under `integrations/` as the team needs
  them.
- Consider enabling branch protection on `main`, so the "no direct pushes" rule is enforced by
  GitHub.
- Possible extras: `agentbus.py who-owns <file>`, and a `--reply-to` for message threads.

## Setup for the team

1. ~~Copy `AGENTS.md` and `tools/` to the repo root, then commit and push.~~ Done.
2. ~~One person runs `python3 tools/agentbus.py init`.~~ Done.
3. Each person runs `git config agentbus.name <name>` and, optionally,
   `python3 tools/agentbus.py install-hook`.
4. Optionally, add a per-tool integration (see `integrations/README.md`).
5. Re-verify any time with `bash tests/simulate_four_machines.sh`.
