import json
import tempfile
import unittest
from pathlib import Path

from claude_projects.hook import handle
from claude_projects.status_store import StatusStore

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
        for index, (case, (env, events)) in enumerate(cases.items()):
            with self.subTest(case):
                store = self.fresh_store(str(index))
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
        for index, (case, (handed, new)) in enumerate(cases.items()):
            with self.subTest(case):
                store = self.fresh_store(str(index))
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


if __name__ == "__main__":
    unittest.main()
