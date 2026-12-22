import json
import os
import unittest

from helpers import Repo


class Worktrees(Repo):
    def test_worktree_holds_agent_to_its_files(self):
        self.write("notes.md", "user's draft\n")
        self.run_it("snapshot", want=0)
        self.git("worktree", "add", "-q", self.tree)
        self.write("src/api/a.py", "new\n", root=self.tree)
        self.run_it("check", "--agent", "api", "--root", self.tree, want=0)
        self.write("src/ui/u.py", "new\n", root=self.tree)
        self.assertIn("belongs to ui, not api", self.run_it("check", "--agent", "api", "--root", self.tree, want=1))

    def start(self):
        self.run_it("snapshot", "--worktrees", want=0)
        with open(self.state("orchestration-snapshot.json"), encoding="utf-8") as f:
            return json.load(f)["worktrees"]

    def test_accept_brings_in_owned_changes(self):
        self.write("notes.md", "user's draft\n")
        trees = self.start()
        self.write("src/api/a.py", "new\n", root=trees["api"])
        self.write("src/api/b é.py", "added", root=trees["api"])
        self.git("add", "-A", cwd=trees["api"])
        self.git("commit", "-qm", "agent commit", cwd=trees["api"])
        os.remove(os.path.join(trees["ui"], "src/ui/u.py"))
        with open(os.path.join(trees["ui"], "src/ui/i.bin"), "wb") as f:
            f.write(bytes(range(256)))
        self.assertIn("Not accepted yet: api, ui", self.run_it("check", want=0))
        self.run_it("accept", "api", want=0)
        self.run_it("accept", "ui", want=0)
        self.assertEqual(self.read("src/api/a.py"), "new\n")
        self.assertEqual(self.read("src/api/b é.py"), "added")
        self.assertFalse(os.path.exists(os.path.join(self.root, "src/ui/u.py")))
        with open(os.path.join(self.root, "src/ui/i.bin"), "rb") as f:
            self.assertEqual(f.read(), bytes(range(256)))
        self.assertEqual(self.read("notes.md"), "user's draft\n")
        self.assertIn("4 file(s)", self.run_it("check", want=0))

    def test_accept_rejects_strays_and_brings_in_nothing(self):
        tree = self.start()["api"]
        self.write("src/api/a.py", "new\n", root=tree)
        for stray, why in (("package.json", "frozen"), ("src/ui/u.py", "belongs to ui"), ("x.txt", "nobody"),
                           ("orchestration.json", "frozen")):
            self.write(stray, "stray", root=tree)
            self.assertIn(why, self.run_it("accept", "api", want=1))
        self.assertEqual(self.read("src/api/a.py"), "start\n")
        self.assertIn("0 file(s)", self.run_it("check", want=0))

    def test_accept_again_after_a_fix(self):
        tree = self.start()["api"]
        self.write("src/api/a.py", "one\n", root=tree)
        self.run_it("accept", "api", want=0)
        self.write("src/api/a.py", "two\n", root=tree)
        self.run_it("accept", "api", want=0)
        self.assertEqual(self.read("src/api/a.py"), "two\n")
        self.assertIn("Nothing new", self.run_it("accept", "api", want=0))

    def test_accept_never_overwrites_edits_in_the_main_folder(self):
        tree = self.start()["api"]
        self.write("src/api/a.py", "agent\n", root=tree)
        self.write("src/api/other.py", "agent\n", root=tree)
        self.write("src/api/a.py", "user\n")
        self.assertIn("don't apply", self.run_it("accept", "api", want=1))
        self.assertEqual(self.read("src/api/a.py"), "user\n")
        self.assertFalse(os.path.exists(os.path.join(self.root, "src/api/other.py")))

    def test_accept_with_crlf_checkout(self):
        self.git("config", "core.autocrlf", "true")
        self.write("src/api/a.py", "one\r\ntwo\r\n")
        self.git("add", "src")
        self.git("commit", "-qm", "crlf")
        tree = self.start()["api"]
        self.write("src/api/a.py", "one\r\n2\r\n", root=tree)
        self.run_it("accept", "api", want=0)
        self.assertEqual(self.read("src/api/a.py").split(), ["one", "2"])

    def test_diverged_worktree_is_measured_from_the_snapshot(self):
        tree = self.start()["api"]
        self.git("checkout", "-q", "--orphan", "other", cwd=tree)
        self.write("src/api/a.py", "new\n", root=tree)
        self.git("add", "-A", cwd=tree)
        self.git("commit", "-qm", "unrelated history", cwd=tree)
        self.assertIn("1 file(s)", self.run_it("check", "--agent", "api", want=0))

    def test_uncommitted_work_an_agent_needs_blocks_worktrees(self):
        self.write("src/api/a.py", "draft\n")
        self.assertIn("Commit it first", self.run_it("snapshot", "--worktrees", want=1))

    def test_edit_to_main_folder_from_a_worktree_agent_is_found(self):
        self.start()
        self.write("package.json", "sneaky")
        self.assertIn("package.json: frozen", self.run_it("check", want=1))


if __name__ == "__main__":
    unittest.main()
