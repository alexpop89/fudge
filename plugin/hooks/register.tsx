import type { EngineInterface, Register } from 'claude-code'

import { showSettings } from './actions'
import { band } from './band'
import { isActive, noticeFocus, writeFront } from './front'
import { pane } from './pane'
import { autoPark } from './park'
import { keepPlace, noticeFront } from './handoff'
import { refreshOlder } from './history'
import { PANE } from './ids'
import { noticeClosed, show, showsInBand, yieldToOtherSplits } from './place'
import { configure, settings } from './settings'
import { scrollList } from './scroll'
import { refresh } from './state'
import { joinTab } from './tabs'
import { watched } from './watch'
import { locate } from './where'

// When Fudge works. Claude Code tells it the moment a watched file changes (watch.ts) and when its split gains or
// loses focus (front.ts). Every Fudge gives its pane up at once when another split of its tab takes it; only the
// Fudge in the tab in front rebuilds and redraws, and the rest stay idle until you switch to their tab. The
// check every poll_seconds keeps ages current and catches what nothing announced, in the tab in front alone.

// `after`: the time, in seconds, of the latest change the check must show (0: any recent snapshot will do).
async function poll($: EngineInterface, after: number): Promise<void> {
  const state = await refresh($, false, after)
  await refreshOlder($)
  await noticeClosed($)
  if (state === null) return
  const found = await locate($, state.iterm_panel === true)
  await joinTab($)
  await keepPlace($, state, found)
  await noticeFront($)
}

// A `claude -p` run, which a hook or another plugin may start inside a session's split, inherits that split's
// terminal but has no person at it: it shows no Fudge, keeps no records and acts on no file change. Unknown until
// session.start says, and classic.SessionStart can come first. Until then a watch counts the session as attended,
// so none is lost to the order events arrive in, but front.json waits for a person known to be there.
let interactive: boolean | undefined

// One check at a time: a change that lands during one runs one more after it, however many arrived.
let checking = false
let pending: number | null = null

async function check($: EngineInterface, after: number): Promise<void> {
  if (checking) return void (pending = Math.max(pending ?? 0, after))
  checking = true
  await poll($, after).finally(() => (checking = false))
  const next = pending
  pending = null
  if (next !== null) await check($, next)
}

async function changed($: EngineInterface): Promise<void> {
  if (interactive === false) return
  await yieldToOtherSplits($)
  if (await isActive($)) await check($, (await $.clock.now()) / 1000)
}

// The split gained focus: its tab is in front now, so bring it up to date (the tab's other splits hear front.json).
async function focusMoved($: EngineInterface, data: any): Promise<object> {
  if (typeof data?.focused === 'boolean' && (await noticeFocus($, data.focused))) await check($, 0)
  return {}
}

// Automatic parking never delays a session start, a check or a file change; one in flight per Fudge.
// So it is asked here alone, after the check: no hook waits on this timer.
async function tick($: EngineInterface): Promise<void> {
  await yieldToOtherSplits($)
  if (!(await isActive($))) return
  await check($, 0)
  await autoPark($)
}

// The band scrolls Fudge's list only while the list is in it; its one-line news is the engine's to scroll.
async function scrollBand($: EngineInterface, e: any, next: (e: any) => Promise<any>): Promise<any> {
  return (await showsInBand($)) ? scrollList($, e, next) : next(e)
}

export const register: Register = (on, options) => {
  configure(options)
  on('session.start', async ($, e, next) => {
    interactive = e.isInteractive
    if (!interactive) return next(e)
    await $.command.register({ name: 'fudge', description: 'Show every Claude session: what needs you and what finished. /fudge settings for its settings' })
    $.clock.every(settings().pollSeconds * 1000, () => tick($))
    await check($, 0) // a cache read, or a ~0.2 s rebuild: the pane and the band have something to show from the start
    return next(e)
  })

  // Claude Code watches these from session start (and again after /clear or a compaction) for as long as it runs.
  on('classic.SessionStart', async ($, e, next) => {
    if (interactive === false) return next(e)
    // /clear and /resume are typed in the split you are in, and no focus report follows them to rename front.json.
    // Compaction raises this hook too, with nobody there, so it names no one.
    // The id is the input's: during a /resume, $.session.id() still names the conversation before.
    if (interactive && (e.source === 'clear' || e.source === 'resume')) await writeFront($, e.session_id).catch(() => undefined)
    return { ...(await next(e)), watchPaths: await watched($) }
  })
  on('classic.FileChanged', async ($, e, next) => {
    await changed($)
    return next(e)
  })
  on('ui.message', ($, e) => focusMoved($, e.data))

  // /fudge shows Fudge where its Side setting says; /fudge settings opens those settings there.
  on('command.run', { command: 'fudge' }, async ($, e) => {
    if (e.args.trim() === 'settings') await showSettings($)
    await show($, settings().side)
    return { text: settings().side === 'bottom' ? 'Fudge is open above the prompt.' : 'Fudge is open.' }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, ($, e) => pane($, e))
  on('ui.render', { component: 'AbovePrompt' }, ($, e, next) => band($, e, next))
  on('ui.scroll', { component: 'Pane', requestId: PANE }, ($, e, next) => scrollList($, e, next))
  on('ui.scroll', { component: 'AbovePrompt' }, ($, e, next) => scrollBand($, e, next))
}
