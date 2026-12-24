"""Connects iTerm2's sessions and Claude's registry to the script's server routes (no iterm2 import)."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from .server import Routes


@dataclass(frozen=True)
class Services:
    source: Any  # snapshots() -> [SessionSnapshot]
    builder: Any  # build(snapshots) -> dict
    terminal: Any  # focus(session_id) -> bool
    resumer: Any  # async resume(session_id) -> Optional[dict]
    opened: Any  # live_session_ids(): what is open now, and the claims on tabs Claude has since taken over, ended


def build_routes(services: Services) -> Routes:
    async def state() -> dict:
        # Building reads files and may run git, so keep it off the event loop.
        return await asyncio.to_thread(services.builder.build, await services.source.snapshots())

    return Routes(state, services.terminal.focus, services.resumer.resume)
