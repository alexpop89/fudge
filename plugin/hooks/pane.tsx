import { atom, read } from 'claude-code'
import type { EngineInterface } from 'claude-code'

import type { Session } from '../types'

import { markSeen, openClosed, openSession, toggleProject, toggleSettings } from './actions'
import { age, clip, usageRows } from './format'
import { older } from './older'
import { options } from './options'
import { parts } from './parts'
import { hide } from './place'
import { scrolled } from './scroll'

// The full Fudge list: in the pane, or in the band above the prompt (see place.ts). Each line of it is one row, so
// scroll.tsx can scroll the list under the usage, which stays at the bottom.

// The engine lists the state each file touches, so each file declares the slots it uses (same key, same slot).
const snapshot = atom({ plugin: 'fudge', key: 'snapshot' } as const, null, { shape: 'snapshot-2' })
const problem = atom({ plugin: 'fudge', key: 'problem' } as const, '')
const collapsed = atom({ plugin: 'fudge', key: 'collapsed' } as const, [], { shape: 'collapsed-1' })
const settingsOpen = atom({ plugin: 'fudge', key: 'settingsOpen' } as const, false)
const front = atom({ plugin: 'fudge', key: 'front' } as const, null as string | null)

const TONE: Record<string, string> = { waiting: 'error', done: 'success', working: 'warning' }

type $ = EngineInterface

export async function pane($: $, e: any): Promise<JSX.Element> {
  if (await read($, settingsOpen)) return options($, e)
  const { Box, Text, Button, row, press, pinToggle, header, gap } = parts($, e)
  const top = header('Fudge', { key: 'close', onPress: () => hide($) }, <Button key="settings" label="⚙ Settings" onPress={() => toggleSettings($)} />)
  const state = await read($, snapshot)
  const issue = await read($, problem)
  if (state === null) return <Box flexDirection="column">{top}{gap('gap:top')}<Text dimColor>{issue || 'Looking for your Claude sessions…'}</Text></Box>
  const closedProjects = new Set(await read($, collapsed))
  const now = (await $.clock.now()) / 1000
  const columns = e.props.bodyColumns ?? e.viewport?.columns ?? 40
  const fit = (text: string) => clip(text, Math.max(8, columns - 18))
  const sessions = state.projects.flatMap(project => project.sessions.map(session => ({ session, label: project.label })))
  const withStatus = (status: string) =>
    sessions.filter(({ session }) => session.status === status).sort((a, b) => (a.session.since ?? 0) - (b.session.since ?? 0))

  const open = (session: Session) => openSession($, session.conversation || session.id, session.status)
  // The conversation in the split you're in: a bar at its left edge in Claude's colour, and its name in bold.
  const inFront = await read($, front)
  const bar = (session: Session) => <Text color="claude">{session.id === inFront ? '▌' : ' '}</Text>
  const name = (session: Session) => (session.id === inFront ? <Text bold>{fit(session.name)}</Text> : fit(session.name))

  const attention = (title: string, status: string, extra?: (session: Session) => JSX.Element) => {
    const list = withStatus(status)
    return list.length === 0 ? [] : [
      row(title, <Text bold color={TONE[status]}>{title}</Text>, <Text color="subtle">{String(list.length)}</Text>),
      ...list.map(({ session, label }) => row(`${title}:${session.id}`,
        press(`${title}:open:${session.id}`, () => open(session), bar(session), <Text color={TONE[status]}>● </Text>, name(session)),
        <Text color="subtle">{label} {session.since ? age(session.since, now) : ''}</Text>, ...(extra ? [extra(session)] : []))),
    ]
  }

  const sessionRows = (session: Session) => {
    const pin = <Text color="subtle">{session.pinned ? '⚲ ' : '  '}</Text>
    if (session.status === 'closed') {
      return [row(session.id, press(`resume:${session.id}`, () => openClosed($, session.id), bar(session), pin, <Text color="subtle">○ </Text>, <Text dimColor>{fit(session.name)}</Text>),
        <Text color="subtle">{age(session.updated ?? now, now)}</Text>, pinToggle(session.id, true))]
    }
    const tone = TONE[session.status] ?? 'subtle'
    return [
      row(session.id, press(`open:${session.id}`, () => open(session), bar(session), pin, <Text color={tone}>● </Text>, name(session)),
        <Text color={tone}>{session.status}</Text>, pinToggle(session.conversation, session.pinned)),
      ...session.agents.map((agent, index) => row(`${session.id}:agent:${index}`,
        <Text wrap="truncate-end" color="subtle">     ↳ {agent.description || agent.type}</Text>,
        <Text color="subtle">{agent.parked ? 'waiting ' : ''}{age(agent.started, now)}</Text>)),
    ]
  }

  const projects = state.projects.flatMap(project => {
    const isOpen = !closedProjects.has(project.key)
    const path = project.path === project.label ? '' : ` ${project.path}`
    return [gap(`gap:${project.key}`),
      row(project.key, press(`project:${project.key}`, () => toggleProject($, project.key),
        <Text color="subtle">{isOpen ? '▾ ' : '▸ '}</Text>, <Text bold>{project.label}</Text>, <Text color="subtle">{fit(path)}</Text>),
        <Text color="subtle">{String(project.sessions.length)}</Text>),
      ...(isOpen ? project.sessions.flatMap(sessionRows) : [])]
  })
  const lines = [top, gap('gap:top'),
    ...attention('Needs you', 'waiting'),
    ...attention('Finished', 'done', session => (
      <Button key={`seen:${session.id}`} label="Seen" onPress={() => markSeen($, session.conversation || session.id)} />
    )),
    ...projects,
    ...(await older($, e, { now, fit, shown: new Set(sessions.map(({ session }) => session.conversation || session.id)) })),
    ...(issue ? [<Text key="issue" color="warning" wrap="truncate-end">{issue}</Text>] : []),
  ]
  const usage = state.usage ? [gap('gap:usage'), ...state.usage.limits.flatMap(limit => usageRows(Text, limit, columns, now))] : []
  return scrolled($, e, lines, usage)
}
