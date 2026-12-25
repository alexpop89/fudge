"""Shared test doubles for iTerm2 objects, Claude's registry, and a minimal async HTTP client."""
import asyncio
import itertools
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from claude_projects.transcripts import Conversation

RULE = "─" * 100
SID = "38185197-ecb0-41dd-9ec7-1703134e950f"

# The bottom of a real idle Claude Code screen, captured from iTerm2 (NUL padding included).
IDLE_SCREEN = [
    "  ▝▝ ▝▝  /Users/me",
    "\x00\x00❯ /rename probe title",
    "  ⎿  Session renamed to: probe title",
    "─" * 60 + " wiz fix issues ─",
    "❯\x00",
    RULE,
    "⏵⏵ auto mode on (shift+tab to cycle) · ← for agents",
]


class FakeLine:
    def __init__(self, string):
        self.string = string


class FakeScreen:
    def __init__(self, lines):
        self._lines = list(lines)

    @property
    def number_of_lines(self):
        return len(self._lines)

    def line(self, index):
        return FakeLine(self._lines[index])


class FakeSession:
    frame = None  # iTerm2 reports none for a split it hasn't laid out

    def __init__(self, session_id, **variables):
        self.session_id = session_id
        self.variables = variables
        self.activations, self.sent, self.screen = [], [], []

    async def async_get_variable(self, name):
        return self.variables.get(name)

    async def async_activate(self, select_tab=True, order_window_front=True):
        self.activations.append((select_tab, order_window_front))

    async def async_get_screen_contents(self):
        return FakeScreen(self.screen)

    async def async_send_text(self, text, suppress_broadcast=False):
        self.sent.append((text, suppress_broadcast))

    async def async_set_profile_properties(self, profile):
        pass


class BrokenSession(FakeSession):
    async def async_get_variable(self, name):
        raise RuntimeError("session closed mid-poll")


class FakeTab:
    _numbers = itertools.count(1)

    def __init__(self, *sessions):
        self.tab_id, self.sessions = f"T-{next(FakeTab._numbers)}", list(sessions)

    @property
    def current_session(self):
        return self.sessions[0] if self.sessions else None


class FakeWindow:
    def __init__(self, *tabs):
        self.tabs = list(tabs)

    @property
    def current_tab(self):
        return self.tabs[0] if self.tabs else None

    async def async_create_tab(self):
        tab = FakeTab(FakeSession("S-NEW"))
        self.tabs.append(tab)
        return tab


class FakeApp:
    app_active = True

    def __init__(self, *windows):
        self.windows = list(windows)

    @property
    def current_window(self):
        return self.windows[0] if self.windows else None

    def get_session_by_id(self, session_id):
        sessions = (session for window in self.windows for tab in window.tabs for session in tab.sessions)
        return next((session for session in sessions if session.session_id == session_id), None)


class FakeRegistry:
    """jobs: the conversations the background service runs, each with the id `claude attach` takes."""

    def __init__(self, entries=None, live=(), jobs=None):
        self.entries, self.live, self.jobs = entries or {}, set(live), jobs or {}

    def entry_for_pid(self, pid):
        return self.entries.get(pid, {})

    def entry_for_job(self, job):
        return next((entry for entry in self.entries.values() if job and entry.get("jobId") == job), {})

    def live_session_ids(self):
        return set(self.live)

    def background(self):
        return dict(self.jobs)

    def left_behind(self, conversation):
        return []


class FakeTranscripts:
    """moves: the ids each conversation's transcript says it went on as."""

    def __init__(self, moves=None, **titles):
        self.moves, self.titles = moves or {}, titles

    def get(self, session_id):
        title = self.titles.get(session_id, "moved" if session_id in self.moves else "")
        moved = self.moves.get(session_id, "")
        return (Conversation(session_id, "/p", title, "prompt", continued_in=moved), 0.0) if title else None


class FakeLauncher:
    """Records what Resumer asked to open; raises `error` instead when given one."""

    def __init__(self, error=None):
        self.opened, self.attached, self.error = [], [], error

    async def open(self, cwd, session_id):
        if self.error:
            raise self.error
        self.opened.append((cwd, session_id))
        return "T-NEW"

    async def attach(self, job):
        if self.error:
            raise self.error
        self.attached.append(job)
        return "T-NEW"


class FakeTabFactory:
    """Stands in for opening a tab in the focused window: counts calls, returns a tab (or None)."""

    def __init__(self, session=None, returns_tab=True):
        self.session, self.returns_tab, self.calls = session or FakeSession("S-NEW"), returns_tab, 0

    async def __call__(self):
        self.calls += 1
        return FakeTab(self.session) if self.returns_tab else None


class FakeStore:
    """Maps names to records; children maps a name to the records of its child store."""

    def __init__(self, by_name=None, children=None):
        self.by_name, self.children = by_name or {}, children or {}

    def read(self, name):
        return self.by_name.get(name)

    def records(self):
        return dict(self.by_name)

    def child(self, name):
        return FakeStore(self.children.get(name))


def claude_session(session_id, auto_name, path, pid=None):
    return FakeSession(session_id, processTitle="claude", commandLine="claude", autoName=auto_name,
                       name=f"{auto_name} (claude)", path=path, jobPid=pid)


async def http_request(url, method="GET", raw=None):
    """Returns (status, headers, body). Pass raw bytes to send a hand-made request."""
    parts = urlsplit(url)
    reader, writer = await asyncio.open_connection(parts.hostname, parts.port)
    target = parts.path + (f"?{parts.query}" if parts.query else "")
    writer.write(raw if raw is not None else f"{method} {target} HTTP/1.1\r\nHost: {parts.netloc}\r\n\r\n".encode())
    await writer.drain()
    response = await reader.read()
    writer.close()
    head, _, body = response.partition(b"\r\n\r\n")
    status_line, *header_lines = head.decode("latin-1").split("\r\n")
    return int(status_line.split()[1]), dict(line.split(": ", 1) for line in header_lines), body


def cli_user(text="hello", **fields):
    """A first user record as Claude Code's interactive CLI writes it."""
    record = {"type": "user", "entrypoint": "cli", "cwd": "/Users/me/p/pawpy", "message": {"role": "user", "content": text}}
    return dict(record, **fields)


def iso_time(epoch):
    """A time as Claude Code writes it into a transcript: 2026-12-24T23:06:20.499Z."""
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def end_notice(task_id, status="completed", timestamp="2026-12-18T10:00:39.452Z"):
    """The line Claude Code 2.1.353 writes to the transcript when a background task ends, idle or busy."""
    content = (f"<task-notification>\n<task-id>{task_id}</task-id>\n<tool-use-id>toolu_01N6x</tool-use-id>\n"
               f"<output-file>/private/tmp/claude-501/tasks/{task_id}.output</output-file>\n<status>{status}</status>\n"
               f'<summary>Background command "npm test" {status}</summary>\n</task-notification>')
    return {"type": "queue-operation", "operation": "enqueue", "timestamp": timestamp, "sessionId": SID, "content": content}


def folder_name(path):
    """The transcript folder Claude Code files a conversation started in `path` under."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def write_transcript(directory, session_id, records, project="-Users-me-p-pawpy"):
    """Writes <directory>/<project>/<session_id>.jsonl in Claude Code's compact one-record-per-line form."""
    path = Path(directory) / project / f"{session_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = (record if isinstance(record, str) else json.dumps(record, separators=(",", ":")) for record in records)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
