"""Tracks the subagents a Claude session has running, one record per agent, from Claude Code hook events.

An agent that starts a background command (a long test run, a build) may stop to wait for it. Claude reports
that stop like a finished agent, so the agent's record remembers its commands and is kept as "parked" while
one of them still runs. Claude sends "started" again when the agent wakes up.
"""
from __future__ import annotations

import time
from typing import Callable, Dict, List, Optional

from .status_store import StatusStore

_RUNNING = frozenset({"running", "pending"})


def track(payload: dict, agents: StatusStore) -> None:
    """agents: the store for one iTerm2 session. Events that say nothing about subagents are ignored."""
    action = _ACTIONS.get(payload.get("hook_event_name", ""))
    if action:
        action(payload, agents)


def running_agents(agents: StatusStore) -> List[dict]:
    rows = [_row(agent_id, record) for agent_id, record in agents.records().items()]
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
    record = agents.read(agent_id) if agent_id and command_id else None
    if record is not None:
        agents.write(agent_id, dict(record, waiting_on=[*_commands(record), command_id]))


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
        for agent_id, record in agents.records().items():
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
    return text if isinstance(text, str) else ""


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
