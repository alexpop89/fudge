"""Connects sessions, Claude's registry, history, the renamer and static assets into server routes (no iterm2 import)."""
from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict

from .renamer import RenameRefused
from .server import Asset, Routes

STATIC_DIR = Path(__file__).with_name("static")
_JS = "text/javascript; charset=utf-8"
_ASSETS = {
    "": ("index.html", "text/html; charset=utf-8"),
    "panel.css": ("panel.css", "text/css; charset=utf-8"),
    "live.css": ("live.css", "text/css; charset=utf-8"),
    "panel.js": ("panel.js", _JS),
    "dom.js": ("dom.js", _JS),
    "menu.js": ("menu.js", _JS),
    "rename.js": ("rename.js", _JS),
    "older.js": ("older.js", _JS),
    "needs.js": ("needs.js", _JS),
    "agents.js": ("agents.js", _JS),
    "usage.js": ("usage.js", _JS),
    "pins.js": ("pins.js", _JS),
}


@dataclass(frozen=True)
class Services:
    source: Any  # snapshots() -> [SessionSnapshot]
    builder: Any  # build(snapshots) -> dict
    terminal: Any  # focus(session_id) -> bool
    renamer: Any  # rename(session_id, name) -> str, raises RenameRefused
    history: Any  # build() -> dict
    resumer: Any  # async resume(session_id) -> Optional[dict]
    usage: Any  # () -> Optional[dict], plan usage for the footer
    pins: Any  # ids(), set(conversation_id, pinned)


def load_assets(directory: Path = STATIC_DIR) -> Dict[str, Asset]:
    return {route: Asset(kind, (directory / name).read_bytes()) for route, (name, kind) in _ASSETS.items()}


def assets_digest(assets: Dict[str, Asset]) -> str:
    """Fingerprint of the panel files: an open panel reloads itself when a restart ships different ones."""
    digest = hashlib.sha256()
    for route in sorted(assets):
        digest.update(f"{route}\0{assets[route].content_type}\0".encode() + assets[route].body + b"\0")
    return digest.hexdigest()[:16]


def _state(services: Services, snapshots) -> dict:
    return dict(services.builder.build(snapshots), usage=services.usage())


def build_routes(services: Services, assets: Dict[str, Asset]) -> Routes:
    build = assets_digest(assets)

    async def state() -> dict:
        # Building reads files and may run git, so keep it off the event loop.
        return dict(await asyncio.to_thread(_state, services, await services.source.snapshots()), build=build)

    async def rename(session_id: str, name: str) -> dict:
        try:
            return {"ok": True, "name": await services.renamer.rename(session_id, name)}
        except RenameRefused as refusal:
            return {"ok": False, "error": str(refusal)}

    async def history() -> dict:
        return await asyncio.to_thread(lambda: unpinned(services.history.build(), services.pins.ids()))

    async def pin(session_id: str, pinned: bool) -> None:
        services.pins.set(session_id, pinned)

    return Routes(assets, state, services.terminal.focus, rename, history, services.resumer.resume, pin)


def unpinned(history: dict, pinned) -> dict:
    """Pinned conversations live under their project, so Older conversations leaves them out."""
    # shortcut: pins beyond the listed 200 aren't subtracted from the total; filter in HistoryView if that matters.
    rows = [row for row in history["conversations"] if row["id"] not in pinned]
    return dict(history, conversations=rows, total=history["total"] - (len(history["conversations"]) - len(rows)))
