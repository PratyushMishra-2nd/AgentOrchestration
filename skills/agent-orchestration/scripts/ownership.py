#!/usr/bin/env python3
"""Check that delegated agents stayed inside the files they were given.

  ownership.py plan                               validate orchestration.json
  ownership.py snapshot                           record the starting state, before launching agents
  ownership.py check [--agent NAME] [--root DIR]  list changes outside the plan
  ownership.py verify                             run the plan's verify commands

Exit codes: 0 clean, 1 problems found, 2 cannot run (bad plan, no snapshot, not a git repo).
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

PLAN = "orchestration.json"
SNAPSHOT = "orchestration-snapshot.json"  # kept in the git folder, so it is never committed
BACKUPS = "orchestration-backups"  # copies of uncommitted files, also in the git folder, named by content hash
MAX_BACKUP = 20 * 1024 * 1024


class Fail(Exception):
    pass


def git(root, *args):
    try:
        r = subprocess.run(["git", "-C", root, *args], capture_output=True)
    except OSError as e:
        raise Fail(f"cannot run git: {e}")
    if r.returncode:
        raise Fail(f"git {args[0]} failed: {r.stderr.decode('utf-8', 'replace').strip()}")
    return os.fsdecode(r.stdout)


def toplevel(path):
    return git(path, "rev-parse", "--show-toplevel").rstrip("\r\n")


def common_dir(root):
    # Shared by all worktrees of one repo.
    return os.path.realpath(os.path.join(root, git(root, "rev-parse", "--git-common-dir").rstrip("\r\n")))


def to_regex(glob):
    """`*` and `?` stay inside one folder, `**` crosses folders, and a plain folder name covers its contents."""
    g = glob[2:] if glob.startswith("./") else glob
    g = g.rstrip("/")
    out, i = "", 0
    while i < len(g):
        if g.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif g.startswith("**", i):
            out, i = out + ".*", i + 2
        elif g[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif g[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(g[i]), i + 1
    return re.compile(out + "(?:/.*)?", re.S)


def matches(path, globs):
    return any(to_regex(g).fullmatch(path) for g in globs)


def owners(path, plan):
    return [name for name, a in plan["agents"].items() if matches(path, a["owns"])]


def read_plan(root):
    try:
        with open(os.path.join(root, PLAN), "rb") as f:
            raw = f.read()
        plan = json.loads(raw.decode("utf-8-sig"))
    except OSError:
        raise Fail(f"no {PLAN} at {root}")
    except ValueError as e:
        raise Fail(f"{PLAN} is not valid JSON: {e}")

    def globs(value, where, required=False):
        if not isinstance(value, list) or (required and not value):
            raise Fail(f"{where} must be a {'non-empty ' if required else ''}list")
        for g in value:
            if not isinstance(g, str) or not g.strip("./ "):
                raise Fail(f"{where}: {g!r} is not a usable path")
            if "\\" in g or g.startswith("/") or ".." in g.split("/") or re.match(r"[A-Za-z]:", g):
                raise Fail(f"{where}: {g!r} must be relative to the repo root, with forward slashes")

    if not isinstance(plan, dict) or not isinstance(plan.get("agents"), dict) or not plan["agents"]:
        raise Fail(f'{PLAN} needs an "agents" object with at least one agent')
    for name, a in plan["agents"].items():
        if not isinstance(a, dict):
            raise Fail(f'agent "{name}" must be an object with an "owns" list')
        globs(a.get("owns"), f'"owns" of agent "{name}"', required=True)
    globs(plan.setdefault("frozen", []), '"frozen"')
    cmds = plan.setdefault("verify", [])
    if not isinstance(cmds, list) or not all(isinstance(c, str) and c.strip() for c in cmds):
        raise Fail('"verify" must be a list of commands')
    return plan, hashlib.sha256(raw).hexdigest()


def untracked(root):
    return set(filter(None, git(root, "ls-files", "-z", "--others", "--exclude-standard").split("\0")))


def changed_since(root, base):
    diff = git(root, "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff", base, "--")
    return set(filter(None, diff.split("\0"))) | untracked(root)


def digest(root, path):
    full = os.path.join(root, path)
    try:
        if os.path.islink(full):
            return "link:" + os.readlink(full)
        if os.path.isdir(full):
            return "folder"
        with open(full, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except FileNotFoundError:
        return None
    except OSError as e:
        raise Fail(f"cannot read {path}: {e}")


def back_up(root, dirty):
    """Copy uncommitted files aside, since git can't restore them. Returns the ones that were not copied."""
    folder = os.path.join(common_dir(root), BACKUPS)
    os.makedirs(folder, exist_ok=True)
    skipped = []
    for path, h in dirty.items():
        if h is None:
            continue  # already deleted, nothing to copy
        full = os.path.join(root, path)
        if os.path.islink(full) or not os.path.isfile(full) or os.path.getsize(full) > MAX_BACKUP:
            skipped.append(path)
        elif not os.path.exists(os.path.join(folder, h)):
            shutil.copyfile(full, os.path.join(folder, h))
    return skipped


def cmd_plan(root, args):
    plan, _ = read_plan(root)
    paths = set(filter(None, git(root, "ls-files", "-z").split("\0"))) | untracked(root)
    # Files that don't exist yet: try each glob as a path too, so src/** and src/new.py still collide.
    for globs in [a["owns"] for a in plan["agents"].values()] + [plan["frozen"]]:
        paths |= {g.removeprefix("./").rstrip("/").replace("**", "x").replace("*", "x").replace("?", "x")
                  for g in globs}
    problems = []
    for p in sorted(paths):
        who = owners(p, plan)
        if len(who) > 1:
            problems.append(f"{p}: owned by {' and '.join(who)}")
        if who and matches(p, plan["frozen"]):
            problems.append(f"{p}: frozen, but owned by {' and '.join(who)}")
    if problems:
        print("Plan has overlaps:")
        print("\n".join("  " + p for p in problems))
        return 1
    print(f"Plan OK: {len(plan['agents'])} agent(s), no overlaps found.")
    return 0


def cmd_snapshot(root, args):
    if cmd_plan(root, args):
        return 1
    _, plan_hash = read_plan(root)
    base = git(root, "rev-parse", "--verify", "HEAD").strip()
    dirty = {p: digest(root, p) for p in changed_since(root, base) if p != PLAN}
    skipped = back_up(root, dirty)
    data = {"base": base, "root": os.path.realpath(root), "plan": plan_hash, "dirty": dirty}
    with open(os.path.join(common_dir(root), SNAPSHOT), "w", encoding="utf-8") as f:
        json.dump(data, f)
    print(f"Snapshot taken at {base[:10]} with {len(dirty)} uncommitted file(s) recorded and backed up.")
    for p in skipped:
        print(f"  not backed up (a link, a folder, or over 20 MB): {p}")
    return 0


def cmd_check(root, args):
    target = toplevel(args.root) if args.root else root
    if common_dir(target) != common_dir(root):
        raise Fail(f"{target} is not a worktree of this repo")
    try:
        with open(os.path.join(common_dir(root), SNAPSHOT), encoding="utf-8") as f:
            snap = json.load(f)
    except (OSError, ValueError):
        raise Fail("no usable snapshot; run `snapshot` before launching agents")
    plan, plan_hash = read_plan(snap["root"])
    if args.agent and args.agent not in plan["agents"]:
        raise Fail(f'no agent "{args.agent}" in {PLAN}')

    # Uncommitted work recorded at the snapshot exists only in the folder it was taken in.
    dirty = snap["dirty"] if os.path.realpath(target) == snap["root"] else {}
    changed = [p for p in sorted(changed_since(target, snap["base"]) | set(dirty))
               if p != PLAN and not (p in dirty and digest(target, p) == dirty[p])]
    problems = []
    if plan_hash != snap["plan"]:
        problems.append(f"{PLAN}: changed since the snapshot")
    for p in changed:
        who = owners(p, plan)
        note = ""
        if p in dirty:
            note = " (had uncommitted work before the agents started"
            copy = os.path.join(common_dir(root), BACKUPS, dirty[p] or "-")
            note += f"; backup: {copy})" if os.path.isfile(copy) else ")"
        if matches(p, plan["frozen"]):
            problems.append(f"{p}: frozen{note}")
        elif not who:
            problems.append(f"{p}: owned by nobody{note}")
        elif len(who) > 1:
            problems.append(f"{p}: owned by {' and '.join(who)}{note}")
        elif args.agent and args.agent not in who:
            problems.append(f"{p}: belongs to {who[0]}, not {args.agent}{note}")
    print(f"{len(changed)} file(s) changed since the snapshot.")
    if problems:
        print("Outside the plan:")
        print("\n".join("  " + p for p in problems))
        return 1
    print("All changes are inside the plan. This says nothing about whether the code is right.")
    return 0


def cmd_verify(root, args):
    plan, _ = read_plan(root)
    if not plan["verify"]:
        raise Fail(f'{PLAN} has no "verify" commands')
    results = []
    for c in plan["verify"]:
        print(f"$ {c}", flush=True)
        results.append((c, subprocess.run(c, shell=True, cwd=root).returncode))
    print("\nResults:")
    for c, code in results:
        print(f"  {'pass' if code == 0 else 'FAIL'} (exit {code})  {c}")
    return int(any(code for _, code in results))


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("plan", cmd_plan), ("snapshot", cmd_snapshot), ("check", cmd_check), ("verify", cmd_verify)):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        if name == "check":
            p.add_argument("--agent", help="hold every change to this one agent's files")
            p.add_argument("--root", help="the agent's worktree (default: current repo)")
    args = ap.parse_args(argv)
    try:
        return args.fn(toplevel(os.getcwd()), args)
    except Fail as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
