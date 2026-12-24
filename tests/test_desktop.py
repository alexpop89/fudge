import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

from claude_projects.desktop import copy, iterm_script_running, notify
from claude_projects.panel_address import PanelAddress


class FakeRun:
    def __init__(self, returncode=0, error=None):
        self.returncode, self.error, self.calls = returncode, error, []

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        if self.error:
            raise self.error
        return subprocess.CompletedProcess(command, self.returncode)


class NotifyTest(unittest.TestCase):
    def test_the_message_is_passed_as_data_never_as_applescript(self):
        run = FakeRun()
        notify('Claude needs you: "quoted" \\ name', run=run)
        command, _ = run.calls[0]
        self.assertEqual(command[-1], 'Claude needs you: "quoted" \\ name')
        self.assertNotIn("quoted", " ".join(command[:-1]))

    def test_a_failing_notifier_is_harmless(self):
        notify("hi", run=FakeRun(error=FileNotFoundError("osascript")))


class CopyTest(unittest.TestCase):
    def test_copies_through_pbcopy_and_reports_failure(self):
        run = FakeRun()
        self.assertTrue(copy("claude --resume x", run=run))
        self.assertEqual(run.calls[0][1]["input"], "claude --resume x")
        self.assertFalse(copy("x", run=FakeRun(returncode=1)))
        self.assertFalse(copy("x", run=FakeRun(error=OSError("no pbcopy"))))


class ItermScriptRunningTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.address = PanelAddress(Path(self.tmp.name) / "panel-address.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_running_only_while_something_listens_on_its_saved_address(self):
        self.assertFalse(iterm_script_running(self.address))
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        self.address.save(f"http://127.0.0.1:{port}/raVFcSUzJHOiHH0hqCZuYJo1/")
        self.assertTrue(iterm_script_running(self.address))
        listener.close()
        self.assertFalse(iterm_script_running(self.address))


if __name__ == "__main__":
    unittest.main()
