<p align="center">
  <img src="assets/fudge.jpg" width="600" alt="Fudge, a brownie in sunglasses and headphones, lounging on a beanbag with a laptop that says Fudge you!">
</p>

# Fudge

A sidebar for iTerm2 that keeps track of every Claude Code session you have open.

When you run several Claude Code sessions at once, the hard part is knowing which one needs you right now. Fudge lives in iTerm2's toolbelt and answers that at a glance: what's waiting on you, what finished while you were looking elsewhere, which background agents are still running, and how much of your weekly plan you've used.

```
 Needs you                                 1
   ● fix login redirect          webapp   2m
 Finished                                  1
   ● release notes draft          docs   14m
 ─────────────────────────────────────────
 › webapp ~/code/webapp                    3
   ● fix login redirect           waiting  ⌘1
   ● add rate limiting            working  ⌘2
       ↳ Map the API routes   Explore      1m
       ↳ Run the test suite   waiting      4m
 ⚲ ○ old checkout bug                      5d
 › Older conversations                    64
 ─────────────────────────────────────────
 Usage                              as of 1m
 Week   ████▒░░░░░░░░░░░░░░░           21%
 resets Sun 01:59 · in 3d 17h
```

Inspired by [Herdr](https://herdr.dev), built for people who'd rather stay in iTerm2.

## What it does

- **Sessions grouped by project.** Every Claude Code session in iTerm2, grouped by the git repository it runs in, with its status: working, waiting on you, finished, or idle. Click one to jump to its tab.
- **Needs you.** Sessions waiting on you (a question, a permission prompt, a plan to approve) are listed at the top, longest wait first. Their tab turns red, and you get a notification. Clicking the notification takes you to the session.
- **Finished.** A session that finishes a turn while you're looking at another tab moves to Finished and its tab turns green, until you look at it.
- **Background agents.** Subagents a session starts show up under it with their task and how long they've been running. An agent waiting on its own background command (a test run, a build) stays listed as *waiting* until it's really done.
- **Pins.** Right-click any conversation, open or closed, and pin it. It stays under its project until you unpin it, and a closed one resumes in a new tab with a double-click.
- **Older conversations.** Search your past conversations and resume any of them in a new tab.
- **Names.** Rename a session from the panel (F2), and conversations you never named get a name automatically after five minutes. A name you give always wins.
- **Plan usage.** Weekly usage and time until reset at the bottom, with a warning if you're on track to run out before the reset.
- **Keyboard friendly.** Arrow keys move between rows, Enter opens, F2 renames, and Shift+F10 or the context-menu key opens the row menu.

## Requirements

- macOS with [iTerm2](https://iterm2.com) and its Python API turned on: **iTerm2 > Settings > General > Magic > Enable Python API**. The first time a script runs, iTerm2 offers to install its Python runtime; accept it.
- [Claude Code](https://code.claude.com) installed, with `claude` on your `PATH` or in `~/.local/bin`.
- The macOS command line tools, which provide `/usr/bin/python3`: `xcode-select --install` if you don't have them.

Fudge uses only the Python standard library and iTerm2's own Python package. There's nothing to `pip install`.

## Install

1. Clone it somewhere permanent. The installer points Claude Code and iTerm2 at this folder, so don't move it afterwards.

   ```sh
   git clone https://github.com/alexpop89/fudge.git ~/.config/fudge
   cd ~/.config/fudge
   ```

2. Run the installer.

   ```sh
   /usr/bin/python3 install.py
   ```

   This does two things:

   - adds a status hook to `~/.claude/settings.json`, keeping a backup next to it as `settings.json.bak-claude-projects-<timestamp>`;
   - writes a small launcher to `~/Library/Application Support/iTerm2/Scripts/AutoLaunch/claude_projects.py`, so the panel starts with iTerm2.

3. Restart iTerm2, or start the script once by hand from **Scripts > AutoLaunch > claude_projects.py**.

4. Open the panel: show the toolbelt (**View > Toolbelt > Show Toolbelt**, or ⌘⇧B) and tick **Fudge** in the same **View > Toolbelt** menu.

5. Start new Claude Code sessions. Claude Code reads its hooks when a session starts, so sessions that were already open won't report their status until you restart them.

If you'd like notifications, allow them for iTerm2 in **System Settings > Notifications**.

## Uninstall

```sh
/usr/bin/python3 install.py --uninstall
```

This removes the hook from `~/.claude/settings.json` (keeping a backup) and deletes the iTerm2 launcher. Then delete the folder.

## Updates

Fudge can keep itself up to date. Turn it on by creating an empty `.auto-update` file in the install folder:

```sh
touch ~/.config/fudge/.auto-update
```

Every two minutes it then checks GitHub, and when there's something new it fast-forwards the folder and restarts itself. An open panel reconnects and reloads on its own. It never touches a folder that has uncommitted edits or commits you haven't pushed. It's off until you turn it on, because it runs whatever gets pushed to this repository.

Without it, update with `git pull` in the install folder. Fudge notices the new code and restarts itself within two minutes.

## Privacy and what it touches

Everything stays on your Mac.

- The panel is served from a small web server bound to `127.0.0.1`, behind a random token that only the iTerm2 panel knows.
- Fudge reads Claude Code's own files in `~/.claude` (the session registry and transcripts) and never writes to them. The only Claude Code file it changes is `settings.json`, at install and uninstall.
- Its own files live in `~/.cache/claude-projects` (session status, readable only by you) and `~/.local/state/claude-projects/pins.json` (your pins).
- **Automatic naming** is the one feature that talks to a model: it runs `claude -p --model haiku` with the prompts you typed in that conversation to suggest a name. It uses your own Claude login, and each name is one small request.
- **The usage footer** makes no network calls of its own. It reads `~/.claude/.usage-cache.json`, which some status line scripts write (for example ContextBricks). Without that file, the footer stays hidden.

## Good to know

- Fudge types into a terminal only to rename a session, and only when Claude is idle at an empty prompt, so it never interferes with a question or a half-written message.
- Finished is held in memory: restarting the panel script clears it, and sessions that were already idle at startup aren't marked.
- If the panel ever says it can't reach the script, check **Scripts > Manage > Console** in iTerm2 for errors.

## Development

```sh
python3 -m unittest
```

The tests use only the standard library and fake iTerm2 objects, so they run anywhere without iTerm2.

- `claude_projects/app.py` is the iTerm2 entry point. It is the only module that imports `iterm2`.
- `claude_projects/hook.py` is what Claude Code's hooks run. It records each session's status.
- `claude_projects/static/` holds the panel itself: plain HTML, CSS and JavaScript modules, with no build step.

After changing the code, restart the script from **Scripts > Manage**. An open panel reconnects by itself and reloads when its files changed.

## License

[MIT](LICENSE)
