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
import termios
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
# a curses whose import blocks inside a weakref callback, where an exception is printed and then swallowed
_SLOW_CURSES = """import time, weakref
weakref.ref(lambda: 0, lambda _: (open({marker!r}, "w").close(), time.sleep({hang})))
"""
# the view's shell stand-in: it leads the terminal's session, ignores the hang-up, and starts the view reading /dev/tty
_LEADER = """import fcntl, os, signal, subprocess, sys, termios, time
signal.signal(signal.SIGHUP, signal.SIG_IGN)
fcntl.ioctl(0, termios.TIOCSCTTY, 0)
view = subprocess.Popen([sys.executable, {fudge!r}], stdin=open("/dev/tty"))
open({pid!r}, "w").write(str(view.pid))
while not os.path.exists({release!r}):
    view.poll()  # reaps a view that ends, so the test can tell it from one that runs
    time.sleep(0.05)
"""
# the view with Ctrl-C arriving as curses opens the screen: just after it set the terminal up, or before it started
_INTERRUPTED_OPENING = """import curses, sys
sys.path.insert(0, {root!r})
from claude_projects import tui_app
opened = curses.initscr
def interrupted():
    if {after_setup}:
        opened()
    raise KeyboardInterrupt
curses.initscr = interrupted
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
        """`main` through one poll: its execv, as a mock, and what it printed."""
        updated, printed = threading.Event(), io.StringIO()
        window = OnePollWindow(updated, landed, pressed)
        core = mock.Mock(**{"state.return_value": {"projects": []}, "history.return_value": {"conversations": [], "total": 0}})
        with mock.patch.multiple(tui_app, watch_for_updates=lambda: updated, LocalCore=lambda: core, _attributes=dict,
                                 _terminal_gone=lambda: False), \
                mock.patch.multiple(curses, curs_set=mock.DEFAULT, mousemask=mock.DEFAULT,
                                    wrapper=lambda draw, *args: draw(window, *args)), \
                mock.patch.multiple(os, execv=mock.DEFAULT, _exit=mock.DEFAULT) as process, \
                mock.patch.object(signal, "signal"), \
                mock.patch.object(locale, "setlocale"), mock.patch.object(logging.root, "handlers", []), \
                contextlib.redirect_stderr(printed):
            tui_app.main()
        return process["execv"], printed.getvalue()

    def test_restarts_onto_new_code_only_after_an_update_landed(self):
        execv, printed = self.view(landed=True, pressed=curses.error())
        execv.assert_called_once_with(sys.executable, [sys.executable, *sys.argv])
        self.assertEqual(printed, "")  # a logged failure never lands on the curses screen
        with self.subTest("a quit in the same poll wins"):  # F-BRAC-004
            execv, _ = self.view(landed=True, pressed="q")
            execv.assert_not_called()

    def test_the_view_starts_even_without_the_fallback_language(self):
        with mock.patch.object(locale, "setlocale", side_effect=locale.Error) as asked:
            tui_app._set_locale()
        self.assertEqual(asked.call_args_list, [mock.call(locale.LC_ALL, ""), mock.call(locale.LC_CTYPE, "C.UTF-8")])

    def test_a_background_session_is_drawn_dim(self):
        with mock.patch.multiple(curses, start_color=mock.DEFAULT, use_default_colors=mock.DEFAULT,
                                 init_pair=mock.DEFAULT, color_pair=mock.DEFAULT):
            self.assertEqual(tui_app._attributes()["background"], curses.A_DIM)


class TerminalTest(unittest.TestCase):
    """The real view in a pseudo-terminal of its own, its state and its git all inside a temporary folder."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)  # registered first, so it runs after the cleanups that read this folder

    def start(self, script, git, **env):
        """Runs `script` in a new terminal, with the shell line `git` as the only git it finds."""
        fake = self.folder / "git"
        fake.write_text(f"#!/bin/sh\n{git}\n")
        fake.chmod(0o755)
        env = {"HOME": self.tmp.name, "CLAUDE_PROJECTS_STATUS_DIR": str(self.folder / "status"), "TERM": "xterm-256color",
               "PATH": f"{self.folder}:/usr/bin:/bin", "LANG": "en_US.UTF-8", "LINES": "24", "COLUMNS": "80",
               "PYTHONPATH": str(self.folder), **env}
        self.screen, slave = os.openpty()
        self.view = subprocess.Popen([sys.executable, str(script)], env=env, stdin=slave, stdout=slave, stderr=slave,
                                     start_new_session=True)
        os.close(slave)
        self.output = b""
        self.addCleanup(self.close_screen, self.screen)
        self.addCleanup(self.view.kill)

    def close_screen(self, screen):
        with contextlib.suppress(OSError):  # a test may have closed its end already
            os.close(screen)

    def wait_for(self, done):
        end = time.monotonic() + _PATIENCE
        while not done():
            self.assertLess(time.monotonic(), end, self.output[-1000:])
            if select.select([self.screen], [], [], 0.05)[0]:  # undrained, a view can't finish writing and exit
                with contextlib.suppress(OSError):  # the terminal closes with the view
                    self.output += os.read(self.screen, 65536)

    def assert_quits(self, quit_, status=0):
        quit_()
        self.wait_for(lambda: self.view.poll() is not None)
        self.assertEqual(self.view.returncode, status)
        self.assertNotIn(b"Traceback", self.output)

    def kill_listed(self, pids):
        for pid in pids.read_text().split() if pids.exists() else []:
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(pid), signal.SIGKILL)

    def running(self, pid):
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, 0)
            return True
        return False

    def test_quitting_never_waits_for_a_git_call(self):
        for name, quit_, status in (("q", lambda: os.write(self.screen, b"q"), 0),
                                    ("Ctrl-C", lambda: self.view.send_signal(signal.SIGINT), 130)):
            with self.subTest(name):
                calls = self.folder / name
                self.addCleanup(self.kill_listed, calls)
                self.start(ROOT / "fudge", f"echo $$ >> '{calls}'\nexec sleep {_HANG}")
                self.wait_for(lambda: b"search" in self.output and calls.exists())  # drawn, with git hanging
                self.assert_quits(quit_, status)
                # on Linux a view can exit before its last output is read
                self.wait_for(lambda: b"\x1b[?1049l" in self.output)
                self.assertEqual(self.output.count(b"\x1b[?1049l"), 1)  # the screen is put back once, not twice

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

    def test_a_terminal_language_that_is_not_installed_still_starts_the_view(self):
        self.start(ROOT / "fudge", "exit 1", LC_ALL="xx_XX.UTF-8")
        self.wait_for(lambda: b"search" in self.output)
        self.assertIn("⏎".encode(), self.output)  # and draws its symbols as themselves
        self.assert_quits(lambda: os.write(self.screen, b"q"))

    def test_a_closed_terminal_ends_the_view(self):
        self.start(ROOT / "fudge", "exit 1")
        self.wait_for(lambda: b"search" in self.output)
        self.close_screen(self.screen)  # as GNU screen closes a window: the view's process is left running
        self.assertEqual(self.view.wait(_PATIENCE), 0)

    def test_ctrl_c_while_importing_quits_quietly(self):
        marker = self.folder / "importing"
        (self.folder / "curses.py").write_text(_SLOW_CURSES.format(marker=str(marker), hang=_HANG))
        self.start(ROOT / "fudge", "exit 1")
        self.wait_for(marker.exists)
        self.assert_quits(lambda: self.view.send_signal(signal.SIGINT), 130)

    def test_a_view_on_dev_tty_runs_until_its_session_leader_and_terminal_are_gone(self):
        pid_file, release, calls = (self.folder / name for name in ("view_pid", "release", "calls"))
        (self.folder / "leader.py").write_text(
            _LEADER.format(fudge=str(ROOT / "fudge"), pid=str(pid_file), release=str(release)))
        self.addCleanup(self.kill_listed, calls)
        self.addCleanup(self.kill_listed, pid_file)
        self.start(self.folder / "leader.py", f"echo $$ >> '{calls}'\nexec sleep {_HANG}")
        self.wait_for(lambda: b"search" in self.output and calls.exists())  # drawn, with git hanging
        polled = time.monotonic() + 3 * tui_app._POLL_MS / 1000
        self.wait_for(lambda: time.monotonic() > polled)
        view = int(pid_file.read_text())
        self.assertTrue(self.running(view), "the view ended while its terminal was there")
        release.touch()  # the leader exits
        self.view.wait(_PATIENCE)
        self.close_screen(self.screen)  # on Linux a terminal outlives its session leader, until its last end closes
        end = time.monotonic() + _PATIENCE
        while self.running(view):  # no reading: the screen is closed
            self.assertLess(time.monotonic(), end, "the view kept running without its terminal")
            time.sleep(0.05)

    def test_ctrl_c_before_or_while_curses_opens_the_screen_quits_with_the_terminal_echoing(self):
        for name, after_setup in (("after the terminal is set up", True), ("before curses has started", False)):
            with self.subTest(name):
                driver = self.folder / "driver.py"
                driver.write_text(_INTERRUPTED_OPENING.format(root=str(ROOT), after_setup=after_setup))
                self.start(driver, "exit 1")
                self.assert_quits(lambda: None, 130)
                local_modes = termios.tcgetattr(self.screen)[3]
                self.assertTrue(local_modes & termios.ECHO)


if __name__ == "__main__":
    unittest.main()
