"""Tracks the subagents a Claude session has running, one record per agent, from Claude Code hook events.

An agent that starts a background command (a long test run, a build) may stop to wait for it. Claude reports
that stop like a finished agent, so the agent's record remembers its commands and is kept as "parked" while
one of them still runs. Claude sends "started" again when the agent wakes up.

A background command the session itself starts is a "shell" record, named by its task id and keeping the transcript
that will say when it ends. Claude lists it at each turn end while it runs, like an agent; between turns the
transcript's end notice for its task is what ends it (forget_finished). A /clear gives the session a new id, as a
move to the background does, so its shell records are carried to that id's folder (clears.py).
"""
from __future__ import annotations

import contextlib
import time
from typing import Callable, Dict, List, Optional, Tuple

from .moves import beside
from .status_store import StatusStore
from .transcripts import ended_tasks

_RUNNING = frozenset({"running", "pending"})
_SHELL = "shell"


def track(payload: dict, agents: StatusStore) -> None:
    """agents: the store for one iTerm2 session. Events that say nothing about subagents are ignored."""
    action = _ACTIONS.get(payload.get("hook_event_name", ""))
    if action:
        action(payload, agents)


def _records(folder: StatusStore) -> Dict[str, dict]:
    """The folder's records that are JSON objects. Fudge writes no other kind, so anything else is passed over."""
    return {name: record for name, record in folder.records().items() if isinstance(record, dict)}


def running_agents(agents: StatusStore) -> List[dict]:
    rows = [_row(agent_id, record) for agent_id, record in _records(agents).items()]
    return sorted(rows, key=lambda row: row["started"])


def _row(agent_id: str, record: dict) -> dict:
    started = next((value for value in (record.get("started"), record.get("updated")) if _is_number(value)), 0)
    kind = record.get("type")
    return {"id": agent_id, "type": kind if isinstance(kind, str) and kind else "agent",
            "description": _description(None, record), "started": float(started), "parked": record.get("parked") is True}


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _start(payload: dict, agents: StatusStore) -> None:
    agent_id = payload.get("agent_id")
    if agent_id:  # waking up from a park keeps the start time and description
        record = agents.read(agent_id) or {"type": payload.get("agent_type"), "started": time.time()}
        agents.write(agent_id, dict(record, parked=False))


def _command_started(payload: dict, agents: StatusStore) -> None:
    agent_id, command_id = payload.get("agent_id"), _background_task_id(payload)
    if command_id and not agent_id and payload.get("tool_name") == "Bash":
        _shell_started(payload, command_id, agents)
    else:
        _agent_waits(agent_id, command_id, agents)


def _agent_waits(agent_id: Optional[str], command_id: Optional[str], agents: StatusStore) -> None:
    record = agents.read(agent_id) if agent_id and command_id else None
    if record is not None:
        agents.write(agent_id, dict(record, waiting_on=[*_commands(record), command_id]))


def _shell_started(payload: dict, task_id: str, agents: StatusStore) -> None:
    record = {"type": _SHELL, "description": _shell_text(payload), "started": time.time(),
              "transcript": payload.get("transcript_path")}
    with contextlib.suppress(ValueError):  # a task id the store cannot name is not recorded; the hook must not fail
        agents.write(task_id, record)


def _shell_text(payload: dict) -> str:
    """Bash's own description of the command, else the command's first line."""
    fields = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    texts = (fields.get("description"), _first_line(fields.get("command")))
    return next((text.strip() for text in texts if isinstance(text, str) and text.strip()), "")


def _first_line(command) -> str:
    lines = command.strip().splitlines() if isinstance(command, str) else []
    return lines[0] if lines else ""


def forget_finished(*folders: StatusStore, shown: str = "") -> None:
    """Deletes the shell records whose task Claude's transcript says has ended: nothing else tells a panel that a
    shell ended while the session idles, because no turn ends, whatever other shell still runs.
    It deletes, not hides, so a row cannot come back once its notice has left the part of the transcript read.
    Each distinct transcript is read once, and none when the folders hold no shell.
    shown: the conversation a parked process shows. A shell it started before the move ends in that one's transcript."""
    shells = [(folder, task_id, path) for folder in folders for task_id, named in _shells(folder)
              for path in _judged_by(named, shown)]
    ended = {path: ended_tasks(path) for path in {path for _, _, path in shells}}
    for folder, task_id, path in shells:
        if task_id in ended[path]:
            folder.delete(task_id)


def _judged_by(transcript: str, shown: str) -> List[str]:
    """The transcripts that can say a shell ended: the one it was started in, and the one that went on from it."""
    return [transcript, beside(transcript, shown)] if shown else [transcript]


def own_shells(folder: StatusStore) -> Dict[str, dict]:
    """The session's own shell records, by task id."""
    return {task_id: record for task_id, record in _records(folder).items() if record.get("type") == _SHELL}


def _shells(folder: StatusStore) -> List[Tuple[str, str]]:
    """(task id, transcript) of each shell record that names a transcript."""
    return [(task_id, record["transcript"]) for task_id, record in own_shells(folder).items()
            if isinstance(record.get("transcript"), str)]


def _background_task_id(payload: dict) -> Optional[str]:
    response = payload.get("tool_response")
    task_id = response.get("backgroundTaskId") if isinstance(response, dict) else None
    return task_id if isinstance(task_id, str) and task_id else None


def _stop(payload: dict, agents: StatusStore) -> None:
    agent_id = payload.get("agent_id")
    record = agents.read(agent_id) if agent_id else None
    if record is not None:
        _save(agents, agent_id, _parked(record, agent_id, _running_tasks(payload)))


def _parked(record: dict, agent_id: str, running: Dict[str, dict]) -> Optional[dict]:
    """The agent's record if it stopped only to wait for one of its own commands, else None."""
    if not any(command in running for command in _commands(record)):
        return None
    return dict(record, parked=True, description=_description(running.get(agent_id), record))


def _turn_end(payload: dict, agents: StatusStore) -> None:
    if isinstance(payload.get("background_tasks"), list):  # older Claude versions don't send the list
        running = _running_tasks(payload)
        for agent_id, record in _records(agents).items():
            _save(agents, agent_id, _still_running(record, agent_id, running))


def _still_running(record: dict, agent_id: str, running: Dict[str, dict]) -> Optional[dict]:
    """Claude lists working background agents; a parked agent shows up only through its command."""
    # shortcut: agents a workflow starts may be missing from the list, so they vanish at turn end; track
    # workflow tasks too if that turns out to matter.
    task = running.get(agent_id)
    if task is None and not any(command in running for command in _commands(record)):
        return None
    return dict(record, description=_description(task, record))


def _running_tasks(payload: dict) -> Dict[str, dict]:
    tasks = payload.get("background_tasks")
    listed = tasks if isinstance(tasks, list) else []
    return {task["id"]: task for task in listed
            if isinstance(task, dict) and isinstance(task.get("id"), str) and task.get("status") in _RUNNING}


def _commands(record: dict) -> List[str]:
    ids = record.get("waiting_on")
    return [task_id for task_id in ids if isinstance(task_id, str)] if isinstance(ids, list) else []


def _description(task: Optional[dict], record: dict) -> str:
    text = task.get("description") if task else record.get("description")
    return " ".join(text.split()) if isinstance(text, str) else ""  # one line: a newline would draw over the next row


def _save(agents: StatusStore, agent_id: str, record: Optional[dict]) -> None:
    if record is None:
        agents.delete(agent_id)
    else:
        agents.write(agent_id, record)


def _session_start(payload: dict, agents: StatusStore) -> None:
    if payload.get("source") != "compact":  # compaction restarts the session; its agents keep running
        agents.clear()


_ACTIONS: Dict[str, Callable[[dict, StatusStore], None]] = {
    "SubagentStart": _start,
    "PostToolUse": _command_started,
    "SubagentStop": _stop,
    "Stop": _turn_end,
    "SessionStart": _session_start,
    "SessionEnd": lambda payload, agents: agents.clear(),
}
