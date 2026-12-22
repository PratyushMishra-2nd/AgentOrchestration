# Agent Orchestration

**A skill for splitting work across coding agents, and checking what they really did.**

Parallel agents fail in predictable ways: two edit the same file, one "helpfully" changes shared config, one reports
"all tests pass" without running them. This skill gives the lead agent a workflow for that, and a script that keeps
each agent's changes out of your folder until they pass an ownership check.

> **Status: early pilot (0.2.0).** The script has automated tests. The workflow was tried live three times in Claude Code,
> on toy projects. In the latest run, two agents built two halves of one feature in separate worktrees; a deliberate
> edit to a frozen file was rejected, then the corrected work was accepted and passed its integration test. There are no benchmarks showing that it improves results.

## What's inside

| | |
|---|---|
| [`SKILL.md`](skills/agent-orchestration/SKILL.md) | The workflow: when to split, plan, brief, verify, red-team |
| [`ownership.py`](skills/agent-orchestration/scripts/ownership.py) | Proves the plan has no overlaps, isolates agents, rejects stray changes, records test evidence |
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
$AO plan                   # could any path, existing or future, belong to two agents?
$AO snapshot --worktrees   # back up your uncommitted work, give each agent its own worktree
# ... agents run ...
$AO accept api             # bring in api's changes, only if every one is in api's files
$AO accept ui
$AO check                  # did anything else change in your folder, even git-ignored files?
$AO verify                 # run the real commands; keep exit codes and full output
```

An agent that strays brings in nothing:

```
Rejected. Nothing from api was brought in:
  package.json: frozen
  src/ui/App.tsx: belongs to ui, not api
```

`*` stays inside one folder, `**` crosses folders, and a plain folder name covers everything in it. Frozen files stay
frozen even inside an agent's folder.

Without `--worktrees`, agents share your folder and `check` reports strays afterwards. `restore <path>` puts back
uncommitted work an agent overwrote.

**File ownership is not enough on its own.** Two agents can stay in their files and still build halves that don't fit.
The skill tells the lead to put each interface in a frozen file and to have a `verify` command that runs both parts
together. The script can't judge whether that test is any good.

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

- **It catches accidents; it is not a sandbox.** An agent with a shell can write outside its worktree, or edit the
  records in `.git`. `check` finds stray changes in your folder, not elsewhere on the machine.
- `verify` runs the shell commands in `orchestration.json` with your privileges. Read that file first in a repo you
  don't trust. For isolation, make the command itself a container run, such as `docker run ...`.
- Without worktrees, git can't tell which agent made a change, so `check` finds only files nobody owns.
- Worktrees start from the last commit and have no git-ignored files, so each may need its dependencies installed.
- Git-ignored files are watched, except common build and dependency folders and `*.log` (`NOISE` in the script). Add
  your own to `"unwatched"` in the plan.
- `snapshot` stops if an uncommitted file can't be backed up (over 20 MB, or a nested repo). Backups include ignored
  files such as `.env`, stay in `.git/orchestration-backups/`, and are kept until you delete them.
- It doesn't launch, schedule or retry agents. Your coding agent already does that.
- Someone still has to read the diff.

## Tests

```bash
python -m unittest discover -s tests
```

MIT © Pratyush Mishra
