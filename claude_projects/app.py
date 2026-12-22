"""iTerm2 entry point: registers the Fudge toolbelt panel and serves it."""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from typing import Awaitable, Callable, NamedTuple, Optional, Tuple

import iterm2

from .auto_namer import AutoNamer
from .claude_registry import ClaudeRegistry
from .events import DONE, WAITING
from .history_index import HistoryIndex, TranscriptCache
from .history_view import HistoryView
from .iterm_launcher import ItermLauncher
from .open_conversations import OpenConversations
from .panel_address import PanelAddress
from .pins import FollowingPins, PinnedConversations, PinStore
from .iterm_source import ItermSessionSource
from .iterm_terminal import ItermTerminal
from .labels import CwdLabeller, ProjectLabels
from .moves import FollowingRegistry
from .projects import ProjectResolver
from .renamer import SessionRenamer
from .seen_store import SeenStore
from .self_update import ensure_hooks, keep_current
from .resumer import Resumer
from .session_namer import ConversationNamer
from .server import PanelServer
from .session_details import DetailsLookup
from .status_store import StatusStore, default_dir
from .tab_layout import TabLayout, active_of, places_of, tabs_of
from .tab_painter import TabPainter, conversations_of, statuses_of
from .usage import UsageReader
from .waiting_alerts import WaitingAlerts
from .view_model import ViewBuilder
from .wiring import Services, build_routes, load_assets

TOOL_NAME = "Fudge"
TOOL_ID = "com.alexpop.claude-projects"
TICK_SECONDS = 1.5
TAB_COLORS = {WAITING: iterm2.Color(214, 76, 62), DONE: iterm2.Color(60, 160, 90)}  # the panel's red and green
_TTY = re.compile(r"/dev/ttys[0-9]+")


def build_services(app: iterm2.App, connection: iterm2.Connection, seen: SeenStore) -> Tuple[Services, FollowingRegistry]:
    """The panel's services, and Claude's registry as the tabs show it, which naming them reads too."""
    registry, terminal, resolver = ClaudeRegistry(), ItermTerminal(app), ProjectResolver()
    index, pins = HistoryIndex(), PinStore()  # one transcript index for Older conversations, pins and moves
    transcripts = TranscriptCache(index)
    shown = FollowingRegistry(registry, transcripts)  # a tab whose conversation was moved on shows the new one
    details = DetailsLookup(StatusStore(default_dir(os.environ)), shown, seen)
    builder = ViewBuilder(details, resolver, PinnedConversations(pins, index, resolver))
    history = _history_services(index, _open_conversations(app, registry), _tab_opener(app, connection))
    services = Services(ItermSessionSource(app), builder, terminal, SessionRenamer(terminal, shown), *history, UsageReader(),
                        FollowingPins(pins, transcripts))
    return services, shown


def _tab_opener(app: iterm2.App, connection: iterm2.Connection):
    async def new_tab():
        window = app.current_window or await iterm2.Window.async_create(connection)
        return await window.async_create_tab() if window else None
    return new_tab


def _open_conversations(app: iterm2.App, registry: ClaudeRegistry) -> OpenConversations:
    return OpenConversations(registry, lambda tab_id: app.get_session_by_id(tab_id) is not None)


def _history_services(index: HistoryIndex, opened: OpenConversations, new_tab):
    history = HistoryView(index, opened, CwdLabeller(ProjectResolver(), ProjectLabels()))
    return history, Resumer(index, opened, ItermLauncher(new_tab))


async def _warm_history(services: Services) -> None:
    """The first read of a big ~/.claude/projects takes over a second; do it before the panel asks."""
    try:
        await asyncio.to_thread(services.history.build)
    except Exception:  # noqa: BLE001 - the panel still works, just slower on its first history call
        logging.exception("Fudge could not pre-read the conversation history")


def _tab_paint(app: iterm2.App):
    async def paint(session_id: str, status: Optional[str]) -> None:
        session = app.get_session_by_id(session_id)
        if session is not None:
            await session.async_set_profile_properties(_tab_color(TAB_COLORS.get(status)))
    return paint


def _focused(app: iterm2.App) -> Callable[[], Optional[str]]:
    def focused() -> Optional[str]:
        """The session in front of you: selected in the front window, while iTerm2 is the active app."""
        window = app.current_window if app.app_active is not False else None  # None: not reported yet
        session = window.current_tab.current_session if window and window.current_tab else None
        return session.session_id if session else None
    return focused


def _post_notification(app: iterm2.App):
    """OSC 9 written to the session's terminal: iTerm2 posts it as that session's, so clicking it opens the session.
    (iTerm2 ignores OSC 9 sent through async_inject, so it goes to the TTY device itself.)"""
    async def notify(session_id: str, message: str) -> None:
        session = app.get_session_by_id(session_id)
        tty = await session.async_get_variable("tty") if session is not None else None
        if isinstance(tty, str) and _TTY.fullmatch(tty):
            await asyncio.to_thread(_write, tty, f"\x1b]9;{message}\x07".encode())
    return notify


def _write(path: str, data: bytes) -> None:
    with open(path, "wb", buffering=0) as terminal:
        terminal.write(data)


def _tab_color(color: Optional[iterm2.Color]) -> iterm2.LocalWriteOnlyProfile:
    profile = iterm2.LocalWriteOnlyProfile()
    # Profiles with separate light and dark colors read the _light/_dark keys, so set all three.
    for set_color, set_use in ((profile.set_tab_color, profile.set_use_tab_color),
                               (profile.set_tab_color_light, profile.set_use_tab_color_light),
                               (profile.set_tab_color_dark, profile.set_use_tab_color_dark)):
        if color is not None:
            set_color(color)
        set_use(color is not None)
    return profile


class Watchers(NamedTuple):
    seen: SeenStore
    focused: Callable[[], Optional[str]]
    conversations: dict  # iTerm2 session id -> conversation, as of the last poll
    painter: TabPainter
    alerts: WaitingAlerts
    namer: AutoNamer
    tabs: Callable[[], Awaitable[None]]  # records each session's tab, each split's place and each tab's active split


async def _watch(services: Services, watchers: Watchers) -> None:
    """Runs for the life of the script, so all of this works even with the panel hidden."""
    while True:
        await _logged(_tick(services, watchers), "read the iTerm2 sessions")
        await asyncio.sleep(TICK_SECONDS)


async def _tick(services: Services, watchers: Watchers) -> None:
    focused = watchers.conversations.get(watchers.focused() or "")
    if focused:  # marked before building, so a session finishing in front of you is never shown as Finished
        watchers.seen.mark(focused)
    snapshots = await services.source.snapshots()
    state = await asyncio.to_thread(services.builder.build, snapshots)  # reads files and may run git
    watchers.conversations.clear()
    watchers.conversations.update(conversations_of(state))
    await _logged(watchers.painter.update(statuses_of(state)), "update tab colors")
    await _logged(watchers.alerts.update(state), "post notifications")
    await _logged(watchers.namer.tick(snapshots, time.time()), "name conversations")
    await _logged(watchers.tabs(), "record which tab each session is in")


async def _logged(job, what: str) -> None:
    try:
        await job
    except Exception:  # noqa: BLE001 - one bad poll (a tab closing mid-update) must not stop the loop
        logging.exception("Fudge could not %s", what)


async def _start_server(services: Services):
    """Same address as the last run when possible, so an open panel reconnects and reloads itself after a restart."""
    address = PanelAddress()
    port, token = address.load()
    server = PanelServer(build_routes(services, load_assets()), token)
    url = await server.start(port)
    address.save(url)
    return server, url


async def main(connection: iterm2.Connection) -> None:
    app, seen = await iterm2.async_get_app(connection), SeenStore()
    services, shown = build_services(app, connection, seen)
    await _logged(asyncio.to_thread(ensure_hooks), "register new hook events")
    warming = asyncio.create_task(_warm_history(services))  # noqa: F841 - keep a reference until we exit
    namer = AutoNamer(shown, ItermTerminal(app), ConversationNamer(HistoryIndex()))
    layout = TabLayout()
    watchers = Watchers(seen, _focused(app), {}, TabPainter(_tab_paint(app)), WaitingAlerts(_post_notification(app)), namer,
                        lambda: asyncio.to_thread(layout.save, tabs_of(app), places_of(app), active_of(app)))  # read here, written off the loop
    watching = asyncio.create_task(_watch(services, watchers))  # noqa: F841 - keep a reference until we exit
    server, url = await _start_server(services)
    updating = asyncio.create_task(keep_current(server))  # noqa: F841 - keep a reference until we exit
    await iterm2.tool.async_register_web_view_tool(connection, TOOL_NAME, TOOL_ID, False, url)
    await server.serve_forever()
