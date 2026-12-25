import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from claude_projects.clears import ENTRY_KEY
from claude_projects.hook import handle
from claude_projects.pins import PinStore
from claude_projects.status_store import StatusStore
from tests.support import cli_user, end_notice, iso_time, write_transcript

OLD = "38185197-ecb0-41dd-9ec7-1703134e950f"
NEW = "5c1f0a6e-2b77-4a4b-9d3f-8e2c6b1a7f20"
THIRD = "d2e4b6a8-1c3e-4f57-9a1b-2c4d6e8f0a12"
RESUMED = "9b0d2c51-5f4e-4f55-8a53-0c0e2a7f1d11"
ENV = {"CLAUDE_PID": "4242"}
RECORD = {"type": "shell", "transcript": "/t/old.jsonl"}
SHELLS = {"b1": RECORD}
# a working agent, an agent parked on its command b2, and a shell of the conversation itself
WORK = {"a1": {"type": "Explore", "started": 100.0, "description": "Map the hooks"},
        "a2": {"type": "Plan", "started": 200.0, "description": "Run the tests", "parked": True, "waiting_on": ["b2"]},
        "b1": {"type": "shell", "started": 300.0, "description": "npm test"}}


def start(session_id, source="clear", transcript="/t/new.jsonl"):
    return {"hook_event_name": "SessionStart", "session_id": session_id, "source": source, "transcript_path": transcript}


def registry(session_id, status):
    """Claude's registry entry for the process, as the hook script puts it in the payload."""
    return {ENTRY_KEY: {"sessionId": session_id, "status": status}}


def started(session_id, entry=None, source="clear"):
    """A SessionStart payload that also carries `entry`, the field the hook script adds."""
    return dict(start(session_id, source), **(entry or {}))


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
            "names no session": ({"records": SHELLS}, NEW),
            "names the new session": ({"session_id": NEW, "records": SHELLS}, NEW),
            "records is not a dict": ({"session_id": OLD, "records": ["b1"]}, NEW),
            "a record is not a dict": ({"session_id": OLD, "records": {"b1": "shell"}}, NEW),
            "a task id the store cannot name": ({"session_id": OLD, "records": {"../b1": RECORD}}, NEW),
            "the new session has no id": ({"session_id": OLD, "records": SHELLS}, None),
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


class AgentsAfterClearTest(unittest.TestCase):
    """The agents that keep running after /clear stay listed under the conversation's new id until each one ends."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.store = StatusStore(self.dir / "status")

    def tearDown(self):
        self.tmp.cleanup()

    def file(self, session_id, transcript="/t/old.jsonl"):
        for task_id, record in WORK.items():
            self.store.child(session_id).write(task_id, dict(record, transcript=transcript))

    def clear(self, old, start_payload, env=ENV):
        handle(end(old), ENV, self.store)
        handle(start_payload, env, self.store)

    def carried(self, session_id):
        return {task_id: {name: value for name, value in record.items() if name != "updated"}
                for task_id, record in self.store.child(session_id).records().items()}

    def under_a_fresh_store(self, name):
        self.store = StatusStore(self.dir / name)
        self.file(OLD)

    def test_working_and_parked_agents_stay_under_the_new_id_and_a_second_clear_carries_them_again(self):
        self.file(OLD)
        expected = {task_id: dict(record, transcript="/t/new.jsonl") for task_id, record in WORK.items()}
        for old, new in ((OLD, NEW), (NEW, THIRD)):
            self.clear(old, started(new, registry(new, "busy")))
            self.assertEqual(self.carried(new), expected)
            self.assertEqual((self.store.child(old).records(), list((self.dir / "status" / "cleared").glob("*"))), ({}, []))

    def test_the_registry_says_which_agents_can_still_run_and_shells_are_carried_whatever_it_says(self):
        cases = {
            "an agent works": (registry(NEW, "busy"), ["a1", "a2", "b1"]),
            "only a shell or a parked agent is left": (registry(NEW, "shell"), ["a2", "b1"]),
            "nothing runs": (registry(NEW, "idle"), ["b1"]),
            "the process is on another conversation": (registry(OLD, "busy"), ["b1"]),
            "an entry with nothing in it": ({ENTRY_KEY: {}}, ["b1"]),
            "an entry that is not one": ({ENTRY_KEY: "busy"}, ["b1"]),
            "no entry": ({}, ["b1"]),
        }
        for case, (entry, carried) in cases.items():
            with self.subTest(case):
                self.under_a_fresh_store(case)
                self.clear(OLD, started(NEW, entry))
                self.assertEqual(sorted(self.carried(NEW)), carried)

    def test_a_start_that_is_not_the_clears_in_the_same_process_carries_no_agent(self):
        cases = {"startup": ("startup", ENV), "resume": ("resume", ENV), "another process": ("clear", {"CLAUDE_PID": "4343"})}
        for case, (source, env) in cases.items():
            with self.subTest(case):
                self.under_a_fresh_store(case)
                self.clear(OLD, started(NEW, registry(NEW, "busy"), source), env)
                self.assertEqual(self.carried(NEW), {})

    def test_a_carried_agent_leaves_on_its_stop_and_on_a_turn_end_that_no_longer_lists_it(self):
        listed = {"id": "a1", "type": "subagent", "status": "running", "description": "Map the hooks"}
        cases = {"its SubagentStop": ({"hook_event_name": "SubagentStop", "agent_id": "a1"}, ["a2"]),
                 "a turn end that lists it alone": ({"hook_event_name": "Stop", "background_tasks": [listed]}, ["a1"])}
        for case, (event, agents) in cases.items():
            with self.subTest(case):
                self.under_a_fresh_store(case)
                self.clear(OLD, started(NEW, registry(NEW, "busy")))
                handle(dict(event, session_id=NEW), ENV, self.store)
                self.assertEqual([task_id for task_id in self.carried(NEW) if task_id.startswith("a")], agents)

    def test_a_carried_parked_agent_keeps_its_start_when_it_wakes_and_leaves_when_it_stops(self):
        self.file(OLD)
        self.clear(OLD, started(NEW, registry(NEW, "shell")))
        handle({"hook_event_name": "SubagentStart", "session_id": NEW, "agent_id": "a2", "agent_type": "Plan"}, ENV, self.store)
        woken = self.carried(NEW)["a2"]
        self.assertEqual((woken["parked"], woken["started"], woken["description"]), (False, 200.0, "Run the tests"))
        handle({"hook_event_name": "SubagentStop", "session_id": NEW, "agent_id": "a2"}, ENV, self.store)
        self.assertNotIn("a2", self.carried(NEW))

    def test_a_malformed_agent_record_costs_the_shells_nothing(self):
        transcript = str(write_transcript(self.dir, OLD, [end_notice("a8", "killed")]))
        odd = {"type": ["x"], "started": "soon", "transcript": transcript, "updated": "soon", "parked": "yes", "waiting_on": 5}
        self.file(OLD)
        (self.dir / "status" / OLD / "a8.json").write_text(json.dumps(odd))
        self.clear(OLD, started(NEW, registry(NEW, "busy")))
        self.assertIn("b1", self.carried(NEW))

    def test_an_agent_killed_before_the_clear_is_not_carried_and_one_that_still_runs_is(self):
        notice = end_notice("a1", "killed", timestamp=iso_time(time.time() + 60))  # after the records below were written
        old = str(write_transcript(self.dir, OLD, [notice]))
        self.file(OLD, old)
        self.clear(OLD, started(NEW, registry(NEW, "busy")))
        self.assertEqual(sorted(self.carried(NEW)), ["a2", "b1"])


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
        self.store.child(OLD).write("agent", {"type": "Explore", "started": 1.0, "transcript": old})  # a move stops it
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
