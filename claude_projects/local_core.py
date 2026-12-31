"""The terminal panel's core: every Claude session on this machine, built from Claude Code's own files without iTerm2.

It shares the state builder with the iTerm2 script, which lists iTerm2's own sessions and no pins. Here the sessions
come from Claude's registry, and pinned conversations are listed too.
"""
from __future__ import annotations

import os
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Tuple

from .claude_registry import DEFAULT_DIR as REGISTRY_DIR, ClaudeRegistry, attach_command, pid_alive
from .history_index import DEFAULT_DIR as PROJECTS_DIR, HistoryIndex, TranscriptCache
from .history_view import HistoryView, unpinned
from .labels import CwdLabeller, ProjectLabels
from .moves import FollowingRegistry
from .parked import DEFAULT_DIR as PARKED_DIR
from .pins import DEFAULT_FILE as PINS_FILE, FollowingPins, PinnedConversations, PinStore
from .projects import ProjectResolver
from .registry_source import RegistrySessionSource
from .resumer import ALREADY_OPEN, folder_problem
from .seen_store import DEFAULT_DIR as SEEN_DIR, SeenStore
from .session_details import DetailsLookup
from .status_store import StatusStore, default_dir
from .usage import DEFAULT_FILE as USAGE_FILE, UsageReader
from .view_model import ViewBuilder

UNKNOWN_CONVERSATION = "Can't find that conversation."


def resume_problem(found) -> str:
    """Why the conversation whose transcript read gave `found` can't be opened again, or ""."""
    return (folder_problem(found[0].cwd) or "") if found else UNKNOWN_CONVERSATION


@dataclass(frozen=True)
class LocalPaths:
    registry: Path = REGISTRY_DIR
    projects: Path = PROJECTS_DIR
    status: Path = field(default_factory=lambda: default_dir(os.environ))
    pins: Path = PINS_FILE
    usage: Path = USAGE_FILE
    home: str = os.path.expanduser("~")
    seen: Path = SEEN_DIR
    parked: Path = PARKED_DIR


class LocalCore:
    def __init__(self, paths: LocalPaths = LocalPaths(), alive: Callable[[int], bool] = pid_alive):
        self._registry, self._index = ClaudeRegistry(paths.registry, alive), HistoryIndex(paths.projects)
        self._store, self._pins, self._seen = StatusStore(paths.status), PinStore(paths.pins), SeenStore(paths.seen)
        self._transcripts, self._usage = TranscriptCache(self._index), UsageReader(paths.usage)
        self._wire(ProjectResolver(), paths.home)

    def _wire(self, resolver: ProjectResolver, home: str) -> None:
        self._shown = FollowingRegistry(self._registry)
        details = DetailsLookup(self._store, self._shown, self._seen)
        pinned = PinnedConversations(self._pins, self._index, resolver)
        self._following = FollowingPins(self._pins, self._transcripts)
        self._builder = ViewBuilder(details, resolver, pinned, home=home)
        self._source = RegistrySessionSource(self._registry, self._transcripts)
        self._history = HistoryView(self._index, self._registry, CwdLabeller(resolver, ProjectLabels(home)))

    def state(self) -> dict:
        return dict(self._builder.build(self._source.snapshots()), usage=self._usage())

    def history(self) -> dict:
        return unpinned(self._history.build(), self._following.ids())

    def mark_seen(self, conversation_id: str) -> None:
        self._seen.mark(conversation_id)

    def pin(self, conversation_id: str, pinned: bool) -> None:
        self._following.set(conversation_id, pinned)

    def resume_command(self, conversation_id: str) -> Tuple[str, str]:
        """(command to paste into a terminal, "") or ("", why it can't be resumed). One the background service runs is
        attached to, since resuming it would start a second copy."""
        job = self._registry.background().get(conversation_id)
        if job:
            return attach_command(job), ""
        if conversation_id in self._registry.live_session_ids():
            return "", ALREADY_OPEN
        found = self._transcripts.get(conversation_id)
        problem = resume_problem(found)
        return ("", problem) if problem else (f"cd {shlex.quote(found[0].cwd)} && claude --resume {conversation_id}", "")

    def should_notify(self, session_id: str, iterm_script_running: bool) -> bool:
        """A session in iTerm2 gets its notification from the iTerm2 script when that is running, so not from here too.
        A moved conversation is in iTerm2 when a tab it was moved from is. Two still come (F-FBC-CR-008) when only a
        `claude attach` tab shows it: the iTerm2 script posts for that tab, and no record here says it is in one."""
        ids = [session_id, *self._shown.left_behind(session_id)]
        in_iterm = any((self._store.read(one) or {}).get("in_iterm") is True for one in ids)
        return not (iterm_script_running and in_iterm)
