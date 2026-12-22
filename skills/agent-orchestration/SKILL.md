---
name: agent-orchestration
description: Workflow for splitting work across coding subagents without file collisions or unverified "done" reports. Use before launching two or more agents, before delegating a large change, when the user asks to red-team or independently review code, or when checking what delegated agents actually did.
---

# Agent orchestration

The lead session plans, briefs and verifies. Agents work inside boundaries the lead fixed beforehand, and their
reports are claims until the lead checks them.

`<AO>` below is `python <this skill's folder>/scripts/ownership.py`, run from inside the project's git repo.

## 1. Decide whether to split at all

Do the task yourself by default. Use agents only when one of these holds:
- the parts have separate files and the interface between them can be fixed now;
- a search would flood your context and you only need its conclusion;
- the work is bigger than one context window;
- you want a review that isn't anchored on your own reading.

If two parts need the same file, they are one part. If you can't write down the interface, you aren't ready to split.

If the design will be repeated across many files or pages, build one first and get the user's approval, then delegate
the rest.

## 2. Write the plan

Create `orchestration.json` at the repo root (from `templates/orchestration.json`): the files each agent owns, the
files nobody may touch, and the commands that prove the result. Then run:

    <AO> plan        # fails if two agents own the same file, or an agent owns a frozen one
    <AO> snapshot    # records the starting commit and the plan, and backs up uncommitted work

Run `snapshot` right before launch. It is what lets `check` tell the agents' changes from the user's own.

## 3. Brief each agent

Fill in `templates/brief.md`. A fresh agent knows only what the brief says, and some agent types start without the
project's instruction files, so copy in the rules that matter. State what you have already ruled out. Give each agent
its own scratch folder: agents sharing one overwrite each other's files.

Set the model and effort explicitly. `references/model-routing.md` is a dated example for Claude models.

Launch independent agents together. Don't chain agents over the same files.

## 4. Verify before reporting

    <AO> check       # files changed outside every agent's ownership, frozen files, edits to the plan
    <AO> verify      # runs the plan's verify commands and reports the real exit codes

For an agent working in its own worktree, `<AO> check --agent <name> --root <worktree>` holds it to its own files. In
a shared folder, git can't say which agent made a change, so `check` only finds files that nobody owns.

Then read the diff. A clean `check` means the agents stayed in their files, not that the code is right. Compare each
claim in a report with the diff or a command you ran. Never repeat "tests pass" from a report.

When `check` finds a stray file, look at it before undoing anything: it may be the user's work or a needed change the
plan missed. If an agent overwrote uncommitted work, `check` prints where the backup is; offer to restore it. Tell the user about anything you couldn't verify.

When the work is accepted, delete `orchestration.json` unless the user wants to keep it.

## Red-team mode

To have work attacked, use `templates/red-team.md`:
1. Give each reviewer a different angle, the code, and no hint of what you think is wrong or right.
2. Reviewers are read-only and must give a reproduction for each finding.
3. Reproduce every finding yourself. Drop what doesn't reproduce.
4. Fix, and keep each reproduction as a regression test.
