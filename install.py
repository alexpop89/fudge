#!/usr/bin/python3
"""Installs the Fudge panel. Pass --uninstall to remove it."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from claude_projects.installer import main  # noqa: E402

if __name__ == "__main__":
    main(sys.argv[1:])
