import { atom, read } from 'claude-code'
import type { EngineInterface } from 'claude-code'

import type { Older } from '../types'

import { openClosed } from './actions'
import { age } from './format'
import { searchOlder, toggleOlder } from './history'
import { parts } from './parts'

// The Older conversations section at the foot of Fudge's list, one row per line: folded until clicked, then a
// search box and every conversation that isn't open or pinned, newest first. A click opens one in a new iTerm2 tab.

// The engine lists the state each file touches, so each file declares the slots it uses (same key, same slot).
const history = atom({ plugin: 'fudge', key: 'history' } as const, null, { shape: 'history-1' })
const olderOpen = atom({ plugin: 'fudge', key: 'olderOpen' } as const, false)
const olderQuery = atom({ plugin: 'fudge', key: 'olderQuery' } as const, '')
const olderProblem = atom({ plugin: 'fudge', key: 'olderProblem' } as const, '')

type View = { now: number; fit: (text: string) => string; shown: Set<string> } // `shown`: conversations listed above

export async function older($: EngineInterface, e: any, view: View): Promise<JSX.Element[]> {
  const { Text, Input, row, press, pinToggle, gap } = parts($, e)
  const [isOpen, list, query, issue] = [await read($, olderOpen), await read($, history), await read($, olderQuery), await read($, olderProblem)]
  const carried = list?.conversations ?? [] // the cache file is read unchecked
  const unlisted = carried.filter(one => !view.shown.has(one.id))
  const rows = unlisted.filter(one => matches(one, query))
  // The number leaves out those listed above, parked ones among them; a search doesn't change it.
  // shortcut: one past the rows `--history` carries stays counted, until fudge takes it off `total` itself
  const count = list ? String(list.total - (carried.length - unlisted.length)) : ''
  const line = (one: Older) => row(`older:${one.id}`,
    press(`older:open:${one.id}`, () => openClosed($, one.id), <Text color="subtle">  ○ </Text>, view.fit(one.title || one.prompt)),
    <Text color="subtle">{one.label} {age(one.updated, view.now)}</Text>, pinToggle(one.id, false))
  const head = row('older', press('older', () => toggleOlder($), <Text color="subtle">{isOpen ? '▾ ' : '▸ '}</Text>, <Text bold>Older conversations</Text>),
    <Text color="subtle">{count}</Text>)
  if (!isOpen) return [gap('gap:older'), head]
  const note = list === null ? (issue ? '' : 'Reading your conversations…') : rows.length === 0 ? (query ? 'Nothing matches.' : 'None yet.') : ''
  return [
    gap('gap:older'), head,
    <Input key="older:search" placeholder="Search older conversations" value={query} onInput={(text: string) => searchOlder($, text)} onSubmit={(text: string) => searchOlder($, text)} />,
    ...rows.map(line),
    ...(note ? [<Text key="older:note" dimColor>  {note}</Text>] : []),
    ...(issue ? [<Text key="older:issue" color="warning" wrap="truncate-end">{issue}</Text>] : []),
  ]
}

// The same match as Fudge's other panels: the text anywhere in the title, project, folder or first prompt.
function matches(one: Older, query: string): boolean {
  const needle = query.trim().toLowerCase()
  return !needle || [one.title, one.label, one.path, one.prompt].some(field => String(field ?? '').toLowerCase().includes(needle))
}
