import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from claude_projects.claude_registry import ClaudeRegistry, panel_status, pid_alive, user_name

ENTRY = {"pid": 9308, "sessionId": "38185197", "cwd": "/p/pawpy", "name": "pawpy sleep fix",
         "nameSource": "user", "status": "busy"}


class ClaudeRegistryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.registry = ClaudeRegistry(self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def test_reads_the_entry_for_a_pid(self):
        (self.dir / "9308.json").write_text(json.dumps(ENTRY))
        self.assertEqual(self.registry.entry_for_pid(9308), ENTRY)

    def test_missing_corrupt_or_non_object_entries_are_empty(self):
        (self.dir / "2.json").write_text("{broken")
        (self.dir / "3.json").write_text("[1, 2]")
        for pid in (1, 2, 3):
            with self.subTest(pid=pid):
                self.assertEqual(self.registry.entry_for_pid(pid), {})

    def test_rejects_values_that_are_not_pids(self):
        (self.dir / "1.json").write_text(json.dumps(ENTRY))
        for value in (None, 0, -1, True, "9308", 9308.0):
            with self.subTest(value=value):
                self.assertEqual(self.registry.entry_for_pid(value), {})


class LiveSessionIdsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.alive = {100, 200}
        self.registry = ClaudeRegistry(self.dir, alive=lambda pid: pid in self.alive)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, entry):
        (self.dir / name).write_text(entry if isinstance(entry, str) else json.dumps(entry))

    def test_only_entries_whose_process_is_alive(self):
        self.write("100.json", {"sessionId": "live-1"})
        self.write("300.json", {"sessionId": "dead-1"})
        self.assertEqual(self.registry.live_session_ids(), {"live-1"})

    def test_skips_corrupt_unrelated_and_malformed_entries(self):
        self.write("100.json", "{broken")
        self.write("200.json", {"sessionId": 42})
        self.write("abc.json", {"sessionId": "not-a-pid"})
        self.write("100.abc123.key", {"sessionId": "a-key-file"})
        self.write("1.json", {"name": "no session id"})
        self.alive.update({1})
        self.assertEqual(self.registry.live_session_ids(), set())

    def test_live_entries_pair_each_running_pid_with_its_entry(self):
        self.write("100.json", {"sessionId": "live-1"})
        self.write("300.json", {"sessionId": "dead-1"})
        self.assertEqual(self.registry.live_entries(), [(100, {"sessionId": "live-1"})])

    def test_background_conversations_by_the_id_claude_attach_takes(self):
        sid = "38185197-ecb0-41dd-9ec7-1703134e950f"
        entry = {"sessionId": sid, "kind": "bg", "jobId": "38185197"}
        cases = {"100": entry, "200": dict(entry, sessionId=sid[::-1], jobId="x\rrm -rf ~"),
                 "201": dict(entry, jobId="11111111", spare=True), "202": dict(entry, jobId="22222222", kind="interactive")}
        for pid, case in cases.items():
            self.write(f"{pid}.json", case)
        self.alive.update({201, 202})
        self.assertEqual(self.registry.background(), {sid: "38185197"})
        self.assertEqual(self.registry.entry_for_job("38185197"), entry)
        for job in ("", "11111111"):
            self.assertEqual(self.registry.entry_for_job(job), {})

    def test_missing_directory_is_empty(self):
        self.assertEqual(ClaudeRegistry(self.dir / "nope", alive=lambda pid: True).live_session_ids(), set())


class PidAliveTest(unittest.TestCase):
    def test_signal_zero_outcomes(self):
        cases = ((None, True), (ProcessLookupError(), False), (PermissionError(), True), (OSError(), False))
        for outcome, expected in cases:
            with self.subTest(outcome=outcome), mock.patch("os.kill", side_effect=outcome) as kill:
                self.assertIs(pid_alive(4242), expected)
                kill.assert_called_once_with(4242, 0)


class PanelStatusTest(unittest.TestCase):
    def test_maps_registry_statuses(self):
        cases = {"busy": "working", "shell": "background", "waiting": "waiting", "idle": "idle", "compacting": None,
                 None: None}
        for status, expected in cases.items():
            with self.subTest(status=status):
                self.assertEqual(panel_status({"status": status}), expected)

    def test_missing_status(self):
        self.assertIsNone(panel_status({}))


class UserNameTest(unittest.TestCase):
    def test_only_user_chosen_names(self):
        cases = [(ENTRY, "pawpy sleep fix"), (dict(ENTRY, nameSource="derived"), ""),
                 (dict(ENTRY, name=None), ""), (dict(ENTRY, name=42), ""), ({}, "")]
        for entry, expected in cases:
            with self.subTest(entry=entry):
                self.assertEqual(user_name(entry), expected)


if __name__ == "__main__":
    unittest.main()
