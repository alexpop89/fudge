import os
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from claude_projects import desktop
from claude_projects.desktop import copy, iterm_script_running, notify, start_iterm_script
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


class FakeClock:
    """Stands in for `time` in desktop.py, so no test waits for real."""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


FIND_ITERM = ["/usr/bin/pgrep", "-ax", "-U", str(os.getuid()), "iTerm2"]
LAUNCH = ["/usr/bin/osascript", "-e", 'tell application "iTerm2" to launch API script named "claude_projects.py"']


class Answers:
    """`run` answering each call in turn: an exit status, or an error it raises."""

    def __init__(self, *answers):
        self.answers, self.commands = list(answers), []

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return subprocess.CompletedProcess(command, answer)


class StartItermScriptTest(unittest.TestCase):
    """The launcher is a stand-in file and `run` a fake: nothing here may reach the real iTerm2."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        folder = Path(self.tmp.name)
        self.address, self.launcher = PanelAddress(folder / "panel-address.json"), folder / "claude_projects.py"
        self.launcher.touch()
        self.clock = FakeClock()
        patched = mock.patch.multiple(desktop, AUTOLAUNCH=self.launcher, time=self.clock)
        patched.start()
        self.addCleanup(patched.stop)

    def test_without_fudge_s_launcher_nothing_is_run_or_waited_for(self):
        self.launcher.unlink()
        run = Answers()
        self.assertFalse(start_iterm_script(self.address, run))
        self.assertEqual((run.commands, self.clock.now), ([], 0))

    def test_osascript_is_never_run_unless_an_iterm2_process_is_found(self):
        for name, found in (("iTerm2 isn't open", 1), ("no pgrep", OSError()),
                            ("pgrep hangs", subprocess.TimeoutExpired("pgrep", 1))):
            with self.subTest(name):
                run = Answers(found)
                self.assertFalse(start_iterm_script(self.address, run))
                self.assertEqual((run.commands, self.clock.now), ([FIND_ITERM], 0))

    def test_a_launch_that_fails_is_not_waited_for(self):
        for name, launch in (("osascript fails", 1), ("no osascript", OSError()),
                             ("osascript hangs", subprocess.TimeoutExpired("osascript", 1))):
            with self.subTest(name):
                self.assertFalse(start_iterm_script(self.address, Answers(0, launch)))
                self.assertEqual(self.clock.now, 0)

    def test_answers_once_the_launched_script_listens_on_the_address_it_saves(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            url = f"http://127.0.0.1:{listener.getsockname()[1]}/raVFcSUzJHOiHH0hqCZuYJo1/"

            def comes_up(seconds):
                self.address.save(url)
                self.clock.now += seconds

            self.clock.sleep = comes_up
            run = Answers(0, 0)
            self.assertTrue(start_iterm_script(self.address, run))
        self.assertEqual(run.commands, [FIND_ITERM, LAUNCH])

    def test_one_deadline_covers_the_look_for_iterm2_the_launch_and_the_wait(self):
        timeouts, takes = [], iter((1, 5))

        def slow(command, timeout, **kwargs):
            timeouts.append(timeout)
            self.clock.now += next(takes)
            return subprocess.CompletedProcess(command, 0)

        self.assertFalse(start_iterm_script(self.address, slow))
        self.assertEqual(timeouts, [desktop.START_SECONDS, desktop.START_SECONDS - 1])
        self.assertAlmostEqual(self.clock.now, desktop.START_SECONDS, delta=0.5)


if __name__ == "__main__":
    unittest.main()
