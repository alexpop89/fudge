"""What iTerm2 alone can tell Claude Code's Fudge plugin about a tab: which tab each session sits in (so Fudge keeps to
one per tab), where each split sits in it (so the rightmost or bottommost one left takes Fudge over when the split
showing it closes), and which split of each tab is the active one (whose conversation Fudge highlights). tmux and
WezTerm answer the same questions themselves; see the plugin's where.ts.

A session's ITERM_SESSION_ID names the tab it started in and never changes, so it goes wrong as soon as
tabs move or close; only iTerm2's API knows the tab now. Duck-typed against iterm2.App, like iterm_source.
"""
from __future__ import annotations

import os
from typing import Dict, Optional

from .status_store import StatusStore, default_dir

DEFAULT_DIR = default_dir(os.environ).parent / "tabs"  # the plugin's claims ("tab-<id>.json") live here too
LAYOUT = "layout"


def tabs_of(app) -> Dict[str, str]:
    """Session GUID -> the id of the tab it is in now, for every session in every window."""
    return {session.session_id: tab.tab_id for window in app.windows for tab in window.tabs for session in tab.sessions}


def places_of(app) -> Dict[str, Dict[str, float]]:
    """Session GUID -> its split's edges in points from the tab's top left (y grows downward, as iTerm2 reports
    frames). A split iTerm2 hasn't laid out yet has no frame, and is left out."""
    sessions = (session for window in app.windows for tab in window.tabs for session in tab.sessions)
    return {session.session_id: _edges(session.frame) for session in sessions if session.frame}


def active_of(app) -> Dict[str, str]:
    """Tab id -> the GUID of the split that has the keyboard in it."""
    tabs = (tab for window in app.windows for tab in window.tabs)
    return {tab.tab_id: tab.current_session.session_id for tab in tabs if tab.current_session}


def _edges(frame) -> Dict[str, float]:
    x, y = frame.origin.x, frame.origin.y
    return {"left": x, "top": y, "right": x + frame.size.width, "bottom": y + frame.size.height}


class TabLayout:
    """Rewrites the map only when it changed: a split opened, closed, resized or dragged to another tab."""

    def __init__(self, store: Optional[StatusStore] = None):
        self._store, self._last = store or StatusStore(DEFAULT_DIR), None

    def save(self, tabs: Dict[str, str], places: Optional[dict] = None, active: Optional[Dict[str, str]] = None) -> None:
        layout = {"tabs": tabs, "places": places or {}, "active": active or {}}
        if layout != self._last:
            self._store.write(LAYOUT, layout)
            self._last = layout
