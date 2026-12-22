import contextlib
import curses
import io
import locale
import logging
import os
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from claude_projects import tui_app

ROOT = Path(__file__).resolve().parents[1]
_HANG, _PATIENCE = 30, 10  # seconds: a git call that hangs outlasts the longest wait for the view
# the view with its two-minute wait cut short, noting each start
_DRIVER = """import os, sys
sys.path.insert(0, {root!r})
from claude_projects import self_update, tui_app
self_update.UPDATE_SECONDS = 0.2
with open({starts!r}, "a") as starts:
    starts.write(str(os.getpid()) + "\\n")
tui_app.main()
"""


class OnePollWindow:
    """The curses window `run` draws on, good for one poll: the update may land during it, then `pressed` is
    what get_wch gives. A second poll fails instead of hanging: the loop should have stopped."""

    def __init__(self, updated, landed, pressed):
        self.updated, self.landed, self.pressed = updated, landed, [pressed]
        self.erase = self.addstr = self.refresh = self.timeout = lambda *args: None

    def getmaxyx(self):
        return 24, 80

    def get_wch(self):
        if self.landed:
            logging.error("Fudge could not check for updates")
            self.updated.set()
        pressed = self.pressed.pop()
        if isinstance(pressed, BaseException):
            raise pressed
        return pressed


class MainTest(unittest.TestCase):
    def view(self, landed, pressed):
        """`main` through one poll: what it did to the process (execv, _exit) and what it printed."""
        updated, printed = threading.Event(), io.StringIO()
        window = OnePollWindow(updated, landed, pressed)
        core = mock.Mock(**{"state.return_value": {"projects": []}, "history.return_value": {"conversations": [], "total": 0}})
        with mock.patch.multiple(tui_app, watch_for_updates=lambda: updated, LocalCore=lambda: core, _attributes=dict), \
                mock.patch.multiple(curses, curs_set=mock.DEFAULT, mousemask=mock.DEFAULT,
                                    wrapper=lambda draw, *args: draw(window, *args)), \
                mock.patch.multiple(os, execv=mock.DEFAULT, _exit=mock.DEFAULT) as process, \
                mock.patch.object(locale, "setlocale"), mock.patch.object(logging.root, "handlers", []), \
                contextlib.redirect_stderr(printed):
            try:
                tui_app.main()
            except KeyboardInterrupt:  # left alone it would stop the whole test run
                self.fail("Ctrl-C got past main")
        return process["execv"], process["_exit"], printed.getvalue()

    def test_restarts_onto_new_code_only_after_an_update_landed(self):
        execv, _, printed = self.view(landed=True, pressed=curses.error())
        execv.assert_called_once_with(sys.executable, [sys.executable, *sys.argv])
        self.assertEqual(printed, "")  # a logged failure never lands on the curses screen
        with self.subTest("a quit in the same poll wins"):  # F-BRAC-004
            execv, _, _ = self.view(landed=True, pressed="q")
            execv.assert_not_called()

    def test_quitting_ends_the_process_without_shutting_python_down(self):
        # F-BRAC-003, F-BRAC-011: a normal exit joins the update check's thread, and so waits for its git call
        for pressed in ("q", KeyboardInterrupt()):
            with self.subTest(pressed=pressed):
                execv, ended, _ = self.view(landed=False, pressed=pressed)
                execv.assert_not_called()
                ended.assert_called_once_with(0)


class TerminalTest(unittest.TestCase):
    """The real view in a pseudo-terminal of its own, its state and its git all inside a temporary folder."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)  # registered first, so it runs after the cleanups that read this folder
        # a suite run as a background job ignores Ctrl-C and hands that down; a handled signal resets in the child
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.default_int_handler))

    def start(self, script, git):
        """Runs `script` in a new terminal, with the shell line `git` as the only git it finds."""
        fake = self.folder / "git"
        fake.write_text(f"#!/bin/sh\n{git}\n")
        fake.chmod(0o755)
        env = {"HOME": self.tmp.name, "CLAUDE_PROJECTS_STATUS_DIR": str(self.folder / "status"), "TERM": "xterm-256color",
               "PATH": f"{self.folder}:/usr/bin:/bin", "LANG": "en_US.UTF-8", "LINES": "24", "COLUMNS": "80"}
        self.screen, slave = os.openpty()
        self.view = subprocess.Popen([sys.executable, str(script)], env=env, stdin=slave, stdout=slave, stderr=slave,
                                     start_new_session=True)
        os.close(slave)
        self.output = b""
        self.addCleanup(os.close, self.screen)
        self.addCleanup(self.view.kill)

    def wait_for(self, done):
        end = time.monotonic() + _PATIENCE
        while not done():
            self.assertLess(time.monotonic(), end, self.output[-1000:])
            if select.select([self.screen], [], [], 0.05)[0]:  # undrained, a view can't finish writing and exit
                with contextlib.suppress(OSError):  # the terminal closes with the view
                    self.output += os.read(self.screen, 65536)

    def assert_quits(self, quit_):
        quit_()
        self.wait_for(lambda: self.view.poll() is not None)
        self.assertEqual(self.view.returncode, 0)
        self.assertNotIn(b"Traceback", self.output)

    def stop_git(self, calls):
        for pid in calls.read_text().split() if calls.exists() else []:
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(pid), signal.SIGKILL)

    def test_quitting_never_waits_for_a_git_call(self):
        for name, quit_ in (("q", lambda: os.write(self.screen, b"q")),
                            ("Ctrl-C", lambda: self.view.send_signal(signal.SIGINT))):
            with self.subTest(name):
                calls = self.folder / name
                self.addCleanup(self.stop_git, calls)
                self.start(ROOT / "fudge", f"echo $$ >> '{calls}'\nexec sleep {_HANG}")
                self.wait_for(lambda: b"search" in self.output and calls.exists())  # drawn, with git hanging
                self.assert_quits(quit_)

    def test_an_update_restarts_the_view_in_the_same_process(self):
        head, asked, starts, driver = (self.folder / name for name in ("head", "asked", "starts", "driver.py"))
        head.write_text("abc")
        driver.write_text(_DRIVER.format(root=str(ROOT), starts=str(starts)))
        self.start(driver, f"cat '{head}'\necho >> '{asked}'")
        self.wait_for(lambda: b"search" in self.output and asked.exists())  # the starting commit has been read
        head.write_text("def")
        self.wait_for(lambda: self.output.count(b"search") == 2)  # drawn again, by the new start
        self.assertEqual(starts.read_text().split(), [str(self.view.pid)] * 2)
        self.assert_quits(lambda: os.write(self.screen, b"q"))


if __name__ == "__main__":
    unittest.main()
