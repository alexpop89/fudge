"""Keeps the running panel on the latest code.

Every two minutes: pull what was pushed (only when the folder holds an .auto-update file), then restart if the
checkout moved since this script started, whether by that pull or by a commit made here. An update may add
hook events, so a fresh start registers any that are missing.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Awaitable, Callable

from .installer import AUTOLAUNCH, HOOK_COMMAND, INSTALL_DIR, SETTINGS, add_hooks, missing_events, update_settings
from .updater import Git, head, pull

UPDATE_SECONDS = 120
AUTO_UPDATE = INSTALL_DIR / ".auto-update"  # presence opts in to pulling; restarting onto local commits is always on


async def keep_current(server) -> None:
    git = Git(INSTALL_DIR)
    started = await asyncio.to_thread(head, git)
    while True:
        await asyncio.sleep(UPDATE_SECONDS)
        try:
            await check_once(git, started, lambda: restart(server))
        except Exception:  # noqa: BLE001 - a failed check must not stop the next one
            logging.exception("Fudge could not check for updates")


async def check_once(git, started: str, restart: Callable[[], Awaitable[None]]) -> None:
    if AUTO_UPDATE.exists():
        logging.info("Fudge update check: %s", await asyncio.to_thread(pull, git))
    if started and await asyncio.to_thread(head, git) != started:
        await restart()


async def restart(server) -> None:
    """Frees the port first, so the new copy takes the same address and the open panel reloads itself."""
    await server.close()
    subprocess.Popen(["/usr/bin/osascript", "-e", f'tell application "iTerm2" to launch API script named "{AUTOLAUNCH.name}"'])
    os._exit(0)  # the new copy is starting; nothing here needs a clean shutdown


def ensure_hooks(path: Path = SETTINGS, command: str = HOOK_COMMAND) -> None:
    settings = json.loads(path.read_text()) if path.exists() else {}
    if missing_events(settings, command):
        update_settings(path, add_hooks, command)
