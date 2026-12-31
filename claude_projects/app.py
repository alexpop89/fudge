"""iTerm2 entry point, the script iTerm2 runs for as long as it is open. It paints a tab red or green when its
conversation needs you or has finished, posts a notification when one starts waiting, notes the conversation in front
of you as seen, names conversations, records which tab holds each session, and keeps Fudge up to date. It serves the
local routes `fudge --focus` and `fudge --open` use to switch to a tab or open one."""
from __future__ import annotations

import asyncio
import contextlib
import fcntl
import logging
import os
import re
import sys
import time
from typing import IO, Awaitable, Callable, NamedTuple, Optional, Tuple

import iterm2

from .auto_namer import AutoNamer
from .claude_registry import ClaudeRegistry
from .events import DONE, WAITING
from .history_index import HistoryIndex
from .iterm_launcher import ItermLauncher
from .open_conversations import OpenConversations
from .panel_address import PanelAddress
from .pins import PinnedConversations, PinStore
from .iterm_source import ItermSessionSource
from .iterm_terminal import ItermTerminal
from .moves import FollowingRegistry
from .projects import ProjectResolver
from .seen_store import SeenStore
from .self_update import ensure_hooks, keep_current
from .resumer import Resumer
from .session_namer import ConversationNamer
from .server import PanelServer
from .session_details import DetailsLookup
from .status_store import StatusStore, default_dir
from .tab_layout import TabLayout, active_of, places_of, tabs_of
from .tab_painter import TabPainter, conversations_of, statuses_of
from .waiting_alerts import WaitingAlerts
from .view_model import ViewBuilder
from .wiring import Services, build_routes

TICK_SECONDS = 1.5
TAB_COLORS = {WAITING: iterm2.Color(214, 76, 62), DONE: iterm2.Color(60, 160, 90)}  # red: needs you; green: finished
_TTY = re.compile(r"/dev/ttys[0-9]+")


def build_services(app: iterm2.App, connection: iterm2.Connection, seen: SeenStore) -> Tuple[Services, FollowingRegistry]:
    """The script's services, and Claude's registry as the tabs show it, which naming them reads too."""
    registry, resolver, index = ClaudeRegistry(), ProjectResolver(), HistoryIndex()
    shown = FollowingRegistry(registry)  # a parked tab reads as the background conversation it shows
    details = DetailsLookup(StatusStore(default_dir(os.environ)), shown, seen)
    # Nothing shows the rows of pinned conversations from here any more, but building them keeps `index` warm for
    # `resumer`: opening a conversation looks it up there, and a first read of a big history takes seconds, against
    # the 5 s that `fudge --open` waits.
    builder = ViewBuilder(details, resolver, PinnedConversations(PinStore(), index, resolver))
    opened = _open_conversations(app, registry)
    resumer = Resumer(index, opened, ItermLauncher(_tab_opener(app, connection)))
    return Services(ItermSessionSource(app), builder, ItermTerminal(app), resumer, opened), shown


def _tab_opener(app: iterm2.App, connection: iterm2.Connection):
    async def new_tab():
        window = app.current_window or await iterm2.Window.async_create(connection)
        return await window.async_create_tab() if window else None
    return new_tab


def _open_conversations(app: iterm2.App, registry: ClaudeRegistry) -> OpenConversations:
    return OpenConversations(registry, lambda tab_id: app.get_session_by_id(tab_id) is not None)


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
    # Asking is what ends the claim on a conversation opened here once Claude has registered it, so a tab left at the
    # shell afterwards doesn't keep it looking open.
    # shortcut: a conversation that starts and ends within one long tick (naming can take up to 90 s) keeps its claim
    # until its tab closes; give this its own timer if that is reported.
    await _logged(asyncio.to_thread(services.opened.live_session_ids), "note which opened conversations Claude has registered")
    await _logged(watchers.painter.update(statuses_of(state)), "update tab colors")
    await _logged(watchers.alerts.update(state), "post notifications")
    await _logged(watchers.namer.tick(snapshots, time.time()), "name conversations")
    await _logged(watchers.tabs(), "record which tab each session is in")


async def _logged(job, what: str) -> None:
    try:
        await job
    except Exception:  # noqa: BLE001 - one bad poll (a tab closing mid-update) must not stop the loop
        logging.exception("Fudge could not %s", what)


async def _start_server(services: Services) -> PanelServer:
    """Same address as the last run when possible, so a Fudge page an older version left open in iTerm2's toolbelt
    finds this server, reloads onto a 404 and stops asking."""
    address = PanelAddress()
    port, token = address.load()
    server = PanelServer(build_routes(services), token)
    address.save(await server.start(port))
    return server


def _only_copy() -> IO[str]:
    """The lock to hold while this copy runs. Another one ends here: two quick clicks, or a click while the script
    restarts, can launch it, and iTerm2 lets it run."""
    folder = default_dir(os.environ).parent
    folder.mkdir(parents=True, exist_ok=True)
    lock = open(folder / "iterm-script.lock", "a")
    with contextlib.suppress(BlockingIOError):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return lock
    print("Fudge's script is already running, so this copy ends.")
    sys.exit(0)  # iTerm2 calls any other status a failure, and run_forever goes on after main only returns


async def main(connection: iterm2.Connection) -> None:
    app = await iterm2.async_get_app(connection)
    # Only once iTerm2 has answered: a copy it quit on first waits above for good, and must hold no lock. Still before
    # anything is built, saved or painted.
    lock, seen = _only_copy(), SeenStore()  # noqa: F841 - the lock is kept until we exit
    services, shown = build_services(app, connection, seen)
    await _logged(asyncio.to_thread(ensure_hooks), "register new hook events")
    namer = AutoNamer(shown, ItermTerminal(app), ConversationNamer(HistoryIndex()))
    layout = TabLayout()
    watchers = Watchers(seen, _focused(app), {}, TabPainter(_tab_paint(app)), WaitingAlerts(_post_notification(app)), namer,
                        lambda: asyncio.to_thread(layout.save, tabs_of(app), places_of(app), active_of(app)))  # read here, written off the loop
    watching = asyncio.create_task(_watch(services, watchers))  # noqa: F841 - keep a reference until we exit
    server = await _start_server(services)
    updating = asyncio.create_task(keep_current(server))  # noqa: F841 - keep a reference until we exit
    await connection.websocket.wait_closed()  # iTerm2 quit: a script left running would keep the next one out
