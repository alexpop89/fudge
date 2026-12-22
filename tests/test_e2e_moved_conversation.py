"""End to end: a pinned conversation is moved to the background, and the real hook and `fudge` commands are run as
Claude Code and the pane run them, in a home of their own."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.support import cli_user, folder_name, write_transcript

ROOT = Path(__file__).resolve().parent.parent
OLD, NEW, BUILD = (f"{digit * 8}-{digit * 4}-4{digit * 3}-8{digit * 3}-{digit * 12}" for digit in "123")
JOB = NEW[:8]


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
        entry = dict(entry, sessionId=session_id, cwd=str(self.home / "app"))
        (self.home / ".claude" / "sessions" / f"{process.pid}.json").write_text(json.dumps(entry))
        return str(process.pid)

    def transcript(self, session_id, *records):
        cwd = str(self.home / "app")
        write_transcript(self.home / ".claude" / "projects", session_id, [cli_user("fix it", cwd=cwd), *records],
                         project=folder_name(cwd))

    def hook(self, session_id, pid, **env):
        payload = {"hook_event_name": "SessionStart", "cwd": str(self.home / "app"), "session_id": session_id}
        env = dict(self.env, CLAUDE_PID=pid, CLAUDE_CODE_SESSION_ATTENDED="0", **env)
        self.run_script("record_status.py", env=env, stdin=json.dumps(payload))

    def fudge(self, *args):
        return self.run_script("fudge", *args, env=self.env)

    def run_script(self, script, *args, env, stdin=""):
        return subprocess.run(["/usr/bin/python3", str(ROOT / script), *args], env=env, input=stdin,
                              capture_output=True, text=True, timeout=30)

    def rows(self):
        snapshot = json.loads(self.fudge("--json").stdout)
        return [row for project in snapshot["projects"] for row in project["sessions"]]

    def move_a_pinned_conversation(self):
        self.transcript(OLD)
        self.process(OLD, kind="interactive", status="idle")
        self.assertEqual(self.fudge("--pin", OLD, "on").returncode, 0)
        self.transcript(OLD, {"type": "continued-in", "sessionId": OLD, "continuedInSessionId": NEW})
        self.transcript(NEW)
        return self.process(NEW, kind="bg", entrypoint="cli", jobId=JOB, status="busy")

    def test_one_row_with_its_build_and_pin_that_attaches_and_never_resumes(self):
        env_file = self.home / "env.sh"
        self.hook(NEW, self.move_a_pinned_conversation(), CLAUDE_ENV_FILE=str(env_file))
        launcher = env_file.read_text().split("=")[1].strip()
        self.hook(BUILD, self.process(BUILD, kind="interactive", entrypoint="sdk-cli"), FUDGE_LAUNCHED_BY=launcher)
        rows = self.rows()
        self.assertEqual([(row["conversation"], row["status"], row["pinned"]) for row in rows], [(NEW, "working", True)])
        self.assertEqual([agent["id"] for agent in rows[0]["agents"]], [BUILD])
        self.assertEqual(self.fudge("--focus", NEW).returncode, 2)  # no iTerm2 panel: the pane copies the command
        self.assertEqual(self.fudge("--resume", NEW).stdout.strip(), f"command claude attach {JOB}")
        self.assertEqual(self.fudge("--pin", NEW, "off").returncode, 0)
        self.assertEqual([row["pinned"] for row in self.rows()], [False])


if __name__ == "__main__":
    unittest.main()
