"""Keeps the parsed transcripts in memory, re-reading only the files that changed since the last refresh."""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple

from .transcripts import Conversation, is_session_id, read_conversation

DEFAULT_DIR = Path.home() / ".claude" / "projects"
Found = Tuple[Conversation, float]  # the conversation and its file's mtime (last activity)


class _Cached(NamedTuple):
    stamp: Tuple[int, int]  # (st_mtime_ns, st_size)
    conversation: Optional[Conversation]  # None: unreadable or not an interactive conversation
    mtime: float


class HistoryIndex:
    """reader: path -> Optional[Conversation]. Calls come from worker threads, so the cache is locked."""

    def __init__(self, directory: Path = DEFAULT_DIR, reader: Callable = read_conversation):
        self._dir, self._reader = Path(directory), reader
        self._cache: Dict[Path, _Cached] = {}
        self._lock = threading.Lock()

    def entries(self) -> List[Found]:
        with self._lock:
            return list(self._newest().values())

    def find(self, session_id: str) -> Optional[Found]:
        with self._lock:
            return self._newest().get(session_id)

    def _newest(self) -> Dict[str, Found]:
        """One entry per session id; a session copied into two folders keeps its most recently touched file."""
        newest: Dict[str, Found] = {}
        for cached in self._refresh().values():
            conversation = cached.conversation
            if conversation and cached.mtime >= newest.get(conversation.session_id, (None, -1.0))[1]:
                newest[conversation.session_id] = (conversation, cached.mtime)
        return newest

    def _refresh(self) -> Dict[Path, _Cached]:
        fresh = {path: self._cached(path) for path in self._paths()}
        self._cache = {path: cached for path, cached in fresh.items() if cached}
        return self._cache

    def _paths(self) -> List[Path]:
        try:
            return [path for path in self._dir.glob("*/*.jsonl") if is_session_id(path.stem)]
        except OSError:
            return []

    def _cached(self, path: Path) -> Optional[_Cached]:
        try:
            info = os.stat(path)
        except OSError:
            return None
        stamp = (info.st_mtime_ns, info.st_size)
        known = self._cache.get(path)
        return known if known and known.stamp == stamp else _Cached(stamp, self._reader(path), info.st_mtime)
