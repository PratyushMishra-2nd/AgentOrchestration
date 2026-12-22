---
name: agent-orchestration
description: Workflow for splitting work across coding subagents without file collisions or unverified "done" reports. Use before launching two or more agents, before delegating a large change, when the user asks to red-team or independently review code, or when checking what delegated agents actually did.
---

# Agent orchestration

The lead session plans, briefs and verifies. Agents work inside boundaries the lead fixed beforehand, and their
reports are claims until the lead checks them.

`<AO>` below is `python "<this skill's folder>/scripts/ownership.py"`, run from inside the project's git repo.

## 1. Decide whether to split at all

Do the task yourself by default. Use agents only when one of these holds:
- the parts have separate files and the interface between them can be fixed now;
- a search would flood your context and you only need its conclusion;
- the work is bigger than one context window;
- you want a review that isn't anchored on your own reading.

If two parts need the same file, they are one part. If you can't write down the interface, you aren't ready to split.

If the design will be repeated across many files or pages, build one first and get the user's approval, then delegate
the rest.

## 2. Fix the contract, then write the plan

File ownership stops agents overwriting each other. It does not stop them building two halves that don't fit. For
every point where two parts meet:
- write the interface down as a file both sides use (types, schema, API spec, fixture), commit it, and freeze it;
- have a verify command that runs both parts together: an integration test, or a type check across the boundary. If
  none exists, write that test yourself before launch, then commit and freeze it too. Worktrees contain only what is
  committed.

Create `orchestration.json` at the repo root (from `templates/orchestration.json`): the files each agent owns, the
files nobody may touch, and the commands that prove the result. Then run:

    <AO> plan                    # fails if any path, existing or future, could belong to two agents
    <AO> snapshot --worktrees    # records and backs up the starting state, creates one worktree per agent

Run `snapshot` right before launch. If one is left from an earlier, finished run, add `--replace`. Worktrees start from the last commit and contain no git-ignored files, so
dependencies may need installing in each. If that is too costly, leave out `--worktrees`: agents then share the
folder, and mistakes are found afterwards instead of being kept out.

## 3. Brief each agent

Fill in `templates/brief.md`. A fresh agent knows only what the brief says, and some agent types start without the
project's instruction files, so copy in the rules that matter. State what you have already ruled out. Give each agent
its worktree path and its own scratch folder, outside the repo.

Set the model and effort explicitly. `references/model-routing.md` is a dated example for Claude models.

Launch independent agents together. Don't chain agents over the same files.

## 4. Accept, then verify

With worktrees, look at the agent's work first. `git diff` leaves out new files, so read the files `check` lists:

    <AO> check --agent <name>
    <AO> accept <name>    # brings the changes in only if every one is in that agent's files

A rejected agent brings in nothing. Resume it, or brief a new agent, to fix the same worktree, then accept again; `accept` picks up only what is
new. Never copy files across by hand to get around a rejection. If the plan was wrong, tell the user.

Then, with or without worktrees:

    <AO> check       # anything changed outside the plan, including git-ignored files such as .env
    <AO> verify      # runs the verify commands with a timeout; saves exit codes and full output

A clean `check` means the agents stayed in their files, not that the code is right. Compare each claim in a report with
the diff or a command you ran. Never repeat "tests pass" from a report; quote `verify`.

When `check` finds a stray file, look at it before undoing anything: it may be the user's work or a needed change the
plan missed. If an agent overwrote uncommitted work, `<AO> restore <path>` brings it back; ask the user first. Tell
the user about anything you couldn't verify.

When the work is accepted, delete `orchestration.json` unless the user wants to keep it. Tell the user where the
worktrees are and let them decide on removal. On Windows, `git worktree remove` can follow linked folders such as
`node_modules` and empty the original, so remove those links first.

## Red-team mode

To have work attacked, use `templates/red-team.md`:
1. Give each reviewer a different angle, the code, and no hint of what you think is wrong or right.
2. Reviewers are read-only and must give a reproduction for each finding.
3. Reproduce every finding yourself. Drop what doesn't reproduce.
4. Fix, and keep each reproduction as a regression test.
