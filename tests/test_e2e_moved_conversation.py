"""End to end: a pinned conversation with work running is moved to the background, and the real hook, the `fudge`
commands and the iTerm2 script, started as iTerm2 starts it, are run as Claude Code, the pane and iTerm2 run them,
in a home of their own."""
import asyncio
import json
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from claude_projects.desktop import iterm_script_running
from claude_projects.installer import EVENTS, HOOK_COMMAND
from claude_projects.panel_address import PanelAddress
from claude_projects.status_store import StatusStore
from tests.support import cli_user, end_notice, folder_name, http_request, write_transcript

ROOT = Path(__file__).resolve().parent.parent
OLD, NEW, BUILD, EARLIER = (f"{digit * 8}-{digit * 4}-4{digit * 3}-8{digit * 3}-{digit * 12}" for digit in "1234")
JOB = NEW[:8]
SCRIPT_LIFETIME = 60  # seconds
WAIT, POLL = 10, 0.05  # seconds: how long a test waits for the script, and how often it looks

# app.py's own main, run whole over one fake tab, with iterm2 stood in. It stops by itself after SCRIPT_LIFETIME: a
# test run killed hard must not leave a script that goes on to update itself and restart onto the developer's own.
SCRIPT = """
import asyncio, os, sys
from unittest import mock
sys.modules["iterm2"] = iterm2 = mock.MagicMock()
from claude_projects import app
from tests.support import FakeApp, FakeTab, FakeWindow, claude_session

def note_reads(event, args):  # every conversation file this script opens, one a line in ~/opened
    if event == "open" and str(args[0]).endswith(".jsonl"):
        with open(os.path.expanduser("~/opened"), "a") as log:
            log.write(os.path.basename(args[0]) + "\\n")

sys.addaudithook(note_reads)
tab = claude_session("GUID", "fix it", "/", int(sys.argv[1]))

async def answer(connection):
    if os.environ.get("ITERM_NEVER_ANSWERS"):  # as when iTerm2 quits first: this wait has no end
        open(os.path.expanduser("~/unanswered"), "w").close()
        await asyncio.Event().wait()
    return FakeApp(FakeWindow(FakeTab(tab)))

iterm2.async_get_app = answer

async def closed():  # iTerm2's end of the connection, open until the test drops this file
    while not os.path.exists(os.path.expanduser(f"~/hang-up-{os.getpid()}")):
        await asyncio.sleep(0.05)

connection = mock.MagicMock()
connection.websocket.wait_closed = closed
asyncio.run(asyncio.wait_for(app.main(connection), int(sys.argv[2])))
"""


class MovedConversationEndToEndTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)  # last: the processes it started go first
        self.home = Path(self.tmp.name).resolve()
        (self.home / ".claude" / "sessions").mkdir(parents=True)
        (self.home / "app").mkdir()
        self.env = {"HOME": str(self.home), "PATH": os.environ["PATH"]}
        self.cache = self.home / ".cache" / "claude-projects"
        self.address = PanelAddress(self.cache / "panel-address.json")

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
        self.assertEqual(self.fudge("--focus", NEW).returncode, 2)  # no iTerm2 script: the pane copies the command
        self.assertEqual(self.fudge("--resume", NEW).stdout.strip(), f"command claude attach {JOB}")
        self.assertEqual(self.fudge("--pin", NEW, "off").returncode, 0)
        self.assertEqual([row["pinned"] for row in self.rows()], [False])

    def script_command(self):
        return ["/usr/bin/python3", "-c", SCRIPT, self.old, str(SCRIPT_LIFETIME)]

    def launch(self, **env):
        """Runs the iTerm2 script as iTerm2 does, and leaves it in self.script."""
        errors = self.home / "script.err"
        with errors.open("w") as stderr:
            self.script = subprocess.Popen(self.script_command(), cwd=ROOT, env=dict(self.env, **env), stderr=stderr)
        self.addCleanup(self.script.wait)
        self.addCleanup(self.script.kill)
        self.errors = errors.read_text

    def start_script(self):
        """Once it listens and the record of its tabs is there, it is up."""
        self.launch()
        self.wait_for(lambda: iterm_script_running(self.address) and (self.cache / "tabs" / "layout.json").exists(),
                      "the script to come up")

    def wait_for(self, condition, what):
        """The condition's value once it holds; fails when the script stops or WAIT seconds pass first."""
        deadline = time.monotonic() + WAIT
        while not (value := condition()):
            if self.script.poll() is not None:
                self.fail(f"the script stopped while waiting for {what}: {self.errors()}")
            if time.monotonic() > deadline:
                self.fail(f"timed out waiting for {what}")
            time.sleep(POLL)
        return value

    def stop_script(self):
        """What the script wrote to stderr up to being stopped: a traceback or a logged failure, else nothing."""
        self.script.terminate()
        self.script.wait(timeout=WAIT)
        return self.errors()

    def state(self):
        port, token = self.address.load()
        status, _, body = asyncio.run(asyncio.wait_for(http_request(f"http://127.0.0.1:{port}/{token}/state"), WAIT))
        self.assertEqual(status, 200)
        return json.loads(body)

    def marked_after(self, moment):
        """When the script last marked the conversation in front of you seen, if that was after `moment`."""
        mark = StatusStore(self.cache / "seen").read(NEW) or {}
        return mark.get("at", 0) if mark.get("at", 0) > moment else None

    def wait_for_a_whole_tick(self):
        """Each tick begins by marking the conversation in front of you seen, so a second mark after one made now
        means a tick that began now has run to its end."""
        now = time.time()
        first = self.wait_for(lambda: self.marked_after(now), "a tick to begin")
        self.wait_for(lambda: self.marked_after(first), "that tick to end")

    def end(self, pid):
        """As parking or `/exit` ends a Claude process: it goes, and its registry entry with it."""
        os.kill(int(pid), signal.SIGKILL)
        (self.home / ".claude" / "sessions" / f"{pid}.json").unlink()

    def test_the_iterm_script_treats_the_tab_it_was_moved_from_as_the_conversation_that_went_on(self):
        self.move_a_pinned_conversation()
        ours = {"hooks": [{"type": "command", "command": HOOK_COMMAND}]}  # installed, before the other events existed
        (self.home / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"Stop": [ours]}}))
        self.start_script()
        [row] = self.rows(self.state())
        self.assertEqual((row["id"], row["conversation"], row["status"], row["pinned"]), ("GUID", NEW, "working", False))
        self.assertEqual([agent["id"] for agent in row["agents"]], ["b1", EARLIER])
        self.assertEqual(self.fudge("--focus", NEW).returncode, 0)
        hooks = json.loads((self.home / ".claude" / "settings.json").read_text())["hooks"]
        self.assertEqual(sorted(hooks), sorted(EVENTS))
        self.assertEqual(self.stop_script(), "")

    def opened(self):
        """The conversation files the script has opened so far, by name."""
        log = self.home / "opened"
        return log.read_text().split() if log.exists() else []

    def test_the_iterm_script_reads_no_conversation_until_it_needs_one_and_then_only_that_one(self):
        """A click that starts the script waits 5 s for it, and reading every conversation takes longer than that."""
        self.env["PATH"] = "/usr/bin:/bin"  # no `claude` there: a wrong turn must never ask the real one for a name
        self.old = self.process(OLD, kind="interactive", status="idle")
        self.transcript(OLD, {"type": "custom-title", "customTitle": "mine", "sessionId": OLD})
        self.transcript(BUILD), self.transcript(EARLIER)
        self.assertEqual(self.fudge("--pin", BUILD, "on").returncode, 0)
        self.start_script()
        self.assertEqual([row["conversation"] for row in self.rows(self.state())], [OLD])  # not the pinned, closed one
        self.assertEqual(self.opened(), [])
        self.assertEqual(self.fudge("--open", BUILD).returncode, 0)
        self.assertEqual(self.opened(), [f"{BUILD}.jsonl"])
        now = time.time() * 1000  # the tab's conversation is now due for a name
        self.register(self.old, OLD, kind="interactive", status="idle", startedAt=now - 600_000, statusUpdatedAt=now - 400_000)
        self.wait_for(lambda: len(self.opened()) > 1, "the script to look up the conversation it is due to name")
        self.assertEqual(self.opened(), [f"{BUILD}.jsonl", f"{OLD}.jsonl"])
        self.assertEqual(self.stop_script(), "")

    def test_a_second_copy_of_the_iterm_script_ends_at_once_and_leaves_the_first_one_alone(self):
        """Two quick clicks, or a click while the script restarts, can launch one: iTerm2 runs it all the same."""
        self.move_a_pinned_conversation()
        self.start_script()
        address = self.address.load()
        second = subprocess.run(self.script_command(), cwd=ROOT, env=self.env, capture_output=True, text=True,
                                timeout=WAIT)
        self.assertEqual(second.returncode, 0, second.stderr)  # not empty: SCRIPT's `wait_for` task reports the exit
        self.assertRegex(second.stdout, r"\A.*already running.*\n\Z")  # one line, for iTerm2's script console
        self.assertEqual(self.address.load(), address)
        self.assertEqual([row["id"] for row in self.rows(self.state())], ["GUID"])
        self.assertEqual(self.stop_script(), "")

    def test_a_copy_iterm2_never_answered_does_not_keep_the_next_one_out(self):
        self.move_a_pinned_conversation()
        self.launch(ITERM_NEVER_ANSWERS="1")
        self.wait_for((self.home / "unanswered").exists, "a copy to be left waiting on iTerm2")
        self.start_script()
        self.assertEqual([row["id"] for row in self.rows(self.state())], ["GUID"])
        self.assertEqual(self.stop_script(), "")

    def test_the_iterm_script_ends_with_its_connection_to_iterm2_and_the_next_copy_takes_over(self):
        """iTerm2 leaves its scripts running when it quits: one left so would keep the next copy out."""
        self.move_a_pinned_conversation()
        self.start_script()
        (self.home / f"hang-up-{self.script.pid}").touch()
        self.assertEqual((self.script.wait(timeout=WAIT), self.errors()), (0, ""))
        self.start_script()
        self.assertEqual([row["id"] for row in self.rows(self.state())], ["GUID"])
        self.assertEqual(self.stop_script(), "")

    def test_a_conversation_opened_from_fudge_opens_again_once_it_has_ended_in_its_tab(self):
        """Claude's registry takes over the script's claim on a new tab; once it has, a tab left at the shell after
        parking or `/exit` must not keep the conversation looking open."""
        self.move_a_pinned_conversation()
        self.transcript(BUILD)
        self.start_script()
        self.assertEqual(self.fudge("--open", BUILD).returncode, 0)
        again = self.fudge("--open", BUILD)
        self.assertEqual((again.returncode, again.stderr.strip()), (1, "That conversation is already open."))
        claude = self.process(BUILD, kind="interactive", status="idle")  # Claude in the new tab registers itself
        self.wait_for_a_whole_tick()  # no `--open` while it is registered: that would drop the claim itself
        self.end(claude)
        reopened = self.fudge("--open", BUILD)
        self.assertEqual((reopened.returncode, reopened.stderr), (0, ""))
        self.assertEqual(self.stop_script(), "")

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
