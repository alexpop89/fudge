import { atom, update } from 'claude-code'
import type { EngineInterface } from 'claude-code'

import type { Snapshot } from '../types'

import { mayBeLooking } from './front'
import { fudgePath } from './run'
import { settings } from './settings'

// What every Claude session's Fudge pane and band show: one snapshot, shared through fudge's cache file. A cache
// another session built after the latest change is reused; so is one younger than half of poll_seconds, so two
// Fudges checking out of step share a rebuild while each still sees data no older than half its interval.

const CACHE = '.cache/claude-projects/pane-state.json'
const SEEN = '.cache/claude-projects/seen' // when each conversation was last seen, shared by every Fudge panel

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
    if (next.iterm_panel === false && (await finishedUnderYourEyes($, next))) await markOwnSeen($, home)
    await update($, snapshot, () => next)
    return next
  } catch (error) {
    await update($, problem, () => `Fudge couldn't refresh: ${String(error).slice(0, 160)}`)
    return null
  }
}

// Without the iTerm2 panel to say which session is in front of you, the one this Fudge sits in is, while its split
// has focus (or the terminal can't say). Marked only when it shows as finished, so the mark changes the snapshot
// once: a mark on every refresh would wake every watching Fudge, whose own marks would wake this one.
async function finishedUnderYourEyes($: $, state: Snapshot): Promise<boolean> {
  const own = await $.session.id()
  const finished = state.projects.some(project => project.sessions.some(session => (session.conversation || session.id) === own && session.status === 'done'))
  return finished && (await mayBeLooking($))
}

async function markOwnSeen($: $, home: string): Promise<void> {
  try {
    await $.fs.write(`${home}/${SEEN}/${await $.session.id()}.json`, JSON.stringify({ at: (await $.clock.now()) / 1000 }))
  } catch {
    // the seen folder appears with fudge's first run; until then there's nothing to keep in step
  }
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
