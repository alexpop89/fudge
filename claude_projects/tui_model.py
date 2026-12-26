"""Turns the panel's state into lines of text for the terminal panel. Pure: no curses, so all of it is testable."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Set, Tuple

from .tui_text import age, clip, countdown, display_width, when

PIN, DOTS = "⚲", {"closed": "○", "unknown": "◌"}
_STALE_SECONDS = 15 * 60


@dataclass(frozen=True)
class Span:
    text: str
    style: str = ""  # "", bold, muted, waiting, done, working, background, idle, unknown, closed


@dataclass(frozen=True)
class Line:
    left: Tuple[Span, ...] = ()
    right: Tuple[Span, ...] = ()
    key: str = ""  # set on rows you can select and act on


@dataclass
class Ui:
    selected: str = ""
    collapsed: Set[str] = field(default_factory=set)
    older_open: bool = False
    query: str = ""
    searching: bool = False


def body_lines(state: dict, history: dict, ui: Ui, now: float) -> List[Line]:
    projects = state["projects"]
    lines = _attention(projects, "waiting", "n", "Needs you", now) + _attention(projects, "done", "f", "Finished", now)
    lines += [Line()] if lines else []
    for project in projects:
        lines += _project(project, ui, now)
    return lines + [Line()] + _older(history, ui, now)


def _attention(projects: list, status: str, prefix: str, title: str, now: float) -> List[Line]:
    rows = [(s, p["label"]) for p in projects for s in p["sessions"] if s["status"] == status]
    rows.sort(key=lambda row: row[0].get("since") or float("inf"))
    header = Line((Span(title, f"{status} bold"),), (Span(str(len(rows)), "muted"),))
    items = [Line((Span("  "), Span("●", status), Span(f" {s['name']}")),
                  (Span(label, "muted"), Span(f"  {age(s['since'], now) if s.get('since') else ''}")), f"{prefix}:{s['id']}")
             for s, label in rows]
    return [header] + items if rows else []


def _project(project: dict, ui: Ui, now: float) -> List[Line]:
    is_open = project["key"] not in ui.collapsed
    path = f" {project['path']}" if project["path"] != project["label"] else ""
    header = Line((Span("▾ " if is_open else "▸ ", "muted"), Span(project["label"], "bold"), Span(path, "muted")),
                  (Span(str(len(project["sessions"])), "muted"),), f"p:{project['key']}")
    return [header] + ([line for s in project["sessions"] for line in _session(s, now)] if is_open else [])


def _session(session: dict, now: float) -> List[Line]:
    pin = Span(f"{PIN} " if session.get("pinned") else "  ", "muted")
    status = session["status"]
    if status == "closed":
        return [Line((pin, Span("○ ", "muted"), Span(session["name"], "muted")), (Span(age(session["updated"], now), "muted"),),
                     f"c:{session['id']}")]
    row = Line((pin, Span(DOTS.get(status, "●"), status), Span(f" {session['name']}")), (Span(status, status),), f"s:{session['id']}")
    return [row] + [_agent(agent, now) for agent in session.get("agents", [])]


def _agent(agent: dict, now: float) -> Line:
    kind = "waiting" if agent.get("parked") else agent["type"] if agent.get("description") else ""
    return Line((Span("      ↳ ", "muted"), Span(agent.get("description") or agent["type"], "muted" if agent.get("parked") else "")),
                (Span(kind, "muted"), Span(f"  {age(agent['started'], now)}", "muted")))


def _older(history: dict, ui: Ui, now: float) -> List[Line]:
    header = Line((Span("▾ " if ui.older_open else "▸ ", "muted"), Span("Older conversations", "bold")),
                  (Span(str(history.get("total", 0)), "muted"),), "older")
    if not ui.older_open:
        return [header]
    search = [Line((Span("  / ", "muted"), Span(f"{ui.query}▏" if ui.searching else ui.query)))] if ui.searching or ui.query else []
    rows = [Line((Span("  ○ ", "muted"), Span(row["title"])), (Span(row["label"], "muted"), Span(f"  {age(row['updated'], now)}", "muted")),
                 f"o:{row['id']}") for row in history.get("conversations", []) if matches(row, ui.query)]
    return [header] + search + rows


def matches(row: dict, query: str) -> bool:
    needle = query.strip().lower()
    return not needle or any(needle in str(row.get(field_name, "")).lower() for field_name in ("title", "label", "path", "prompt"))


def footer_lines(usage: Optional[dict], width: int, now: float) -> List[Line]:
    if not usage or not usage.get("limits"):
        return []
    stale = now - usage["as_of"] > _STALE_SECONDS
    header = Line((Span("Usage", "bold"),), (Span(f"as of {age(usage['as_of'], now)}", "working" if stale else "muted"),))
    return [header] + [line for limit in usage["limits"] for line in _limit(limit, width, now)]


def _limit(limit: dict, width: int, now: float) -> List[Line]:
    percent, level = round(limit["percent"]), _level(limit)
    filled_room = max(4, width - 11 - 5)
    filled = round(filled_room * min(percent, 100) / 100)
    bar = Line((Span(f"{clip(limit['label'], 10):<11}"), Span("█" * filled, level), Span("░" * (filled_room - filled), "muted")),
               (Span(f"{percent}%"),))
    reached = "limit reached · " if percent >= 100 else ""
    note = Line((Span(f"{reached}resets {when(limit['resets_at'])} · in {countdown(limit['resets_at'] - now)}", "muted"),))
    warning = [Line((Span(f"at this rate, runs out {when(limit['runs_out_at'])}", "waiting"),))] if limit.get("runs_out_at") else []
    return [bar, note] + warning


def _level(limit: dict) -> str:
    if limit.get("runs_out_at") or limit["percent"] >= 90:
        return "waiting"
    return "working" if limit["percent"] >= 70 else "done"


def keys_of(lines: Sequence[Line]) -> List[str]:
    return [line.key for line in lines if line.key]


def move(keys: Sequence[str], selected: str, step: int) -> str:
    """The key `step` rows away from the selection, clamped to the ends; a vanished selection starts at the top."""
    if not keys:
        return ""
    index = keys.index(selected) + step if selected in keys else 0
    return keys[max(0, min(len(keys) - 1, index))]


def layout(line: Line, width: int) -> List[Tuple[int, str, str]]:
    """(column, text, style) pieces: left spans from the left edge, right spans flush right, left cut to make room."""
    right_width = sum(display_width(span.text) for span in line.right)
    room, pieces, x = width - right_width - (2 if right_width else 0), [], 0
    for span in line.left:
        text = clip(span.text, room - x) if display_width(span.text) > room - x else span.text
        pieces += [(x, text, span.style)] if text else []
        x += display_width(text)
    x = width - right_width
    for span in line.right:
        pieces += [(x, span.text, span.style)] if span.text else []
        x += display_width(span.text)
    return pieces
