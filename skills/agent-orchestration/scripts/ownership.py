#!/usr/bin/env python3
"""Keep delegated agents inside the files they were given, and record evidence of what was checked.

  ownership.py plan                               validate orchestration.json, prove no two agents can collide
  ownership.py snapshot [--worktrees]             record and back up the starting state, before launching agents
                                                  (--worktrees: also create one git worktree per agent)
  ownership.py check [--agent NAME] [--root DIR]  list changes outside the plan
  ownership.py accept NAME                        bring an agent's worktree changes in, only if all are its own
  ownership.py verify                             run the plan's verify commands, with timeouts and logs
  ownership.py restore PATH                       put back a file that was uncommitted at the snapshot

Exit codes: 0 clean, 1 problems found, 2 cannot run (bad plan, no snapshot, not a git repo).

This catches accidents. It is not a sandbox: an agent with a shell can write anywhere its user can.
"""
import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import deque

PLAN = "orchestration.json"
# All state lives in the git folder, so it is never committed and all worktrees share it.
SNAPSHOT = "orchestration-snapshot.json"
BACKUPS = "orchestration-backups"  # named by content hash
LOGS = "orchestration-logs"
REPORT = "orchestration-report.json"
LOCK = "orchestration.lock"
LOCK_WAIT = 60
MAX_BACKUP = 20 * 1024 * 1024
DEFAULT_TIMEOUT = 600
# Git-ignored paths that tools rewrite all the time. Other ignored files, such as .env, are watched.
NOISE = ["**/" + n for n in (
    "node_modules", "__pycache__", ".venv", "venv", "dist", "build", "out", "target", "coverage", ".next", ".nuxt",
    ".turbo", ".cache", ".gradle", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", ".idea", ".vs",
    ".coverage", ".DS_Store", "*.pyc", "*.log", "*.tsbuildinfo")]


class Fail(Exception):
    pass


# ---------------------------------------------------------------- git and files

def git_bytes(root, *args, stdin=None, env=None):
    try:
        r = subprocess.run(["git", "-C", root, *args], capture_output=True, input=stdin,
                           env={**os.environ, **env} if env else None)
    except OSError as e:
        raise Fail(f"cannot run git: {e}")
    if r.returncode:
        raise Fail(f"git {args[0]} failed: {r.stderr.decode('utf-8', 'replace').strip()}")
    return r.stdout


def git(root, *args, **kw):
    return os.fsdecode(git_bytes(root, *args, **kw))


def git_paths(root, *args, **kw):
    return set(filter(None, git(root, *args, **kw).split("\0")))


def toplevel(path):
    return git(path, "rev-parse", "--show-toplevel").rstrip("\r\n")


def common_dir(root):
    return os.path.realpath(os.path.join(root, git(root, "rev-parse", "--git-common-dir").rstrip("\r\n")))


def write_json(path, data):
    """Replace the file in one step, so an interrupted or parallel run can't leave half a file."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix="orchestration-tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


@contextlib.contextmanager
def locked(root):
    """Let one command at a time change the snapshot. The system drops the lock if the process dies."""
    with open(os.path.join(common_dir(root), LOCK), "a+b") as f:
        if os.name == "nt":
            import msvcrt

            def take():
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)

            def drop():
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            def take():
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)

            def drop():
                fcntl.flock(f, fcntl.LOCK_UN)
        deadline = time.monotonic() + LOCK_WAIT
        while True:
            try:
                take()
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise Fail(f"another ownership.py command has been running for over {LOCK_WAIT}s; try again later")
                time.sleep(0.1)
        try:
            yield
        finally:
            drop()


def digest(root, path):
    """Content plus the executable bit. None if the file doesn't exist."""
    full = os.path.join(root, path)
    try:
        if os.path.islink(full):
            return "link:" + os.readlink(full)
        if os.path.isdir(full):
            return "folder"
        h = hashlib.sha256()
        with open(full, "rb") as f:
            while block := f.read(1 << 20):
                h.update(block)
        return h.hexdigest() + ("+x" if os.name != "nt" and os.stat(full).st_mode & 0o100 else "")
    except FileNotFoundError:
        return None
    except OSError as e:
        raise Fail(f"cannot read {path}: {e}")


# ---------------------------------------------------------------- globs

def tokens(glob):
    """`*` and `?` stay inside one folder, `**` crosses folders, and a plain folder name covers its contents."""
    g = glob.removeprefix("./").rstrip("/")
    i = 0
    while i < len(g):
        if g.startswith("**/", i):
            yield "folders"
            i += 3
        elif g.startswith("**", i):
            yield "anything"
            i += 2
        else:
            yield {"*": "star", "?": "one"}.get(g[i], ("char", g[i]))
            i += 1


def to_regex(glob):
    parts = {"folders": "(?:.*/)?", "anything": ".*", "star": "[^/]*", "one": "[^/]"}
    return re.compile("".join(parts[t] if isinstance(t, str) else re.escape(t[1]) for t in tokens(glob))
                      + "(?:/.*)?", re.S)


def matches(path, globs):
    return any(to_regex(g).fullmatch(path) for g in globs)


def automaton(glob):
    """The same language as to_regex, as (moves, skips, final states). A move is (test, next state)."""
    moves, skips, s = {0: []}, {}, 0

    def new():
        moves[len(moves)] = []
        return len(moves) - 1

    for t in tokens(glob):
        if t == "star":
            moves[s].append(("not/", s))
        elif t == "anything":
            moves[s].append(("any", s))
        elif t == "folders":
            loop, end = new(), new()
            skips.setdefault(s, []).extend([loop, end])
            moves[loop] += [("any", loop), ("/", end)]
            s = end
            continue
        else:
            n = new()
            moves[s].append(("not/" if t == "one" else t[1], n))
            s = n
            continue
        n = new()
        skips.setdefault(s, []).append(n)
        s = n
    inside = new()
    moves[s].append(("/", inside))
    moves[inside].append(("any", inside))
    return moves, skips, {s, inside}


def collision(glob_a, glob_b):
    """A short path both globs match, or None if no path can match both. Exact, not a sample."""
    (ma, ea, fa), (mb, eb, fb) = automaton(glob_a), automaton(glob_b)
    literals = {t[1] for g in (glob_a, glob_b) for t in tokens(g) if not isinstance(t, str)} - {"/"}
    # Any character neither glob names behaves like any other, so one stand-in is enough.
    other = next(c for c in "xyzabcdefghijklmnopqrstuvw" + "".join(map(chr, range(0xE000, 0xF000)))
                 if c not in literals)
    alphabet = [other, *sorted(literals), "/"]

    def allows(test, c):
        return test == "any" or (c != "/" if test == "not/" else test == c)

    start = (0, 0, True)  # the third part is "at the start of a name": rules out //, /x and x/
    came_from, queue = {start: None}, deque([start])
    while queue:
        state = queue.popleft()
        a, b, fresh = state
        if a in fa and b in fb and not fresh:
            path = []
            while came_from[state]:
                state, c = came_from[state]
                path.append(c)
            return "".join(reversed(path))
        # appendleft: skips read no character, so they must be explored before longer paths
        for nxt in [(n, b, fresh) for n in ea.get(a, [])] + [(a, n, fresh) for n in eb.get(b, [])]:
            if nxt not in came_from:
                came_from[nxt] = (state, "")
                queue.appendleft(nxt)
        for c in alphabet:
            if c == "/" and fresh:
                continue
            for ta, na in ma[a]:
                if allows(ta, c):
                    for tb, nb in mb[b]:
                        nxt = (na, nb, c == "/")
                        if allows(tb, c) and nxt not in came_from:
                            came_from[nxt] = (state, c)
                            queue.append(nxt)
    return None


# ---------------------------------------------------------------- plan and snapshot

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
    unknown = set(plan) - {"agents", "frozen", "unwatched", "verify", "verify_timeout"}
    if unknown:
        raise Fail(f"{PLAN}: unknown key(s) {', '.join(sorted(unknown))}")
    for name, a in plan["agents"].items():
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
            raise Fail(f'agent name "{name}" may only use letters, digits, - and _')
        if not isinstance(a, dict):
            raise Fail(f'agent "{name}" must be an object with an "owns" list')
        globs(a.get("owns"), f'"owns" of agent "{name}"', required=True)
    globs(plan.setdefault("frozen", []), '"frozen"')
    globs(plan.setdefault("unwatched", []), '"unwatched"')
    cmds = plan.setdefault("verify", [])
    if not isinstance(cmds, list) or not all(isinstance(c, str) and c.strip() for c in cmds):
        raise Fail('"verify" must be a list of commands')
    limit = plan.setdefault("verify_timeout", DEFAULT_TIMEOUT)
    if isinstance(limit, bool) or not isinstance(limit, (int, float)) or limit <= 0:
        raise Fail('"verify_timeout" must be a number of seconds')
    return plan, hashlib.sha256(raw).hexdigest()


def read_snapshot(root):
    path = os.path.join(common_dir(root), SNAPSHOT)
    try:
        with open(path, encoding="utf-8") as f:
            snap = json.load(f)
        shape = {"base": str, "root": str, "plan": str, "dirty": dict, "ignored": dict, "worktrees": dict,
                 "accepted": dict}
        if not all(isinstance(snap[k], t) for k, t in shape.items()):
            raise ValueError
    except FileNotFoundError:
        raise Fail("no snapshot; run `snapshot` before launching agents")
    except (OSError, ValueError, KeyError, TypeError):
        raise Fail(f"the snapshot is damaged or from another version: {path}\n"
                   "Changes since it was taken can't be checked. Review them by hand, then `snapshot --replace`.")
    return snap


def changed_since(root, base):
    return (git_paths(root, "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff", base, "--")
            | git_paths(root, "ls-files", "-z", "--others", "--exclude-standard"))


def ignored_files(root, plan):
    skip = [to_regex(g) for g in NOISE + plan["unwatched"]]

    def noisy(p):
        return any(r.fullmatch(p) for r in skip)

    # --directory lists a fully ignored folder as one entry, so node_modules is never walked.
    found = set()
    for p in git_paths(root, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory"):
        if noisy(p.rstrip("/")):
            continue
        if not p.endswith("/"):
            found.add(p)
            continue
        for folder, subs, files in os.walk(os.path.join(root, p)):
            rel = os.path.relpath(folder, root).replace(os.sep, "/")
            subs[:] = [s for s in subs if s != ".git" and not noisy(f"{rel}/{s}")]
            found |= {f"{rel}/{f}" for f in files if not noisy(f"{rel}/{f}")}
    return found


def backup_path(root, h):
    return os.path.join(common_dir(root), BACKUPS, h.removesuffix("+x"))


def back_up(root, path, h):
    """Copy a file git can't restore. Returns False if it can't be backed up."""
    if h is None or h.startswith("link:"):
        return True  # nothing to copy; a link's target is already in the snapshot
    full, copy = os.path.join(root, path), backup_path(root, h)
    if h == "folder" or os.path.getsize(full) > MAX_BACKUP:
        return False
    if not os.path.exists(copy):
        os.makedirs(os.path.dirname(copy), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(copy))  # readable by this user only
        os.close(fd)
        shutil.copyfile(full, tmp)
        os.replace(tmp, copy)
    return True


def discard_worktree(root, path):
    """Remove a worktree this run just created. Returns False if something is left."""
    # Not `git worktree remove` on the full folder: on Windows it can follow links a checkout hook made and empty
    # their targets. rmtree removes links without following them, then git only has to forget the entry.
    shutil.rmtree(path, ignore_errors=True)
    if os.path.lexists(path):
        return False
    with contextlib.suppress(Fail):  # git may have already forgotten it
        git(root, "worktree", "remove", "--force", path)
    return True


def agent_tree(tree, base):
    """Store the worktree's current state as a git tree, without touching the agent's own index."""
    with tempfile.TemporaryDirectory() as tmp:
        env = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
        git(tree, "read-tree", base, env=env)
        git(tree, "add", "-A", env=env)
        return git(tree, "write-tree", env=env).strip()


def outside_plan(changed, plan, agent=None, notes=None):
    problems = []
    for p in sorted(changed):
        who, note = owners(p, plan), (notes or {}).get(p, "")
        if p == PLAN or matches(p, plan["frozen"]):
            problems.append(f"{p}: frozen{note}")
        elif not who:
            problems.append(f"{p}: owned by nobody{note}")
        elif len(who) > 1:
            problems.append(f"{p}: owned by {' and '.join(who)}{note}")
        elif agent and agent not in who:
            problems.append(f"{p}: belongs to {who[0]}, not {agent}{note}")
    return problems


def show(title, lines):
    if lines:
        if title:
            print(title)
        print("\n".join("  " + line for line in lines))


# ---------------------------------------------------------------- commands

def cmd_plan(root, args):
    plan, _ = read_plan(root)
    fold = subprocess.run(["git", "-C", root, "config", "--type=bool", "core.ignorecase"],
                          capture_output=True, text=True).stdout.strip() == "true"
    names, problems, notes = list(plan["agents"]), [], []

    def meet(globs_a, globs_b):
        for a in globs_a:
            for b in globs_b:
                hit = collision(a.lower(), b.lower()) if fold else collision(a, b)
                if hit:
                    return f'"{a}" and "{b}" both match {hit}'

    for i, a in enumerate(names):
        for b in names[i + 1:]:
            hit = meet(plan["agents"][a]["owns"], plan["agents"][b]["owns"])
            if hit:
                problems.append(f"{a} and {b}: {hit}")
        hit = meet(plan["agents"][a]["owns"], plan["frozen"])
        if hit:
            notes.append(f"{a}: {hit}")
    if problems:
        show("Two agents could change the same file:", problems)
        return 1
    print(f"Plan OK: {len(names)} agent(s), and no path can belong to two of them.")
    show("Frozen files inside an agent's area stay frozen:", notes)
    if len(names) > 1 and not plan["verify"]:
        print('Warning: no "verify" commands, so nothing will test that the parts work together.')
    return 0


def cmd_snapshot(root, args):
    if cmd_plan(root, args):
        return 1
    plan, plan_hash = read_plan(root)
    root = os.path.realpath(root)
    state = common_dir(root)
    if os.path.exists(os.path.join(state, SNAPSHOT)) and not args.replace:
        raise Fail("a snapshot already exists, and a new one would accept every change made since. "
                   "If that run is finished, use `snapshot --replace`.")
    base = git(root, "rev-parse", "--verify", "HEAD").strip()
    dirty = {p: digest(root, p) for p in changed_since(root, base) if p != PLAN}
    ignored = {p: digest(root, p) for p in ignored_files(root, plan)}
    if args.worktrees:
        unseen = [p for p in sorted(dirty) if owners(p, plan)]
        if unseen:
            show("Worktrees start from the last commit, so agents would not see this work. Commit it first:", unseen)
            return 1
    lost = [p for p, h in sorted(dirty.items()) if not back_up(root, p, h)]
    if lost and not args.allow_unbacked:
        show("No snapshot taken. These uncommitted files can't be backed up (a folder with its own git repo, or over "
             "20 MB):", lost)
        print("Commit or move them, or accept the risk with --allow-unbacked.")
        return 1
    show("Not backed up:", lost + [f"{p} (ignored by git)" for p, h in sorted(ignored.items())
                                   if not back_up(root, p, h)])
    trees = {}
    if args.worktrees:
        trees = {n: os.path.join(root + ".agents", base[:8], n) for n in plan["agents"]}
        for path in trees.values():
            if os.path.exists(path):
                raise Fail(f"{path} already exists; remove that worktree first")
    try:
        for path in trees.values():
            git(root, "worktree", "add", "--detach", path, base)
        write_json(os.path.join(state, SNAPSHOT), {
            "base": base, "root": root, "plan": plan_hash, "dirty": dirty, "ignored": ignored, "worktrees": trees,
            "accepted": {}})
    except BaseException:
        # All worktrees or none: a leftover one would block the next try.
        show("Could not remove:", [p for p in trees.values() if not discard_worktree(root, p)])
        raise
    print(f"Snapshot taken at {base[:10]}: {len(dirty)} uncommitted and {len(ignored)} git-ignored file(s) recorded.")
    show("Worktrees, one per agent:", [f"{n}: {p}" for n, p in trees.items()])
    return 0


def agent_changes(snap, plan, agent, tree):
    """What the agent's worktree holds now: its git tree, the changed paths, and those outside the plan."""
    if not os.path.isdir(tree):
        raise Fail(f"no worktree at {tree}")
    if common_dir(tree) != common_dir(snap["root"]):
        raise Fail(f"{tree} is not a worktree of this repo")
    if os.path.realpath(tree) == snap["root"]:
        raise Fail(f"{agent} has no worktree of its own, so its changes can't be told apart. Use `check` instead")
    now = agent_tree(tree, snap["base"])
    raw = git(tree, "diff-tree", "-r", "-z", "--no-renames", snap["base"], now).split("\0")
    entries = dict(zip(raw[1::2], raw[0::2]))
    problems = outside_plan(entries, plan, agent)
    problems += [f"{p}: is a separate git repo" for p, meta in sorted(entries.items())
                 if "160000" in meta.split()[1]]
    return now, sorted(entries), problems


def cmd_check(root, args):
    snap = read_snapshot(root)
    main = snap["root"]
    plan, plan_hash = read_plan(main)
    problems = [f"{PLAN}: changed since the snapshot"] if plan_hash != snap["plan"] else []
    if args.root and not args.agent:
        raise Fail("--root needs --agent")
    if args.agent:
        if args.agent not in plan["agents"]:
            raise Fail(f'no agent "{args.agent}" in {PLAN}')
        tree = toplevel(args.root) if args.root else snap["worktrees"].get(args.agent, main)
        _, changed, more = agent_changes(snap, plan, args.agent, tree)
        problems += more
    else:
        before = {**snap["ignored"], **snap["dirty"]}
        # A file can move between ignored and not ignored, so compare both sets together.
        now = changed_since(main, snap["base"]) | ignored_files(main, plan) | set(before)
        changed = [p for p in now if p != PLAN and not (p in before and digest(main, p) == before[p])]
        notes = {}
        for p in changed:
            if p in before:
                kind = "had uncommitted work" if p in snap["dirty"] else "ignored by git"
                saved = before[p] and (before[p].startswith("link:") or os.path.isfile(backup_path(main, before[p])))
                notes[p] = f" ({kind} at the snapshot{'; undo with `restore`' if saved else ''})"
        problems += outside_plan(changed, plan, notes=notes)
    print(f"{len(changed)} file(s) changed since the snapshot{':' if changed else '.'}")
    show("", sorted(changed))
    waiting = [n for n in snap["worktrees"] if n not in snap["accepted"]]
    if waiting and not args.agent:
        print(f"Not accepted yet: {', '.join(waiting)}")
    if problems:
        show("Outside the plan:", problems)
        return 1
    print("All changes are inside the plan. This says nothing about whether the code is right.")
    return 0


def cmd_accept(root, args):
    snap = read_snapshot(root)
    main = snap["root"]
    plan, plan_hash = read_plan(main)
    if plan_hash != snap["plan"]:
        raise Fail(f"{PLAN} changed since the snapshot, so ownership can't be trusted")
    if args.name not in snap["worktrees"]:
        raise Fail(f'"{args.name}" has no worktree; use `snapshot --worktrees`')
    now, changed, problems = agent_changes(snap, plan, args.name, snap["worktrees"][args.name])
    if problems:
        show(f"Rejected. Nothing from {args.name} was brought in:", problems)
        return 1
    since = snap["accepted"].get(args.name, snap["base"])
    # The patch comes from the same stored tree that was just checked, so later edits can't slip in.
    patch = git_bytes(main, "diff-tree", "-r", "-p", "--binary", "--full-index", "--no-renames", "--no-ext-diff",
                      "--no-textconv", "--no-color", "--src-prefix=a/", "--dst-prefix=b/", since, now)
    if not patch:
        print(f"Nothing new from {args.name}.")
    else:
        try:
            git_bytes(main, "apply", "--whitespace=nowarn", "-", stdin=patch)  # all or nothing
        except Fail as e:
            try:  # an earlier accept may have been stopped after applying, before it was recorded
                git_bytes(main, "apply", "--check", "--reverse", "-", stdin=patch)
            except Fail:
                print(f"Rejected. {args.name}'s changes don't apply, so nothing was brought in:\n{e}")
                return 1
            print(f"{args.name}'s changes were already here.")
        print(f"Accepted {len(changed)} file(s) from {args.name}, uncommitted in {main}:")
        print("\n".join("  " + p for p in changed))
    snap["accepted"][args.name] = now
    write_json(os.path.join(common_dir(main), SNAPSHOT), snap)
    return 0


def run_limited(command, cwd, log, seconds):
    """Run a command and everything it starts. Returns its exit code, or None if it ran out of time."""
    group = {} if os.name == "nt" else {"start_new_session": True}
    p = subprocess.Popen(command, shell=True, cwd=cwd, stdin=subprocess.DEVNULL, stdout=log,
                         stderr=subprocess.STDOUT, **group)

    def stop():
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        p.wait()

    try:
        return p.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        stop()
        return None
    except BaseException:
        stop()
        raise


def cmd_verify(root, args):
    plan, plan_hash = read_plan(root)
    if not plan["verify"]:
        raise Fail(f'{PLAN} has no "verify" commands')
    state = common_dir(root)
    if os.path.exists(os.path.join(state, SNAPSHOT)) and read_snapshot(root)["plan"] != plan_hash:
        raise Fail(f"{PLAN} changed since the snapshot, so its commands may not be the ones you approved")
    os.makedirs(os.path.join(state, LOGS), exist_ok=True)
    results = []
    report = {"started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "head": git(root, "rev-parse", "HEAD").strip(),
              "finished": False, "results": results}
    write_json(os.path.join(state, REPORT), report)
    for i, c in enumerate(plan["verify"], 1):
        print(f"$ {c}", flush=True)
        path, t = os.path.join(state, LOGS, f"verify-{i}.log"), time.monotonic()
        with open(path, "wb") as log:
            code = run_limited(c, root, log, plan["verify_timeout"])
        results.append({"command": c, "exit": code, "seconds": round(time.monotonic() - t, 1), "log": path})
        write_json(os.path.join(state, REPORT), report)
        with open(path, "rb") as log:
            log.seek(max(0, os.path.getsize(path) - 4000))
            tail = log.read().decode("utf-8", "replace").rstrip()
        print(tail if code != 0 else "\n".join(tail.splitlines()[-5:]))
    report["finished"] = True
    write_json(os.path.join(state, REPORT), report)
    print("Results:")
    for r in results:
        how = f"timed out after {plan['verify_timeout']}s" if r["exit"] is None else f"exit {r['exit']}"
        print(f"  {'pass' if r['exit'] == 0 else 'FAIL'} ({how}, {r['seconds']}s)  {r['command']}")
    print(f"Report and full output: {os.path.join(state, REPORT)}")
    return int(any(r["exit"] != 0 for r in results))


def cmd_restore(root, args):
    snap = read_snapshot(root)
    main, path = snap["root"], args.path.replace("\\", "/").removeprefix("./")
    before = {**snap["ignored"], **snap["dirty"]}
    if path not in before:
        raise Fail(f"{path} was not uncommitted or git-ignored at the snapshot; use git to restore it")
    old, now, full = before[path], digest(main, path), os.path.join(main, path)
    if old == now:
        print(f"{path} is unchanged since the snapshot.")
        return 0
    if old is None:
        raise Fail(f"{path} was already deleted at the snapshot; delete it yourself if you want that back")
    link = old.startswith("link:")
    if old == "folder" or not (link or os.path.isfile(backup_path(main, old))):
        raise Fail(f"there is no backup of {path}")
    if not back_up(main, path, now):
        raise Fail(f"the current {path} is too big to back up, or a folder; move it away first")
    os.makedirs(os.path.dirname(full), exist_ok=True)
    if link:
        if now is not None:
            os.unlink(full)
        os.symlink(old.removeprefix("link:"), full)
    else:
        mode = os.stat(full).st_mode if now and not now.startswith("link:") else None
        tmp = full + ".orchestration-restore"
        shutil.copyfile(backup_path(main, old), tmp)
        if os.name != "nt":
            os.chmod(tmp, ((mode or 0o644) & 0o666) | (0o111 if old.endswith("+x") else 0))
        os.replace(tmp, full)
    print(f"Restored {path}.")
    if now and not now.startswith("link:"):
        print(f"The version it replaced is saved at {backup_path(main, now)}")
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        return p

    add("plan", cmd_plan)
    p = add("snapshot", cmd_snapshot)
    p.add_argument("--worktrees", action="store_true", help="create one git worktree per agent")
    p.add_argument("--replace", action="store_true", help="discard the previous snapshot")
    p.add_argument("--allow-unbacked", action="store_true", help="continue if some files can't be backed up")
    p = add("check", cmd_check)
    p.add_argument("--agent", help="hold this agent's worktree to its own files")
    p.add_argument("--root", help="the worktree, if `snapshot --worktrees` didn't create it")
    add("accept", cmd_accept).add_argument("name", help="agent name")
    add("verify", cmd_verify)
    add("restore", cmd_restore).add_argument("path", help="path relative to the repo root")
    args = ap.parse_args(argv)
    try:
        root = toplevel(os.getcwd())
        with locked(root) if args.fn in (cmd_snapshot, cmd_accept, cmd_restore) else contextlib.nullcontext():
            return args.fn(root, args)
    except Fail as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
