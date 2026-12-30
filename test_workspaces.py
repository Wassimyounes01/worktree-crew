"""All Git operations run in disposable, local fixtures."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

from workspaces import execute, git


class Worktrees(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "fixture repo"
        self.root.mkdir()
        git(self.root, "init", "--quiet")
        (self.root / "example").write_text("before")
        (self.root / ".gitignore").write_text("ignored\n")
        self.commit()

    def commit(self, repo=None):
        repo = repo or self.root
        git(repo, "add", ".")
        git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "commit", "--no-gpg-sign", "-qm", "fixture")

    def run_cli(self, action):
        out = subprocess.check_output([sys.executable, "-B", str(Path(__file__).with_name("workspaces.py")),
                                       action, "--repo", str(self.root), "--run", "trial", "--workers", "3"])
        return json.loads(out)

    def test_cli(self):
        created = self.run_cli("create")
        self.assertEqual(len(set(created["workers"])), 3)
        for path in map(Path, created["workers"]):
            self.assertFalse(path.is_relative_to(self.root))
            self.assertEqual(git(path, "rev-parse", "--abbrev-ref", "HEAD"), "HEAD")
            self.assertEqual(git(path, "rev-parse", "HEAD"), created["base"])
        with self.assertRaises(FileExistsError):
            execute("create", self.root, "trial")
        self.assertEqual(self.run_cli("inspect")["status"], "unchanged")
        self.assertEqual(self.run_cli("finish")["status"], "finished")
        self.assertTrue(Path(created["receipt"]).exists())
        self.assertFalse(any(Path(p).exists() for p in created["workers"]))
        with self.assertRaises(ValueError):
            execute("finish", self.root, "trial")

    def test_reject(self):
        for run in ("../trial", "abc/def", r"..\trial", "", "."):
            with self.assertRaises(ValueError):
                execute("create", self.root, run)
        with self.assertRaises(ValueError):
            execute("create", self.root, "extra", 4)
        (self.root / "example").write_text("pending")
        with self.assertRaises(ValueError):
            execute("create", self.root, "dirty")

    def test_changed_base(self):
        started = execute("create", self.root, "base")
        (self.root / "example").write_text("new base")
        self.commit()
        for action in ("inspect", "finish"):
            with self.assertRaises(ValueError):
                execute(action, self.root, "base")
        self.assertTrue(all(Path(p).exists() for p in started["workers"]))

    def test_missing_reflog_policy(self):
        git(self.root, "config", "core.logAllRefUpdates", "false")
        with self.assertRaisesRegex(ValueError, "disables reflogs"):
            execute("create", self.root, "logs")

    def test_dirty_base_untracked(self):
        (self.root / "notes").write_text("new")
        with self.assertRaises(ValueError):
            execute("create", self.root, "dirty")
        self.assertEqual((self.root / "notes").read_text(), "new")

    def test_hidden_edit(self):
        data = execute("create", self.root, "hidden")
        a, b = map(Path, data["workers"])
        git(b, "update-index", "--assume-unchanged", "example")
        (b / "example").write_text("only here")
        self.assertFalse(git(b, "status", "--porcelain"))
        with self.assertRaises(ValueError):
            execute("finish", self.root, "hidden")
        self.assertEqual((b / "example").read_text(), "only here")
        self.assertEqual((a / "example").read_text(), "before")

    def test_unexpected_file_outside_workers(self):
        data = execute("create", self.root, "drift")
        path = Path(data["receipt"]).parent / "other"
        path.write_text("extra")
        with self.assertRaises(ValueError):
            execute("finish", self.root, "drift")
        self.assertEqual(path.read_text(), "extra")
        self.assertTrue(all(Path(p).exists() for p in data["workers"]))

    def test_preserve_all(self):
        for run in ("ignored", "edited", "committed", "receipt", "moved", "locked", "empty"):
            with self.subTest(run=run):
                data = execute("create", self.root, run)
                a, b = map(Path, data["workers"])
                if run == "receipt":
                    data["workers"][0] = str(self.root)
                    Path(data["receipt"]).write_text(json.dumps(data))
                elif run == "ignored":
                    (b / "ignored").write_text("precious")
                elif run == "locked":
                    git(self.root, "worktree", "lock", b)
                elif run == "empty":
                    (b / "empty").mkdir()
                else:
                    (b / "example").write_text("precious")
                    if run in ("committed", "moved"):
                        self.commit(b)
                    if run == "moved":
                        git(b, "checkout", "--detach", data["base"])
                with self.assertRaises(ValueError):
                    execute("finish", self.root, run)
                self.assertEqual((a / "example").read_text(), "before")
                self.assertEqual((self.root / "example").read_text(), "before")
                self.assertTrue(b.exists())
                if run == "ignored":
                    self.assertEqual((b / "ignored").read_text(), "precious")


if __name__ == "__main__":
    unittest.main()
