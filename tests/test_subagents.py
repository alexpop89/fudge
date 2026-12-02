import tempfile
import time
import unittest
from pathlib import Path

from claude_projects.status_store import StatusStore
from claude_projects.subagents import running_agents, track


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

    def test_malformed_fields_fall_back_to_safe_values(self):
        self.agents.write("odd", {"type": 3, "started": "soon", "description": None})
        row = running_agents(self.agents)[0]
        self.assertEqual((row["type"], row["description"]), ("agent", ""))
        self.assertIsInstance(row["started"], float)


if __name__ == "__main__":
    unittest.main()
