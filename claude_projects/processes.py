"""What `ps` says of one process: the state it is in, and when it started."""
from __future__ import annotations

import contextlib
import subprocess
from typing import Tuple

# The words Claude Code files procStart in, whatever this Mac's time zone and language.
_PS_ENV = {"TZ": "UTC0", "LC_ALL": "C"}


def read_process(pid: int, run=subprocess.run) -> Tuple[str, str]:
    """The process's state and its start as `ps` words them, ("", "") when it can't say."""
    command = ["/bin/ps", "-o", "stat=,lstart=", "-p", str(pid)]
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        line = run(command, env=_PS_ENV, capture_output=True, text=True, check=True).stdout
        state, _, started = line.strip().partition(" ")
        return state, started.strip()
    return "", ""
