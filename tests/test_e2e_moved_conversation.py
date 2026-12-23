"""End to end: a pinned conversation with work running is moved to the background, and the real hook, the `fudge`
commands and the iTerm2 script's wiring are run as Claude Code, the pane and iTerm2 run them, in a home of their own."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.support import cli_user, end_notice, folder_name, write_transcript

ROOT = Path(__file__).resolve().parent.parent
OLD, NEW, BUILD, EARLIER = (f"{digit * 8}-{digit * 4}-4{digit * 3}-8{digit * 3}-{digit * 12}" for digit in "1234")
JOB = NEW[:8]

# app.py's own wiring over one fake tab, with what it needs from iterm2 to be imported stood in.
SCRIPT = """
import asyncio, json, sys, types
sys.modules["iterm2"] = types.SimpleNamespace(Color=lambda *rgb: rgb)
from claude_projects import app
from claude_projects.renamer import RenameRefused
from claude_projects.seen_store import SeenStore
from tests.support import IDLE_SCREEN, FakeApp, FakeTab, FakeWindow, claude_session

async def main():
    tab = claude_session("GUID", "fix it", "/", int(sys.argv[1]))
    tab.screen = list(IDLE_SCREEN)
    services, _ = app.build_services(FakeApp(FakeWindow(FakeTab(tab))), None, SeenStore())
    state = services.builder.build(await services.source.snapshots())
    try:
        refused = await services.renamer.rename("GUID", "x") and ""
    except RenameRefused as refusal:
        refused = str(refusal)
    print(json.dumps({"projects": state["projects"], "refused": refused, "typed": tab.sent}))

asyncio.run(main())
"""


class MovedConversationEndToEndTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name).resolve()
        (self.home / ".claude" / "sessions").mkdir(parents=True)
        (self.home / "app").mkdir()
        self.env = {"HOME": str(self.home), "PATH": os.environ["PATH"]}

    def tearDown(self):
        self.tmp.cleanup()

    def process(self, session_id, **entry):
        """A process standing in for a Claude one, registered as Claude Code would."""
        process = subprocess.Popen(["/bin/sleep", "60"])
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        self.register(str(process.pid), session_id, **entry)
        return str(process.pid)

    def register(self, pid, session_id, **entry):
        entry = dict(entry, sessionId=session_id, cwd=str(self.home / "app"))
        (self.home / ".claude" / "sessions" / f"{pid}.json").write_text(json.dumps(entry))

    def transcript(self, session_id, *records):
        cwd = str(self.home / "app")
        return str(write_transcript(self.home / ".claude" / "projects", session_id,
                                    [cli_user("fix it", cwd=cwd), *records], project=folder_name(cwd)))

    def hook(self, session_id, pid, fields=None, **env):
        payload = {"hook_event_name": "SessionStart", "cwd": str(self.home / "app"), "session_id": session_id}
        env = dict(self.env, **dict({"CLAUDE_PID": pid, "CLAUDE_CODE_SESSION_ATTENDED": "0"}, **env))
        self.run_script("record_status.py", env=env, stdin=json.dumps(dict(payload, **(fields or {}))))

    def fudge(self, *args):
        return self.run_script("fudge", *args, env=self.env)

    def run_script(self, script, *args, env, stdin=""):
        return subprocess.run(["/usr/bin/python3", str(ROOT / script), *args], env=env, input=stdin,
                              capture_output=True, text=True, timeout=30)

    def rows(self, snapshot=None):
        snapshot = snapshot or json.loads(self.fudge("--json").stdout)
        return [row for project in snapshot["projects"] for row in project["sessions"]]

    def work_before_the_move(self, pid, transcript):
        """A background shell and a build the conversation starts while it is still in its tab."""
        shell = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_response": {"backgroundTaskId": "b1"},
                 "transcript_path": transcript}
        self.hook(OLD, pid, shell, CLAUDE_CODE_SESSION_ATTENDED="1", ITERM_SESSION_ID="w0t0p0:GUID")
        self.hook(EARLIER, self.process(EARLIER, kind="interactive", entrypoint="sdk-cli"), FUDGE_LAUNCHED_BY=OLD)

    def move_a_pinned_conversation(self):
        """As the left arrow does it: the old process stays in its tab, parked on the new one."""
        self.old = self.process(OLD, kind="interactive", status="idle")
        self.work_before_the_move(self.old, self.transcript(OLD))
        self.assertEqual(self.fudge("--pin", OLD, "on").returncode, 0)
        self.old_transcript = self.transcript(OLD, {"type": "continued-in", "sessionId": OLD, "continuedInSessionId": NEW})
        self.transcript(NEW)
        new = self.process(NEW, kind="bg", entrypoint="cli", jobId=JOB, status="busy")
        self.register(self.old, OLD, kind="interactive", status="idle", parkedJobId=JOB)
        return new

    def agents(self):
        [row] = self.rows()
        return row["conversation"], [agent["id"] for agent in row["agents"]]

    def close_the_parked_tab(self):
        ending = {"hook_event_name": "SessionEnd", "reason": "prompt_input_exit", "transcript_path": self.old_transcript}
        self.hook(OLD, self.old, ending, CLAUDE_CODE_SESSION_ATTENDED="1", ITERM_SESSION_ID="w0t0p0:GUID")
        (self.home / ".claude" / "sessions" / f"{self.old}.json").unlink()

    def test_its_pin_outlives_the_old_transcript_and_unpinning_removes_it_for_good(self):
        """Claude Code deletes an old transcript after some weeks, and with it the link the old pin followed."""
        new = self.move_a_pinned_conversation()
        self.close_the_parked_tab()
        Path(self.old_transcript).unlink()
        (self.home / ".claude" / "sessions" / f"{new}.json").unlink()
        self.assertEqual([(row["conversation"], row["pinned"]) for row in self.rows()], [(NEW, True)])
        self.fudge("--pin", NEW, "off")
        self.assertEqual(self.rows(), [])

    def test_one_row_with_its_work_and_pin_that_attaches_and_never_resumes(self):
        env_file = self.home / "env.sh"
        self.hook(NEW, self.move_a_pinned_conversation(), CLAUDE_ENV_FILE=str(env_file))
        launcher = env_file.read_text().split("=")[1].strip()
        self.hook(BUILD, self.process(BUILD, kind="interactive", entrypoint="sdk-cli"), FUDGE_LAUNCHED_BY=launcher)
        rows = self.rows()
        self.assertEqual([(row["conversation"], row["status"], row["pinned"]) for row in rows], [(NEW, "working", True)])
        self.assertEqual([agent["id"] for agent in rows[0]["agents"]], ["b1", EARLIER, BUILD])
        self.assertEqual(self.fudge("--focus", NEW).returncode, 2)  # no iTerm2 panel: the pane copies the command
        self.assertEqual(self.fudge("--resume", NEW).stdout.strip(), f"command claude attach {JOB}")
        self.assertEqual(self.fudge("--pin", NEW, "off").returncode, 0)
        self.assertEqual([row["pinned"] for row in self.rows()], [False])

    def test_the_iterm_script_treats_the_tab_it_was_moved_from_as_the_conversation_that_went_on(self):
        self.move_a_pinned_conversation()
        run = subprocess.run(["/usr/bin/python3", "-c", SCRIPT, self.old], cwd=ROOT, env=self.env, capture_output=True,
                             text=True, timeout=30)
        result = json.loads(run.stdout)
        [row] = self.rows(result)
        self.assertEqual((row["id"], row["conversation"], row["status"], row["pinned"]), ("GUID", NEW, "working", True))
        self.assertEqual([agent["id"] for agent in row["agents"]], ["b1", EARLIER])
        self.assertIn("busy", result["refused"])  # it is, whatever the copy left in the tab says
        self.assertEqual(result["typed"], [])

    def test_its_work_stays_on_the_row_after_the_old_process_ends_until_the_new_transcript_says_it_ended(self):
        """While parked, and then once that process has ended, as `/background` or closing the tab ends it."""
        self.move_a_pinned_conversation()
        self.assertEqual(self.agents(), (NEW, ["b1", EARLIER]))
        self.close_the_parked_tab()
        self.assertEqual(self.agents(), (NEW, ["b1", EARLIER]))
        self.transcript(NEW, end_notice("b1"))
        self.assertEqual(self.agents(), (NEW, [EARLIER]))


if __name__ == "__main__":
    unittest.main()
