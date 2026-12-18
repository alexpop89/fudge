import { atom, read, update } from 'claude-code'
import type { EngineInterface } from 'claude-code'

import { fileSafe, readJson, tabsDir } from './files'
import { located } from './where'

// What a terminal tab's splits share, in files every Fudge on this Mac reads (where.ts says which tab):
// - the tab's Fudge record: the split where Fudge opened last keeps it, and the tab's other splits close theirs;
// - each split's record of the Claude session running in it and when it joined, which no terminal knows: where
//   Fudge should be, whether the tab's line-up changed since Fudge was placed, and whose conversation is in the
//   split you're in.
// Where the terminal can't say which tab, there are no records, and every Fudge stays.

type $ = EngineInterface
export type Claim = { session?: string; at?: number; closed?: boolean }
export type Member = { session?: string; at?: number }

// Marks this session as the one showing its tab's Fudge, and returns when, for `claimedSince`.
export async function claimTab($: $): Promise<number> {
  const at = await $.clock.now()
  const path = await claimPath($)
  if (path !== null) await $.fs.write(path, JSON.stringify({ session: await $.session.id(), at })).catch(() => undefined)
  return at
}

// Whether another split of this tab showed Fudge after `since`.
export async function claimedSince($: $, since: number): Promise<boolean> {
  const claim = await tabClaim($)
  return (claim?.at ?? 0) > since && claim?.session !== (await $.session.id())
}

// This session closed its Fudge, so its tab shows none now (unless another split has claimed it since). The record
// takes the time it closed: only a session joining after that opens it again.
export async function releaseTab($: $): Promise<void> {
  const path = await claimPath($)
  const claim = path === null ? null : await readJson<Claim>($, path)
  if (path === null || claim === null || claim.session !== (await $.session.id())) return
  await $.fs.write(path, JSON.stringify({ ...claim, at: await $.clock.now(), closed: true })).catch(() => undefined)
}

// The tab's record: null when no Fudge has shown there, undefined while the tab isn't known.
export async function tabClaim($: $): Promise<Claim | null | undefined> {
  const path = await claimPath($)
  return path === null ? undefined : readJson<Claim>($, path)
}

// Whether this run has recorded itself in its split. The host keeps it through a reload of this code but not past
// the process, so a resumed conversation, which keeps its session id, joins its split again as a new arrival.
const joined = atom({ plugin: 'fudge', key: 'joined' } as const, false)

// Records that this split runs this Claude session, and since when. A reload keeps the time: only a run that is
// new to the split (a new session, one moved there, this one after /clear or resumed) joins the tab. Checked on
// every check, so a record anything else overwrote is put right at once.
export async function joinTab($: $): Promise<void> {
  const where = located()
  const path = where === null ? '' : await splitPath($, where.tab, where.me)
  const own = await $.session.id()
  if (path === '' || ((await read($, joined)) && (await readJson<Member>($, path))?.session === own)) return
  await $.fs.write(path, JSON.stringify({ session: own, at: await $.clock.now() })).catch(() => undefined)
  await update($, joined, () => true)
}

// What a split of this tab says runs in it, or null for nothing (a shell, or a session without Fudge).
export async function memberOf($: $, split: string): Promise<Member | null> {
  const where = located()
  return where === null ? null : readJson<Member>($, await splitPath($, where.tab, split))
}

async function claimPath($: $): Promise<string | null> {
  const where = located()
  return where === null ? null : `${await tabsDir($)}/tab-${fileSafe(where.tab)}.json`
}

async function splitPath($: $, tab: string, split: string): Promise<string> {
  return `${await tabsDir($)}/splits/${fileSafe(`${tab}-${split}`)}.json`
}
