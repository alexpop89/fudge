import { atom, read } from 'claude-code'
import type { EngineInterface } from 'claude-code'

import type { Session, Snapshot } from '../types'

import { frontSession } from './front'
import { runFudge } from './run'
import { settings } from './settings'

// Parking: asks Fudge to end a conversation's Claude Code process, which frees its memory. Once the process has gone
// the conversation is still listed, shown as parked. Fudge does the checking, and says why when it won't.

type $ = EngineInterface

// `minimum`: the seconds the conversation must have been left alone; Fudge refuses a younger one.
function park($: $, conversation: string, minimum: number) {
  return runFudge($, ['--park', conversation, String(minimum)])
}

// By hand any age will do. No refresh follows: a list built now would still show the process.
export async function parkByHand($: $, conversation: string): Promise<void> {
  const ran = await park($, conversation, 0)
  $.ui.toast(ran?.exitCode === 0 ? 'Asked that conversation to close. It shows as parked once it has.' : ran?.stderr.trim() || "Fudge isn't installed.")
}

// Parking by itself: what has been in Finished, or idle since you last looked, for longer than its limit. Only the
// safety-net timer asks (register.tsx), and Fudge checks it all again under its lock.

const snapshot = atom({ plugin: 'fudge', key: 'snapshot' } as const, null, { shape: 'snapshot-2' })

type Due = { conversation: string; limit: number; key: string }

// One park at a time from this Fudge. `tried` were asked already, so a refusal neither blocks the other rows nor
// starts Python on every check; a later finish or look makes a new key.
let parking = false
const tried = new Set<string>()
let dueBefore = new Set<string>()

export async function autoPark($: $): Promise<void> {
  if (parking) return
  parking = true
  // a status panel never fails a Claude turn, and nobody pressed anything, so an error has nobody to tell
  await parkNext($).catch(() => undefined).finally(() => (parking = false))
}

async function parkNext($: $): Promise<void> {
  const next = await nextDue($)
  if (next) await ask($, next)
}

// The first row due at the last check too and not asked yet. Waiting a check matters after the Mac wakes: every look
// is hours old then, and one period lets the Fudges in this tab's other splits renew theirs.
async function nextDue($: $): Promise<Due | undefined> {
  const state = await current($)
  if (state === null) return undefined
  const due = await dueNow($, state)
  const next = due.find(one => dueBefore.has(one.key) && !tried.has(one.key))
  dueBefore = new Set(due.map(one => one.key))
  return next
}

// The list to park from, or null: a fudge that takes `--park` built it, and it is younger than both limits. Fudge
// dates a row by what it is now but holds it to the limit passed, so a finish since the list was built could pass as
// idle. Whatever changed since is younger than the list: from a young one, nothing changed can pass.
async function current($: $): Promise<Snapshot | null> {
  const state = await read($, snapshot)
  if (!state?.can_park) return null
  const age = (await $.clock.now()) / 1000 - state.at
  return age < Math.min(settings().parkAfterSeconds, settings().parkIdleAfterSeconds) ? state : null
}

// The rows due now, in list order. This Fudge's own is left out, as parking it would end the one that parks, and so
// is the conversation front.json names, even where this terminal never reported focus.
async function dueNow($: $, state: Snapshot): Promise<Due[]> {
  const spared = [await $.session.id(), await frontSession($)]
  const now = (await $.clock.now()) / 1000
  const rows = state.projects.flatMap(project => project.sessions)
  return rows.flatMap(row => dueRow(row, now) ?? []).filter(one => !spared.includes(one.conversation))
}

// Whether nothing on a row itself rules a park out. Fudge never closes a conversation Claude Code runs in the
// background, so such a row offers no Park and is never asked about; Fudge refuses it anyway, so this only saves a call.
export function mayPark(row: Session): boolean {
  return row.agents.length === 0 && !row.background
}

function dueRow(row: Session, now: number): Due | null {
  const [from, limit] = leftAlone(row)
  if (from == null || now - from < limit || !mayPark(row)) return null
  const conversation = row.conversation || row.id
  return { conversation, limit, key: `${conversation}:${row.since}:${row.seen}` }
}

// Since when the row has been left alone, and for how long its kind may be: Finished from its finish, an idle one from
// your last look. No other row has a time, so none is ever due.
function leftAlone(row: Session): [number | null | undefined, number] {
  if (row.status === 'done') return [row.since, settings().parkAfterSeconds]
  return [row.status === 'idle' ? row.seen : null, settings().parkIdleAfterSeconds]
}

// Only another park running (exit 2) is worth asking again: every other refusal stands until the row changes.
async function ask($: $, { conversation, limit, key }: Due): Promise<void> {
  tried.add(key)
  const ran = await park($, conversation, limit)
  if (ran?.exitCode === 2) tried.delete(key)
}
