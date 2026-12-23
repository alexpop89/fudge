import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from claude_projects.hook import handle
from claude_projects.pins import PinStore
from claude_projects.status_store import StatusStore
from tests.support import cli_user, end_notice, write_transcript

OLD = "38185197-ecb0-41dd-9ec7-1703134e950f"
NEW = "5c1f0a6e-2b77-4a4b-9d3f-8e2c6b1a7f20"
RESUMED = "9b0d2c51-5f4e-4f55-8a53-0c0e2a7f1d11"
ENV = {"CLAUDE_PID": "4242"}
RECORD = {"type": "shell", "transcript": "/t/old.jsonl"}
SHELLS = {"b1": RECORD}


def start(session_id, source="clear", transcript="/t/new.jsonl"):
    return {"hook_event_name": "SessionStart", "session_id": session_id, "source": source, "transcript_path": transcript}


def end(session_id, reason="clear"):
    return {"hook_event_name": "SessionEnd", "session_id": session_id, "reason": reason}


SHELL = {"hook_event_name": "PostToolUse", "session_id": OLD, "tool_name": "Bash", "transcript_path": "/t/old.jsonl",
         "tool_response": {"backgroundTaskId": "b1"}}


class ClearHandOverTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def fresh_store(self, name):
        self.root = Path(self.tmp.name) / name
        return StatusStore(self.root)

    def assert_nothing_carried(self):
        self.assertEqual([path for path in self.root.rglob("b1.json") if path.parent.name != OLD], [])
        self.assertEqual(list(self.root.glob("cleared/*")), [])

    def test_carries_nothing_unless_a_clear_of_the_same_process_handed_it_over(self):
        cases = {
            "no process id": ({}, [end(OLD), start(NEW)]),
            "a process id that is not a number": ({"CLAUDE_PID": "12x"}, [end(OLD), start(NEW)]),
            "ended for another reason": (ENV, [end(OLD, "logout"), start(NEW)]),
            "another start came first": (ENV, [end(OLD), start(RESUMED, "resume"), start(NEW)]),
            "the ending session has no id": (ENV, [end(None), start(NEW)]),
        }
        for case, (env, events) in cases.items():
            with self.subTest(case):
                store = self.fresh_store(case)
                for payload in [SHELL, *events]:
                    handle(payload, env, store)
                self.assert_nothing_carried()

    def test_a_hand_over_that_does_not_read_as_one_carries_nothing(self):
        cases = {
            "not a dict": ([OLD], NEW),
            "names no session": ({"shells": SHELLS}, NEW),
            "names the new session": ({"session_id": NEW, "shells": SHELLS}, NEW),
            "shells is not a dict": ({"session_id": OLD, "shells": ["b1"]}, NEW),
            "a shell is not a record": ({"session_id": OLD, "shells": {"b1": "shell"}}, NEW),
            "a task id the store cannot name": ({"session_id": OLD, "shells": {"../b1": RECORD}}, NEW),
            "the new session has no id": ({"session_id": OLD, "shells": SHELLS}, None),
        }
        for case, (handed, new) in cases.items():
            with self.subTest(case):
                store = self.fresh_store(case)
                handle(SHELL, ENV, store)
                handle(end(OLD), ENV, store)
                (self.root / "cleared" / "4242.json").write_text(json.dumps(handed))
                handle(start(new), ENV, store)
                self.assert_nothing_carried()

    def test_a_start_that_names_no_transcript_leaves_the_shell_its_old_one(self):
        store = StatusStore(self.root)
        for payload in (SHELL, end(OLD), start(NEW, transcript=None)):
            handle(payload, ENV, store)
        self.assertEqual(store.child(NEW).read("b1")["transcript"], "/t/old.jsonl")


MOVED = {"type": "continued-in", "sessionId": OLD, "continuedInSessionId": NEW}


class MovedHandOverTest(unittest.TestCase):
    """OLD was moved to the background as NEW, and then its own process ends."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.store = StatusStore(self.dir / "status")

    def tearDown(self):
        self.tmp.cleanup()

    def shell(self, key, task_id, transcript):
        self.store.child(key).write(task_id, {"type": "shell", "transcript": transcript})

    def end_old(self, *records, env=ENV):
        transcript = str(write_transcript(self.dir, OLD, records))
        handle(dict(end(OLD, "prompt_input_exit"), transcript_path=transcript), env, self.store)
        return transcript

    def test_a_pin_goes_over_too_and_one_that_cannot_be_saved_costs_nothing_else(self):
        # F-FBC-CR-001: in the file the panels read under the hook's HOME
        env, pins = dict(ENV, HOME=str(self.dir)), PinStore(self.dir / ".local" / "state" / "claude-projects" / "pins.json")
        self.end_old(cli_user(), MOVED, env=env)
        self.assertEqual(pins.ids(), set())
        pins.set(OLD, True)
        self.shell(OLD, "b1", "/t/old.jsonl")
        self.store.write(OLD, {"status": "idle"})
        with mock.patch("claude_projects.pins._save", side_effect=PermissionError):
            self.end_old(cli_user(), MOVED, env=env)
        self.assertEqual((self.store.read(OLD), list(self.store.child(NEW).records()), pins.ids()), (None, ["b1"], {OLD}))
        self.end_old(cli_user(), MOVED, env=env)
        self.assertEqual(pins.ids(), {OLD, NEW})

    def test_running_shells_and_builds_go_on_under_the_new_id_before_the_old_one_is_forgotten(self):
        old = str(self.dir / "-Users-me-p-pawpy" / f"{OLD}.jsonl")
        for task_id in ("running", "ended", "known"):
            self.shell(OLD, task_id, old)
        self.shell(NEW, "known", "/t/its-own.jsonl")
        self.store.child("builds").child(OLD).write(RESUMED, {"type": "build"})
        self.store.write(OLD, {"status": "idle"})
        self.end_old(cli_user(), end_notice("ended"), MOVED, {"type": "cost-state"})
        carried = self.store.child(NEW).records()
        self.assertEqual({task_id: record["transcript"] for task_id, record in carried.items()},
                         {"running": old.replace(OLD, NEW), "known": "/t/its-own.jsonl"})
        self.assertEqual(self.store.child("builds").read(NEW)["cleared_from"], [OLD])
        self.assertEqual((self.store.read(OLD), self.store.child(OLD).records()), (None, {}))

    def test_nothing_goes_over_from_one_not_moved_or_talked_to_since(self):
        cases = {"not moved": [], "resumed by hand since": [MOVED, cli_user("more")],
                 "answered since": [MOVED, {"type": "assistant"}], "moved to itself": [dict(MOVED, continuedInSessionId=OLD)],
                 "names no id": [dict(MOVED, continuedInSessionId="../../x")]}
        for case, records in cases.items():
            with self.subTest(case):
                self.shell(OLD, "b1", "/t/old.jsonl")
                self.end_old(cli_user(), *records)
                self.assertEqual((self.store.child(NEW).records(), self.store.child("builds").records()), ({}, {}))

    def test_a_transcript_that_cannot_be_read_still_lets_the_old_id_be_forgotten(self):
        for transcript in (str(self.dir / "gone.jsonl"), "\x00", None, 7):
            with self.subTest(transcript=transcript):
                self.store.write(OLD, {"status": "idle"})
                handle(dict(end(OLD), transcript_path=transcript), ENV, self.store)
                self.assertIsNone(self.store.read(OLD))


if __name__ == "__main__":
    unittest.main()
