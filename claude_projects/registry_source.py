"""Lists every Claude session someone works in on this machine from Claude Code's registry, whatever terminal runs
it, or none does: Claude Code's background service.

This is what the terminal panel shows; the iTerm2 panel lists iTerm2's own sessions instead.
"""
from __future__ import annotations

from typing import List

from .claude_registry import is_background
from .moves import moved_into
from .transcripts import is_session_id
from .view_model import SessionSnapshot


class RegistrySessionSource:
    """registry: live_entries() -> [(pid, entry)]. transcripts: get(session_id) -> (Conversation, mtime) or None."""

    def __init__(self, registry, transcripts):
        self._registry, self._transcripts = registry, transcripts

    def snapshots(self) -> List[SessionSnapshot]:
        live = [(pid, entry) for pid, entry in self._registry.live_entries() if _conversation(entry)]
        ids = {entry["sessionId"] for _, entry in live}
        return [self._snapshot(pid, entry) for pid, entry in sorted(live, key=_started)
                if not moved_into(entry["sessionId"], ids, self._transcripts)]  # else it's the copy left behind

    def _snapshot(self, pid: int, entry: dict) -> SessionSnapshot:
        found = self._transcripts.get(entry["sessionId"])
        name = found[0].title if found else entry.get("name") if isinstance(entry.get("name"), str) else ""
        cwd = entry.get("cwd") if isinstance(entry.get("cwd"), str) else ""
        return SessionSnapshot(entry["sessionId"], name or "Claude", cwd, "", pid)


def _started(live) -> tuple:
    pid, entry = live
    started = entry.get("startedAt")
    return (started if isinstance(started, (int, float)) and not isinstance(started, bool) else 0), pid


def _conversation(entry: dict) -> bool:
    """A session someone works in, not the spare process the background service keeps warm. Headless `claude -p`
    runs also register as interactive, but with an SDK entrypoint."""
    headless = str(entry.get("entrypoint") or "").startswith("sdk")
    hosted = entry.get("kind") in (None, "interactive") or is_background(entry) and not entry.get("spare")
    return hosted and not headless and is_session_id(entry.get("sessionId"))
