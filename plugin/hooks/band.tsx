import { atom, read } from 'claude-code'
import type { EngineInterface } from 'claude-code'

import { openSession } from './actions'
import { age, clip } from './format'
import { pane } from './pane'
import { showsInBand } from './place'

// One line above the prompt in every Claude session, only while something needs you or finished elsewhere,
// so a split layout gets the news without a full list in every split. With Side set to Bottom, /fudge fills it
// with the full list instead. Every session's band also carries focus.tsx, which draws nothing and reports when
// its split gains or loses focus (front.ts).

// The engine lists the state each file touches, so each file declares the slots it uses (same key, same slot).
const snapshot = atom({ plugin: 'fudge', key: 'snapshot' } as const, null, { shape: 'snapshot-2' })

const SHOWN = 3
const TONE: Record<string, string> = { waiting: 'error', done: 'success' }
const VERB: Record<string, string> = { waiting: 'needs you', done: 'finished' }

type $ = EngineInterface

export async function band($: $, e: any, next: (e: any) => Promise<any>): Promise<any> {
  if (e.props.hasSurvey) return next(e) // a survey has the band
  const { Box, Button, Client, Text } = $.ui.resolve(e)
  const withFocus = (tree: unknown) => <Box flexDirection="column"><Client key="focus" module="./focus.tsx" />{tree}</Box>
  if (await showsInBand($)) return withFocus(await pane($, e))
  const state = await read($, snapshot)
  const own = await $.session.id() // the session you're typing in needs no news about itself
  const rows = state === null ? [] : ['waiting', 'done'].flatMap(status => state.projects
    .flatMap(project => project.sessions.map(session => ({ session, label: project.label })))
    .filter(({ session }) => session.status === status && session.id !== own)
    .sort((a, b) => (a.session.since ?? 0) - (b.session.since ?? 0)))
  if (rows.length === 0) return withFocus(await next(e)) // nothing to say: the band stays as Claude Code has it
  const now = (await $.clock.now()) / 1000
  const room = Math.max(10, (e.props.bodyColumns ?? 60) - 30)
  return withFocus(
    <Box flexDirection="column">
      {rows.slice(0, SHOWN).map(({ session, label }) => (
        <Button key={`band:${session.id}`} plain onPress={() => openSession($, session.conversation || session.id, session.status)}>
          <Text color={TONE[session.status]}>● </Text>{clip(session.name, room)}
          <Text color="subtle"> {VERB[session.status]} · {label} · {age(session.since ?? now, now)}</Text>
        </Button>
      ))}
      {rows.length > SHOWN ? <Text color="subtle">+{rows.length - SHOWN} more · /fudge for the list</Text> : null}
    </Box>
  )
}
