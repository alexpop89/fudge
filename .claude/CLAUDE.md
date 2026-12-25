# Claude Code Instructions

Fudge: a panel that keeps track of every open Claude Code session (what needs you, what finished, which background work still runs, how much of the weekly plan is used), shipped two ways: a Claude Code plugin pane, and the `fudge` command for any terminal pane. A background script in iTerm2 adds what only iTerm2 can do: switching to a session's tab, opening a conversation in a new one, tab colours, notifications that open their session, and automatic names.

## Inviolable principles

- **SIMPLE AND ELEGANT FIRST.** No bloat, no over-engineering. Delete before adding; when a fix needs another fix, stop and look for the simpler shape.
- **STOP. THINK. THEN ACT.** Never make architectural decisions on the fly (routing, infrastructure, service boundaries, schema shape), and never pick the quick fix over the right fix. When in doubt, ask.
- **ALWAYS verify your own output.** Read the actual file, run the actual command, check the actual result. Don't assume.
- **NEVER land on the integration branch, push, or run destructive ops without explicit user approval** (`drop`, `rm -rf`, `git reset --hard`, force-push, truncate, etc.). Checkpoint commits on a ticket branch need none.
- **Rules evolve.** A rule that no longer fits is updated or deleted, never worked around; its history goes in the decision log.
- **Centralize configuration.** No hardcoded values. Ports, URLs, secrets: one source of truth.
- **SOLID + small functions + minimal nesting.** Composition over inheritance. Explicit naming. Guard clauses.
- **WORKS IN ANY TERMINAL.** Every feature works in any terminal, not iTerm2 alone. What only one terminal can report goes behind a per-terminal adapter, and terminals that can't answer get a defined fallback.
- **NEVER BREAK A CLAUDE SESSION.** Hooks and the plugin swallow their own errors: a status panel never fails, blocks or slows a Claude turn.

## Convention summary

Workflow rules for anyone working in this codebase:

- **Maestro-routed by default.** Route development work (tickets, features, fixes, reviews, audits, planning, diagnosis) through `/sfaw-maestro:maestro` before acting; plain conversational questions need no routing. Maestro sizes each request, so trivial and small work stays light; routing changes the entry point, never a gate.
- **Plan-first, worktree-first for non-trivial work.** Work runs in `.worktrees/<branch>`, never in the main checkout. Plans live in `docs/plans/` (gitignored).
- **Code brain first.** Where `recall` is in your tools, call it before searching or reading committed code, and `lookup` a hit's `subject_ref` for more; a name (symbol, file, `path::Symbol`) goes to `lookup(name=…)` first, and its `[]` means not held. A TRUSTED hit means its span is current, not that it is on topic; judge relevance from its statement. A TRUSTED `lookup` fact carrying `text` replaces reading its `text_lines` only, though you still read the lines you edit; an UNTRUSTED or empty answer means read the files, and a trailing UNTRUSTED notice naming branch files only names files to search.
- **Pre-commit gates (in order):** `python3 -m unittest` → `claude plugin test plugin`. Never `--no-verify`. Never `it.skip` as a "fix".
- **No-defer triage.** Decide each change-candidate on the spot: fix a small one now; ask "do it now, or drop it?" of a significant one worth doing, and a yes does it in this ticket, or on its own branch when it is another ticket's work or widens a shared component; drop anything else. Nothing is deferred for later.
- **Commit messages:** imperative, no period, shaped per `sfaw-maestro:commit-flow`; rationale goes in the PR description. Ticket prefix: none.
- **Branch naming:** `<short-description>`.
- **Landing:** solo project. Ticket branches merge into `master` with a regular merge commit, not squash (preserve history); no pull request.
- **Feature specs:** none kept in the repo; requirements come from the developer in chat.
- **Canonical scripts** (use these, never start things manually): `python3 -m unittest`, `claude plugin test plugin`, `./fudge` (the panel in a terminal pane), `/usr/bin/python3 install.py` (adds the status hook and the iTerm2 launcher).
- **Tech stack:** Python 3, standard library only (`claude_projects/app.py` is the only module that imports `iterm2`); the Claude Code plugin pane is TypeScript under `plugin/`.
- **Releases:** a push to `master` is a release. Every install with an `.auto-update` file pulls it within a few minutes while a Claude Code pane, a `fudge` view or the iTerm2 script runs, and the view and the script restart onto it. With or without that file, all three also add Fudge's hook to every event that lacks it, as long as one has it; when none does, only `install.py` adds it.

### Layer-3 declarations

Maestro reads each key below only where it opens its own line; a bulleted, quoted, backticked, fenced or commented copy is prose and declares nothing.

qa-mode: in-flow

code-brain-egress: per-commit

integration-branch: master

qa-dir: docs/qa

git-push: allow

With `block` you run every push yourself and Maestro hands you the exact command; `allow` lets Maestro push from your own session after asking `Push <branch> to <remote>?`. Sub-agents, background builds the plugin launches and force or deleting pushes are refused either way, and so is a push from a `claude -p` run you start yourself from a terminal, which Claude Code marks headless.

background-build: on

With `on`, anything bigger than a small fix builds in a background session while this chat stays free for your decisions: Maestro says so when it proposes the plan, its questions and the finished work come back to this chat, and "build it here" keeps that one ticket in the chat. The background session works without asking before each command (Claude Code's auto mode), so a team that wants every command approved sets `off`, which builds every ticket in the chat.

## MCP servers

What a Claude Code session in this project launches, and where each server comes from. Project-scope MCP config resolves by an ancestor-directory walk that takes no notice of repository boundaries, and ancestor files UNION rather than shadow, so a project can run servers it never declared, and meeting them as an unexplained approval prompt is the usual way people find out.

- **Declared here** (`.mcp.json` in this project): none
- **Inherited from an ancestor**: none

Re-derive rather than trust these lines when it matters; they are a starting point, not an inventory: read this project's `.mcp.json`, then the nearest `.mcp.json` above it, and ask `claude mcp get <name>` for the scope actually in effect. WHICH servers are enabled is per-developer approval state and is deliberately not recorded here, because this file is shared and that state is not.

## Index: where to go next

| Looking for... | Read... |
|---|---|
| What Fudge does, how to install it, auto-update | `README.md` |
| The project's test plan | `docs/qa/test-plan.md` |
