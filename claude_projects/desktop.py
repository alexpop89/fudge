"""What Fudge does on the Mac outside the terminal: notifications, the clipboard, and spotting the iTerm2 script
(so the two never notify twice for the same session) or starting it when it has stopped."""
from __future__ import annotations

import os
import socket
import subprocess
import time
from typing import Callable

from .installer import AUTOLAUNCH, LAUNCH_SCRIPT
from .panel_address import PanelAddress

# The message travels as an argument to the script, so no session name can be read as AppleScript.
_NOTIFY = ["/usr/bin/osascript", "-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "Fudge"',
           "-e", "end run"]
# Asked before a click runs any AppleScript, which may open iTerm2, or put up a dialog looking for one that isn't
# installed. -a: pgrep leaves out its own ancestors, and a click made inside iTerm2 has iTerm2 as one. -U: the iTerm2
# of someone else logged in to this Mac is not ours.
_FIND_ITERM = ["/usr/bin/pgrep", "-ax", "-U", str(os.getuid()), "iTerm2"]
# The launch and the script coming up take about 3 s. The pane gives a whole click 20 s, and the two asks that
# follow a start may take 5 s each.
START_SECONDS = 8
_POLL_SECONDS = 0.1  # how often the wait looks: a look on localhost costs next to nothing


def notify(message: str, run: Callable = subprocess.run) -> None:
    try:
        run([*_NOTIFY, message], capture_output=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        pass  # a missed notification is not worth breaking the panel over


def copy(text: str, run: Callable = subprocess.run) -> bool:
    try:
        return run(["/usr/bin/pbcopy"], input=text, text=True, capture_output=True, timeout=5, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def iterm_script_running(address: PanelAddress = PanelAddress()) -> bool:
    port, _ = address.load()
    if not port:
        return False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return True
    except OSError:
        return False


def start_iterm_script(address: PanelAddress = PanelAddress(), run: Callable = subprocess.run) -> bool:
    """Launches Fudge's script in an iTerm2 that is already open; True once it listens, within START_SECONDS."""
    if not AUTOLAUNCH.is_file():
        return False
    deadline = time.monotonic() + START_SECONDS  # one for the look for iTerm2, the launch and the wait together
    launched = _succeeds(_FIND_ITERM, deadline, run) and _succeeds(LAUNCH_SCRIPT, deadline, run)
    return launched and _listens_by(deadline, address)


def _succeeds(command: list, deadline: float, run: Callable) -> bool:
    try:
        left = deadline - time.monotonic()
        return run(command, capture_output=True, timeout=left, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _listens_by(deadline: float, address: PanelAddress) -> bool:
    while not iterm_script_running(address):
        if time.monotonic() >= deadline:
            return False
        time.sleep(_POLL_SECONDS)
    return True
