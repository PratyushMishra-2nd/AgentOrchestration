# Model routing: an example for Claude models

Checked 2026-12-22 against Anthropic's docs. **This goes stale with each model release.** Re-check the sources, or
replace this file with your own rules.

| Work | Model | Effort |
|---|---|---|
| Lead session: planning, design, refactors | Opus | `medium`, then `high` |
| Finding problems: review, red-team | Opus | `high` |
| Applying decided edits, tests, docs | Sonnet | `medium` |
| Search, log reading, extraction | Haiku | `low` or `medium` |

- When a model falls short: give it a way to check its own work, then raise effort, then change model.
- Try lower effort in the lead session before adding cheaper agents to save money.
- Don't use the cheapest model to judge, for example to decide whether something is a bug.
- Claude Code's built-in Explore and Plan agents start without `CLAUDE.md`. Put the rules they need in the brief.

Sources: [Choosing the right model](https://platform.claude.com/docs/en/about-claude/models/choosing-a-model),
[Optimizing for cost and intelligence](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence),
[Subagents](https://code.claude.com/docs/en/sub-agents)
