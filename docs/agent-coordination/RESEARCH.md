# Research: why fewer rules work better

The talk the user remembered is most likely **"Rethinking Claude Code Best Practices" by Lydia
Hallie** (Anthropic, Claude Code team). It was given at AI Engineer and posted on its YouTube
channel on 2026-11-11 (about 18 minutes). The notes below are paraphrases taken from write-ups of
the talk, not from the transcript.

## Points from the talk

- Instruction files used to be full of capital-letter warnings and "never do X" lines. Current
  models don't need them. Those lines can steer a model off course, causing extra tool calls and
  worse results.
- Keep in the instructions file only what the model can't learn by reading the code. Her example
  was a dependency on a legacy source that nothing in the codebase references. The stack and
  folder layout can go.
- Her test for a hard rule: if the agent gets this wrong once, can you take it back? If yes, leave
  it to the model's judgment. If no (discarding uncommitted work, leaking a secret), write a hard
  rule.
- Enforce what matters deterministically (deny rules, hooks), not with more prose. One detail:
  most tools exit 1 on a test failure, which her tool treats as non-blocking. Exit 2 makes the
  agent go back and fix it.
- At scale, review pass/fail checkpoints (tests, builds, screenshots) rather than every change.

## Related sources making the same point

- An Anthropic post from July 2026 (reported by Techstrong.ai). It said Anthropic cut more than 80%
  of Claude Code's system prompt for its newest models without losing ground on coding evals. It
  also said guardrails like "never write code comments" were often wrong in specific situations.
- Anthropic's prompting docs. Prompts written to stop a model under-using tools can make newer
  models over-use them. The fix is calmer wording: "Use this tool when…" instead of
  "CRITICAL: You MUST use this tool when…".
- Giving the reason behind a rule lets a model apply the intent to cases the rule didn't
  anticipate.

## Does this apply to non-Claude models?

The sources above are about Claude. The underlying ideas apply to any capable agent: keep the
instructions file short, explain the reasons behind rules, save hard rules for actions that can't
be undone, and enforce those with tooling. Tooling-based enforcement such as git hooks and branch
protection works the same whichever model or tool makes the commit, which is why this kit relies
on it.

## Links

- Talk notes: https://brycewatson.com/research/claude-code-best-practices
- Talk write-up: https://www.developersdigest.tech/blog/lydia-hallie-rethinking-claude-code-best-practices-ai-engineer-2026
- Anthropic post coverage: https://techstrong.ai/?p=61680
- Prompting docs: https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices
