"""What the terminal panel does on the Mac outside the terminal: notifications, the clipboard, and spotting the
iTerm2 script (so the two never notify twice for the same session)."""
from __future__ import annotations

import socket
import subprocess
from typing import Callable

from .panel_address import PanelAddress

# The message travels as an argument to the script, so no session name can be read as AppleScript.
_NOTIFY = ["/usr/bin/osascript", "-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "Fudge"',
           "-e", "end run"]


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
