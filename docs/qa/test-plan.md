# Test plan

## Scope
<!-- PROJECT: fill via the qa capability -->

## Risk-driven prioritization
Parking is the riskiest thing Fudge does: it ends a process the user may be working in. So everything that must refuse a park is tested case by case, each case with its reason, no signal sent and no record written.

## Test layers
- Python unit tests, `python3 -m unittest`. Parking runs there on a fake machine: temporary copies of Claude Code's files, and processes, a clock and a kill that belong to the test. The iTerm2 script is started whole there, with iTerm2 stood in and a home of its own.
- Pane tests, `claude plugin test plugin`: what the Claude Code pane shows, asks Fudge to do, and parks by itself, with the clock, the files and every command answered by the test.
- One check on real conversations, only for a change to how parking decides or signals.
- One check on a scratch install, only for a change to how updates are fetched or hooks registered (`self_update.py`, `updater.py`, `installer.py`, the `--json` branch of `fudge`): a clone of a local bare repository with a `HOME` of its own, never the installed copy, the real settings file or GitHub.
- One check under iTerm2's own Python, only for a change to `claude_projects/app.py`: the script starts with the real `iterm2` package, a stand-in for iTerm2 itself and a home of its own. Where no pane and no `fudge` view is in use, that script is what fetches updates, so one that dies at start can't fetch its own fix. To run it, start `claude_projects.app.main` with iTerm2's Python (under `~/.config/iterm2/AppSupport/uv/venvs/`), replace only `iterm2.async_get_app` with a coroutine that returns the fakes in `tests/support.py`, give it a scratch `HOME`, and stop it within 60 seconds, before its update check starts.

## Confidence vs effort tradeoffs
<!-- PROJECT: fill via the qa capability -->

## Test data strategy
- No parking test reaches the developer's home, their conversations or a process it didn't start. The kill only records what it was asked, and asking for the real Mac raises an error, except in the script tests, which run the real `fudge` in an empty home of their own, where no conversation can be found. The only real processes a test stops are ones it started itself.
- The check on real conversations starts its own, keeps every list automatic parking reads limited to those, confirms before any signal that the process is one it started, and removes them all at the end.

## Execution cadence
Both suites run before every commit. The check on real conversations runs before a change to how parking decides or signals lands, the one on a scratch install before a change to how updates are fetched or hooks registered does, and the one under iTerm2's own Python before a change to `app.py` does, on the exact code that lands.

## Open questions
<!-- PROJECT: fill via the qa capability -->
