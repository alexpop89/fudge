"""Pinned conversations: kept under their project in the panel, open or closed, until the user unpins them."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Dict, FrozenSet, List, Set, Tuple

from .events import CLOSED
from .transcripts import Conversation, is_session_id

DEFAULT_FILE = Path.home() / ".local" / "state" / "claude-projects" / "pins.json"
_REREAD_SECONDS = 15.0  # reading every transcript's timestamp each second would be wasteful
_CLOSED_ORDER = 10_000  # after every open session in the project


class PinStore:
    """Read from worker threads, changed on the event loop, so the set is swapped whole."""

    def __init__(self, path: Path = DEFAULT_FILE):
        self._path = Path(path)
        self._ids = frozenset(_load(self._path))

    def ids(self) -> FrozenSet[str]:
        return self._ids

    def set(self, session_id: str, pinned: bool) -> None:
        ids = self._ids | {session_id} if pinned else self._ids - {session_id}
        _save(self._path, ids)
        self._ids = frozenset(ids)


class PinnedConversations:
    """pins: ids(). index: entries() -> [(Conversation, mtime)]. resolver: root_for(directory) -> project root."""

    def __init__(self, pins, index, resolver, clock: Callable[[], float] = time.monotonic):
        self._pins, self._index, self._resolver, self._clock = pins, index, resolver, clock
        self._found: Dict[str, Tuple[Conversation, float]] = {}
        self._read_at, self._lock = None, threading.Lock()

    def is_pinned(self, session_id: str) -> bool:
        return session_id in self._pins.ids()

    def closed(self, live: Set[str]) -> List[Tuple[str, dict]]:
        """(project root, row) for each pinned conversation that isn't open, newest first."""
        found = self._transcripts()
        pinned = sorted((found[i] for i in self._pins.ids() - live if i in found), key=lambda entry: -entry[1])
        return [(self._resolver.root_for(c.cwd), _row(c, mtime, order)) for order, (c, mtime) in enumerate(pinned)]

    def _transcripts(self) -> Dict[str, Tuple[Conversation, float]]:
        with self._lock:
            if self._read_at is None or self._clock() - self._read_at >= _REREAD_SECONDS:
                self._found = {conversation.session_id: (conversation, mtime) for conversation, mtime in self._index.entries()}
                self._read_at = self._clock()
            return self._found


def _row(conversation: Conversation, mtime: float, order: int) -> dict:
    return {"id": conversation.session_id, "conversation": conversation.session_id, "name": conversation.title,
            "status": CLOSED, "pinned": True, "updated": int(mtime), "since": None, "shortcut": "",
            "order": _CLOSED_ORDER + order, "agents": []}


def _load(path: Path) -> Set[str]:
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError):
        return set()
    return {item for item in saved if is_session_id(item)} if isinstance(saved, list) else set()


def _save(path: Path, ids) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w") as handle:
        json.dump(sorted(ids), handle)
    os.replace(tmp_path, path)
