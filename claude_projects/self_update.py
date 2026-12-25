"""Keeps Fudge on the latest code, for its three users: the Claude Code pane, the `fudge` view and the iTerm2 script.

One check every two minutes for the whole install, however many of them run, pulls what was pushed (only when the
folder holds an .auto-update file). The pane hands a due check to a process of its own; the view and the script run
it in their loop, and restart if the checkout moved since they started, whoever moved it. An update may add hook
events, so every `fudge --json`, and the start of the view and of the script, registers any that are missing.
"""
from __future__ import annotations

import asyncio
import contextlib
import fcntl
import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Awaitable, Callable

from .installer import (AUTOLAUNCH, EVENTS, HOOK_COMMAND, INSTALL_DIR, SETTINGS, add_hooks, missing_events,
                        update_settings)
from .updater import Git, head, pull

UPDATE_SECONDS = 120
# presence opts in to pulling (restarting onto local commits is always on); its time is when the last check began
AUTO_UPDATE = INSTALL_DIR / ".auto-update"


async def keep_current(server) -> None:
    await follow(lambda: restart(server))


def watch_for_updates() -> threading.Event:
    """The same check run beside the `fudge` view's screen; the event is set once the view should restart."""
    updated = threading.Event()

    async def tell() -> None:
        updated.set()

    threading.Thread(target=asyncio.run, args=(follow(tell),), daemon=True).start()
    return updated


async def follow(restart: Callable[[], Awaitable[None]]) -> None:
    git = Git(INSTALL_DIR)
    started = await asyncio.to_thread(head, git)
    with contextlib.suppress(Exception):  # settings Fudge can't read or write must not end the update checks
        await asyncio.to_thread(ensure_hooks)
    while True:
        await asyncio.sleep(UPDATE_SECONDS)
        try:
            await check_once(git, started, restart)
        except Exception:  # noqa: BLE001 - a failed check must not stop the next one
            logging.exception("Fudge could not check for updates")


async def check_once(git, started: str, restart: Callable[[], Awaitable[None]]) -> None:
    if claim_check():
        logging.info("Fudge update check: %s", await asyncio.to_thread(pull, git))
    if started and await asyncio.to_thread(head, git) != started:
        await restart()


async def restart(server) -> None:
    """Frees the port first, so the new copy takes the same address."""
    await server.close()
    subprocess.Popen(["/usr/bin/osascript", "-e", f'tell application "iTerm2" to launch API script named "{AUTOLAUNCH.name}"'])
    os._exit(0)  # the new copy is starting; nothing here needs a clean shutdown


def claim_check() -> bool:
    """Whether this process runs the install's next check. The time on the opt-in file says when the last one began,
    read and set under a lock, so of all the panes, views and scripts one gets it."""
    try:
        with open(AUTO_UPDATE, "r+") as opted_in:  # closing it gives the lock back
            fcntl.flock(opted_in, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return _stamp_if_due(time.time())
    except OSError:  # not opted in, or another process is claiming it right now
        return False


def _stamp_if_due(now: float) -> bool:
    due = not 0 <= now - AUTO_UPDATE.stat().st_mtime < UPDATE_SECONDS  # a time in the future: the clock moved back
    if due:
        os.utime(AUTO_UPDATE, (now, now))
    return due


def check_from_pane() -> None:
    """The pane's share, on every `fudge --json`: starts a due check in a session of its own, which no closed
    terminal ends, and registers new hook events. It never waits for the check; the caller swallows what it raises."""
    if claim_check():
        subprocess.Popen([sys.executable, "-m", __name__], cwd=INSTALL_DIR, start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ensure_hooks()


def ensure_hooks(path: Path = SETTINGS, command: str = HOOK_COMMAND) -> None:
    """Adds our hook to the events that lack it, only where some event already has it: a checkout nobody installed,
    or one uninstalled, never adds itself. A read-only settings file is left alone."""
    missing = missing_events(json.loads(path.read_text()), command) if path.exists() else EVENTS
    if 0 < len(missing) < len(EVENTS) and os.access(path, os.W_OK):
        update_settings(path, add_hooks, command)


if __name__ == "__main__":  # the process `check_from_pane` starts
    pull(Git(INSTALL_DIR))
