import { atom, read } from 'claude-code'
import type { EngineInterface } from 'claude-code'

import type { Session } from '../types'

import { markSeen, openRow, toggleProject, toggleSettings, unpark } from './actions'
import { age, clip, usageRows } from './format'
import { older } from './older'
import { options } from './options'
import { parkByHand } from './park'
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

// The status a row is listed under: a parked conversation you haven't looked at since it finished stays `done`.
export function listedAs(session: Session): string {
  return session.parked && (session.since ?? 0) > (session.seen ?? 0) ? 'done' : session.status
}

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
  const fit = (text: string, taken = 0) => clip(text, Math.max(8, columns - 18 - taken))
  const sessions = state.projects.flatMap(project => project.sessions.map(session => ({ session, label: project.label })))
  const withStatus = (status: string) =>
    sessions.filter(({ session }) => listedAs(session) === status).sort((a, b) => (a.session.since ?? 0) - (b.session.since ?? 0))

  const open = (session: Session) => openRow($, session)
  // The conversation in the split you're in: a bar at its left edge in Claude's colour, and its name in bold.
  const inFront = await read($, front)
  const bar = (session: Session) => <Text color="claude">{session.id === inFront ? '▌' : ' '}</Text>
  // A parked row says so in a word beside its age.
  const parkedWord = (session: Session) => (session.parked ? [<Text color="subtle">parked</Text>] : [])
  // It also carries a ✕ that takes it off the list. A row listed in two places needs a key in each.
  const removal = (session: Session, key = `unpark:${session.id}`) => (session.parked
    ? [<Button key={key} plain onPress={() => unpark($, session.conversation || session.id)}><Text color="subtle">✕</Text></Button>]
    : [])
  // Park is on a row in Finished and on an idle row under its project, unless the row already shows it can't work.
  // F-PARK-023: Fudge never closes a conversation Claude Code runs in the background, so such a row offers none
  const offersPark = (session: Session) => state.can_park && !session.parked && !session.background && session.agents.length === 0
  const parkButton = (session: Session) => <Button key={`park:${session.id}`} label="Park" onPress={() => parkByHand($, session.conversation || session.id)} />
  // A name is clipped shorter by what else its row carries: "parked" and its ✕, or Park as the terminal draws a button.
  const clipped = (session: Session, parks = false) => fit(session.name, session.parked ? ' parked ✕'.length : parks ? ' [ Park ]'.length : 0)
  const name = (session: Session, parks?: boolean) => (session.id === inFront ? <Text bold>{clipped(session, parks)}</Text> : clipped(session, parks))

  const attention = (title: string, status: string, extra: (session: Session) => JSX.Element[] = () => []) => {
    const list = withStatus(status)
    return list.length === 0 ? [] : [
      row(title, <Text bold color={TONE[status]}>{title}</Text>, <Text color="subtle">{String(list.length)}</Text>),
      ...list.map(({ session, label }) => row(`${title}:${session.id}`,
        press(`${title}:open:${session.id}`, () => open(session), bar(session), <Text color={TONE[status]}>● </Text>, name(session, status === 'done' && offersPark(session))),
        <Text color="subtle">{label} {session.since ? age(session.since, now) : ''}</Text>, ...parkedWord(session), ...extra(session))),
    ]
  }

  const sessionRows = (session: Session) => {
    const pin = <Text color="subtle">{session.pinned ? '⚲ ' : '  '}</Text>
    if (session.status === 'closed') {
      return [row(session.id, press(`resume:${session.id}`, () => open(session), bar(session), pin, <Text color="subtle">○ </Text>, <Text dimColor>{clipped(session)}</Text>),
        <Text color="subtle">{age(session.updated ?? now, now)}</Text>, ...parkedWord(session), ...removal(session), pinToggle(session.id, session.pinned))]
    }
    const tone = TONE[session.status] ?? 'subtle'
    const parks = session.status === 'idle' && offersPark(session) // a finished one has it in Finished
    return [
      row(session.id, press(`open:${session.id}`, () => open(session), bar(session), pin, <Text color={tone}>● </Text>, name(session, parks)),
        <Text color={tone}>{session.status}</Text>, ...(parks ? [parkButton(session)] : []), pinToggle(session.conversation, session.pinned)),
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
    ...attention('Finished', 'done', session => [
      <Button key={`seen:${session.id}`} label="Seen" onPress={() => markSeen($, session.conversation || session.id)} />,
      ...(offersPark(session) ? [parkButton(session)] : []),
      ...removal(session, `Finished:unpark:${session.id}`),
    ]),
    ...projects,
    ...(await older($, e, { now, fit, shown: new Set(sessions.map(({ session }) => session.conversation || session.id)) })),
    ...(issue ? [<Text key="issue" color="warning" wrap="truncate-end">{issue}</Text>] : []),
  ]
  const usage = state.usage ? [gap('gap:usage'), ...state.usage.limits.flatMap(limit => usageRows(Text, limit, columns, now))] : []
  return scrolled($, e, lines, usage)
}
