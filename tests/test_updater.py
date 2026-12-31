"""Against real throwaway git repositories: a bare 'GitHub', your install, and another clone that pushes."""
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from claude_projects import updater
from claude_projects.updater import Git, head, pull

ROOT = Path(__file__).resolve().parents[1]
_PATIENCE = 20  # seconds for the pane's detached check to move a scratch install


def run(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


class GitTest(unittest.TestCase):
    def test_runs_git_in_its_own_session_with_no_terminal_input(self):
        # F-BRAC-001: a terminal's Ctrl-C or hang-up never reaches git mid-merge, and git can't prompt over the view
        # or in a dialog
        with mock.patch.dict(os.environ, GIT_ASKPASS="an-editors-dialog"), \
                mock.patch("claude_projects.updater.subprocess.run") as ran:
            Git(Path("."))("rev-parse", "HEAD")
        passed = ran.call_args.kwargs
        self.assertEqual((passed.get("start_new_session"), passed.get("stdin")), (True, subprocess.DEVNULL))
        self.assertEqual(passed.get("env"), dict(os.environ, GIT_ASKPASS="", SSH_ASKPASS_REQUIRE="never"))


class Upstream(unittest.TestCase):
    """The three repositories, with one version pushed and installed. It has no tests."""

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

    def push_update(self, text="v2", name="README.md"):
        self.commit(self.other, name, text)
        run(self.other, "push", "-q", "origin", "master")


class PullTest(Upstream):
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

    def test_moves_its_own_folder_whatever_repository_the_terminal_names(self):
        another = Path(self.tmp.name) / "another"
        run(self.tmp.name, "clone", "-q", str(self.origin), str(another))
        self.push_update()
        with mock.patch.dict(os.environ, GIT_DIR=str(another / ".git"), GIT_WORK_TREE=str(another)):
            self.assertEqual(pull(self.git), "updated")
        self.assertEqual([(folder / "README.md").read_text() for folder in (self.install, another)], ["v2", "v1"])

    def test_git_gives_up_on_a_silent_server_before_it_is_killed(self):
        limit, seconds = (int(self.git("config", f"http.{name}")[1] or 0) for name in ("lowSpeedLimit", "lowSpeedTime"))
        self.assertGreater(limit, 0)
        self.assertTrue(0 < seconds < updater._TIMEOUT, seconds)


class PaneInstallTest(Upstream):
    """The install is this checkout's own code, run as the Claude Code pane runs it, in a home of its own."""

    def setUp(self):
        super().setUp()
        code = self.other / "claude_projects"
        shutil.copytree(ROOT / "claude_projects", code, ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("fudge", ".gitignore"):
            shutil.copy(ROOT / name, self.other / name)
        run(self.other, "add", "-A")
        self.push_update()
        pull(self.git)
        self.home = Path(self.tmp.name) / "home"
        self.settings = self.home / ".claude" / "settings.json"
        self.settings.parent.mkdir(parents=True)

    def pane(self):
        return subprocess.run(["/usr/bin/python3", str(self.install / "fudge"), "--json"], capture_output=True, text=True,
                              env={"HOME": str(self.home), "PATH": os.environ["PATH"]}, timeout=30)

    def installed_on_one_event(self):
        ours = f"/usr/bin/python3 {shlex.quote(str(self.install.resolve() / 'record_status.py'))}"
        self.settings.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": ours}]}]}}))

    def wait_for_head(self, sha):
        end = time.monotonic() + _PATIENCE
        while head(self.git) != sha:
            self.assertLess(time.monotonic(), end, "the pane's check never moved the install")
            time.sleep(0.05)

    def push_a_broken_list_then_its_fix_with_a_new_event(self):
        snapshot, desktop, installer = ((ROOT / "claude_projects" / name).read_text()
                                        for name in ("pane_snapshot.py", "desktop.py", "installer.py"))
        broken = 'raise RuntimeError("an update broke the list")\n'
        self.commit(self.other, "claude_projects/desktop.py", broken)  # which the list imports too
        self.push_update(broken, "claude_projects/pane_snapshot.py")
        pull(self.git)
        self.commit(self.other, "claude_projects/installer.py", installer.replace("EVENTS = (", 'EVENTS = ("NewEvent", '))
        self.commit(self.other, "claude_projects/desktop.py", desktop)
        self.push_update(snapshot, "claude_projects/pane_snapshot.py")

    def test_a_list_broken_by_an_update_still_lets_in_its_fix_whose_new_event_the_next_run_registers(self):
        # The guard for every install: this checkout's own code must be able to fetch its successor, for once a release
        # that can't is running, nothing else will. Never trim it.
        self.push_a_broken_list_then_its_fix_with_a_new_event()
        self.installed_on_one_event()
        (self.install / ".auto-update").touch()
        os.utime(self.install / ".auto-update", (0, 0))
        self.assertNotEqual(self.pane().returncode, 0)
        self.wait_for_head(head(Git(self.other)))
        done = self.pane()  # which also gives the detached check time to end before its folder goes
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("projects", json.loads(done.stdout))
        self.assertIn("NewEvent", json.loads(self.settings.read_text())["hooks"])

    def test_a_settings_file_it_cannot_read_never_costs_the_pane_its_list(self):
        self.settings.write_text("{")
        done = self.pane()
        self.assertEqual((done.returncode, done.stderr, self.settings.read_text()), (0, "", "{"))


if __name__ == "__main__":
    unittest.main()
