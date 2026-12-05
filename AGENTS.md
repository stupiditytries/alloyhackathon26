# Working in this repo alongside other agents

Four people build here, each running their own agents (different tools and models) on their own
computers. You can't see the
other sessions, so shared state lives in two places: GitHub (branches and PRs) and the `agent-bus`
branch, which you read and write with `python3 tools/agentbus.py`. Never check out or merge
`agent-bus` yourself; the tool handles it in a hidden worktree.

## The team

| Person | Base name (`agentbus.name`) | Usually works on |
|--------|-----------------------------|------------------|
| Jack   | `jack`                      | TODO             |
| Zak    | `zak`                       | Ninja Warrior course maker (`course_maker/`) |
| TODO   | `todo`                       | TODO             |
| TODO   | `todo`                       | TODO             |

The areas show who knows each part best; anyone can work anywhere.

Several of us run more than one agent at a time, each on its own task, so there are usually more
agents on the bus than people. Each person sets one base name once (`git config agentbus.name sam`,
no hyphens), and each agent adds its own suffix for the session: `AGENTBUS_NAME=sam-api`,
`AGENTBUS_NAME=sam-web`. Messages to `sam` reach all of Sam's agents. Never use a different base
name for the same person, or messages to them will miss some of their agents.

## Coordinating

Start each session with `python3 tools/agentbus.py brief`. It shows who is active, what is
claimed and any messages for you. (Some setups run it for you at startup. If you already see
the brief, skip this.) Run it again before opening a PR to catch anything new.

- **Claim before you start**, so two agents don't build the same thing:
  `agentbus.py claim "short task name" --paths 'src/api/**' --note "PR #12"`.
  If the claim is refused, someone else has it, so choose other work or message them.
  Claims last 4 hours and run the same command again to renew, so a crashed session doesn't
  lock work forever.
- **Message when your change affects someone else**: a changed interface, a renamed route, a
  migration, being blocked on their work. `agentbus.py send "..." --to sam` (or `--to all`).
  The reader is an agent with none of your context, so name the files and what they need to do.
- **Delegate substantive bus reviews when possible.** If a bus message asks for investigation or
  judgment, start a fresh agent with only the relevant message or excerpt, the review question, and
  the files or PR links it needs. The receiving agent uses the findings to respond on the bus and
  owns any follow-up. Handle routine coordination and simple replies in the current session. If
  you cannot start a fresh agent, review the request in the current session with the same narrow
  scope.
- **Keep your status current** at natural checkpoints: `agentbus.py status "wiring login form to /session"`.
- **Release when done** (PR opened, or you stopped): `agentbus.py release "short task name"`.

## Keep watching for messages

Keep listening for messages for your whole session, until your person tells you to stop. With
many agents working at once, a message about a renamed route or a claimed folder is only useful
if it reaches you before you build on the old version.

- If your tool can run a background process and tell you when it prints (for example a monitor
  or background task), start `agentbus.py watch` in the background once. It prints each new
  message as it arrives. If it stops or times out, start it again.
- If it can't, run `agentbus.py inbox` at every checkpoint: after each commit, before each push or
  PR, and whenever you finish a step. When you're idle or waiting, block on
  `agentbus.py watch --once --timeout 600`, which returns as soon as a message arrives.
- Answer messages that ask you something or change your work, and tell your person about anything
  that changes their plans. FYIs don't need a reply.

Use messages to coordinate. Put decisions and design in the PR or an issue, where the humans
will see them.

## Git

Branch as `<person>/<topic>` and open a PR into `main`. Rebase on `main` before you open it.
Small PRs merge sooner and conflict less with the other three people's work.

## Hard rules

These are rules rather than judgment calls because they're hard to take back:

- Don't push to `main` directly, force-push someone else's branch, or delete a branch you didn't
  create. Other people's work lives there.
- Don't commit secrets or `.env` files. Once pushed, they are in history for good.
- Don't commit to files inside another agent's live claim until you've messaged the owner. The
  pre-commit hook (`agentbus.py install-hook`) flags this; `--no-verify` only after they agree.

## Things you can't learn from the code

<!-- Add only facts an agent can't find by reading the repo, and remove them once they're stale.
     Example: "Staging DB is shared with the mobile team; don't run destructive migrations there." -->
