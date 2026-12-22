# Agent Orchestration

**A skill for splitting work across coding agents, and checking what they really did.**

Parallel agents fail in predictable ways: two edit the same file, one "helpfully" changes shared config, one reports
"all tests pass" without running them. This skill gives the lead agent a workflow for that, and a small script that
checks the results against git.

> **Status: early pilot (0.1.0).** The script has automated tests. The workflow was tried live twice in Claude Code: a
> two-agent build, which stayed in its files, and a drill where an agent was told to edit a frozen file and overwrite
> an uncommitted draft, which `check` caught. There are no benchmarks showing that it improves results.

## What's inside

| | |
|---|---|
| [`SKILL.md`](skills/agent-orchestration/SKILL.md) | The workflow: when to split, plan, brief, verify, red-team |
| [`ownership.py`](skills/agent-orchestration/scripts/ownership.py) | Checks the plan for overlaps and the result for stray changes |
| [`brief.md`](skills/agent-orchestration/templates/brief.md) | What a fresh agent needs to be told |
| [`red-team.md`](skills/agent-orchestration/templates/red-team.md) | Brief for reviewers whose job is to break the work |
| [`model-routing.md`](skills/agent-orchestration/references/model-routing.md) | Dated example of which Claude model to use for what; replace it with yours |

## How it works

Say who owns what in `orchestration.json`:

```json
{
  "agents": {
    "api": { "owns": ["src/api/**"] },
    "ui": { "owns": ["src/ui/**"] }
  },
  "frozen": ["package.json"],
  "verify": ["npm test"]
}
```

```bash
AO="python <skill folder>/scripts/ownership.py"
$AO plan       # do any two agents own the same file?
$AO snapshot   # remember the starting point and back up your uncommitted work
# ... agents run ...
$AO check      # what changed outside the plan?
$AO verify     # run the real commands, print the real exit codes
```

```
3 file(s) changed since the snapshot.
Outside the plan:
  notes.md: owned by nobody (had uncommitted work before the agents started; backup: .../orchestration-backups/3f1c...)
  package.json: frozen
```

`*` stays inside one folder, `**` crosses folders, and a plain folder name covers everything in it.

## Install

Needs git and Python 3.10+. No dependencies, no network calls.

**Claude Code plugin**

```
/plugin marketplace add PratyushMishra-2nd/AgentOrchestration
/plugin install agent-orchestration@agent-orchestration
```

**Any agent that reads `SKILL.md` skills:** copy `skills/agent-orchestration/` into its skills folder
(`.claude/skills/` for Claude Code).

## Limits

- In a shared folder, git can't tell which agent made a change, so `check` finds only files nobody owns. Give each
  agent its own worktree and use `check --agent <name> --root <worktree>` to hold it to its own files.
- It reports after the fact and blocks nothing. To stop bad commands before they run, see
  [Déjà Vu](https://github.com/PratyushMishra-2nd/Deja-Vu).
- Backups of uncommitted files stay in `.git/orchestration-backups/` until you delete them. Files over 20 MB aren't
  backed up.
- Files ignored by git, and files outside the repo, aren't seen.
- The overlap check tests existing files and the globs themselves. Two globs that would only collide on some future
  file can slip through `plan`; `check` reports the collision once that file exists.
- `verify` runs the shell commands in `orchestration.json`. Read that file first in a repo you don't trust.
- Staying in your own files is not the same as being correct. Someone still has to read the diff.

## Tests

```bash
python -m unittest discover -s tests
```

MIT © Pratyush Mishra
