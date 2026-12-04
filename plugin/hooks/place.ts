import { atom, read, update } from 'claude-code'
import type { EngineInterface } from 'claude-code'

import { OPEN, PANE } from './ids'
import type { Side } from './settings'
import { claimTab, claimedSince, releaseTab } from './tabs'

// Where Fudge's full list shows. Right is the pane: Claude Code docks it beside the chat in fullscreen from 110
// columns and puts it above the prompt otherwise, and a plugin can't choose which. Bottom is the band above the
// prompt, which the list fills instead of its one-line news.

// The engine lists the state each file touches, so each file declares the slots it uses (same key, same slot).
const inBand = atom({ plugin: 'fudge', key: 'inBand' } as const, false)
// When this session last showed Fudge, for the handoff between splits of one tab; null once it gave it up.
// An atom, not a variable: saving a setting reloads this code, and the handoff has to outlive that.
const shownSince = atom({ plugin: 'fudge', key: 'shownSince' } as const, null as number | null)

type $ = EngineInterface

// `drawn` false: don't wait for Claude Code to draw the pane, as a session start mustn't.
export async function show($: $, side: Side, drawn = true): Promise<void> {
  const at = await claimTab($)
  await update($, shownSince, () => at)
  await update($, inBand, () => side === 'bottom')
  if (side === 'bottom') return void (await $.ui.close({ id: PANE }).catch(() => undefined)) // not open: fine
  const opening = $.ui.open(OPEN)
  if (drawn) await opening
}

export async function hide($: $): Promise<void> {
  await releaseTab($)
  await update($, shownSince, () => null)
  await update($, inBand, () => false)
  await $.ui.close({ id: PANE }).catch(() => undefined) // already closed by hand, or shown in the band
}

// Another split of this tab showed Fudge after this one did: this one steps aside.
export async function yieldToOtherSplits($: $): Promise<void> {
  const since = await read($, shownSince)
  if (since !== null && (await claimedSince($, since))) await hide($)
}

export async function showsInBand($: $): Promise<boolean> {
  return read($, inBand)
}

// The person closed this session's pane with Claude Code's own ×: its tab shows no Fudge now.
export async function noticeClosed($: $): Promise<void> {
  if ((await read($, shownSince)) === null || (await read($, inBand))) return
  if (!(await $.ui.panes()).some(pane => pane.id === PANE)) await hide($)
}
