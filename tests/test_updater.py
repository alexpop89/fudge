"""Against real throwaway git repositories: a bare 'GitHub', your install, and another clone that pushes."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from claude_projects.updater import Git, head, pull


def run(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


class GitTest(unittest.TestCase):
    def test_runs_git_in_its_own_session_with_no_terminal_input(self):
        # F-BRAC-001: a terminal's Ctrl-C or hang-up never reaches git mid-merge, and git can't prompt over the view
        with mock.patch("claude_projects.updater.subprocess.run") as ran:
            Git(Path("."))("rev-parse", "HEAD")
        passed = ran.call_args.kwargs
        self.assertEqual((passed.get("start_new_session"), passed.get("stdin")), (True, subprocess.DEVNULL))


class PullTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.origin, self.install, self.other = base / "origin.git", base / "install", base / "other"
        run(base, "init", "-q", "--bare", "-b", "master", str(self.origin))
        run(base, "clone", "-q", str(self.origin), str(self.other))
        self.commit(self.other, "README.md", "v1")
        run(self.other, "push", "-q", "origin", "master")
        run(base, "clone", "-q", str(self.origin), str(self.install))
        self.git = Git(self.install)

    def tearDown(self):
        self.tmp.cleanup()

    def commit(self, repo, name, text):
        (repo / name).write_text(text)
        run(repo, "add", name)
        run(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", text)

    def push_update(self, text="v2"):
        self.commit(self.other, "README.md", text)
        run(self.other, "push", "-q", "origin", "master")

    def test_fast_forwards_to_what_was_pushed(self):
        before = head(self.git)
        self.push_update()
        self.assertEqual(pull(self.git), "updated")
        self.assertNotEqual(head(self.git), before)
        self.assertEqual((self.install / "README.md").read_text(), "v2")

    def test_nothing_new_changes_nothing(self):
        self.assertEqual(pull(self.git), "current")

    def test_never_touches_uncommitted_edits(self):
        self.push_update()
        (self.install / "README.md").write_text("my edit")
        self.assertEqual(pull(self.git), "local changes")
        self.assertEqual((self.install / "README.md").read_text(), "my edit")

    def test_never_touches_commits_you_have_not_pushed(self):
        self.push_update()
        self.commit(self.install, "notes.md", "mine")
        self.assertEqual(pull(self.git), "unpushed commits")

    def test_a_folder_without_an_upstream_or_a_network_is_left_alone(self):
        run(self.install, "remote", "set-url", "origin", str(Path(self.tmp.name) / "gone.git"))
        self.assertEqual(pull(self.git), "fetch failed")
        plain = Path(self.tmp.name) / "plain"
        plain.mkdir()
        self.assertEqual(pull(Git(plain)), "not a git checkout")


if __name__ == "__main__":
    unittest.main()
