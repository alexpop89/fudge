import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from claude_projects.installer import (EVENTS, HOOK_COMMAND, INSTALL_DIR, SHIM, add_hooks, missing_events, remove_hooks,
                                       update_settings)

OURS = "/usr/bin/python3 /x/record_status.py"
ITERM = "/Users/me/.config/iterm2/cc-status"


def iterm_settings():
    group = {"hooks": [{"command": ITERM, "type": "command"}]}
    return {"theme": "dark", "hooks": {"Stop": [dict(group)], "PreCompact": [dict(group)]}}


def commands(settings, event):
    return [hook["command"] for group in settings["hooks"].get(event, []) for hook in group["hooks"]]


class AddHooksTest(unittest.TestCase):
    def test_adds_ours_to_every_event_after_existing_hooks(self):
        settings = add_hooks(iterm_settings(), OURS)
        self.assertEqual(commands(settings, "Stop"), [ITERM, OURS])
        self.assertTrue(all(commands(settings, event)[-1] == OURS for event in EVENTS))
        self.assertEqual(commands(settings, "PreCompact"), [ITERM])

    def test_is_idempotent(self):
        once = add_hooks(iterm_settings(), OURS)
        self.assertEqual(add_hooks(json.loads(json.dumps(once)), OURS), once)

    def test_listens_for_subagents_starting_and_stopping(self):
        self.assertLessEqual({"SubagentStart", "SubagentStop"}, set(EVENTS))

    def test_reports_which_events_still_lack_our_hook(self):
        settings = add_hooks(iterm_settings(), OURS)
        settings["hooks"]["SubagentStop"] = []
        self.assertEqual(missing_events(settings, OURS), ["SubagentStop"])
        self.assertEqual(missing_events(add_hooks(settings, OURS), OURS), [])

    def test_works_on_empty_settings(self):
        self.assertEqual(set(add_hooks({}, OURS)["hooks"]), set(EVENTS))


class RemoveHooksTest(unittest.TestCase):
    def test_removes_only_ours_and_restores_original(self):
        self.assertEqual(remove_hooks(add_hooks(iterm_settings(), OURS), OURS), iterm_settings())

    def test_settings_without_hooks(self):
        self.assertEqual(remove_hooks({"theme": "dark"}, OURS), {"theme": "dark"})


class UpdateSettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "settings.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_backs_up_then_writes_valid_json(self):
        original = json.dumps(iterm_settings())
        self.path.write_text(original)
        with mock.patch.object(time, "time", return_value=1.0):  # a second change in the same second: same backup name
            update_settings(self.path, add_hooks, OURS)
            update_settings(self.path, add_hooks, OURS)
        backups = list(Path(self.tmp.name).glob("settings.json.bak-claude-projects-*"))
        self.assertEqual([backup.read_text() for backup in backups], [original])
        self.assertEqual(commands(json.loads(self.path.read_text()), "Stop"), [ITERM, OURS])

    def test_creates_missing_file_without_backup(self):
        update_settings(self.path, add_hooks, OURS)
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), ["settings.json"])

    def test_a_linked_settings_file_stays_a_link(self):
        real = Path(self.tmp.name) / "dotfiles.json"
        real.write_text(json.dumps(iterm_settings()))
        self.path.symlink_to(real)
        update_settings(self.path, add_hooks, OURS)
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(commands(json.loads(real.read_text()), "Stop"), [ITERM, OURS])

    def test_a_write_that_fails_leaves_the_file_as_it_was_and_nothing_beside_it(self):
        original = json.dumps(iterm_settings())
        self.path.write_text(original)
        with mock.patch.object(os, "replace", side_effect=OSError("busy")), self.assertRaises(OSError):
            update_settings(self.path, add_hooks, OURS)
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), ["settings.json"])
        self.assertEqual(self.path.read_text(), original)


class InstallTargetsTest(unittest.TestCase):
    def test_hook_command_points_at_the_real_script(self):
        self.assertTrue(HOOK_COMMAND.startswith("/usr/bin/python3 "))
        self.assertTrue((INSTALL_DIR / "record_status.py").is_file())

    def test_shim_is_valid_python_that_loads_this_install(self):
        compile(SHIM, "claude_projects.py", "exec")
        self.assertIn(repr(str(INSTALL_DIR)), SHIM)


if __name__ == "__main__":
    unittest.main()
