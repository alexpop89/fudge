import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from claude_projects.status_store import StatusStore
from claude_projects.subagents import forget_finished, own_shells, running_agents, track
from claude_projects.transcripts import ended_tasks
from tests.support import SID, end_notice, write_transcript


def start(agent_id, agent_type="Explore"):
    return {"hook_event_name": "SubagentStart", "agent_id": agent_id, "agent_type": agent_type}


def turn_end(*tasks):
    return {"hook_event_name": "Stop", "background_tasks": list(tasks)}


def agent_task(agent_id, description="Map the hooks", status="running"):
    return {"id": agent_id, "type": "subagent", "status": status, "description": description, "agent_type": "Explore"}


def shell_task(task_id, status="running"):
    return {"id": task_id, "type": "shell", "status": status, "description": "npm test"}


def command_started(agent_id, task_id):
    return {"hook_event_name": "PostToolUse", "agent_id": agent_id, "tool_name": "Bash",
            "tool_response": {"stdout": "", "backgroundTaskId": task_id}}


def own_shell(task_id, tool_input=None, tool_name="Bash", **fields):
    """A background command the session itself started (no agent_id), as Claude's PostToolUse hook reports it."""
    payload = {"hook_event_name": "PostToolUse", "tool_name": tool_name, "tool_input": tool_input, "transcript_path": "/t/c.jsonl",
               "tool_response": {"stdout": "", "backgroundTaskId": task_id}}
    return dict(payload, **fields)


def agent_stop(agent_id, *tasks):
    return {"hook_event_name": "SubagentStop", "agent_id": agent_id, "background_tasks": list(tasks)}


class TrackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.agents = StatusStore(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def ids(self):
        return sorted(self.agents.records())

    def test_start_records_type_and_start_time(self):
        before = time.time()
        track(start("a1", "Plan"), self.agents)
        record = self.agents.read("a1")
        self.assertEqual(record["type"], "Plan")
        self.assertGreaterEqual(record["started"], before)

    def test_stop_forgets_the_agent(self):
        track(start("a1"), self.agents)
        track(start("a2"), self.agents)
        track({"hook_event_name": "SubagentStop", "agent_id": "a1"}, self.agents)
        self.assertEqual(self.ids(), ["a2"])

    def test_subagent_events_without_an_id_change_nothing(self):
        track(start("a1"), self.agents)
        for event in ("SubagentStart", "SubagentStop"):
            track({"hook_event_name": event}, self.agents)
        self.assertEqual(self.ids(), ["a1"])

    def test_turn_end_keeps_listed_background_agents_and_adds_their_description(self):
        track(start("a1"), self.agents)
        track(turn_end(agent_task("a1", "Map the hooks")), self.agents)
        self.assertEqual(self.agents.read("a1")["description"], "Map the hooks")

    def test_turn_end_drops_agents_claude_no_longer_runs(self):
        for agent_id in ("gone", "done"):
            track(start(agent_id), self.agents)
        track(turn_end(agent_task("done", status="completed"), shell_task("b9")), self.agents)
        self.assertEqual(self.ids(), [])

    def test_a_background_command_is_remembered_for_its_agent(self):
        track(start("a1"), self.agents)
        track(command_started("a1", "b1"), self.agents)
        track(command_started("a1", "b2"), self.agents)
        self.assertEqual(self.agents.read("a1")["waiting_on"], ["b1", "b2"])
        self.assertEqual(self.ids(), ["a1"])  # a subagent's command is its own to wait on, not a shell of the session

    def test_a_background_shell_of_the_session_itself_is_listed(self):
        before = time.time()
        track(own_shell("b1", {"description": "Run the tests", "command": "npm test"}), self.agents)
        record = self.agents.read("b1")
        self.assertEqual((record["type"], record["description"], record["transcript"]), ("shell", "Run the tests", "/t/c.jsonl"))
        self.assertGreaterEqual(record["started"], before)
        self.assertEqual([(row["id"], row["type"]) for row in running_agents(self.agents)], [("b1", "shell")])

    def test_a_shell_without_a_description_is_named_by_its_commands_first_line(self):
        for tool_input, text in (({"command": "npm test\nnpm run lint"}, "npm test"), ({"description": " ", "command": "make"}, "make"),
                                 ({}, ""), (None, "")):
            with self.subTest(tool_input=tool_input):
                track(own_shell("b1", tool_input), self.agents)
                self.assertEqual(self.agents.read("b1")["description"], text)

    def test_the_shell_stores_the_payloads_transcript_path_as_given_whether_or_not_it_is_text(self):
        absent = own_shell("b1", {})
        del absent["transcript_path"]
        for payload, stored in ((absent, None), (own_shell("b1", {}, transcript_path=None), None), (own_shell("b1", {}, transcript_path=7), 7)):
            with self.subTest(transcript=payload.get("transcript_path")):
                track(payload, self.agents)
                self.assertEqual(self.agents.read("b1")["transcript"], stored)

    def test_a_shell_stays_while_claude_lists_it_at_turn_end_with_claudes_description_and_goes_when_it_does_not(self):
        track(own_shell("b1", {"description": "Run the tests"}), self.agents)
        track(turn_end(shell_task("b1")), self.agents)
        record = self.agents.read("b1")
        self.assertEqual((record["description"], record["transcript"]), ("npm test", "/t/c.jsonl"))
        track(turn_end(), self.agents)
        self.assertEqual(self.ids(), [])

    def test_a_shell_the_store_cannot_name_and_other_background_tools_are_ignored(self):
        for payload in (own_shell("b/1", {}), own_shell("../x", {}), own_shell("b1", {}, tool_name="Monitor")):
            with self.subTest(task=payload["tool_response"]["backgroundTaskId"], tool=payload["tool_name"]):
                track(payload, self.agents)
                self.assertEqual(self.ids(), [])

    def test_commands_of_untracked_agents_and_foreground_commands_are_ignored(self):
        track(start("a1"), self.agents)
        track(command_started("a9", "b1"), self.agents)
        track({"hook_event_name": "PostToolUse", "agent_id": "a1", "tool_response": {"stdout": "ok"}}, self.agents)
        self.assertEqual(self.ids(), ["a1"])
        self.assertNotIn("waiting_on", self.agents.read("a1"))

    def test_stopping_to_wait_for_its_command_parks_the_agent_with_its_description(self):
        track(start("a1"), self.agents)
        track(command_started("a1", "b1"), self.agents)
        track(agent_stop("a1", agent_task("a1", "Run the tests"), shell_task("b1")), self.agents)
        record = self.agents.read("a1")
        self.assertEqual((record["parked"], record["description"]), (True, "Run the tests"))

    def test_stopping_after_its_command_finished_forgets_the_agent(self):
        track(start("a1"), self.agents)
        track(command_started("a1", "b1"), self.agents)
        track(agent_stop("a1", agent_task("a1"), shell_task("b1", status="completed")), self.agents)
        self.assertEqual(self.ids(), [])

    def test_waking_up_keeps_start_time_and_description(self):
        track(start("a1"), self.agents)
        started = self.agents.read("a1")["started"]
        track(command_started("a1", "b1"), self.agents)
        track(agent_stop("a1", agent_task("a1", "Run the tests"), shell_task("b1")), self.agents)
        track(start("a1"), self.agents)
        record = self.agents.read("a1")
        self.assertEqual((record["parked"], record["started"], record["description"]), (False, started, "Run the tests"))

    def test_turn_end_keeps_a_parked_agent_only_while_its_command_runs(self):
        track(start("a1"), self.agents)
        track(command_started("a1", "b1"), self.agents)
        track(agent_stop("a1", agent_task("a1"), shell_task("b1")), self.agents)
        track(turn_end(shell_task("b1")), self.agents)
        self.assertEqual(self.ids(), ["a1"])
        track(turn_end(), self.agents)
        self.assertEqual(self.ids(), [])

    def test_turn_end_without_a_task_list_changes_nothing(self):
        track(start("a1"), self.agents)
        track({"hook_event_name": "Stop"}, self.agents)
        self.assertEqual(self.ids(), ["a1"])

    def test_session_end_and_new_session_forget_everything(self):
        for payload in ({"hook_event_name": "SessionEnd"}, {"hook_event_name": "SessionStart", "source": "startup"}):
            with self.subTest(event=payload["hook_event_name"]):
                track(start("a1"), self.agents)
                track(payload, self.agents)
                self.assertEqual(self.ids(), [])

    def test_compaction_keeps_running_agents(self):
        track(start("a1"), self.agents)
        track({"hook_event_name": "SessionStart", "source": "compact"}, self.agents)
        self.assertEqual(self.ids(), ["a1"])

    def test_other_events_change_nothing(self):
        track(start("a1"), self.agents)
        track({"hook_event_name": "PreToolUse", "agent_id": "a1"}, self.agents)
        self.assertEqual(self.ids(), ["a1"])


class ForgetFinishedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.agents = StatusStore(self.dir / "agents")

    def tearDown(self):
        self.tmp.cleanup()

    def record(self, name, kind="shell", store=None, **fields):
        (store or self.agents).write(name, dict({"type": kind, "started": 1.0}, **fields))

    def test_forgets_the_shells_whose_end_the_transcript_records_and_nothing_else(self):
        # a shell row ends on the transcript's own end notice, whatever else the session still runs
        transcript = str(write_transcript(self.dir, SID, [end_notice("b1"), end_notice("a1")]))
        for name, kind in (("b1", "shell"), ("b2", "shell"), ("a1", "Explore")):
            self.record(name, kind, transcript=transcript)
        forget_finished(self.agents)
        self.assertEqual(sorted(self.agents.records()), ["a1", "b2"])

    def test_a_shell_whose_transcript_cannot_be_read_is_kept(self):
        for fields in ({}, {"transcript": str(self.dir / "gone.jsonl")}, {"transcript": ""}, {"transcript": 5}, {"transcript": None}):
            with self.subTest(fields=fields):
                self.record("b1", **fields)
                forget_finished(self.agents)
                self.assertEqual(list(self.agents.records()), ["b1"])

    def test_prunes_every_folder_it_is_given_and_reads_each_transcript_once(self):
        transcript = str(write_transcript(self.dir, SID, [end_notice("b1")]))
        others = StatusStore(self.dir / "others")
        for store in (self.agents, others):
            self.record("b1", store=store, transcript=transcript)
        with mock.patch("claude_projects.subagents.ended_tasks", wraps=ended_tasks) as read:
            forget_finished(self.agents, others)
        self.assertEqual((read.call_count, self.agents.records(), others.records()), (1, {}, {}))

    def test_reads_no_transcript_when_no_shell_is_recorded(self):
        self.record("a1", "Explore", transcript="/t/c.jsonl")
        with mock.patch("claude_projects.subagents.ended_tasks") as read:
            forget_finished(self.agents, StatusStore(self.dir / "empty"))
        read.assert_not_called()


class RunningAgentsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.agents = StatusStore(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_lists_agents_oldest_first_with_display_fields(self):
        self.agents.write("late", {"type": "Plan", "started": 200.0, "description": "Draft plan"})
        self.agents.write("early", {"type": "Explore", "started": 100.0})
        self.agents.write("parked", {"type": "Explore", "started": 300.0, "parked": True})
        self.assertEqual(running_agents(self.agents), [
            {"id": "early", "type": "Explore", "description": "", "started": 100.0, "parked": False},
            {"id": "late", "type": "Plan", "description": "Draft plan", "started": 200.0, "parked": False},
            {"id": "parked", "type": "Explore", "description": "", "started": 300.0, "parked": True}])

    def test_a_description_that_spans_lines_comes_back_on_one_line(self):
        for stored in ("Run the\ntests", "  Run \t the\r\n\n tests  "):
            with self.subTest(stored=stored):
                self.agents.write("a1", {"type": "shell", "started": 1.0, "description": stored})
                self.assertEqual(running_agents(self.agents)[0]["description"], "Run the tests")

    def test_malformed_fields_fall_back_to_safe_values(self):
        self.agents.write("odd", {"type": 3, "started": "soon", "description": None})
        row = running_agents(self.agents)[0]
        self.assertEqual((row["type"], row["description"]), ("agent", ""))
        self.assertIsInstance(row["started"], float)

    def test_a_record_that_is_not_an_object_is_passed_over(self):
        self.agents.write("b1", {"type": "shell", "started": 1.0})
        (Path(self.tmp.name) / "b2.json").write_text("[1, 2]")
        self.assertEqual(list(own_shells(self.agents)), ["b1"])
        self.assertEqual([row["id"] for row in running_agents(self.agents)], ["b1"])
        track(turn_end(shell_task("b1")), self.agents)  # the hook's own pass over every record
        self.assertEqual(list(own_shells(self.agents)), ["b1"])


if __name__ == "__main__":
    unittest.main()
