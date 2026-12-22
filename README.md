<div align="center">

# Agent Orchestration

### *"All tests pass." Did they, though?*

**Split work across coding agents, keep each one inside its own files, and check what they really did.**

[![tests](https://github.com/PratyushMishra-2nd/AgentOrchestration/actions/workflows/test.yml/badge.svg)](https://github.com/PratyushMishra-2nd/AgentOrchestration/actions/workflows/test.yml)
[![Status](https://img.shields.io/badge/status-early%20pilot-orange?style=flat-square)](#tested-how)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776ab?style=flat-square)](#install)
[![Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen?style=flat-square)](#install)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue?style=flat-square)](LICENSE)

</div>

---

## The problem

You split a feature across three agents to go faster. Then:

- two of them edit the same file, and one version wins
- one "helpfully" changes `package.json`
- one overwrites the draft you hadn't committed
- one reports *"all tests pass"* without running them
- everyone stayed in their own files, and the two halves still don't fit together

## The fix

A skill that gives the lead agent a workflow, and one small script that enforces the parts a script can:

```
 plan ──────▶ snapshot ──────▶ agents work ──────▶ accept ──────▶ check + verify
 who owns     back up your     each in its own     only changes    anything else touched?
 which file   uncommitted      git worktree        in its own      run the real tests,
 (no overlap) work                                 files come in   keep the evidence
```

| When this happens | The script |
|---|---|
| Two agents could own the same file, even one that doesn't exist yet | `plan` fails before anything starts |
| An agent changes a file that isn't its own | `accept` brings in **nothing** from that agent |
| An agent changes a frozen file | same |
| An agent overwrites your uncommitted work or your `.env` | `check` finds it, `restore` puts it back |
| An agent says the tests pass | `verify` runs them and saves exit codes and output |
| Someone edits the plan partway through | `check` reports it; `accept` and `verify` refuse to run |

---

## What it looks like

**You say who owns what**, in `orchestration.json` (or the lead agent writes it):

```json
{
  "agents": {
    "api": { "owns": ["src/api/**", "tests/api/**"] },
    "ui": { "owns": ["src/ui/**", "tests/ui/**"] }
  },
  "frozen": ["src/contract.ts", "package.json"],
  "verify": ["npm test"]
}
```

**The api agent also bumps a version in `package.json`. Its work is turned away:**

```
Rejected. Nothing from api was brought in:
  package.json: frozen
```

**It undoes that, and the lead tries again:**

```
Accepted 3 file(s) from api, uncommitted in /work/shop:
  src/api/orders.ts
  tests/api/orders.test.ts
  tests/api/helpers.ts
```

**Then the real test run, not a claim about one:**

```
Results:
  pass (exit 0, 4.2s)  npm test
Report and full output: /work/shop/.git/orchestration-report.json
```

---

## Install

Needs git and Python 3.10+. No dependencies, no network calls.

**Claude Code plugin**

```
/plugin marketplace add PratyushMishra-2nd/AgentOrchestration
/plugin install agent-orchestration@agent-orchestration
```

**Any agent that reads `SKILL.md` skills:** copy `skills/agent-orchestration/` into its skills folder
(`.claude/skills/` for Claude Code). It has only been tried live in Claude Code.

Then ask for it: *"use the agent-orchestration skill to build X with two agents"*, or *"red-team this"*.

## Commands

The agent runs these for you. They work from any shell too:

```bash
AO="python <skill folder>/scripts/ownership.py"
$AO plan                   # could any path, existing or future, belong to two agents?
$AO snapshot --worktrees   # back up your uncommitted work, give each agent its own worktree
$AO check --agent api      # what has api changed so far, and is it all its own?
$AO accept api             # bring in api's changes, only if every one is in api's files
$AO check                  # did anything else change in your folder, even git-ignored files?
$AO verify                 # run the real commands; keep exit codes and full output
$AO restore notes.md       # put back uncommitted work an agent overwrote
```

Without `--worktrees`, agents share your folder. Strays are then reported by `check` afterwards, not kept out.

## The plan file

| Key | Meaning |
|---|---|
| `agents` | Each agent's name and the files it `owns` |
| `frozen` | Files nobody may change, even inside an agent's own folder |
| `verify` | Commands that prove the result, run in order |
| `verify_timeout` | Seconds each verify command may take before it and everything it started is killed. Default 600 |
| `unwatched` | Git-ignored files that `check` should not report, such as local caches |

`*` stays inside one folder, `**` crosses folders, and a plain folder name covers everything in it.

## Files are not enough

Two agents can stay in their own files and still build halves that don't fit. So the skill has the lead do two things
before launch: put each interface in a committed, **frozen** file, and add a `verify` command that runs **both halves
together**. The script can't judge whether that test is any good. That part is still on you and the lead agent.

## What's inside

| | |
|---|---|
| [`SKILL.md`](skills/agent-orchestration/SKILL.md) | The workflow: when to split, contract, plan, brief, accept, verify, red-team |
| [`ownership.py`](skills/agent-orchestration/scripts/ownership.py) | The script behind every command above |
| [`brief.md`](skills/agent-orchestration/templates/brief.md) | What a fresh agent needs to be told |
| [`red-team.md`](skills/agent-orchestration/templates/red-team.md) | Brief for reviewers whose job is to break the work |
| [`model-routing.md`](skills/agent-orchestration/references/model-routing.md) | Dated example of which Claude model to use for what; replace it with yours |

---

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

## Tested how

- **30 automated tests** ([`tests/`](tests/)), run by CI on Linux, macOS and Windows with Python 3.10 and 3.13. The
  overlap check is compared with brute force on random patterns.
- **Three live runs in Claude Code**, all on toy projects. In the latest, two agents built two halves of one feature;
  a planted edit to `package.json` was rejected, then the corrected work was accepted and passed its integration test.
- **Not shown yet:** that this beats a single agent. There are no benchmarks. For small tasks, one agent is probably
  the better choice, and the skill says so.

```bash
python -m unittest discover -s tests
```

---

<div align="center">

**Trust the diff, not the report.**

Pairs with [Déjà Vu](https://github.com/PratyushMishra-2nd/Deja-Vu), which blocks bad commands before they run and
remembers your corrections.

MIT © Pratyush Mishra

</div>
