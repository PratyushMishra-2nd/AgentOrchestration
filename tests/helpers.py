import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(HERE, "..", "skills", "agent-orchestration")
SCRIPT = os.path.join(SKILL, "scripts", "ownership.py")
sys.path.insert(0, os.path.dirname(SCRIPT))
import ownership  # noqa: E402

PLAN = {"agents": {"api": {"owns": ["src/api/**"]}, "ui": {"owns": ["src/ui"]}}, "frozen": ["package.json"]}


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, "repo")
        self.tree = os.path.join(tmp.name, "tree")
        os.mkdir(self.root)
        self.git("init", "-q")
        for k, v in (("user.email", "t@example.com"), ("user.name", "t"), ("core.autocrlf", "false")):
            self.git("config", k, v)
        for p in ("src/api/a.py", "src/ui/u.py", "package.json", "notes.md"):
            self.write(p, "start\n")
        self.git("add", ".")
        self.git("commit", "-qm", "start")
        self.plan(PLAN)

    def git(self, *args, cwd=None):
        subprocess.run(["git", *args], cwd=cwd or self.root, check=True, capture_output=True)

    def write(self, path, text, root=None):
        full = os.path.join(root or self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def read(self, path):
        with open(os.path.join(self.root, path), encoding="utf-8", newline="") as f:
            return f.read()

    def plan(self, plan):
        self.write("orchestration.json", json.dumps(plan))

    def run_it(self, *args, want, cwd=None):
        r = subprocess.run([sys.executable, SCRIPT, *args], cwd=cwd or self.root, capture_output=True,
                           text=True, encoding="utf-8")
        self.assertEqual(r.returncode, want, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def state(self, name):
        return os.path.join(self.root, ".git", name)
