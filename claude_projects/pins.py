"""Pinned conversations: kept under their project in the panel, open or closed, until the user unpins them.
A conversation moved to the background goes on under a new id, and its pin goes with it."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from contextlib import suppress
from pathlib import Path
from typing import Callable, Dict, FrozenSet, List, Mapping, Optional, Set, Tuple

from .events import CLOSED
from .history_index import DirectTranscripts, TranscriptCache
from .moves import moved_to
from .transcripts import Conversation, is_session_id

_CLOSED_ORDER = 10_000  # after every open session in the project


def default_file(home: Path) -> Path:
    return home / ".local" / "state" / "claude-projects" / "pins.json"


DEFAULT_FILE = default_file(Path.home())


class PinStore:
    """The file is read at every ask: the hook and every panel write it."""

    def __init__(self, path: Path = DEFAULT_FILE):
        self._path = Path(path)

    def ids(self) -> FrozenSet[str]:
        return frozenset(_load(self._path))

    def set(self, session_id: str, pinned: bool) -> None:
        ids = self.ids() | {session_id} if pinned else self.ids() - {session_id}
        _save(self._path, ids)


def keep_pin(env: Mapping[str, str], old: str, new: str) -> None:
    """Pins `new` too when `old` is pinned: a pin follows the link in `old`'s transcript, and Claude Code deletes that
    after some weeks. env: its HOME says whose pins, and without one none are touched. A failed save costs only this."""
    if not env.get("HOME"):
        return
    pins = PinStore(default_file(Path(env["HOME"])))
    if old in pins.ids():
        with suppress(OSError):
            pins.set(new, True)


class FollowingPins:
    """The pins as they read now: each covers its conversation and every one that was moved on to (moves.py).
    store: ids(), set(id, pinned). transcripts: get(session_id) -> (Conversation, mtime) or None."""

    def __init__(self, store, transcripts):
        self._store, self._transcripts = store, transcripts

    def chains(self) -> List[Tuple[str, ...]]:
        """(pinned id, then every id it went on as) for each pin."""
        return [(pin, *moved_to(pin, self._transcripts)) for pin in self._store.ids()]

    def ids(self) -> FrozenSet[str]:
        return frozenset(one for chain in self.chains() for one in chain)

    def set(self, session_id: str, pinned: bool) -> None:
        if pinned:
            return self._store.set(session_id, True)
        for chain in self.chains():
            if session_id in chain:
                self._store.set(chain[0], False)


class PinnedConversations:
    """pins: ids(). index: entries() -> [(Conversation, mtime)]. resolver: root_for(directory) -> project root."""

    def __init__(self, pins, index, resolver, clock: Callable[[], float] = time.monotonic):
        self._resolver, self._transcripts = resolver, TranscriptCache(index, clock)
        self._pins = FollowingPins(pins, self._transcripts)

    def is_pinned(self, session_id: str) -> bool:
        return session_id in self._pins.ids()

    def closed(self, live: Set[str]) -> List[Tuple[str, dict]]:
        """(project root, row) for each pinned conversation that isn't open, newest first. A moved one shows as what
        it last went on as, and not at all while any of those is open."""
        found = self._transcripts.all()
        latest = {next((one for one in reversed(chain) if one in found), None)
                  for chain in self._pins.chains() if live.isdisjoint(chain)}
        pinned = sorted((found[i] for i in latest - {None}), key=lambda entry: -entry[1])
        return [(self._resolver.root_for(c.cwd), _row(c, mtime, order)) for order, (c, mtime) in enumerate(pinned)]


def _row(conversation: Conversation, mtime: float, order: int) -> dict:
    return {"id": conversation.session_id, "conversation": conversation.session_id, "name": conversation.title,
            "status": CLOSED, "pinned": True, "updated": int(mtime), "since": None, "shortcut": "",
            "order": _CLOSED_ORDER + order, "agents": []}


def _load(path: Path) -> Set[str]:
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError, RecursionError):
        return set()
    return {item for item in saved if is_session_id(item)} if isinstance(saved, list) else set()


def _save(path: Path, ids) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w") as handle:
        json.dump(sorted(ids), handle)
    os.replace(tmp_path, path)


def cli_pin(conversation_id: str, switch: str, pins: Optional[FollowingPins] = None) -> int:
    """`fudge --pin <id> on|off`, which the Claude Code pane runs; exit 1 for anything it can't use."""
    if not is_session_id(conversation_id) or switch not in ("on", "off"):
        print("usage: fudge --pin <conversation id> on|off", file=sys.stderr)
        return 1
    (pins or FollowingPins(PinStore(), DirectTranscripts())).set(conversation_id, switch == "on")
    return 0
