#!/usr/bin/python3
"""Claude Code hook entry point: records per-session status for the Fudge panel."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from claude_projects.hook import main  # noqa: E402

if __name__ == "__main__":
    main()
