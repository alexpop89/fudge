"""Resolves which project a working directory belongs to."""
from __future__ import annotations

import subprocess
import time
from typing import Callable, Dict, Optional, Tuple

GitRoot = Callable[[str], Optional[str]]


def git_toplevel(cwd: str) -> Optional[str]:
    command = ["git", "-C", cwd, "rev-parse", "--show-toplevel"]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


class ProjectResolver:
    """A project is the git repository a directory is in, or the directory itself outside git."""

    def __init__(self, git_root: GitRoot = git_toplevel, ttl: float = 60.0, clock: Callable[[], float] = time.monotonic):
        self._git_root, self._ttl, self._clock = git_root, ttl, clock
        self._cache: Dict[str, Tuple[str, float]] = {}

    def root_for(self, cwd: str) -> str:
        if not cwd:
            return ""
        cached = self._cache.get(cwd)
        if cached is None or self._clock() - cached[1] >= self._ttl:
            cached = self._cache[cwd] = (self._git_root(cwd) or cwd, self._clock())
        return cached[0]
