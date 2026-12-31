"""Adds or removes the status hook in Claude Code settings and the iTerm2 AutoLaunch shim."""
from __future__ import annotations

import contextlib
import json
import os
import shlex
import shutil
import tempfile
import time
from pathlib import Path
from typing import Callable, Iterator, List, Sequence

EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PermissionRequest",
          "Notification", "Stop", "StopFailure", "SessionEnd", "SubagentStart", "SubagentStop")
INSTALL_DIR = Path(__file__).resolve().parent.parent
HOOK_COMMAND = f"/usr/bin/python3 {shlex.quote(str(INSTALL_DIR / 'record_status.py'))}"
SETTINGS = Path.home() / ".claude" / "settings.json"
AUTOLAUNCH = Path.home() / "Library" / "Application Support" / "iTerm2" / "Scripts" / "AutoLaunch" / "claude_projects.py"
# Starts that script by name in an open iTerm2. Here, not in desktop.py, because the update check runs it: a release
# that breaks what the list imports must still let its fix in.
LAUNCH_SCRIPT = ["/usr/bin/osascript", "-e",
                 f'tell application "iTerm2" to launch API script named "{AUTOLAUNCH.name}"']
SHIM = f'''"""iTerm2 AutoLaunch shim: starts Fudge's background script, which lives in {INSTALL_DIR}."""
import sys

sys.path.insert(0, {str(INSTALL_DIR)!r})

import iterm2  # noqa: E402
from claude_projects.app import main  # noqa: E402

iterm2.run_forever(main)
'''


def add_hooks(settings: dict, command: str) -> dict:
    hooks = settings.setdefault("hooks", {})
    for event in EVENTS:
        if not _has_command(hooks.get(event, []), command):
            hooks.setdefault(event, []).append({"hooks": [{"type": "command", "command": command, "timeout": 5}]})
    return settings


def missing_events(settings: dict, command: str) -> List[str]:
    """Events our hook isn't registered for yet; an update that adds an event shows up here."""
    hooks = settings.get("hooks", {}) if isinstance(settings.get("hooks"), dict) else {}
    return [event for event in EVENTS if not _has_command(hooks.get(event, []), command)]


def remove_hooks(settings: dict, command: str) -> dict:
    hooks = settings.get("hooks", {})
    for event, groups in list(hooks.items()):
        kept = [group for group in (_without(group, command) for group in groups) if group["hooks"]]
        hooks[event] = kept
        if not kept:
            del hooks[event]
    return settings


def _has_command(groups: List[dict], command: str) -> bool:
    return any(hook.get("command") == command for group in groups for hook in group.get("hooks", []))


def _without(group: dict, command: str) -> dict:
    return dict(group, hooks=[hook for hook in group.get("hooks", []) if hook.get("command") != command])


def update_settings(path: Path, change: Callable[[dict, str], dict], command: str = HOOK_COMMAND) -> None:
    settings = json.loads(path.read_text()) if path.exists() else {}
    text = json.dumps(change(settings, command), indent=2, ensure_ascii=False) + "\n"  # an odd shape fails here
    with _removed_on_failure(path.with_name(f"{path.name}.bak-claude-projects-{int(time.time())}")) as backup:
        if path.exists() and not backup.exists():
            shutil.copy2(path, backup)
        _atomic_write(path.resolve(), text)  # resolved: a linked settings file stays a link


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with _removed_on_failure(Path(tmp_path)) as new:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
        os.replace(new, path)


@contextlib.contextmanager
def _removed_on_failure(file: Path) -> Iterator[Path]:
    """Hands out a file to make, and removes it when the work fails: a write that keeps failing leaves no pile."""
    try:
        yield file
    except BaseException:  # Ctrl-C during an install too
        file.unlink(missing_ok=True)
        raise


def main(argv: Sequence[str]) -> None:
    if "--uninstall" in argv:
        update_settings(SETTINGS, remove_hooks)
        AUTOLAUNCH.unlink(missing_ok=True)
        return print(f"Removed hooks from {SETTINGS} and {AUTOLAUNCH}")
    update_settings(SETTINGS, add_hooks)
    _atomic_write(AUTOLAUNCH, SHIM)
    print(f"Added hooks to {SETTINGS} and wrote {AUTOLAUNCH}")
