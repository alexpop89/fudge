"""Which conversations are open right now, including ones the panel just launched that Claude hasn't registered yet."""
from __future__ import annotations

from typing import Callable, Dict, Set


class OpenConversations:
    """registry: live_session_ids(), background(). tab_open: (iTerm2 session id) -> bool."""

    def __init__(self, registry, tab_open: Callable[[str], bool]):
        self._registry, self._tab_open = registry, tab_open
        self._launched: Dict[str, str] = {}

    def remember(self, session_id: str, tab_id: str) -> None:
        self._launched[session_id] = tab_id

    def job_of(self, session_id: str) -> str:
        """The id `claude attach` takes when the background service runs this conversation, else ""."""
        return self._registry.background().get(session_id, "")

    def live_session_ids(self) -> Set[str]:
        registered = self._registry.live_session_ids()
        self._forget(lambda session_id, tab_id: session_id in registered or not self._tab_open(tab_id))
        return registered | set(self._launched)

    def _forget(self, done: Callable[[str, str], bool]) -> None:
        """Claude's registry takes over once it knows the session; a closed tab ends the claim either way."""
        for session_id, tab_id in list(self._launched.items()):
            if done(session_id, tab_id):
                self._launched.pop(session_id, None)
