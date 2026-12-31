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

const SEEN = '.cache/claude-projects/seen' // when each conversation was last seen, shared by every Fudge panel

// The engine lists the state each file touches, so each file declares the slots it uses (same key, same slot).
const knowsFocus = atom({ plugin: 'fudge', key: 'knowsFocus' } as const, false)
const focused = atom({ plugin: 'fudge', key: 'focused' } as const, null as boolean | null)

type $ = EngineInterface
type Front = { session?: string; tab?: string | null; at?: number }

// Takes a report from focus.tsx; true when this split has just gained focus.
export async function noticeFocus($: $, isFocused: boolean): Promise<boolean> {
  if ((await read($, focused)) === isFocused) return false // a redraw repeating what it said
  await update($, focused, () => isFocused)
  await markOwnSeen($) // you came or you left: either way you were here until now
  if (!isFocused) await update($, knowsFocus, () => true)
  if (isFocused) await writeFront($, await $.session.id())
  return isFocused
}

export async function writeFront($: $, session: string): Promise<void> {
  await $.fs.write(await frontPath($), JSON.stringify({ session, tab: located()?.tab ?? null, at: await $.clock.now() })).catch(() => undefined)
}

// Whether this Fudge should keep up: its split has focus, its tab holds the split that has, or it can't tell.
export async function isActive($: $): Promise<boolean> {
  if (!(await read($, knowsFocus)) || (await read($, focused))) return true
  const front = await readJson<Front>($, await frontPath($))
  const tab = located()?.tab
  return front === null || front.session === (await $.session.id()) || (tab !== undefined && front.tab === tab)
}

// The session front.json names, whatever this terminal has shown about focus: parking by itself leaves it alone.
export async function frontSession($: $): Promise<string | null> {
  return (await readJson<Front>($, await frontPath($)))?.session ?? null
}

// The session whose split has focus; undefined where this terminal hasn't shown it reports focus, or where the last
// report came from another tab: whoever looks at this Fudge is in its tab, so that report is late or one was missed.
export async function focusedSession($: $): Promise<string | null | undefined> {
  if (!(await read($, knowsFocus))) return undefined
  const front = await readJson<Front>($, await frontPath($))
  const here = located()
  return here !== null && front?.tab !== here.tab ? undefined : (front?.session ?? null)
}

// Whether you may be looking at this session: its split has focus, or the terminal can't say it hasn't.
export async function mayBeLooking($: $): Promise<boolean> {
  return (await read($, focused)) !== false
}

// Records a look at the conversation this Fudge sits in; every such mark is made here. Fudge parks an idle one by
// itself only where the look carries `away` (seen_store.py `away`, in epoch seconds like `at`), so a mark made while
// you may be looking leaves it out.
export async function markOwnSeen($: $): Promise<void> {
  try {
    const at = (await $.clock.now()) / 1000
    const look = (await mayBeLooking($)) ? { at } : { at, away: at }
    await $.fs.write(`${(await $.env.get('HOME')) ?? ''}/${SEEN}/${await $.session.id()}.json`, JSON.stringify(look))
  } catch {
    // the seen folder appears with fudge's first run; until then there's nothing to keep in step
  }
}

async function frontPath($: $): Promise<string> {
  return `${await tabsDir($)}/front.json`
}
