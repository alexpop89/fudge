import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from claude_projects import self_update
from claude_projects.installer import EVENTS

OURS = "/usr/bin/python3 /x/record_status.py"


class FakeGit:
    """Answers rev-parse HEAD with a scripted commit, and anything else as a clean, current checkout."""

    def __init__(self, sha):
        self.sha, self.calls = sha, []

    def __call__(self, *args):
        self.calls.append(args)
        if args == ("rev-parse", "HEAD"):
            return 0, self.sha
        if args[:2] == ("rev-list", "--count"):
            return 0, "0"
        return 0, ""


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
        await self.check(git)
        self.assertIn(("fetch", "--quiet"), git.calls)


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


if __name__ == "__main__":
    unittest.main()
