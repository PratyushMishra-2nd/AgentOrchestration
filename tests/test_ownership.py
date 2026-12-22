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


class Globs(unittest.TestCase):
    def test_matching(self):
        for glob, path, want in [
            ("src/**", "src/a/b.py", True), ("src/*", "src/a.py", True), ("src", "src/a/b.py", True),
            ("src/", "src/a.py", True), ("./src/**", "src/a.py", True), ("**/x.py", "x.py", True),
            ("**/x.py", "a/b/x.py", True), ("*.py", "a.py", True), ("*.py", "d/a.py", False),
            ("src", "src2/a.py", False), ("a.py", "axpy", False), ("a?.py", "a/.py", False),
            ("app/[id]/page.tsx", "app/[id]/page.tsx", True), ("app/[id]/page.tsx", "app/i/page.tsx", False),
        ]:
            with self.subTest(glob=glob, path=path):
                self.assertEqual(ownership.matches(path, [glob]), want)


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

    def plan(self, plan):
        self.write("orchestration.json", json.dumps(plan))

    def run_it(self, *args, want, cwd=None):
        r = subprocess.run([sys.executable, SCRIPT, *args], cwd=cwd or self.root, capture_output=True,
                           text=True, encoding="utf-8")
        self.assertEqual(r.returncode, want, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def test_plan_overlaps(self):
        self.run_it("plan", want=0)
        self.plan({"agents": {"a": {"owns": ["src/**"]}, "b": {"owns": ["src/api/a.py"]}}})
        self.assertIn("a and b", self.run_it("plan", want=1))
        self.plan({"agents": {"a": {"owns": ["new/**"]}, "b": {"owns": ["new/later.py"]}}})
        self.assertIn("new/later.py", self.run_it("plan", want=1))
        self.plan({"agents": {"a": {"owns": ["package.json"]}}, "frozen": ["package.json"]})
        self.assertIn("frozen", self.run_it("snapshot", want=1))

    def test_bad_plans_are_errors(self):
        for bad in ([], {}, {"agents": {}}, {"agents": {"a": {}}}, {"agents": {"a": {"owns": "src"}}},
                    {"agents": {"a": {"owns": ["../x"]}}}, {"agents": {"a": {"owns": ["C:/x"]}}},
                    {"agents": {"a": {"owns": ["src\\x"]}}}, {"agents": {"a": {"owns": ["x"]}}, "verify": "x"}):
            with self.subTest(bad=bad):
                self.plan(bad)
                self.assertIn("error:", self.run_it("plan", want=2))
        self.write("orchestration.json", "{")
        self.run_it("plan", want=2)

    def test_clean_run_including_commits(self):
        self.run_it("snapshot", want=0)
        self.write("src/api/a.py", "new\n")
        self.git("add", "src")
        self.git("commit", "-qm", "agent")
        self.write("src/ui/new file é.py", "x")
        self.assertIn("2 file(s)", self.run_it("check", want=0))

    def test_strays_are_found(self):
        self.run_it("snapshot", want=0)
        self.write("package.json", "changed")
        self.write("stray.txt", "x")
        self.git("rm", "-q", "notes.md")
        self.git("commit", "-qm", "agent deletes a file")
        out = self.run_it("check", want=1, cwd=os.path.join(self.root, "src"))
        for text in ("package.json: frozen", "stray.txt: owned by nobody", "notes.md: owned by nobody"):
            self.assertIn(text, out)

    def test_move_out_of_owned_folder(self):
        self.run_it("snapshot", want=0)
        self.git("mv", "src/api/a.py", "moved.py")
        self.assertIn("moved.py: owned by nobody", self.run_it("check", want=1))

    def test_users_uncommitted_work(self):
        self.write("notes.md", "user's draft\n")
        self.write("draft.txt", "user's new file\n")
        self.run_it("snapshot", want=0)
        self.assertIn("0 file(s)", self.run_it("check", want=0))
        self.git("checkout", "--", "notes.md")  # an agent throws the draft away
        os.remove(os.path.join(self.root, "draft.txt"))
        out = self.run_it("check", want=1)
        self.assertIn("notes.md: owned by nobody (had uncommitted work", out)
        self.assertIn("draft.txt: owned by nobody (had uncommitted work", out)
        copies = [line.split("backup: ")[1].rstrip(")") for line in out.splitlines() if "backup: " in line]
        texts = []
        for c in copies:
            with open(c, encoding="utf-8") as f:
                texts.append(f.read())
        self.assertEqual(sorted(texts), ["user's draft\n", "user's new file\n"])

    def test_plan_edit_is_reported(self):
        self.run_it("snapshot", want=0)
        self.plan({"agents": {"api": {"owns": ["src/**"]}}})
        self.assertIn("changed since the snapshot", self.run_it("check", want=1))

    def test_worktree_holds_agent_to_its_files(self):
        self.write("notes.md", "user's draft\n")
        self.run_it("snapshot", want=0)
        self.git("worktree", "add", "-q", self.tree)
        self.write("src/api/a.py", "new\n", root=self.tree)
        self.run_it("check", "--agent", "api", "--root", self.tree, want=0)
        self.write("src/ui/u.py", "new\n", root=self.tree)
        self.assertIn("belongs to ui, not api", self.run_it("check", "--agent", "api", "--root", self.tree, want=1))

    def test_cannot_run(self):
        self.assertIn("snapshot", self.run_it("check", want=2))
        self.run_it("snapshot", want=0)
        self.assertIn("no agent", self.run_it("check", "--agent", "nope", want=2))

    def test_verify_reports_real_exit_codes(self):
        py = f'"{sys.executable}"'
        self.plan({**PLAN, "verify": [f'{py} -c "raise SystemExit(3)"', f'{py} -c "pass"']})
        out = self.run_it("verify", want=1)
        self.assertIn("FAIL (exit 3)", out)
        self.assertIn("pass (exit 0)", out)

    def test_shipped_template_is_valid(self):
        with open(os.path.join(SKILL, "templates", "orchestration.json"), encoding="utf-8") as f:
            self.write("orchestration.json", f.read())
        self.run_it("plan", want=0)


if __name__ == "__main__":
    unittest.main()
