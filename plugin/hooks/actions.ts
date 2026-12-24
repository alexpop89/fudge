import { atom, update } from 'claude-code'
import type { EngineInterface } from 'claude-code'

import type { Session } from '../types'

import { refreshOlder } from './history'
import { show } from './place'
import { copyResume, runFudge } from './run'
import type { Side } from './settings'
import { refresh } from './state'

// What a click in the pane or the band does.

// The engine lists the state each file touches, so each file declares the slots it uses (same key, same slot).
const collapsed = atom({ plugin: 'fudge', key: 'collapsed' } as const, [], { shape: 'collapsed-1' })
const settingsOpen = atom({ plugin: 'fudge', key: 'settingsOpen' } as const, false)

type $ = EngineInterface

export async function openSession($: $, conversation: string, status: string): Promise<void> {
  try {
    const ran = await runFudge($, ['--focus', conversation]) // the switch goes first; marking seen and the refresh can wait
    if (ran?.exitCode === 2) await copyResume($, conversation) // it runs in the background, with no iTerm2 tab to show it
    else if (ran?.exitCode !== 0) $.ui.toast(ran?.stderr.trim() || "Fudge isn't installed.")
  } finally {
    if (status === 'done') await markSeen($, conversation) // seen everywhere, even where switching tabs isn't possible or times out
  }
}

// True when the conversation opened, or its resume command was copied.
export async function openClosed($: $, id: string): Promise<boolean> {
  const ran = await runFudge($, ['--open', id])
  if (ran?.exitCode === 2) return copyResume($, id) // no iTerm2 panel running to open it in
  $.ui.toast(ran?.exitCode === 0 ? 'Opened in a new iTerm2 tab.' : ran?.stderr.trim() || "Fudge isn't installed.")
  return ran?.exitCode === 0
}

// Opens a listed row. A parked one is marked seen only if that worked: a failed open leaves it in Finished.
export async function openRow($: $, session: Session): Promise<void> {
  const conversation = session.conversation || session.id
  if (session.status !== 'closed') return openSession($, conversation, session.status)
  if ((await openClosed($, conversation)) && session.parked) await markSeen($, conversation)
}

export async function markSeen($: $, conversation: string): Promise<void> {
  await runFudge($, ['--seen', conversation])
  await refresh($, true) // every panel reads the same seen file; show it here now
}

// Has Fudge change what it lists, then lists it again. A refusal says why.
async function relist($: $, args: string[]): Promise<void> {
  const ran = await runFudge($, args)
  if (ran?.exitCode !== 0) return void $.ui.toast(ran?.stderr.trim() || "Fudge isn't installed.")
  await refresh($, true)
  await refreshOlder($, true) // a closed conversation, unpinned or no longer parked, goes back to Older conversations
}

export async function togglePin($: $, conversation: string, pinned: boolean): Promise<void> {
  await relist($, ['--pin', conversation, pinned ? 'on' : 'off'])
}

// Takes a parked conversation off the list. Nothing is lost, so nothing asks first.
export async function unpark($: $, conversation: string): Promise<void> {
  await relist($, ['--unpark', conversation])
}

export async function toggleProject($: $, key: string): Promise<void> {
  await update($, collapsed, keys => (keys.includes(key) ? keys.filter(one => one !== key) : [...keys, key]))
}

export async function toggleSettings($: $): Promise<void> {
  await update($, settingsOpen, isOpen => !isOpen)
}

export async function showSettings($: $): Promise<void> {
  await update($, settingsOpen, () => true)
}

// Saves where Fudge shows, and moves it there now, its settings still open.
export async function chooseSide($: $, key: string, side: Side): Promise<void> {
  const saved = await $.config.set({ key, value: side })
  if ('deny' in saved && saved.deny) return void $.ui.toast(`Not saved: ${saved.deny}`)
  await show($, side)
}

// Saves one option as /config would. Claude Code holds it to plugin.json (a number, at least its min) and
// reloads the plugin with it; a value it refuses comes back with the reason.
export async function saveSetting($: $, key: string, text: string): Promise<void> {
  const value = Number(text.trim())
  if (text.trim() === '' || !Number.isFinite(value)) return void $.ui.toast('Type a number of seconds.')
  const saved = await $.config.set({ key, value })
  $.ui.toast('deny' in saved && saved.deny ? `Not saved: ${saved.deny}` : 'Saved.')
}
