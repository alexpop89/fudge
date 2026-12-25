"""Keeps an install current with its git upstream: fast-forward only, and never over local work.

It pulls only when the folder has no uncommitted edits and no commits that were not pushed, so a checkout
someone is working in is never touched. Restarting onto the new code is the caller's job.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Tuple

_TIMEOUT = 60  # seconds for one git call; past it git is killed, but not the helper processes it started
# So over http git ends a silent fetch by itself first, helpers and all: under 1 byte a second (nothing arrives, so a
# slow download is never cut) for 30 s, half of _TIMEOUT, which leaves as long again for what came before the silence.
_STALL_LIMIT = ("-c", "http.lowSpeedLimit=1", "-c", "http.lowSpeedTime=30")


class Git:
    """Runs git in one folder. iTerm2 scripts get a bare PATH, so it falls back to the command line tools' git."""

    def __init__(self, folder: Path):
        self._folder, self._git = Path(folder), shutil.which("git") or "/usr/bin/git"

    def __call__(self, *args: str) -> Tuple[int, str]:
        # F-UPDT-001: the folder's own repository, by name; GIT_DIR or GIT_WORK_TREE would point git at another one
        command = [self._git, "-C", str(self._folder), "--git-dir=.git", "--work-tree=.", *_STALL_LIMIT, *args]
        try:
            # F-BRAC-001: no terminal signal or prompt reaches git, and no sign-in dialog either; a merge cut short
            # would block every later pull
            # F-BRAC-013 shortcut: _STALL_LIMIT covers neither an ssh address nor the connecting itself. There an
            # https helper left behind ends by itself within minutes, an ssh one runs on until the network answers;
            # limit those if seen to linger
            done = subprocess.run(command, capture_output=True, text=True, timeout=_TIMEOUT, check=False,
                                  start_new_session=True, stdin=subprocess.DEVNULL,
                                  env={**os.environ, "GIT_ASKPASS": "", "SSH_ASKPASS_REQUIRE": "never"})
        except (OSError, subprocess.SubprocessError):
            return 1, ""
        return done.returncode, done.stdout.strip()


def head(git: Git) -> str:
    code, sha = git("rev-parse", "HEAD")
    return sha if code == 0 else ""


def pull(git: Git) -> str:
    """One of: updated, current, local changes, unpushed commits, fetch failed, merge failed, not a git checkout."""
    if git("rev-parse", "--abbrev-ref", "@{upstream}")[0] != 0:
        return "not a git checkout"
    if git("status", "--porcelain")[1]:
        return "local changes"
    if git("fetch", "--quiet")[0] != 0:
        return "fetch failed"
    return _fast_forward(git)


def _fast_forward(git: Git) -> str:
    if _count(git, "@{upstream}..HEAD"):
        return "unpushed commits"
    if not _count(git, "HEAD..@{upstream}"):
        return "current"
    return "updated" if git("merge", "--ff-only", "--quiet", "@{upstream}")[0] == 0 else "merge failed"


def _count(git: Git, revisions: str) -> int:
    code, out = git("rev-list", "--count", revisions)
    return int(out) if code == 0 and out.isdigit() else 0
