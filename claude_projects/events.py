"""Maps Claude Code hook events to the panel's session status."""
from __future__ import annotations

from typing import Optional

WORKING, WAITING, IDLE = "working", "waiting", "idle"
BACKGROUND = "background"  # the turn ended but a background shell still runs; only Claude's registry says so
UNKNOWN = "unknown"  # no source has reported a status yet
DONE = "done"  # finished a turn while you were not looking at it; set by the panel, not by Claude
CLOSED = "closed"  # a pinned or parked conversation with no open session; set by the panel
END = "end"  # the Claude session is gone; forget its status

_BY_EVENT = {
    "UserPromptSubmit": WORKING,
    "PostToolUse": WORKING,
    "PermissionRequest": WAITING,
    "Stop": IDLE,
    "StopFailure": IDLE,
    "SessionEnd": END,
}
_ASKING_TOOLS = frozenset({"AskUserQuestion", "ExitPlanMode"})
_WAITING_NOTIFICATIONS = frozenset({"permission_prompt", "elicitation_dialog"})


def status_for(payload: dict) -> Optional[str]:
    """Returns the new status, or None when the event should leave the current one alone."""
    event = payload.get("hook_event_name", "")
    special = _SPECIAL.get(event)
    return special(payload) if special else _BY_EVENT.get(event)


def _pre_tool_use(payload: dict) -> str:
    return WAITING if payload.get("tool_name") in _ASKING_TOOLS else WORKING


def _session_start(payload: dict) -> Optional[str]:
    # Auto-compaction restarts the session mid-turn, so keep whatever status it had.
    return None if payload.get("source") == "compact" else IDLE


def _notification(payload: dict) -> Optional[str]:
    kind = payload.get("notification_type")
    if kind is not None:
        return WAITING if kind in _WAITING_NOTIFICATIONS else None
    return WAITING if "permission" in str(payload.get("message", "")).lower() else None


_SPECIAL = {
    "PreToolUse": _pre_tool_use,
    "SessionStart": _session_start,
    "Notification": _notification,
}
