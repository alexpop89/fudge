"""When you last looked at each Claude conversation, shared by every Fudge panel so they agree on Finished.

A session is finished, for every panel alike, when it went idle after the last time you saw it. The iTerm2 script
marks the conversation in front of you; any panel marks one you click. One small file per conversation, so
panels writing at once never lose each other's marks. Only the conversation's own pane writes `away`, when you go
elsewhere, and automatic parking of an idle conversation needs it.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Callable, Optional

from .status_store import StatusStore, default_dir
from .transcripts import is_session_id

DEFAULT_DIR = default_dir(os.environ).parent / "seen"


class SeenStore:
    def __init__(self, directory: Path = DEFAULT_DIR, clock: Callable[[], float] = time.time):
        self._store, self._clock = StatusStore(directory), clock

    def mark(self, conversation_id: str) -> None:
        if is_session_id(conversation_id):
            self._store.write(conversation_id, dict(self._look(conversation_id), at=self._clock()))

    def last_seen(self, conversation_id: str) -> float:
        """A conversation seen for the first time counts as seen now, so a new install doesn't flood Finished."""
        at = number(self._look(conversation_id).get("at"))
        if at is not None:
            return at
        self.mark(conversation_id)
        return self._clock()

    def away(self, conversation_id: str) -> Optional[float]:
        """When its own pane last recorded you elsewhere; None when it never said."""
        return number(self._look(conversation_id).get("away"))

    def _look(self, conversation_id: str) -> dict:
        look = self._store.read(conversation_id)
        return look if isinstance(look, dict) else {}


def number(value) -> Optional[float]:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def cli_seen(conversation_id: str, seen: Optional[SeenStore] = None) -> int:
    """`fudge --seen <id>`, which the Claude Code pane runs when you press Seen."""
    if not is_session_id(conversation_id):
        print("usage: fudge --seen <conversation id>", file=sys.stderr)
        return 1
    (seen or SeenStore()).mark(conversation_id)
    return 0
