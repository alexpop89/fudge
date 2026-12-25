import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from claude_projects.builds import running_builds
from claude_projects.clears import ENTRY_KEY
from claude_projects.hook import handle, iterm_session_guid
from claude_projects.status_store import DIR_ENV, StatusStore
from tests.support import end_notice, write_transcript

GUID = "793BECAB-36D3-4E13-B4D1-D6846093154C"
CLAUDE_ID = "38185197-ecb0-41dd-9ec7-1703134e950f"
NEW_ID = "5c1f0a6e-2b77-4a4b-9d3f-8e2c6b1a7f20"  # the id the same conversation gets at /clear
BUILD_ID = "9b0d2c51-5f4e-4f55-8a53-0c0e2a7f1d11"
ITERM_ENV = {"ITERM_SESSION_ID": f"w0t5p0:{GUID}"}
SCRIPT = Path(__file__).resolve().parent.parent / "record_status.py"


class ItermSessionGuidTest(unittest.TestCase):
    def test_extracts_guid(self):
        self.assertEqual(iterm_session_guid(ITERM_ENV), GUID)

    def test_none_outside_iterm_or_malformed(self):
        for env in ({}, {"ITERM_SESSION_ID": ""}, {"ITERM_SESSION_ID": GUID}, {"ITERM_SESSION_ID": "w0t0p0:"}):
            with self.subTest(env=env):
                self.assertIsNone(iterm_session_guid(env))


class HandleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = StatusStore(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_records_status_project_dir_and_claude_session(self):
        payload = {"hook_event_name": "UserPromptSubmit", "cwd": "/p/pawpy/src", "session_id": "c-1"}
        handle(payload, dict(ITERM_ENV, CLAUDE_PROJECT_DIR="/p/pawpy"), self.store)
        record = self.store.read(GUID)
        self.assertEqual((record["status"], record["project_dir"], record["claude_session_id"]), ("working", "/p/pawpy", "c-1"))

    def test_falls_back_to_payload_cwd_without_project_dir(self):
        handle({"hook_event_name": "Stop", "cwd": "/p/pawpy"}, ITERM_ENV, self.store)
        self.assertEqual(self.store.read(GUID)["project_dir"], "/p/pawpy")

    def test_ignores_sessions_outside_iterm(self):
        handle({"hook_event_name": "Stop", "cwd": "/p"}, {}, self.store)
        self.assertEqual(list(Path(self.tmp.name).iterdir()), [])

    def test_unmapped_event_keeps_previous_status(self):
        handle({"hook_event_name": "PermissionRequest"}, ITERM_ENV, self.store)
        handle({"hook_event_name": "SubagentStop"}, ITERM_ENV, self.store)
        self.assertEqual(self.store.read(GUID)["status"], "waiting")

    def test_subagents_are_tracked_under_their_iterm_session_without_touching_status(self):
        handle({"hook_event_name": "UserPromptSubmit"}, ITERM_ENV, self.store)
        handle({"hook_event_name": "SubagentStart", "agent_id": "a1", "agent_type": "Explore"}, ITERM_ENV, self.store)
        self.assertEqual(self.store.child(GUID).read("a1")["type"], "Explore")
        self.assertEqual(self.store.read(GUID)["status"], "working")

    def test_sessions_outside_iterm_are_filed_under_claudes_session_id(self):
        handle({"hook_event_name": "UserPromptSubmit", "session_id": CLAUDE_ID}, {}, self.store)
        self.assertEqual(self.store.read(CLAUDE_ID)["status"], "working")

    def test_iterm_sessions_are_filed_under_both_ids_for_the_iterm_script_and_the_other_panels(self):
        handle({"hook_event_name": "UserPromptSubmit", "session_id": CLAUDE_ID}, ITERM_ENV, self.store)
        start = {"hook_event_name": "SubagentStart", "session_id": CLAUDE_ID, "agent_id": "a1", "agent_type": "Explore"}
        handle(start, ITERM_ENV, self.store)
        self.assertEqual((self.store.read(GUID)["status"], self.store.read(CLAUDE_ID)["status"]), ("working", "working"))
        self.assertEqual([s.child(i).read("a1")["type"] for s, i in ((self.store, GUID), (self.store, CLAUDE_ID))],
                         ["Explore", "Explore"])

    def test_records_say_whether_the_session_runs_in_iterm(self):
        handle({"hook_event_name": "Stop", "session_id": CLAUDE_ID}, ITERM_ENV, self.store)
        self.assertTrue(self.store.read(CLAUDE_ID)["in_iterm"])
        handle({"hook_event_name": "Stop", "session_id": CLAUDE_ID}, {}, self.store)
        self.assertFalse(self.store.read(CLAUDE_ID)["in_iterm"])

    def test_a_malformed_claude_session_id_is_ignored(self):
        handle({"hook_event_name": "Stop", "session_id": "../escape"}, {}, self.store)
        self.assertEqual(list(Path(self.tmp.name).iterdir()), [])

    def test_a_headless_run_in_the_same_split_leaves_its_session_alone(self):
        handle({"hook_event_name": "UserPromptSubmit", "cwd": "/p", "session_id": CLAUDE_ID}, ITERM_ENV, self.store)
        headless = dict(ITERM_ENV, CLAUDE_CODE_SESSION_ATTENDED="0")
        for event in ("SessionStart", "UserPromptSubmit", "SessionEnd"):
            handle({"hook_event_name": event, "cwd": "/p", "session_id": "c-headless"}, headless, self.store)
        self.assertEqual(self.store.read(GUID)["claude_session_id"], CLAUDE_ID)
        self.assertIsNone(self.store.read("c-headless"))

    def test_session_end_forgets_the_session(self):
        handle({"hook_event_name": "Stop"}, ITERM_ENV, self.store)
        handle({"hook_event_name": "SessionEnd"}, ITERM_ENV, self.store)
        self.assertIsNone(self.store.read(GUID))

    def test_a_headless_run_launched_from_the_session_is_filed_as_its_build_and_changes_nothing_else(self):
        handle({"hook_event_name": "UserPromptSubmit", "cwd": "/p", "session_id": CLAUDE_ID}, ITERM_ENV, self.store)
        start = {"hook_event_name": "SubagentStart", "session_id": CLAUDE_ID, "agent_id": "a1", "agent_type": "Explore"}
        handle(start, ITERM_ENV, self.store)
        env_file = Path(self.tmp.name) / "env.sh"
        env_file.write_text("")
        headless = dict(ITERM_ENV, CLAUDE_CODE_SESSION_ATTENDED="0", FUDGE_LAUNCHED_BY=CLAUDE_ID, CLAUDE_ENV_FILE=str(env_file))
        launcher = self.launcher_files()
        steps = [("SessionStart", True), ("UserPromptSubmit", True), ("Stop", True), ("SessionEnd", False)]
        for event, listed in steps:
            handle({"hook_event_name": event, "cwd": "/p/build", "session_id": BUILD_ID, "background_tasks": []}, headless, self.store)
            with self.subTest(event=event):
                self.assertEqual(self.launcher_files(), launcher)
                self.assertEqual(self.store.child("builds").child(CLAUDE_ID).read(BUILD_ID) is not None, listed)
        self.assertEqual(env_file.read_text(), "")  # a headless run never exports

    def test_an_attended_session_start_names_the_session_to_what_it_launches(self):
        env_file = Path(self.tmp.name) / "env.sh"
        env_file.write_text("export KEPT=1")
        env = dict(ITERM_ENV, CLAUDE_ENV_FILE=str(env_file))
        handle({"hook_event_name": "SessionStart", "cwd": "/p", "session_id": CLAUDE_ID}, env, self.store)
        self.assertEqual(env_file.read_text().splitlines(), ["export KEPT=1", f"export FUDGE_LAUNCHED_BY={CLAUDE_ID}"])
        self.assertEqual(self.store.read(CLAUDE_ID)["status"], "idle")

    def test_a_clear_keeps_the_running_shells_and_agents_under_the_conversations_new_id(self):
        env = {"CLAUDE_PID": "4242"}  # no iTerm2 id: any terminal
        old = str(write_transcript(Path(self.tmp.name) / "projects", CLAUDE_ID, [end_notice("b2")]))
        new = str(Path(old).with_name(f"{NEW_ID}.jsonl"))
        first = {"session_id": CLAUDE_ID, "transcript_path": old}
        handle(dict(first, hook_event_name="SessionStart", source="startup"), env, self.store)
        for task_id in ("b1", "b2"):
            bash = {"tool_name": "Bash", "tool_response": {"backgroundTaskId": task_id}}
            handle(dict(first, hook_event_name="PostToolUse", **bash), env, self.store)
        handle(dict(first, hook_event_name="SubagentStart", agent_id="a1", agent_type="Explore"), env, self.store)
        started = {task_id: self.store.child(CLAUDE_ID).read(task_id)["started"] for task_id in ("a1", "b1")}
        handle(dict(first, hook_event_name="SessionEnd", reason="clear"), env, self.store)
        again = {"hook_event_name": "SessionStart", "source": "clear", "session_id": NEW_ID, "transcript_path": new}
        handle(dict(again, **{ENTRY_KEY: {"sessionId": NEW_ID, "status": "busy"}}), env, self.store)
        carried = self.store.child(NEW_ID).records()
        self.assertEqual(list(carried), ["a1", "b1"])  # b2 had ended
        self.assertEqual({task_id: (record["transcript"], record["started"]) for task_id, record in carried.items()},
                         {task_id: (new, started[task_id]) for task_id in ("a1", "b1")})
        self.assertEqual(self.store.child(CLAUDE_ID).records(), {})
        self.assertEqual(list((Path(self.tmp.name) / "cleared").glob("*")), [])

    def test_a_build_launched_before_a_clear_stays_listed_after_it(self):
        headless = {"CLAUDE_CODE_SESSION_ATTENDED": "0", "FUDGE_LAUNCHED_BY": CLAUDE_ID}
        handle({"hook_event_name": "SessionStart", "cwd": "/p/build", "session_id": BUILD_ID}, headless, self.store)
        env = {"CLAUDE_PID": "4242"}
        for source, listed in (("resume", []), ("clear", [BUILD_ID])):  # only a /clear's start takes the old id on
            with self.subTest(source):
                handle({"hook_event_name": "SessionEnd", "reason": "clear", "session_id": CLAUDE_ID}, env, self.store)
                handle({"hook_event_name": "SessionStart", "source": source, "session_id": NEW_ID}, env, self.store)
                rows = running_builds(self.store, NEW_ID, lambda: {BUILD_ID})
                self.assertEqual([row["id"] for row in rows], listed)

    def test_a_stop_says_whether_anything_is_scheduled(self):
        for crons, scheduled in (([], False), ([{"id": "cron-1"}], True)):
            with self.subTest(scheduled=scheduled):
                record = self.record_after({"hook_event_name": "Stop", "session_crons": crons})
                self.assertIs(record["scheduled"], scheduled)

    def test_only_a_stop_that_lists_its_scheduled_jobs_records_whether_there_are_any(self):
        stop = {"hook_event_name": "Stop", "session_crons": []}
        events = [{"hook_event_name": name} for name in ("UserPromptSubmit", "PostToolUse", "StopFailure")]
        events += [{"hook_event_name": "SessionStart", "source": source} for source in ("resume", "clear")]
        silent = [dict(event, session_crons=[]) for event in events]  # a list on any other event says nothing
        silent += [{"hook_event_name": "Stop"}, {"hook_event_name": "Stop", "session_crons": {}}]
        for payload in silent:
            with self.subTest(payload=payload):
                self.assertNotIn("scheduled", self.record_after(stop, payload))
        for payload in ({"hook_event_name": "SubagentStop"}, {"hook_event_name": "SessionStart", "source": "compact"}):
            with self.subTest(payload=payload):
                self.assertIs(self.record_after(stop, payload)["scheduled"], False)

    def record_after(self, *payloads):
        for payload in payloads:
            handle(dict(payload, session_id=CLAUDE_ID), {}, self.store)
        return self.store.read(CLAUDE_ID)

    def launcher_files(self):
        """Every record outside builds/, byte for byte: any rewrite of one shows."""
        root = Path(self.tmp.name)
        return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*.json") if "builds" not in path.parts}


class HookScriptIntegrationTest(unittest.TestCase):
    """Runs record_status.py the way Claude Code does: JSON on stdin, env vars set."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = dict(os.environ, **ITERM_ENV, **{DIR_ENV: self.tmp.name})
        self.env.pop("CLAUDE_PROJECT_DIR", None)
        for name in ("CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_ENV_FILE", "FUDGE_LAUNCHED_BY", "CLAUDE_PID"):
            self.env.pop(name, None)  # set when run from a session's Bash or a claude -p: a real env file or hand-over

    def tearDown(self):
        self.tmp.cleanup()

    def run_hook(self, stdin, env=None):
        return subprocess.run([sys.executable, str(SCRIPT)], input=stdin, env=env or self.env,
                              capture_output=True, text=True, timeout=10)

    def status(self):
        return (StatusStore(Path(self.tmp.name)).read(GUID) or {}).get("status")

    def test_full_turn_lifecycle(self):
        steps = [("SessionStart", "idle"), ("UserPromptSubmit", "working"), ("PreToolUse", "working"),
                 ("PermissionRequest", "waiting"), ("PostToolUse", "working"), ("Stop", "idle"), ("SessionEnd", None)]
        for event_name, expected in steps:
            result = self.run_hook(json.dumps({"hook_event_name": event_name, "cwd": "/p/pawpy", "tool_name": "Bash"}))
            with self.subTest(event=event_name):
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
                self.assertEqual(self.status(), expected)

    def test_bad_input_exits_cleanly_and_writes_nothing(self):
        for stdin in ("", "not json", "[1, 2]", "null"):
            with self.subTest(stdin=stdin):
                result = self.run_hook(stdin)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(list(Path(self.tmp.name).iterdir()), [])

    def test_unwritable_status_dir_exits_cleanly(self):
        blocker = Path(self.tmp.name) / "a-file"
        blocker.write_text("")
        result = self.run_hook('{"hook_event_name": "Stop"}', dict(self.env, **{DIR_ENV: str(blocker / "status")}))
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def start_in_a_process_registered_as(self, entry, session_id, **env):
        """A SessionStart as Claude Code runs it for a session with no one at its keyboard, `entry` being its own."""
        home = Path(self.tmp.name) / "home"
        (home / ".claude" / "sessions").mkdir(parents=True)
        (home / ".claude" / "sessions" / "4242.json").write_text(json.dumps(entry))
        env = dict(self.env, HOME=str(home), CLAUDE_PID="4242", CLAUDE_CODE_SESSION_ATTENDED="0", **env)
        result = self.run_hook(json.dumps({"hook_event_name": "SessionStart", "cwd": "/p/build", "session_id": session_id}), env)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        return StatusStore(Path(self.tmp.name))

    def test_a_background_conversation_is_recorded_under_its_own_id_and_names_itself_to_what_it_launches(self):
        env_file = Path(self.tmp.name) / "env.sh"
        store = self.start_in_a_process_registered_as({"kind": "bg", "entrypoint": "cli"}, CLAUDE_ID,
                                                      CLAUDE_ENV_FILE=str(env_file))
        self.assertEqual((store.read(CLAUDE_ID)["status"], store.read(CLAUDE_ID)["in_iterm"]), ("idle", False))
        self.assertIsNone(self.status())  # the iTerm2 id it inherited belongs to another tab
        self.assertEqual(env_file.read_text().split(), ["export", f"FUDGE_LAUNCHED_BY={CLAUDE_ID}"])

    def test_a_headless_run_launched_from_a_background_conversation_is_still_only_its_build(self):
        store = self.start_in_a_process_registered_as({"kind": "interactive", "entrypoint": "sdk-cli"}, BUILD_ID,
                                                      FUDGE_LAUNCHED_BY=CLAUDE_ID)
        self.assertIsNotNone(store.child("builds").child(CLAUDE_ID).read(BUILD_ID))
        self.assertEqual((store.read(BUILD_ID), self.status()), (None, None))

    def register_process(self, home, entry):
        """Claude's registry file for the process 4242 under `home`: `entry`, or no file when it is None."""
        registered = home / ".claude" / "sessions" / "4242.json"
        registered.parent.mkdir(parents=True, exist_ok=True)
        registered.unlink(missing_ok=True)
        if entry is not None:
            registered.write_text(json.dumps(entry))

    def clear_with_an_agent_running(self, directory, entry, **stdin):
        """The agent's /clear as Claude Code runs the hook script for it, the process's own registry entry being `entry`
        (none when it is None) and `stdin` fields the SessionStart payload carries besides Claude's own. Returns what
        is filed under the new id."""
        home = Path(self.tmp.name) / "home"
        self.register_process(home, entry)
        env = dict(self.env, HOME=str(home), CLAUDE_PID="4242", **{DIR_ENV: str(directory)})
        steps = [{"hook_event_name": "SessionStart", "session_id": CLAUDE_ID, "source": "startup"},
                 {"hook_event_name": "SubagentStart", "session_id": CLAUDE_ID, "agent_id": "a1", "agent_type": "Explore"},
                 {"hook_event_name": "SessionEnd", "session_id": CLAUDE_ID, "reason": "clear"},
                 dict({"hook_event_name": "SessionStart", "session_id": NEW_ID, "source": "clear"}, **stdin)]
        for payload in steps:
            result = self.run_hook(json.dumps(payload), env)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        return list(StatusStore(directory).child(NEW_ID).records())

    def test_the_registry_alone_says_whether_a_cleared_agent_still_runs(self):
        busy, idle = {"sessionId": NEW_ID, "status": "busy"}, {"sessionId": NEW_ID, "status": "idle"}
        cases = {"the registry says busy": (busy, {}, ["a1"]),
                 "the registry says idle and stdin says busy": (idle, {ENTRY_KEY: busy}, []),
                 "no registry entry and stdin says busy": (None, {ENTRY_KEY: busy}, [])}
        for case, (entry, stdin, carried) in cases.items():
            with self.subTest(case):
                self.assertEqual(self.clear_with_an_agent_running(Path(self.tmp.name) / case, entry, **stdin), carried)

    def test_a_session_start_whose_env_file_cannot_be_written_still_records_the_session(self):
        missing = Path(self.tmp.name) / "missing"
        env = dict(self.env, CLAUDE_ENV_FILE=str(missing / "env.sh"))
        result = self.run_hook(json.dumps({"hook_event_name": "SessionStart", "cwd": "/p", "session_id": CLAUDE_ID}), env)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(self.status(), "idle")
        self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
