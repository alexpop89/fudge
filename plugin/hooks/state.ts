import { atom, update } from 'claude-code'
import type { EngineInterface } from 'claude-code'

import type { Snapshot } from '../types'

import { markOwnSeen, mayBeLooking } from './front'
import { fudgePath } from './run'
import { settings } from './settings'

// What every Claude session's Fudge pane and band show: one snapshot, shared through fudge's cache file. A cache
// another session built after the latest change is reused; so is one younger than half of poll_seconds, so two
// Fudges checking out of step share a rebuild while each still sees data no older than half its interval.

const CACHE = '.cache/claude-projects/pane-state.json'

// Change a tag when that value's fields change: it declines what an earlier version stored.
// The engine lists the state each file touches, so each file declares the slots it uses (same key, same slot).
const snapshot = atom({ plugin: 'fudge', key: 'snapshot' } as const, null, { shape: 'snapshot-2' })
const problem = atom({ plugin: 'fudge', key: 'problem' } as const, '')

type $ = EngineInterface

// `after`: the time, in seconds, of the latest change this refresh must show.
export async function refresh($: $, force = false, after = 0): Promise<Snapshot | null> {
  try {
    const home = (await $.env.get('HOME')) ?? ''
    const next = (force ? null : await cached($, home, after)) ?? (await rebuild($, home))
    if (next === null) return null
    if (await ownLookDue($, next)) await markOwnSeen($)
    await update($, snapshot, () => next)
    return next
  } catch (error) {
    await update($, problem, () => `Fudge couldn't refresh: ${String(error).slice(0, 160)}`)
    return null
  }
}

// Whether the conversation this Fudge sits in is due a mark. Finished: without the iTerm2 script to say which session
// is in front of you, this one is, while its split has focus (or the terminal can't say). Idle: its look is renewed at
// half the idle park limit, so in front of you it never reaches the limit. Rarely either way: a mark on every refresh
// would wake every watching Fudge, whose own marks would wake this one. `refresh` runs only for the Fudge in front, at
// a session's start and on a click, so nothing here asks whether its tab is in front.
async function ownLookDue($: $, state: Snapshot): Promise<boolean> {
  const own = await $.session.id()
  const row = state.projects.flatMap(project => project.sessions).find(one => (one.conversation || one.id) === own)
  if (row?.status === 'done') return state.iterm_panel === false && (await mayBeLooking($))
  if (row?.status !== 'idle' || row.seen === undefined) return false
  return (await $.clock.now()) / 1000 - row.seen > settings().parkIdleAfterSeconds / 2
}

async function cached($: $, home: string, after: number): Promise<Snapshot | null> {
  try {
    const saved = JSON.parse(String(await $.fs.read(`${home}/${CACHE}`))) as Snapshot
    const young = (await $.clock.now()) / 1000 - saved.at < settings().pollSeconds / 2
    return saved.at >= after && young ? saved : null
  } catch {
    return null // no cache yet, or one being replaced right now: rebuild
  }
}

async function rebuild($: $, home: string): Promise<Snapshot | null> {
  const path = await fudgePath($, home)
  if (path === null) return failed($, "Fudge isn't installed in ~/.config/fudge.")
  const ran = await $.process.run(['/usr/bin/python3', path, '--json'], { timeoutMs: 10_000 }) // a hung fudge can't stall a session start for long
  if (ran.exitCode !== 0) return failed($, `fudge --json failed: ${ran.stderr.trim().slice(0, 160)}`)
  await update($, problem, () => '')
  return { ...(JSON.parse(ran.stdout) as Omit<Snapshot, 'at'>), at: (await $.clock.now()) / 1000 }
}

async function failed($: $, text: string): Promise<null> {
  await update($, problem, () => text)
  return null
}
