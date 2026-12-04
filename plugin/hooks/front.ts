import { atom, read, update } from 'claude-code'
import type { EngineInterface } from 'claude-code'

import { readJson, tabsDir } from './files'
import { located } from './where'

// Which split you're in, from the terminal itself. Claude Code turns on the terminal's focus reporting and the
// band's focus.tsx passes each change on; the split that gains focus records itself in front.json, which every
// Fudge watches. Only the Fudge in the tab in front keeps working (register.tsx); the rest stay idle.
//
// A terminal that doesn't report focus says "focused" once and never changes, so until a session has seen focus
// leave it can't tell either way, and works as if its tab were in front.

// The engine lists the state each file touches, so each file declares the slots it uses (same key, same slot).
const knowsFocus = atom({ plugin: 'fudge', key: 'knowsFocus' } as const, false)
const focused = atom({ plugin: 'fudge', key: 'focused' } as const, null as boolean | null)

type $ = EngineInterface
type Front = { session?: string; tab?: string | null; at?: number }

// Takes a report from focus.tsx; true when this split has just gained focus.
export async function noticeFocus($: $, isFocused: boolean): Promise<boolean> {
  if ((await read($, focused)) === isFocused) return false // a redraw repeating what it said
  await update($, focused, () => isFocused)
  if (!isFocused) await update($, knowsFocus, () => true)
  if (isFocused) await $.fs.write(await frontPath($), JSON.stringify({ session: await $.session.id(), tab: located()?.tab ?? null, at: await $.clock.now() })).catch(() => undefined)
  return isFocused
}

// Whether this Fudge should keep up: its split has focus, its tab holds the split that has, or it can't tell.
export async function isActive($: $): Promise<boolean> {
  if (!(await read($, knowsFocus)) || (await read($, focused))) return true
  const front = await readJson<Front>($, await frontPath($))
  const tab = located()?.tab
  return front === null || front.session === (await $.session.id()) || (tab !== undefined && front.tab === tab)
}

// The session whose split has focus; undefined where this terminal hasn't shown it reports focus.
export async function focusedSession($: $): Promise<string | null | undefined> {
  if (!(await read($, knowsFocus))) return undefined
  return (await readJson<Front>($, await frontPath($)))?.session ?? null
}

// Whether you may be looking at this session: its split has focus, or the terminal can't say it hasn't.
export async function mayBeLooking($: $): Promise<boolean> {
  return (await read($, focused)) !== false
}

async function frontPath($: $): Promise<string> {
  return `${await tabsDir($)}/front.json`
}
