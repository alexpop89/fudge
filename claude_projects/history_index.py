"""Keeps the parsed transcripts in memory, re-reading only the files that changed since the last refresh."""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple

from .transcripts import Conversation, is_session_id, read_conversation, read_conversation_fast

DEFAULT_DIR = Path.home() / ".claude" / "projects"
Found = Tuple[Conversation, float]  # the conversation and its file's mtime (last activity)


class DirectTranscripts:
    """get(session_id) -> (Conversation, mtime), reading just that conversation's transcript, and only once: make one
    for each job."""

    def __init__(self, projects: Path = DEFAULT_DIR, reader: Callable = read_conversation_fast):
        self._projects, self._reader = Path(projects), reader
        self._found: Dict[str, Optional[Found]] = {}

    def get(self, session_id: str) -> Optional[Found]:
        if session_id not in self._found:
            self._found[session_id] = self._newest(session_id)
        return self._found[session_id]

    def _newest(self, session_id: str) -> Optional[Found]:
        # the newest file, and a link over the file it points at, as HistoryIndex chooses
        paths = sorted(self._projects.glob(f"*/{session_id}.jsonl"), key=lambda path: (path.stat().st_mtime, path.is_symlink()))
        conversation = self._reader(paths[-1]) if paths else None
        return (conversation, paths[-1].stat().st_mtime) if conversation else None


class _Cached(NamedTuple):
    stamp: Tuple[int, int]  # (st_mtime_ns, st_size)
    conversation: Optional[Conversation]  # None: unreadable or not an interactive conversation
    mtime: float
    linked: bool  # a link to a transcript filed under another project's folder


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
        """One entry per session id: a session copied into two folders keeps its most recently touched file, and a
        session linked into a second folder keeps the link, which is newer: it was put there to move the session."""
        newest: Dict[str, Tuple[Found, Tuple[float, bool]]] = {}
        for cached in self._refresh().values():
            conversation, rank = cached.conversation, (cached.mtime, cached.linked)
            if conversation and rank >= newest.get(conversation.session_id, (None, (-1.0, False)))[1]:
                newest[conversation.session_id] = ((conversation, cached.mtime), rank)
        return {session_id: found for session_id, (found, _) in newest.items()}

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
        return known if known and known.stamp == stamp else _Cached(stamp, self._reader(path), info.st_mtime, path.is_symlink())


class TranscriptCache:
    """The index's conversations by id, re-read at most every 15 seconds: reading every transcript's timestamp each
    second would be wasteful. Read from worker threads, so the refresh is locked."""

    def __init__(self, index, clock: Callable[[], float] = time.monotonic, ttl: float = 15.0):
        self._index, self._clock, self._ttl = index, clock, ttl
        self._found: Dict[str, Found] = {}
        self._read_at: Optional[float] = None
        self._lock = threading.Lock()

    def get(self, session_id: str) -> Optional[Found]:
        return self.all().get(session_id)

    def all(self) -> Dict[str, Found]:
        with self._lock:
            if self._read_at is None or self._clock() - self._read_at >= self._ttl:
                self._found = {conversation.session_id: (conversation, mtime) for conversation, mtime in self._index.entries()}
                self._read_at = self._clock()
            return self._found
