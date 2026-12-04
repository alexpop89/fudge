import { atom, read, update } from 'claude-code'
import type { EngineInterface } from 'claude-code'

import type { History } from '../types'

import { runFudge } from './run'
import { settings } from './settings'

// Older conversations: every conversation that isn't open or pinned. Reading them all takes `fudge --history` a
// second or two, so the pane asks only while that section is open, and every session shares its cache file.

const CACHE = '.cache/claude-projects/pane-history.json'

// The engine lists the state each file touches, so each file declares the slots it uses (same key, same slot).
const history = atom({ plugin: 'fudge', key: 'history' } as const, null, { shape: 'history-1' })
const olderOpen = atom({ plugin: 'fudge', key: 'olderOpen' } as const, false)
const olderQuery = atom({ plugin: 'fudge', key: 'olderQuery' } as const, '')
const olderProblem = atom({ plugin: 'fudge', key: 'olderProblem' } as const, '')

type $ = EngineInterface

let reading = false // one read at a time; a refresh asked for meanwhile waits for the next poll

export async function toggleOlder($: $): Promise<void> {
  await update($, olderOpen, isOpen => !isOpen)
  await refreshOlder($)
}

export async function searchOlder($: $, query: string): Promise<void> {
  await update($, olderQuery, () => query)
}

// While the section is open: show the newest list at hand (this pane's or the shared cache), and read the
// transcripts again once it is older than the older_refresh_seconds option, or when `force` says it changed.
export async function refreshOlder($: $, force = false): Promise<void> {
  if (reading || !(await read($, olderOpen))) return
  reading = true
  try {
    const shown = newer(await read($, history), await cached($))
    if (shown !== null) await update($, history, () => shown)
    if (force || shown === null || (await $.clock.now()) / 1000 - shown.at >= settings().olderRefreshSeconds) await reread($)
  } finally {
    reading = false
  }
}

async function reread($: $): Promise<void> {
  const ran = await runFudge($, ['--history'], settings().olderTimeoutSeconds * 1000)
  const list = ran?.exitCode === 0 ? parsed(ran.stdout) : null
  const why = ran === null ? "Fudge isn't installed." : ran.stderr.trim().slice(0, 160) || 'it gave no list back'
  await update($, olderProblem, () => (list ? '' : `Fudge couldn't read older conversations: ${why}`))
  const at = (await $.clock.now()) / 1000
  if (list) await update($, history, () => ({ ...list, at }))
}

function parsed(stdout: string): Omit<History, 'at'> | null {
  try {
    const list = JSON.parse(stdout) as Omit<History, 'at'>
    return Array.isArray(list.conversations) ? list : null
  } catch {
    return null
  }
}

async function cached($: $): Promise<History | null> {
  try {
    return JSON.parse(String(await $.fs.read(`${(await $.env.get('HOME')) ?? ''}/${CACHE}`))) as History
  } catch {
    return null // no read yet, or one being replaced right now
  }
}

function newer(one: History | null, other: History | null): History | null {
  return one === null || (other !== null && other.at > one.at) ? other : one
}
