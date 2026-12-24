import { atom, read, update } from 'claude-code'
import type { EngineInterface } from 'claude-code'

import type { Snapshot } from '../types'

import { focusedSession } from './front'
import { show } from './place'
import { settings } from './settings'
import type { Claim, Member } from './tabs'
import { memberOf, tabClaim } from './tabs'
import type { Found, Split } from './where'
import { located } from './where'

// Where Fudge goes without being asked, and which conversation is the one in front of you.
//
// Fudge lives in one split of a tab: the rightmost of those running Fudge, or the bottommost with Side on Bottom.
// It moves there whenever the tab's line-up changes: a Claude session joins the tab (a new tab is one joining an
// empty tab), or the split showing Fudge closes. Between changes /fudge puts it where you type it, and ✕ closes
// it until the next session joins. Where the terminal can't say which tab, each new session shows Fudge, once.

// The engine lists the state each file touches, so each file declares the slots it uses (same key, same slot).
// Whether this session has shown Fudge by itself where the terminal can't say which tab; once, reloads included.
const decided = atom({ plugin: 'fudge', key: 'decided' } as const, false)
const front = atom({ plugin: 'fudge', key: 'front' } as const, null as string | null)

type $ = EngineInterface
type Placed = { split: Split; member: Member | null }

export async function keepPlace($: $, state: Snapshot, found: Found): Promise<void> {
  if (found === 'pending') return // the iTerm2 script maps a brand-new split within a tick or two
  if (found === null) return openOnce($)
  const [claim, own, splits] = [await tabClaim($), await $.session.id(), await placed($)]
  if (shownHere(claim, own, splits.find(({ split }) => split.id === found.me)?.member)) return
  const live = splits.filter(({ member }) => member?.session === own || isRunning(state, member?.session))
  if (changedSince(state, claim, live) && pick(live)?.split.id === found.me) await show($, settings().side, false)
}

// This run shows the tab's Fudge: the claim is this session's, open, and made since it joined this split. One made
// before is an earlier run of the same conversation, since exited: a resume keeps the session id.
function shownHere(claim: Claim | null | undefined, own: string, mine: Member | null | undefined): boolean {
  return claim?.session === own && !claim.closed && (claim.at ?? 0) >= (mine?.at ?? 0)
}

async function openOnce($: $): Promise<void> {
  if (await read($, decided)) return
  await update($, decided, () => true)
  await show($, settings().side, false)
}

async function placed($: $): Promise<Placed[]> {
  const splits: Placed[] = []
  for (const split of located()?.splits ?? []) splits.push({ split, member: await memberOf($, split.id) })
  return splits
}

// Whether the tab's line-up changed since Fudge was placed or closed there: it never was, the split showing it
// closed, or a Claude session joined after. `live` are the tab's splits running Fudge, this one counted before
// the snapshot lists it.
function changedSince(state: Snapshot, claim: Claim | null | undefined, live: Placed[]): boolean {
  if (!claim) return true
  if (!claim.closed && hasEnded(state, claim)) return true
  return live.some(({ member }) => (member?.at ?? 0) > (claim.at ?? 0))
}

// Of the tab's splits running Fudge: the rightmost, the lowest of those on a tie, or for Bottom the bottommost,
// then the rightmost.
function pick(live: Placed[]): Placed | undefined {
  const [first, then] = settings().side === 'bottom' ? (['bottom', 'right'] as const) : (['right', 'bottom'] as const)
  return [...live].sort((a, b) => b.split[first] - a.split[first] || b.split[then] - a.split[then])[0]
}

// The conversation in the split you're in: the one whose split has focus, as the terminal reports it. A terminal
// that hasn't shown it reports focus leaves it to the tab's active split, or to this one where it can't say either.
export async function noticeFront($: $): Promise<void> {
  const told = await focusedSession($)
  const session = told !== undefined ? told : await activeSplitSession($)
  if ((await read($, front)) !== session) await update($, front, () => session)
}

async function activeSplitSession($: $): Promise<string | null> {
  const where = located()
  if (where === null) return $.session.id()
  return where.active === null ? null : ((await memberOf($, where.active))?.session ?? null)
}

// The session that showed the tab's Fudge has ended. A record newer than the snapshot can't be judged by it yet.
function hasEnded(state: Snapshot, claim: Claim): boolean {
  return (claim.at ?? 0) / 1000 < state.at && !isRunning(state, claim.session)
}

function isRunning(state: Snapshot, id: string | null | undefined): boolean {
  return state.projects.some(project => project.sessions.some(session => session.id === id && session.status !== 'closed'))
}
