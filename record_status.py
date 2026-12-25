#!/usr/bin/python3
"""Claude Code hook entry point: records per-session status for the Fudge panel."""
import contextlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if __name__ == "__main__":
    with contextlib.suppress(Exception):  # a broken update must never put an error into a Claude session
        from claude_projects.hook import main
        main()
