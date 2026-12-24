import type { EngineInterface } from 'claude-code'

import { readJson, tabsDir } from './files'
import { settings } from './settings'

// Where this Claude session sits: its terminal tab, its split, the tab's splits and the one with the keyboard.
// Fudge keeps to one per tab with it, hands itself to the split that should take it when the one showing it
// closes, and highlights the conversation you're in. Each terminal says it its own way:
//   tmux     its panes, asked directly; first, since inside tmux the splits are tmux's, whatever terminal draws it
//   WezTerm  `wezterm cli list`
//   iTerm2   the map the Fudge iTerm2 script writes while it runs
// Elsewhere it can't be asked (Terminal.app has no splits; Ghostty, Warp and VS Code have no way to ask), and Fudge
// falls back: every new session opens it, and none hands it on.

export type Split = { id: string; left: number; top: number; right: number; bottom: number }
export type Where = { tab: string; me: string; active: string | null; splits: Split[] }
// 'pending': the iTerm2 script runs but hasn't mapped this brand-new split yet; it will within a tick or two.
export type Found = Where | 'pending' | null

type $ = EngineInterface

let here: Found = null // as of the last poll: the handoff check reads it every second, and mustn't spawn tmux to

// Each adapter answers undefined when its terminal isn't the one this session runs in.
export async function locate($: $, scriptRunning: boolean): Promise<Found> {
  here = (await tmux($)) ?? (await wezterm($)) ?? (await iterm($, scriptRunning)) ?? null
  return here
}

export function located(): Where | null {
  return here === 'pending' ? null : here
}

async function tmux($: $): Promise<Found | undefined> {
  const pane = await $.env.get('TMUX_PANE')
  if (!pane) return undefined
  const format = '#{session_id}#{window_id} #{pane_id} #{pane_active} #{pane_left} #{pane_top} #{pane_right} #{pane_bottom}'
  const rows = ((await query($, ['tmux', 'list-panes', '-t', pane, '-F', format])) ?? '').split('\n').filter(Boolean).map(line => line.split(' '))
  const socket = ((await $.env.get('TMUX')) ?? '').split(',')[0] // two tmux servers can both have a window @1
  if (rows.length === 0 || !rows.some(row => row[1] === pane)) return null
  return {
    tab: `tmux${socket}${rows[0]![0]}`, me: pane, active: rows.find(row => row[2] === '1')?.[1] ?? null,
    splits: rows.map(([, id, , left, top, right, bottom]) => ({ id: id!, left: Number(left), top: Number(top), right: Number(right), bottom: Number(bottom) })),
  }
}

type WezPane = { tab_id: number; pane_id: number; is_active?: boolean; left_col?: number; top_row?: number; size?: { cols?: number; rows?: number } }

async function wezterm($: $): Promise<Found | undefined> {
  const pane = await $.env.get('WEZTERM_PANE')
  if (!pane) return undefined
  const panes = parsed<WezPane[]>(await query($, [(await $.env.get('WEZTERM_EXECUTABLE')) || 'wezterm', 'cli', 'list', '--format', 'json']))
  const mine = panes?.find(one => String(one.pane_id) === pane)
  if (!panes || !mine) return null
  const tab = panes.filter(one => one.tab_id === mine.tab_id)
  const edges = (one: WezPane) => ({ left: one.left_col ?? 0, top: one.top_row ?? 0, right: (one.left_col ?? 0) + (one.size?.cols ?? 0), bottom: (one.top_row ?? 0) + (one.size?.rows ?? 0) })
  const socket = (await $.env.get('WEZTERM_UNIX_SOCKET')) ?? '' // tab ids are counted per WezTerm server
  return { tab: `wezterm${socket}${mine.tab_id}`, me: pane, active: tab.some(one => one.is_active) ? String(tab.find(one => one.is_active)!.pane_id) : null,
    splits: tab.map(one => ({ id: String(one.pane_id), ...edges(one) })) }
}

type ItermLayout = { tabs?: Record<string, string>; places?: Record<string, Omit<Split, 'id'>>; active?: Record<string, string> }

// The script writes the map every tick and stops when it stops, so a map with no script running is a stale one.
async function iterm($: $, scriptRunning: boolean): Promise<Found | undefined> {
  const guid = ((await $.env.get('ITERM_SESSION_ID')) ?? '').split(':')[1]
  if (!guid) return undefined
  const layout = scriptRunning ? await readJson<ItermLayout>($, `${await tabsDir($)}/layout.json`) : null
  const tab = layout?.tabs?.[guid]
  if (typeof tab !== 'string') return scriptRunning ? 'pending' : null
  const ids = Object.keys(layout!.tabs!).filter(id => layout!.tabs![id] === tab)
  const unplaced = { left: 0, top: 0, right: 0, bottom: 0 } // a split iTerm2 hasn't laid out yet
  return { tab: `iterm${tab}`, me: guid, active: layout!.active?.[tab] ?? null, splits: ids.map(id => ({ id, ...(layout!.places?.[id] ?? unplaced) })) }
}

async function query($: $, argv: string[]): Promise<string | null> {
  try {
    const ran = await $.process.run(argv, { timeoutMs: settings().terminalQuerySeconds * 1000 })
    return ran.exitCode === 0 ? ran.stdout : null
  } catch {
    return null // the command isn't installed, or didn't answer in time
  }
}

function parsed<T>(text: string | null): T | null {
  try {
    return text === null ? null : (JSON.parse(text) as T)
  } catch {
    return null
  }
}
