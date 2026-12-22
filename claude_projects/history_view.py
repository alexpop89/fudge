"""Builds the Older conversations payload: inactive interactive conversations, newest first, capped."""
from __future__ import annotations

from .history_index import Found
from .moves import moved_into

LIMIT = 200


class HistoryView:
    """index: entries() -> [(Conversation, mtime)]. registry: live_session_ids(). labeller: describe(cwd) -> (label, path)."""

    def __init__(self, index, registry, labeller):
        self._index, self._registry, self._labeller = index, registry, labeller

    def build(self) -> dict:
        live, entries = self._registry.live_session_ids(), self._index.entries()
        by_id = {entry[0].session_id: entry for entry in entries}
        found = [entry for entry in entries  # open ones are listed above, as is what a move left behind them
                 if entry[0].session_id not in live and not moved_into(entry[0].session_id, live, by_id)]
        found.sort(key=lambda entry: (entry[1], entry[0].session_id), reverse=True)
        return {"conversations": [self._row(entry) for entry in found[:LIMIT]], "total": len(found), "limit": LIMIT}

    def _row(self, entry: Found) -> dict:
        conversation, mtime = entry
        label, path = self._labeller.describe(conversation.cwd)
        return {"id": conversation.session_id, "title": conversation.title, "prompt": conversation.prompt,
                "label": label, "path": path, "updated": int(mtime)}
