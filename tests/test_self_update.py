import asyncio
import contextlib
import fcntl
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from claude_projects import self_update
from claude_projects.installer import EVENTS, INSTALL_DIR, LAUNCH_SCRIPT

OURS = "/usr/bin/python3 /x/record_status.py"
ROOT = Path(__file__).resolve().parents[1]


class FakeGit:
    """Answers rev-parse HEAD with each scripted commit in turn, then the last one from there on (a scripted
    exception is raised), and anything else as a clean, current checkout."""

    def __init__(self, *heads):
        self.heads, self.calls = list(heads), []

    def __call__(self, *args):
        self.calls.append(args)
        if args == ("rev-parse", "HEAD"):
            return 0, self._next_head()
        if args[:2] == ("rev-list", "--count"):
            return 0, "0"
        return 0, ""

    def _next_head(self):
        answer = self.heads.pop(0) if len(self.heads) > 1 else self.heads[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


class CheckOnceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.marker = Path(self.tmp.name) / ".auto-update"
        self.restarts = []

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def restart(self):
        self.restarts.append(True)

    async def check(self, git, started="abc"):
        with mock.patch.object(self_update, "AUTO_UPDATE", self.marker):
            await self_update.check_once(git, started, self.restart)

    async def test_restarts_onto_new_code_whether_pulled_or_committed_here(self):
        await self.check(FakeGit("def"))
        self.assertEqual(self.restarts, [True])

    async def test_same_code_keeps_running(self):
        await self.check(FakeGit("abc"))
        self.assertEqual(self.restarts, [])

    async def test_pulls_only_when_opted_in(self):
        git = FakeGit("abc")
        await self.check(git)
        self.assertNotIn(("fetch", "--quiet"), git.calls)
        self.marker.touch()
        os.utime(self.marker, (0, 0))  # a fresh file says a check just began
        await self.check(git)
        self.assertIn(("fetch", "--quiet"), git.calls)
        git.calls.clear()
        await self.check(git)
        self.assertNotIn(("fetch", "--quiet"), git.calls)


class ClaimTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.marker = Path(self.tmp.name) / ".auto-update"
        self.marker.touch()
        patched = mock.patch.object(self_update, "AUTO_UPDATE", self.marker)
        patched.start()
        self.addCleanup(patched.stop)

    def test_one_check_per_interval(self):
        ahead = time.time() + self_update.UPDATE_SECONDS
        for name, began in (("long ago", 0), ("ahead of now: the clock moved back", ahead)):
            with self.subTest(name):
                os.utime(self.marker, (began, began))
                self.assertEqual([self_update.claim_check(), self_update.claim_check()], [True, False])

    def test_leaves_the_check_to_a_process_claiming_it_right_now(self):
        os.utime(self.marker, (0, 0))
        with open(self.marker) as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            self.assertFalse(self_update.claim_check())
        self.assertEqual(self.marker.stat().st_mtime, 0)


class PaneCheckTest(unittest.TestCase):
    def check_from_pane(self, claimed):
        hooks = mock.Mock(side_effect=ValueError)  # settings Fudge can't use: the check has already started by then
        with mock.patch.multiple(self_update, claim_check=lambda: claimed, ensure_hooks=hooks), \
                mock.patch.object(subprocess, "Popen") as popen, self.assertRaises(ValueError):
            self_update.check_from_pane()
        return popen

    def test_a_claimed_check_runs_where_no_closed_terminal_ends_it_and_is_never_waited_for(self):
        popen = self.check_from_pane(claimed=True)
        nowhere = dict.fromkeys(("stdin", "stdout", "stderr"), subprocess.DEVNULL)
        self.assertEqual(popen.call_args.kwargs, dict(nowhere, start_new_session=True, cwd=INSTALL_DIR))
        self.assertEqual(popen.return_value.method_calls, [])

    def test_a_check_someone_else_has_starts_nothing(self):
        self.check_from_pane(claimed=False).assert_not_called()


class FollowTest(unittest.TestCase):
    def test_tells_its_restart_once_new_code_landed_even_after_a_failing_check(self):
        # F-BRAC-002: the real check_once, so the git and the starting commit the loop hands it are pinned too
        git = FakeGit("abc", OSError("no git"), "def")
        # Only the two checks' waits are instant. The watcher outlives the test asleep in its third, real wait, so no
        # git call is in flight when the run exits.
        instant, sleep = iter((0, 0)), asyncio.sleep
        hooks = mock.Mock(side_effect=ValueError)  # settings Fudge can't read: never the end of the checks
        with mock.patch.multiple(self_update, AUTO_UPDATE=ROOT / "no-such-file", Git=lambda folder: git,
                                 ensure_hooks=hooks), \
                mock.patch.object(asyncio, "sleep", lambda seconds: sleep(next(instant, seconds))), \
                self.assertLogs(level="ERROR") as logged:
            self.assertTrue(self_update.watch_for_updates().wait(2))
        hooks.assert_called_once_with()
        self.assertEqual([record.getMessage() for record in logged.records], ["Fudge could not check for updates"])


class KeepCurrentTest(unittest.IsolatedAsyncioTestCase):
    async def test_the_script_restarts_only_when_its_check_says_so(self):
        server = object()
        with mock.patch.object(self_update, "follow") as follow, mock.patch.object(self_update, "restart") as restart:
            await self_update.keep_current(server)
            restart.assert_not_called()
            await follow.call_args.args[0]()
        restart.assert_awaited_once_with(server)

    async def test_a_restart_frees_the_port_launches_the_script_and_ends(self):
        server = mock.AsyncMock()
        # both stood in: the one would start the real script, the other end the tests
        with mock.patch.object(subprocess, "Popen") as popen, mock.patch.object(os, "_exit") as ended:
            await self_update.restart(server)
        server.close.assert_awaited_once_with()
        popen.assert_called_once_with(LAUNCH_SCRIPT)
        ended.assert_called_once_with(0)


class ReleaseTest(unittest.TestCase):
    def test_every_release_reaches_plugin_installs(self):
        # A version in either file pins installs to it: Claude Code updates the pane only when the version changes
        manifest = json.loads((ROOT / "plugin/.claude-plugin/plugin.json").read_text())
        catalog = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())["plugins"]
        listed = next(entry for entry in catalog if entry["name"] == "fudge")
        self.assertNotIn("version", manifest)
        self.assertNotIn("version", listed)


class EnsureHooksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = Path(self.tmp.name) / "settings.json"

    def tearDown(self):
        self.tmp.cleanup()

    def backups(self):
        return list(Path(self.tmp.name).glob("settings.json.bak-*"))

    def test_registers_events_an_update_added_keeping_a_backup(self):
        self.settings.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": OURS}]}]}}))
        self_update.ensure_hooks(self.settings, OURS)
        hooks = json.loads(self.settings.read_text())["hooks"]
        self.assertEqual(set(hooks), set(EVENTS))
        self.assertEqual(len(self.backups()), 1)

    def test_leaves_complete_settings_untouched(self):
        complete = {"hooks": {event: [{"hooks": [{"type": "command", "command": OURS}]}] for event in EVENTS}}
        self.settings.write_text(json.dumps(complete))
        self_update.ensure_hooks(self.settings, OURS)
        self.assertEqual(self.backups(), [])

    def test_never_installs_and_never_writes_over_settings_it_cannot_use(self):
        ours = [{"hooks": [{"type": "command", "command": OURS}]}]
        half, odd = ({"hooks": dict({"Stop": ours}, **more)} for more in ({}, {"SessionEnd": {}}))
        for name, text, writable in (("no hook of ours", '{"theme": "dark"}', True), ("unparsable", "{", True),
                                     ("not an object", "[]", True), ("oddly shaped", json.dumps(odd), True),
                                     ("read-only", json.dumps(half), False)):
            with self.subTest(name), mock.patch.object(os, "access", return_value=writable):
                self.settings.write_text(text)
                with contextlib.suppress(Exception):
                    self_update.ensure_hooks(self.settings, OURS)
                self.assertEqual((self.settings.read_text(), self.backups()), (text, []))
        self.settings.unlink()
        self_update.ensure_hooks(self.settings, OURS)
        self.assertFalse(self.settings.exists())


if __name__ == "__main__":
    unittest.main()
