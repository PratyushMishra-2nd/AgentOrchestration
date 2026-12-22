import json
import os
import subprocess
import sys
import time
import unittest

from helpers import PLAN, SCRIPT, SKILL, Repo, ownership


class Shared(Repo):
    def test_plan_overlaps(self):
        self.run_it("plan", want=0)
        self.plan({"agents": {"a": {"owns": ["src/**"]}, "b": {"owns": ["src/api/a.py"]}}})
        self.assertIn("a and b", self.run_it("plan", want=1))
        self.plan({"agents": {"a": {"owns": ["new/**"]}, "b": {"owns": ["new/later.py"]}}})
        self.assertIn("new/later.py", self.run_it("plan", want=1))
        self.plan({"agents": {"a": {"owns": ["lib/a*"]}, "b": {"owns": ["lib/*b"]}}})
        self.assertIn("both match lib/ab", self.run_it("plan", want=1))
        self.plan({"agents": {"a": {"owns": ["package.json"]}}, "frozen": ["package.json"]})
        self.assertIn("stay frozen", self.run_it("snapshot", want=0))
        self.write("package.json", "changed")
        self.assertIn("package.json: frozen", self.run_it("check", want=1))

    def test_bad_plans_are_errors(self):
        for bad in ([], {}, {"agents": {}}, {"agents": {"a": {}}}, {"agents": {"a": {"owns": "src"}}},
                    {"agents": {"a": {"owns": ["../x"]}}}, {"agents": {"a": {"owns": ["C:/x"]}}},
                    {"agents": {"a": {"owns": ["src\\x"]}}}, {"agents": {"a": {"owns": ["x"]}}, "verify": "x"},
                    {"agents": {"../a": {"owns": ["x"]}}}, {"agents": {"a": {"owns": ["x"]}}, "forzen": []},
                    {"agents": {"a": {"owns": ["x"]}}, "verify_timeout": 0}):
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
        self.run_it("restore", "notes.md", want=0)
        self.run_it("restore", "draft.txt", want=0)
        self.assertEqual(self.read("notes.md"), "user's draft\n")
        self.assertIn("0 file(s)", self.run_it("check", want=0))

    def test_plan_edit_is_reported(self):
        self.run_it("snapshot", want=0)
        self.plan({"agents": {"api": {"owns": ["src/**"]}}})
        self.assertIn("changed since the snapshot", self.run_it("check", want=1))

    def test_cannot_run(self):
        self.assertIn("snapshot", self.run_it("check", want=2))
        self.run_it("snapshot", want=0)
        self.assertIn("no agent", self.run_it("check", "--agent", "nope", want=2))
        self.assertIn("no worktree of its own", self.run_it("check", "--agent", "api", want=2))
        self.assertIn("already exists", self.run_it("snapshot", want=2))
        self.run_it("snapshot", "--replace", want=0)
        for bad in ("{", "[]", '{"base": 1}'):
            with open(self.state("orchestration-snapshot.json"), "w") as f:
                f.write(bad)
            self.assertIn("damaged", self.run_it("check", want=2))

    def test_unusual_repo_states(self):
        self.git("checkout", "-q", "-b", "other")
        self.write("notes.md", "other\n")
        self.git("commit", "-qam", "other")
        self.git("checkout", "-q", "-")
        self.write("notes.md", "main\n")
        self.git("commit", "-qam", "main")
        subprocess.run(["git", "merge", "other"], cwd=self.root, capture_output=True)  # stops on a conflict
        self.run_it("snapshot", want=0)
        self.assertIn("0 file(s)", self.run_it("check", want=0))
        self.write("notes.md", "resolved by an agent\n")
        self.assertIn("notes.md: owned by nobody", self.run_it("check", want=1))
        self.git("checkout", "-q", "--orphan", "empty", "-f")
        self.git("update-ref", "-d", "refs/heads/empty")
        self.assertIn("error:", self.run_it("snapshot", "--replace", want=2))

    def test_ignored_files_are_watched(self):
        self.write(".gitignore", ".env\nnode_modules/\nlocal/\ntmp/\n")
        self.git("add", ".gitignore")
        self.git("commit", "-qm", "ignore")
        self.write(".env", "KEY=1\n")
        self.write("local/deep/settings.ini", "a=1\n")
        self.plan({**PLAN, "unwatched": ["tmp"]})
        self.run_it("snapshot", want=0)
        for p in ("node_modules/x/index.js", "local/node_modules/y.js", "tmp/t"):
            self.write(p, "noise")
        self.run_it("check", want=0)
        self.write(".env", "KEY=2\n")
        self.write("local/deep/settings.ini", "a=2\n")
        self.write("local/new.ini", "x")
        out = self.run_it("check", want=1)
        for p in (".env", "local/deep/settings.ini", "local/new.ini"):
            self.assertIn(f"{p}: owned by nobody", out)
        self.run_it("restore", ".env", want=0)
        self.assertEqual(self.read(".env"), "KEY=1\n")

    def test_restore_keeps_the_version_it_replaces(self):
        self.write("notes.md", "draft\n")
        self.run_it("snapshot", want=0)
        self.write("notes.md", "agent text\n")
        saved = self.run_it("restore", "notes.md", want=0).split("saved at ")[1].strip()
        with open(saved, encoding="utf-8") as f:
            self.assertEqual(f.read(), "agent text\n")
        self.assertIn("use git", self.run_it("restore", "package.json", want=2))

    def test_snapshot_refuses_what_it_cannot_back_up(self):
        with open(os.path.join(self.root, "big.bin"), "wb") as f:
            f.truncate(ownership.MAX_BACKUP + 1)
        self.assertIn("big.bin", self.run_it("snapshot", want=1))
        self.run_it("check", want=2)
        self.run_it("snapshot", "--allow-unbacked", want=0)
        with open(os.path.join(self.root, "big.bin"), "ab") as f:
            f.write(b"x")
        self.assertIn("big.bin: owned by nobody", self.run_it("check", want=1))

    @unittest.skipIf(os.name == "nt", "needs POSIX links and file modes")
    def test_links_and_modes(self):
        os.symlink("a", os.path.join(self.root, "link"))
        self.write("tool.sh", "x")
        self.run_it("snapshot", want=0)
        os.unlink(os.path.join(self.root, "link"))
        os.symlink("b", os.path.join(self.root, "link"))
        os.chmod(os.path.join(self.root, "tool.sh"), 0o755)
        out = self.run_it("check", want=1)
        self.assertIn("link: owned by nobody", out)
        self.assertIn("tool.sh: owned by nobody", out)
        self.run_it("restore", "link", want=0)
        self.run_it("restore", "tool.sh", want=0)
        self.run_it("check", want=0)

    def test_parallel_snapshots_leave_a_usable_one(self):
        self.write("notes.md", "draft\n")
        runs = [subprocess.Popen([sys.executable, SCRIPT, "snapshot", "--replace"], cwd=self.root,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(4)]
        self.assertIn(0, [r.wait() for r in runs])
        self.run_it("check", want=0)

    def test_verify_reports_real_exit_codes(self):
        py = f'"{sys.executable}"'
        self.plan({**PLAN, "verify": [f'{py} -c "raise SystemExit(3)"', f'{py} -c "pass"']})
        out = self.run_it("verify", want=1)
        self.assertIn("FAIL (exit 3,", out)
        self.assertIn("pass (exit 0,", out)

    def test_verify_times_out_and_kills_children(self):
        child = "import time; time.sleep(4); open('late.txt', 'w')"
        self.write("hang.py", f"import subprocess, sys\nsubprocess.run([sys.executable, '-c', {child!r}])\n")
        self.plan({**PLAN, "verify_timeout": 1.5, "verify": [f'"{sys.executable}" hang.py', "echo next"]})
        start = time.monotonic()
        out = self.run_it("verify", want=1)
        self.assertIn("timed out", out)
        self.assertIn("pass (exit 0,", out)
        time.sleep(max(0, 6.5 - (time.monotonic() - start)))
        self.assertFalse(os.path.exists(os.path.join(self.root, "late.txt")), "the child process survived")
        with open(self.state("orchestration-report.json"), encoding="utf-8") as f:
            report = json.load(f)
        self.assertEqual([r["exit"] for r in report["results"]], [None, 0])
        self.assertTrue(report["finished"])

    def test_verify_refuses_an_edited_plan(self):
        self.plan({**PLAN, "verify": ["exit 1"]})
        self.run_it("snapshot", want=0)
        self.plan({**PLAN, "verify": ["echo fine"]})
        self.assertIn("changed since the snapshot", self.run_it("verify", want=2))

    def test_shipped_template_is_valid(self):
        with open(os.path.join(SKILL, "templates", "orchestration.json"), encoding="utf-8") as f:
            self.write("orchestration.json", f.read())
        self.run_it("plan", want=0)


if __name__ == "__main__":
    unittest.main()
