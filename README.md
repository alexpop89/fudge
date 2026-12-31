<p align="center">
  <img src="assets/fudge.jpg" width="600" alt="Fudge, a brownie in sunglasses and headphones, lounging on a beanbag with a laptop that says Fudge you!">
</p>

# Fudge

A pane beside your Claude Code chat that keeps track of every session you have open.

When you run several Claude Code sessions at once, the hard part is knowing which one needs you right now. Fudge answers that at a glance: what's waiting on you, what finished while you were looking elsewhere, what each session still has running in the background, and how much of your plan you've used. It works in any terminal; in iTerm2 it also switches and colours tabs, and names conversations.

```
[ ✕ ] Fudge                           [ ⚙ Settings ]

Needs you                                          1
 ● fix login redirect                      webapp 2m
Finished                                           1
 ● release notes draft    docs 14m [ Seen ] [ Park ]

▸ docs ~/code/docs                                 1

▾ webapp ~/code/webapp                             3
   ● fix login redirect                    waiting ·
▌  ● add rate limiting                     working ·
     ↳ Map the API routes                         1m
     ↳ Run the test suite                 waiting 4m
 ⚲ ○ old checkout bug                           5d ⚲

▸ Older conversations                             64

5 hours    ██████████░░░░░░░░░░░░░░░░░░░░░░░░ 28%
resets Wed 11:30 · in 2h 31m
Week       ███████░░░░░░░░░░░░░░░░░░░░░░░░░░░ 21%
resets Sun 01:59 · in 3d 17h
```

Inspired by [Herdr](https://herdr.dev), built for people who'd rather stay in iTerm2.

## What it does

- **Sessions grouped by project.** Every Claude Code session on your Mac, grouped by the git repository it runs in, with its status: working, waiting on you, finished, background (Claude has finished its turn, but a command it started still runs), or idle. Click one to jump to its iTerm2 tab.
- **Needs you.** Sessions waiting on you (a question, a permission prompt, a plan to approve) are listed at the top, longest wait first. In iTerm2 their tab also turns red and you get a notification; clicking it takes you to the session.
- **Finished.** A session that finishes a turn while you're looking at another tab moves to Finished, and in iTerm2 its tab turns green, until you look at it, press **Seen** or, if it has been [parked](#parking), open it again. While a command it started still runs, it's listed as background instead, and moves to Finished once that ends.
- **Background work.** What a session has running in the background shows up under it, with how long it's been running: the subagents it starts, with their task; the commands it runs in the background itself, such as a test run or a dev server; and the headless `claude -p` runs it launches, such as a background build, by the name of the folder each one works in. Each row goes away when its work ends. An agent waiting on its own background command (a test run, a build) stays listed as *waiting* until it's really done.
- **Pins.** A pinned conversation, open or closed, stays under its project until you unpin it, and a click resumes a closed one in a new iTerm2 tab.
- **Parking.** A conversation you leave open for later keeps using memory and CPU. From the pane inside Claude Code, Fudge can end that conversation's process and keep it in the list, when you ask or by itself after a while, and a click brings it back with its whole history. See [Parking](#parking).
- **Older conversations.** Search the latest 200 of your closed conversations, and click one to resume it in a new iTerm2 tab.
- **Names.** In iTerm2, a conversation you never named gets a name by itself after five minutes. One you give with Claude Code's `/rename` always wins.
- **Plan usage.** How much of your 5-hour and weekly limits you've used and when each resets, at the bottom, with a warning if you're on track to run out before then.

## Requirements

- macOS, with its command line tools, which provide `/usr/bin/python3`: `xcode-select --install` if you don't have them.
- [Claude Code](https://code.claude.com) installed, with `claude` on your `PATH` or in `~/.local/bin`.
- For what Fudge does only in [iTerm2](https://iterm2.com), its Python API turned on: **iTerm2 > Settings > General > Magic > Enable Python API**. The first time a script runs, iTerm2 offers to install its Python runtime; accept it.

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
   - writes a small launcher to `~/Library/Application Support/iTerm2/Scripts/AutoLaunch/claude_projects.py`, so Fudge's background script starts with iTerm2.

3. If you use iTerm2, restart it, or start the script once by hand from **Scripts > AutoLaunch > claude_projects.py**.

4. Install the pane: see [Inside Claude Code](#inside-claude-code).

5. Start new Claude Code sessions. Claude Code reads its hooks when a session starts, so Fudge can't list the background work of a session that was already open until you restart it.

If you'd like notifications, allow them for iTerm2 in **System Settings > Notifications**.

## Inside Claude Code

The pane is a Claude Code plugin, and works in whatever terminal Claude runs in. Install it once, at the prompt of any Claude Code session:

```
/plugin install fudge --marketplace alexpop89/fudge
```

Answer `y` to add the marketplace and pick the user scope, so it loads in every session. Then type `/fudge` to open Fudge, or `/fudge settings` to go straight to its settings. A new tab's first Claude session opens it by itself. Claude Code only draws a pane nobody asked for once the terminal is at least 144 columns wide; narrower, it waits until you type `/fudge`. The ✕ at its top left closes it.

In a split tab you get one Fudge, not one per split, and it lives in the rightmost split running Claude (the bottommost, with Side on Bottom). It moves there whenever the tab's line-up changes: a Claude session starts in one of its splits (resuming a conversation counts), or the split showing Fudge closes. In between, typing `/fudge` in another split moves it there, and its ✕ closes it until the next Claude session starts in that tab. The conversation in the split you're in is marked in the list with a bar at its left edge and its name in bold. Every session also shows a line above its prompt when another session needs you or has finished, and clicking it takes you there.

All of that needs the terminal to say which tab and split a session is in. tmux and WezTerm say it themselves, and so does iTerm2 while the Fudge iTerm2 script runs (tmux wins inside another terminal, since the splits are then tmux's). Terminal.app has no splits, so each session is its own tab. Ghostty, Warp and VS Code have no way to ask: there every new session opens Fudge and none hands it on.

Which split you're in comes from the terminal itself: most terminals tell the program in a split when it gains or loses focus (tmux does with `set -g focus-events on`), so the marked conversation follows your clicks at once. Where a terminal doesn't, Fudge falls back to the tab's active split, or to the conversation it sits in.

Fudge updates the moment something changes: a session starts waiting on you, finishes or starts a background agent, a split takes Fudge over, or your plan usage moves. Only the Fudge in the tab you're looking at does any work; Fudges in other tabs sit idle, with nothing running and nothing redrawn, and catch up the moment you switch to them. On top of that, the Fudge in front checks every `poll_seconds` to keep its ages current and catch anything it wasn't told about. In a terminal that doesn't report focus, every Fudge keeps up all the time.

The list scrolls under the plan usage, which stays on the bottom rows.

Click a session to switch to its iTerm2 tab, click a closed pinned conversation to open it in a new tab, click a project to fold it, and click the mark at the end of a row to pin it (`·`) or unpin it (`⚲`). A conversation you move to Claude Code's background keeps one row, with its live state, its pin and its background work, including the background commands and `claude -p` runs already running when you moved it; subagents stop at the move. Clicking it goes to the iTerm2 tab that shows it, which after the left arrow is the one you moved it from; with no such tab it runs `claude attach` in a new one, or, without the iTerm2 script, copies that command. Older conversations sits at the foot of the pane, folded: click it to list and search the latest 200 conversations not listed above it, and click one to open it in a new tab. The pane needs the Fudge install above: it reads your sessions through `~/.config/fudge/fudge`. Claude Code loads the pane when a conversation starts, so after an update an open conversation keeps its pane until you start a new one or type `/reload-plugins`; see [Updates](#updates).

Where Fudge shows is up to its Side setting. Right, the default, is the pane, and Claude Code decides where that sits: beside the chat in its fullscreen layout once the window is at least 110 columns wide, otherwise above the prompt. A plugin can't move it. Bottom puts Fudge's list in the band right above the prompt instead, at any width, in place of its one-line news.

Its settings are behind **⚙ Settings** at the top right of Fudge: click a side, or type a number and press Enter. They're also in `/config`, with the plugin's other options:

| Option | Default | What it does |
|---|---|---|
| `side` | right | Right: the pane. Bottom: the list in the band above the prompt. |
| `park_after_seconds` | 86400, 24 hours (at least 60) | How long a conversation stays in Finished before Fudge [parks](#parking) it by itself. |
| `park_idle_after_seconds` | 86400, 24 hours (at least 60) | How long after you last looked at an idle conversation Fudge parks it by itself. To turn automatic parking off, see [Parking](#parking). |
| `older_refresh_seconds` | 60 (at least 5) | While Older conversations is open, how old its list may get before Fudge reads your transcripts again. |
| `older_timeout_seconds` | 30 (at least 1) | How long one read of your history may run before Fudge gives up and says so. |
| `poll_seconds` | 10 (at least 1) | How often the Fudge in the tab you're looking at checks for anything it wasn't told about, and brings its ages up to date. Changes Fudge is told about show at once. |
| `terminal_query_seconds` | 2 (at least 0.5) | How long Fudge waits for tmux or WezTerm to say which tab and split a session is in. |

### Parking

A conversation you leave open for later keeps its Claude Code process running, with the memory and CPU that takes. Parking ends the process and keeps the conversation. It stays in the pane's list, dim under its project and marked `parked`, and a finished one stays in Finished too. In one measurement, parking gave back about 870 MB in under a second.

The parked tab or split stays open. Claude Code has closed in it, as if you had quit, so you find your ordinary shell prompt there, under the two lines Claude Code leaves when it closes:

```
Resume this session with:
claude --resume 3b1f6c2a-8d4e-4f7b-9a50-2c6e7d1b9f03
```

To get the conversation back, click its row in Fudge. With the Fudge iTerm2 script, it opens in a new iTerm2 tab (the click starts a stopped script if iTerm2 is open); otherwise Fudge copies the command that resumes it, and you paste that into a terminal. Or go to the parked tab and run the `claude --resume` command you find there. Either way the whole history comes back. (A tab that runs `claude` with no shell under it closes, as it does when you quit; its row in Fudge stays.)

To park a conversation yourself, press **Park** on its row, in Finished or, for an idle one, under its project, however recent it is. If Fudge won't park it, it says why. The small ✕ on a parked row takes it off the list: the conversation moves to Older conversations and nothing in it is lost. A pinned one keeps its pin, and so its row.

The pane also parks by itself: a conversation that has been in Finished for 24 hours, and an idle one, which is one you've already seen, 24 hours after you last looked at it. Hours your Mac sleeps count, so on Monday you may find Friday's conversations parked.

To keep that from ever happening, set both `park_after_seconds` and `park_idle_after_seconds` to a very large number, such as 31536000 (a year). One alone isn't enough: a finished conversation becomes idle once you look at it, and then the second option parks it.

Fudge never parks, when you ask or by itself:

- a conversation that is working, listed as background, waiting for you, or running a command you typed with `!`;
- one with background commands, `claude -p` runs or subagents listed under it;
- one with something scheduled: a reminder, a loop or a repeating job;
- one where it can't know whether something is scheduled, until that conversation next finishes a turn: its last turn was interrupted or ended on an error or a usage limit, it was opened or cleared and has had no turn since, or it last finished before you updated Fudge to a version with parking;
- one suspended with Ctrl-Z, one moved to Claude Code's background, or one that another app runs, such as an editor extension.

By itself, Fudge also leaves alone the conversation you were last in, and an idle one until the Fudge plugin in it has seen you leave. For that, the terminal has to report focus (in tmux, `set -g focus-events on`). In a terminal that doesn't, no idle conversation is parked by itself, and a finished one only while the Fudge iTerm2 script runs or when the plugin isn't loaded in it; **Park** still works. An idle conversation that was already open when you updated Fudge to a version with parking is left alone too, until you type `/reload-plugins` in it.

Before you rely on parking, know that:

- A message you typed but didn't send is lost when its conversation is parked.
- A conversation you can see on screen may be parked by itself when Fudge can't tell you're looking at it: its terminal reported no focus for its whole limit, as in a second window or with a Claude Code survey left unanswered, or it's a finished one without the Fudge plugin loaded. Its terminal drops to the shell prompt, an unsent message is lost, and a click on its row brings the conversation back.
- A prompt you send in the very instant of parking, about 25 milliseconds, ends with the process.
- Pressing **Park** in the first seconds after a conversation finishes can cut off another plugin's end-of-turn hook.
- A process Claude Code doesn't report, such as one a command started with `&`, isn't protected and may end with the conversation.
- The flags and shell variables a conversation was started with, such as `--mcp-config`, `--settings`, `--add-dir` or a permission mode, don't come back with its history. They have to come from your `claude` alias, or you type them again.
- A conversation you drive from your phone through Remote Control is parked too, by default after 24 hours in Finished or idle without a turn. It resumes whole on your Mac, but you can't resume it from the phone.
- Claude Code deletes a conversation nobody has written in for 30 days, and a parked one can't be opened after that. Its `cleanupPeriodDays` setting changes how long that is.
- A conversation started with `claude --worktree` keeps its folder, branch and uncommitted files, and resumes in the same place.

## In any terminal

Fudge can also run on its own, outside Claude Code, as a text panel in a terminal pane next to your sessions. Split your terminal (in iTerm2, ⌘D) and run:

```sh
~/.config/fudge/fudge
```

It lists every Claude Code session on your Mac, whatever terminal it runs in, with Needs you, Finished, background work, pins, Older conversations and usage, and it sends notifications through macOS. Keys: arrows to move, Enter to open (with the iTerm2 script, that switches to the session's tab, or opens a closed conversation in a new one; a stopped script is started first if iTerm2 is open), `p` to pin or unpin, `/` to search older conversations, `q` to quit. The mouse works too.

Outside iTerm2, Fudge can't switch you to a session's tab, name conversations or colour tabs, so a few things in this panel work differently:

- **Finished** clears when you press Enter on the session, because the panel can't see which tab you're looking at.
- **Resume** copies the `claude --resume` command (`claude attach` for a conversation in the background) for you to paste into a terminal.
- **Notifications** for sessions running in iTerm2 come from the iTerm2 script instead, when that's running.

This panel doesn't [park](#parking), but the command does. `--park` parks a conversation that has been left alone for at least that many seconds (0 for any age), or says why it won't. `--unpark` takes a parked one off the list, as its ✕ does. `--json` prints each conversation's id.

```sh
~/.config/fudge/fudge --park <id> <seconds>
~/.config/fudge/fudge --unpark <id>
```

## Uninstall

```sh
/usr/bin/python3 install.py --uninstall
```

This removes the hook from `~/.claude/settings.json` (keeping a backup) and deletes the iTerm2 launcher. Then uninstall the pane in `/plugin`, and delete the folder.

## Updates

Fudge can keep itself up to date. Turn it on by creating an empty `.auto-update` file in the install folder:

```sh
touch ~/.config/fudge/.auto-update
```

Fudge then checks GitHub every two minutes while the Claude Code pane, a `fudge` view or the iTerm2 script runs, with one check for all of them however many are open. When there's something new the folder is fast-forwarded: the pane's list comes from the new code the next time it refreshes, and within two minutes the iTerm2 script starts again by itself and a `fudge` view comes back in the same pane. It never touches a folder that has uncommitted edits or commits you haven't pushed. It's off until you turn it on, because it runs whatever gets pushed to this repository.

Without it, update with `git pull` in the install folder. The pane's list comes from the new code straight away, and the iTerm2 script and an open `fudge` view notice it and restart within two minutes.

While none of the three runs, nothing updates the folder. An install used only through the pane needs one `git pull` by hand to get the first version that updates itself. If an open `fudge` view never restarts after an update, it started on a Fudge too old to check: quit it and run it again once.

A new version may need Fudge's hook on more of Claude Code's events. So, with or without `.auto-update`, Fudge adds it in `~/.claude/settings.json` (keeping a backup) to any of them that lacks it, even one you took it off yourself, as long as at least one still has it. `install.py --uninstall` takes it off all of them, and after that Fudge adds nothing. If that file was replaced or reset, run `/usr/bin/python3 install.py` in the install folder again.

The pane inside Claude Code is a plugin, and Claude Code updates it, not Fudge. If you installed it from GitHub as above, turn on auto-update for the fudge marketplace once, in `/plugin` under **Marketplaces**, and Claude Code fetches its new versions by itself. Claude Code loads the pane when a conversation starts: after an update, a conversation that's already open keeps the pane it started with until you start a new conversation or type `/reload-plugins` in it. What the pane lists is current straight away, because it asks the updated Fudge each time. Claude Code documents no way for Fudge to reload the pane for you.

## Privacy and what it touches

Everything stays on your Mac.

- To switch to a tab or open one, Fudge asks its iTerm2 script through a small server bound to `127.0.0.1`, behind a random token kept in a file only you can read.
- Fudge reads Claude Code's own files in `~/.claude` (the session registry and transcripts, including the last part of a session's transcript while its background commands or subagents run, to see when each one ends) and never writes to them. The only Claude Code files it changes are `settings.json`, at install, at uninstall and when an update needs a new hook or you took it off a single event, and, as each session starts, the environment file Claude Code hands Fudge's hook for it (`CLAUDE_ENV_FILE`), where it adds one line, `export FUDGE_LAUNCHED_BY=<session id>`, so the `claude -p` runs that session launches can name it.
- [Parking](#parking) ends a Claude Code process, only when you ask or when one of its two limits passes. It never edits or deletes a conversation.
- Its own files live in `~/.cache/claude-projects` (each session's status and background work, and in `parked` a record of each conversation it parked, readable only by you) and `~/.local/state/claude-projects/pins.json` (your pins).
- **Automatic naming** is the one feature that talks to a model: it runs `claude -p --model haiku` with the prompts you typed in that conversation to suggest a name. It uses your own Claude login, and each name is one small request.
- **The usage footer** makes no network calls of its own. It reads `~/.claude/.usage-cache.json`, which some status line scripts write (for example ContextBricks). Without that file, the footer stays hidden.

## Good to know

- Fudge types into a terminal only to open a conversation, in a tab it has just opened, and to name one, when Claude is idle at an empty prompt, so it never interferes with a question or a half-written message.
- A `claude -p` run shows under the session that launched it when it runs with `CLAUDE_CODE_SESSION_ATTENDED=0` and was started from that session's own commands. A session tells the runs it launches who it is when it starts, so one started before Fudge did that lists them only after a restart.
- `claude -p` runs that a hook or another plugin starts aren't listed, and one started as a background command shows twice, once as the command and once as the run. After a `/clear`, the background commands, runs and subagents a session started before it keep showing under it until each ends (with Claude Code 2.1.214 or later; before 2.1.358, subagents may drop out of the list).
- Finished is shared by the pane, the `fudge` view and iTerm2's tab colours, and survives restarts. Only the pane keeps a parked conversation there: the `fudge` view lists it under Older conversations, or under its project if it's pinned. A conversation Fudge sees for the first time counts as seen, so an upgrade doesn't fill Finished with old sessions.
- If the Fudge iTerm2 script has stopped, clicking a session or a conversation in Fudge starts it again, as long as iTerm2 is open. If a click still says the script isn't running, start it in iTerm2 from **Scripts > AutoLaunch > claude_projects.py**. If it stops again, run `git pull` in the install folder and start it once more; **Scripts > Manage > Console** shows any error.
- If iTerm2's toolbelt still shows a Fudge tool after an update, blank or saying "not found", untick **Fudge** under **View > Toolbelt**. The name stays in that menu and does nothing.

## Development

```sh
python3 -m unittest
```

The tests use only the standard library and fake iTerm2 objects, so they run anywhere without iTerm2.

- `claude_projects/app.py` is the iTerm2 entry point. It is the only module that imports `iterm2`.
- `claude_projects/hook.py` is what Claude Code's hooks run. It records each session's status.
- `plugin/` is the Claude Code pane, in TypeScript with no build step. Its tests run with `claude plugin test plugin`.

After changing the code, restart the script from **Scripts > Manage**.

## License

[MIT](LICENSE)
