import { expect, mock, test } from 'claude-code/testing'

import { autoPark } from '../hooks/park'
import { nextOffset } from '../hooks/scroll'

const NOW_MS = 1_800_000_000_000
const HOME = '/Users/me'
const TABS = `${HOME}/.cache/claude-projects/tabs`
const FUDGE = { command: 'fudge', args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: true, columns: 200 } } as any
const VIEW = { isFocused: false, scroll: { offset: 0, bodyRows: 30 }, view: {} }
const PANE = { plugin: 'fudge', component: 'Pane', requestId: 'fudge', surface: 'terminal', props: { ...VIEW, title: 'Fudge', bodyColumns: 48, placement: 'dock' } } as const
const BAND = { plugin: 'fudge', component: 'AbovePrompt', surface: 'terminal', props: { hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 6, bodyColumns: 80, scroll: { offset: 0, bodyRows: 6 }, view: {} } } as const

function session(id: string, name: string, status: string, agents: object[] = []) {
  return { id, name, status, since: NOW_MS / 1000 - 120, pinned: false, conversation: id, agents }
}

function cache(statusOfB: string, itermPanel = true, agentsOfB: object[] = []) {
  const closed = { id: 'c', name: 'old checkout bug', status: 'closed', since: null, pinned: true, conversation: 'c', updated: NOW_MS / 1000 - 3600, agents: [] }
  return JSON.stringify({
    at: NOW_MS / 1000,
    iterm_panel: itermPanel,
    projects: [{ key: '/w', label: 'webapp', path: '~/code/webapp', sessions: [session('a', 'fix login redirect', 'waiting'), session('b', 'add rate limiting', statusOfB, agentsOfB), closed] }],
    usage: { as_of: NOW_MS / 1000 - 60, limits: [{ label: 'Week', percent: 21, resets_at: NOW_MS / 1000 + 86400, runs_out_at: null }] },
  })
}

// A conversation Fudge parked, as `fudge --json` lists it: closed, finished `ago` seconds back, last looked at
// `lookedAgo` back.
function parked(id: string, name: string, ago: number, lookedAgo: number) {
  const since = NOW_MS / 1000 - ago
  return { ...session(id, name, 'closed'), parked: true, since, seen: NOW_MS / 1000 - lookedAgo, updated: since }
}

// What a Fudge that can park lists, with these sessions under one project.
function parkable(sessions: object[]) {
  return JSON.stringify({ at: NOW_MS / 1000, iterm_panel: true, can_park: true, projects: [{ key: '/w', label: 'webapp', path: '~/code/webapp', sessions }], usage: null })
}

// `p` finished after your last look, so it is still in Finished; you have looked at `q` since it finished.
const PARKED = parkable([parked('p', 'draft release notes', 7200, 9000), parked('q', 'tidy error logs', 7200, 600)])

const setting = (field: string, label: string, value: number) =>
  ({ key: `fudge.${field}`, label, description: `What ${label} does`, kind: 'number', value, provider: { plugin: 'fudge', tier: 'user' }, isLocked: false })
const CONFIG_ROWS = [
  { key: 'theme', label: 'Theme', kind: 'choice', value: 'dark', options: ['dark', 'light'], provider: { plugin: 'engine', tier: 'core' }, isLocked: false },
  { ...setting('side', 'Show Fudge on', 0), kind: 'choice', value: 'right', options: ['right', 'bottom'] },
  setting('park_after_seconds', 'Park finished conversations after (seconds)', 21600),
  setting('park_idle_after_seconds', 'Park idle conversations after (seconds)', 3600),
  setting('older_refresh_seconds', 'Older conversations refresh (seconds)', 60),
  setting('older_timeout_seconds', 'Older conversations read limit (seconds)', 30),
  setting('poll_seconds', 'Safety-net check (seconds)', 10),
]

type Ran = { exitCode: number; stdout: string; stderr: string }
type Record_ = { runs?: string[]; opens?: number[]; closes?: string[]; sets?: unknown[]; toasts?: string[]; own?: string; iterm?: string; files?: Record<string, string>; history?: Ran; focus?: Ran | Error; open?: Ran; resume?: Ran; copy?: Ran | Error; park?: Ran | (() => Promise<Ran>); unpark?: Ran; missing?: boolean; closeByHand?: () => void; env?: Record<string, string>; tmux?: string; wezterm?: string; json?: string }

// The engine beneath the plugin: a clock that moves when the test says, and files kept in memory.
function engine(on: any, read: string, record: Record_ = {}) {
  const files: Record<string, string> = (record.files = { ...record.files, [`${HOME}/.cache/claude-projects/pane-state.json`]: read })
  on('command.register', () => ({ value: { command: 'fudge' } }))
  on('classic.FileChanged', () => ({})) // no settings hook beneath
  on('classic.SessionStart', () => ({}))
  const open = new Set<string>() // the panes a person would see
  on('ui.open', (_: unknown, e: { id: string }) => {
    record.opens?.push(1)
    open.add(e.id)
    return { value: { isPlaced: true } }
  })
  on('ui.close', (_: unknown, e: { id: string }) => {
    record.closes?.push(e.id)
    open.delete(e.id)
    return { value: undefined }
  })
  on('ui.panes', () => ({ value: [...open].map(id => ({ id, title: 'Fudge', isShown: true, isFocused: false, isPlaced: true })) }))
  record.closeByHand = () => open.clear() // Claude Code's own × on the pane's frame
  on('session.start', (_: unknown, e: { cwd: string }) => ({ cwd: e.cwd }))
  on('env.get', (_: unknown, e: { name: string }) => ({ value: ({ HOME, ITERM_SESSION_ID: record.iterm, ...record.env } as Record<string, string | undefined>)[e.name] }))
  on('session.id', () => ({ value: record.own ?? 'own-session' }))
  on('fs.read', (_: unknown, e: { path: string }) => {
    if (e.path in files) return { value: files[e.path] }
    throw new Error(`no such file: ${e.path}`)
  })
  on('fs.write', (_: unknown, e: { path: string; text: string }) => {
    files[e.path] = e.text
    return { value: undefined }
  })
  on('fs.exists', () => ({ value: !record.missing }))
  on('config.list', () => ({ value: CONFIG_ROWS }))
  on('config.set', (_: unknown, e: { key: string; value: number }) => {
    record.sets?.push({ key: e.key, value: e.value })
    return e.value < 5 ? { deny: 'must be at least 5' } : { value: e.value }
  })
  on('ui.toast', (_: unknown, e: { text: string }) => {
    record.toasts?.push(e.text)
    return { value: undefined }
  })
  on('process.run', (_: unknown, e: unknown) => {
    record.runs?.push(JSON.stringify(e))
    const asked = JSON.stringify(e)
    const terminal = asked.includes('"list-panes"') ? record.tmux : asked.includes('"cli","list"') ? record.wezterm : undefined
    if (terminal !== undefined) return { value: { exitCode: 0, stdout: terminal, stderr: '' } }
    if (asked.includes('"--json"') && record.json) return { value: { exitCode: 0, stdout: record.json, stderr: '' } }
    // What the test says a command answers. An Error rejects the run, as a timeout or a failed start does; a
    // function answers when it chooses.
    const answers = { '"--focus"': record.focus, '"--open"': record.open, '"--resume"': record.resume, '/pbcopy"': record.copy, '"--park"': record.park, '"--unpark"': record.unpark }
    const answer = Object.entries(answers).find(([flag]) => asked.includes(flag))?.[1]
    if (answer instanceof Error) throw answer
    if (typeof answer === 'function') return answer().then(value => ({ value }))
    if (answer) return { value: answer }
    return { value: asked.includes('"--history"') && record.history ? record.history : { exitCode: 0, stdout: '', stderr: '' } }
  })
  return mock.clock(on, { now: NOW_MS })
}

async function start($: any) {
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
}

const STATUS = `${HOME}/.cache/claude-projects/status`

// What Claude Code does when a file Fudge watches changes: the status hook's, the iTerm2 script's, another split's.
async function fileChanged($: any, path: string) {
  await $.classic.FileChanged({ file_path: path, event: 'change' })
}

test('the pane shows what needs you, every session and the week usage', async ($, on) => {
  engine(on, cache('working'))
  await start($)
  const ui = await $.ui.mount(PANE)

  expect((await ui.find({ type: 'Text', text: /^Needs you/ }))?.text).toBe('Needs you')
  expect((await ui.find({ type: 'Button', key: 'open:b' }))?.text).toContain('add rate limiting')
  expect((await ui.find({ type: 'Text', text: /Week/ }))?.text).toContain('21%')
  await ui.unmount()
})

test('a session\'s background shells and the builds it launched show under it like its subagents', async ($, on) => {
  const row = (id: string, type: string, description: string, age: number) => ({ id, type, description, started: NOW_MS / 1000 - age, parked: false })
  engine(on, cache('working', true, [row('b1', 'shell', 'npm test', 90), row('9b0d2c51', 'build', 'background-work-rows', 30)]))
  await start($)
  const ui = await $.ui.mount(PANE)

  expect((await ui.find({ type: 'Text', text: /↳ npm test/ }))?.text).toContain('↳ npm test')
  expect((await ui.find({ type: 'Text', text: /↳ background-work-rows/ }))?.text).toContain('↳ background-work-rows')
  await ui.unmount()
})

test('Finished comes from the shared snapshot, and Seen marks the conversation seen for every panel', async ($, on) => {
  const runs: string[] = []
  engine(on, cache('done'), { runs })
  await start($)
  const ui = await $.ui.mount(PANE)

  expect((await ui.find({ type: 'Text', text: /^Finished/ }))?.text).toBe('Finished')
  await ui.press({ key: 'seen:b' })
  expect(runs.some(run => run.includes('"--seen","b"'))).toBe(true)
  await ui.unmount()
})

test('clicking a session asks Fudge to switch to its tab; clicking a closed one opens it', async ($, on) => {
  const runs: string[] = []
  engine(on, cache('working'), { runs })
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'open:b' })
  await ui.press({ key: 'resume:c' })
  expect(runs.some(run => run.includes('"--focus","b"'))).toBe(true)
  expect(runs.some(run => run.includes('"--open","c"'))).toBe(true)
  await ui.unmount()
})

test('clicking a finished session asks for its tab first, and marks it seen even when the switch fails', async ($, on) => {
  const runs: string[] = [], toasts: string[] = []
  engine(on, cache('done'), { runs, toasts, focus: { exitCode: 1, stdout: '', stderr: 'no tab for b' } })
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'open:b' })
  const at = (flag: string) => runs.findIndex(run => run.includes(`"${flag}","b"`))
  expect(at('--focus')).toBeGreaterThanOrEqual(0)
  expect(at('--seen')).toBeGreaterThan(at('--focus'))
  expect(toasts).toEqual(['no tab for b'])
  await ui.unmount()
})

test('clicking a finished session marks it seen even when the switch times out', async ($, on) => {
  const runs: string[] = []
  engine(on, cache('done'), { runs, focus: new Error('timed out') })
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'open:b' }).catch(() => {}) // the engine reports the rejected switch; the mark below is what the click owes
  expect(runs.some(run => run.includes('"--seen","b"'))).toBe(true)
  await ui.unmount()
})

test('a parked conversation stays in Finished until you look at it, and reads parked wherever it is listed', async ($, on) => {
  engine(on, PARKED)
  await start($)
  const ui = await $.ui.mount(PANE)
  const line = async (key: string) => (await ui.find({ type: 'Box', key }))?.text

  expect(await line('Finished:p')).toContain('parked')
  expect(await ui.find({ type: 'Button', key: 'seen:p' })).toBeTruthy()
  expect(await line('Finished:q')).toBeUndefined()
  expect(await line('p')).toContain('parked')
  expect(await line('q')).toContain('parked')
  await ui.unmount()
})

// The runs that open a conversation or mark it seen, in order.
const acted = (runs: string[]) => runs.flatMap(run => run.match(/"--(open|resume|focus|seen)","\w+"/g) ?? [])
const answered = (exitCode: number, stdout = '', stderr = ''): Ran => ({ exitCode, stdout, stderr })
const RESUME = 'cd ~/code/webapp && claude --resume p'

test('clicking a parked conversation, in Finished or under its project, opens it and then marks it seen', async ($, on) => {
  const runs: string[] = []
  engine(on, PARKED, { runs })
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'Finished:open:p' })
  await ui.press({ key: 'resume:p' })
  expect(acted(runs)).toEqual(['"--open","p"', '"--seen","p"', '"--open","p"', '"--seen","p"'])
  await ui.unmount()
})

test('with no iTerm2 script to open it in, a parked conversation is marked seen once its resume command is copied', async ($, on) => {
  const runs: string[] = [], toasts: string[] = []
  engine(on, PARKED, { runs, toasts, open: answered(2), resume: answered(0, `${RESUME}\n`) })
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'resume:p' })
  expect(acted(runs)).toEqual(['"--open","p"', '"--resume","p"', '"--seen","p"'])
  expect(runs.some(run => run.includes('pbcopy') && run.includes(RESUME))).toBe(true)
  expect(toasts).toEqual([`Copied, paste it into a terminal: ${RESUME}`])
  await ui.unmount()
})

const TYPE_IT = `Run this in a terminal: ${RESUME}`
for (const [why, answers, told] of [
  ['it can\'t be opened', { open: answered(1, '', 'Its folder is gone.') }, 'Its folder is gone.'],
  ['there is no resume command', { open: answered(2), resume: answered(1, '', 'It is already open.') }, 'It is already open.'],
  ['copying the command fails', { open: answered(2), resume: answered(0, RESUME), copy: answered(1) }, TYPE_IT],
  ['there is nothing to copy it with', { open: answered(2), resume: answered(0, RESUME), copy: new Error('no pbcopy') }, TYPE_IT],
] as const) {
  test(`a parked conversation is not marked seen when ${why}`, async ($, on) => {
    const runs: string[] = [], toasts: string[] = []
    engine(on, PARKED, { runs, toasts, ...answers })
    await start($)
    const ui = await $.ui.mount(PANE)

    await ui.press({ key: 'Finished:open:p' })
    expect(acted(runs)).not.toContain('"--seen","p"')
    expect(toasts).toEqual([told])
    await ui.unmount()
  })
}

test('the pin on a parked row is that conversation\'s own, so pressing an unpinned one pins it', async ($, on) => {
  const runs: string[] = []
  engine(on, PARKED, { runs })
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'pin:p' })
  expect(runs.some(run => run.includes('"--pin","p","on"'))).toBe(true)
  await ui.unmount()
})

test('the line above the prompt keeps a parked conversation that is still in Finished, and opens it from there', async ($, on) => {
  const runs: string[] = []
  engine(on, PARKED, { runs })
  await start($)
  const ui = await $.ui.mount(BAND)

  expect((await ui.find({ type: 'Button', key: 'band:p' }))?.text).toContain('finished')
  expect(await ui.find({ type: 'Button', key: 'band:q' })).toBeUndefined()
  await ui.press({ key: 'band:p' })
  expect(acted(runs)).toEqual(['"--open","p"', '"--seen","p"'])
  await ui.unmount()
})

test('clicking a background conversation that no iTerm2 tab can show copies the command that opens it', async ($, on) => {
  const runs: string[] = []
  engine(on, cache('working'), { runs, focus: { exitCode: 2, stdout: '', stderr: '' } }) // what --focus answers then
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'open:b' })
  expect(runs.some(run => run.includes('"--resume","b"'))).toBe(true)
  expect(runs.some(run => run.includes('pbcopy'))).toBe(true)
  await ui.unmount()
})

test('clicking a project folds its sessions away and back', async ($, on) => {
  engine(on, cache('working'))
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'project:/w' })
  expect(await ui.find({ type: 'Button', key: 'open:b' })).toBeUndefined()
  await ui.press({ key: 'project:/w' })
  expect(await ui.find({ type: 'Button', key: 'open:b' })).toBeTruthy()
  await ui.unmount()
})

test('the pin at the end of a row pins an unpinned conversation and unpins a pinned one', async ($, on) => {
  const runs: string[] = []
  engine(on, cache('working'), { runs })
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'pin:b' })
  await ui.press({ key: 'pin:c' })
  expect(runs.some(run => run.includes('"--pin","b","on"'))).toBe(true)
  expect(runs.some(run => run.includes('"--pin","c","off"'))).toBe(true)
  await ui.unmount()
})

// One of each kind of row a Fudge that can park lists. The idle one's row and conversation ids differ, which shows
// which of the two Park sends, and the first two names are long enough to be clipped.
const LONG = 'migrate the billing tables to the new schema'
const WORK = [{ id: 'b1', type: 'shell', description: 'npm test', started: NOW_MS / 1000 - 90, parked: false }]
const ROWS = [
  session('d', LONG, 'done'),
  { ...session('i', LONG, 'idle'), conversation: 'talk-i' },
  session('bd', 'finished, tests running', 'done', WORK),
  session('bi', 'idle, tests running', 'idle', WORK),
  session('w', 'working one', 'working'),
  session('n', 'waiting one', 'waiting'),
  { ...session('gd', 'finished in the background', 'done'), background: true },
  { ...session('gi', 'idle in the background', 'idle'), background: true },
  parked('p', 'draft release notes', 7200, 9000),
  parked('q', 'tidy error logs', 7200, 600),
]

test('a finished row and an idle one offer Park, which asks Fudge to end that conversation now and says so', async ($, on) => {
  const runs: string[] = [], toasts: string[] = []
  engine(on, parkable(ROWS), { runs, toasts })
  await start($)
  const ui = await $.ui.mount(PANE)
  const before = runs.length

  await ui.press({ key: 'park:d' })
  await ui.press({ key: 'park:i' })
  expect(runs.slice(before).flatMap(run => run.match(/"--park","[\w-]+","\d+"/g) ?? [])).toEqual(['"--park","d","0"', '"--park","talk-i","0"'])
  expect(runs.length - before).toBe(2) // no refresh: the process stays listed until it has gone
  const asked = 'Asked that conversation to close. It shows as parked once it has.'
  expect(toasts).toEqual([asked, asked])
  await ui.unmount()
})

test('a Park that is refused shows the reason Fudge gives', async ($, on) => {
  const toasts: string[] = []
  const refusals = [answered(1, '', 'That conversation has something scheduled.\n'), answered(2, '', 'Another park is running.\n')]
  engine(on, parkable(ROWS), { toasts, park: async () => refusals.shift()! })
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'park:d' })
  await ui.press({ key: 'park:i' })
  expect(toasts).toEqual(['That conversation has something scheduled.', 'Another park is running.'])
  await ui.unmount()
})

test('Park says so when the fudge command is not installed', async ($, on) => {
  const toasts: string[] = []
  engine(on, parkable(ROWS), { toasts, missing: true })
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'park:d' })
  expect(toasts).toEqual(['Fudge isn\'t installed.'])
  await ui.unmount()
})

for (const [which, list, offered] of [
  ['a finished row and an idle one alone', parkable(ROWS), ['park:d', 'park:i']],
  ['no row of a list an older fudge built', JSON.stringify({ ...JSON.parse(parkable(ROWS)), can_park: undefined }), []],
] as const) {
  test(`Park is on ${which}`, async ($, on) => {
    engine(on, list)
    await start($)
    const ui = await $.ui.mount(PANE)

    expect((await ui.findAll({ type: 'Button', text: /^Park$/ })).map(button => button.key)).toEqual(offered)
    await ui.unmount()
  })
}

test('a name is clipped shorter on a row that carries Park or reads parked, so that row stays one line', async ($, on) => {
  engine(on, parkable([...ROWS, parked('lp', LONG, 7200, 600)]))
  await start($)
  const ui = await $.ui.mount(PANE)
  const shown = async (key: string) => (await ui.find({ type: 'Button', key }))?.text

  expect(await shown('Finished:open:d')).toContain('migrate the billing …')
  expect(await shown('open:i')).toContain('migrate the billing …')
  expect(await shown('open:d')).toContain('migrate the billing tables to…')
  expect(await shown('resume:lp')).toContain('migrate the billing …') // for "parked" and its ✕
  await ui.unmount()
})

test('a row whose turn ended with a shell running reads background, paler than working, lists the shell and offers no Park', async ($, on) => {
  // the second lists no shell, so only its status keeps Park off it
  engine(on, parkable([session('bg', 'tests running', 'background', WORK), session('bare', 'no shell listed', 'background')]))
  await start($)
  const ui = await $.ui.mount(PANE)

  expect((await ui.find({ type: 'Text', text: /^background$/ }))?.props.color).toBe('subtle')
  expect(await ui.find({ type: 'Text', text: /↳ npm test/ })).toBeTruthy()
  expect(await ui.findAll({ type: 'Button', text: /^Park$/ })).toEqual([])
  await ui.unmount()
})

test('a ✕ is on every parked row, in Finished and under its project, and on no other row', async ($, on) => {
  engine(on, parkable(ROWS))
  await start($)
  const ui = await $.ui.mount(PANE)

  const crosses = await ui.findAll({ type: 'Button', text: /^✕$/ }) // the first is the header's, which closes Fudge
  expect(crosses.map(button => button.key)).toEqual(['close', 'Finished:unpark:p', 'unpark:p', 'unpark:q'])
  await ui.unmount()
})

test('each ✕ asks Fudge to take that conversation off the list, then lists both again', async ($, on) => {
  const runs: string[] = [], toasts: string[] = []
  engine(on, PARKED, { runs, toasts, json: PARKED })
  await start($)
  const ui = await $.ui.mount(PANE)
  await ui.press({ key: 'older' }) // open, so that it is read again
  const before = runs.length

  for (const key of ['Finished:unpark:p', 'unpark:p', 'unpark:q']) await ui.press({ key })
  const listedAgain = ['"--json"', '"--history"']
  expect(runs.slice(before).flatMap(run => run.match(/"--(unpark","\w+|json|history)"/g) ?? []))
    .toEqual(['"--unpark","p"', ...listedAgain, '"--unpark","p"', ...listedAgain, '"--unpark","q"', ...listedAgain])
  expect(toasts).toEqual([])
  await ui.unmount()
})

test('a ✕ that is refused shows the reason Fudge gives', async ($, on) => {
  const toasts: string[] = []
  engine(on, PARKED, { toasts, unpark: answered(1, '', 'usage: fudge --unpark <conversation id>\n') })
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'unpark:q' })
  expect(toasts).toEqual(['usage: fudge --unpark <conversation id>'])
  await ui.unmount()
})

test('the line above the prompt tells what needs you elsewhere, and clicking it goes there', async ($, on) => {
  const runs: string[] = []
  engine(on, cache('done'), { runs })
  await start($)
  const ui = await $.ui.mount(BAND)

  expect((await ui.find({ type: 'Button', key: 'band:a' }))?.text).toContain('needs you')
  expect((await ui.find({ type: 'Button', key: 'band:b' }))?.text).toContain('finished')
  await ui.press({ key: 'band:a' })
  expect(runs.some(run => run.includes('"--focus","a"'))).toBe(true)
  await ui.unmount()
})

test('the line leaves out the session it sits in, and draws nothing when nothing is pending', async ($, on) => {
  engine(on, cache('working'), { own: 'a' })
  await start($)
  const ui = await $.ui.mount(BAND)

  expect(await ui.find({ type: 'Button', key: 'band:a' })).toBeUndefined()
  await ui.unmount()
})

// A split of iTerm2 tab 37, as the iTerm2 script maps it; `claim` is what the tab's Fudge record says.
function inTab37(claim?: object, mapped = true): Record_ {
  const files: Record<string, string> = { [`${TABS}/layout.json`]: JSON.stringify({ tabs: mapped ? { 'GUID-A': '37' } : {} }) }
  if (claim) files[`${TABS}/tab-iterm37.json`] = JSON.stringify(claim)
  return { opens: [], iterm: 'w0t3p1:GUID-A', files }
}

test('a new session in a tab with no Fudge opens it by itself; a new split of a tab that shows one does not', async ($, on) => {
  const fresh = inTab37()
  engine(on, cache('working'), fresh)
  await start($)
  expect(fresh.opens!.length).toBe(1)
  expect(JSON.parse(fresh.files![`${TABS}/tab-iterm37.json`]!).session).toBe('own-session')
})

for (const [why, claim] of [['was closed', { session: 'b', at: NOW_MS - 5000, closed: true }], ['belongs to a session that ended', { session: 'ended', at: NOW_MS - 5000 }]] as const) {
  test(`a tab's Fudge that ${why} opens again in the next new session`, async ($, on) => {
    const split = inTab37(claim)
    engine(on, cache('working'), split)
    await start($)
    expect(split.opens!.length).toBe(1)
  })
}

test('resuming a conversation in the tab where it showed Fudge before opens Fudge again, once', async ($, on) => {
  // The run before showed Fudge here and then exited: its records name the same session, since a resume keeps the id.
  const resumed = inTab37({ session: 'own-session', at: NOW_MS - 60_000 })
  resumed.files![`${TABS}/splits/iterm37-GUID-A.json`] = JSON.stringify({ session: 'own-session', at: NOW_MS - 120_000 })
  engine(on, cache('working'), resumed)
  await start($)
  expect(resumed.opens!.length).toBe(1)
  await fileChanged($, `${STATUS}/b.json`)
  expect(resumed.opens!.length).toBe(1)
})

test('a brand-new split waits for the iTerm2 script to map it to its tab before deciding', async ($, on) => {
  const split = inTab37(undefined, false)
  engine(on, cache('working'), split)
  await start($)
  expect(split.opens!.length).toBe(0)
  split.files![`${TABS}/layout.json`] = JSON.stringify({ tabs: { 'GUID-A': '37' } })
  split.files![`${HOME}/.cache/claude-projects/pane-state.json`] = JSON.stringify({ ...JSON.parse(cache('working')), at: NOW_MS / 1000 + 3 })
  await fileChanged($, `${TABS}/layout.json`)
  expect(split.opens!.length).toBe(1)
})

test('closing Fudge with its ✕, or with Claude Code\'s own ×, frees the tab for the next new session', async ($, on) => {
  const tab = inTab37()
  const clock = engine(on, cache('working'), tab)
  await start($)
  const ui = await $.ui.mount(PANE)
  await ui.press({ key: 'close' })
  expect(JSON.parse(tab.files![`${TABS}/tab-iterm37.json`]!).closed).toBe(true)
  await ui.unmount()

  await $.command.run(FUDGE)
  expect(JSON.parse(tab.files![`${TABS}/tab-iterm37.json`]!).closed).toBeUndefined()
  tab.closeByHand!()
  await clock.advance(10_000) // nothing announces Claude Code's own ×: the safety-net check, every poll_seconds, notices
  expect(JSON.parse(tab.files![`${TABS}/tab-iterm37.json`]!).closed).toBe(true)
})

test('/fudge in another split of the same iTerm2 tab closes this split\'s pane; its own /fudge does not', async ($, on) => {
  const record: Record_ = { closes: [], iterm: 'w0t3p1:GUID-A', files: { [`${TABS}/layout.json`]: JSON.stringify({ tabs: { 'GUID-A': '37' } }) } }
  engine(on, cache('working'), record)
  await start($)
  await $.command.run(FUDGE)
  expect(JSON.parse(record.files![`${TABS}/tab-iterm37.json`]!).session).toBe('own-session')
  await fileChanged($, `${TABS}/tab-iterm37.json`)
  expect(record.closes).toEqual([])

  record.files![`${TABS}/tab-iterm37.json`] = JSON.stringify({ session: 'other-split', at: NOW_MS + 1500 })
  await fileChanged($, `${TABS}/tab-iterm37.json`)
  expect(record.closes).toEqual(['fudge']) // at once, with no wait
})

test('outside iTerm2, where splits can\'t be seen, every new session opens Fudge and claims no tab', async ($, on) => {
  const record: Record_ = { opens: [] }
  engine(on, cache('working'), record)
  await start($)
  expect(record.opens!.length).toBe(1)
  expect(Object.keys(record.files!).some(path => path.startsWith(TABS))).toBe(false)
})

function older(...titles: [string, string][]): Ran {
  const conversations = titles.map(([id, title]) => ({ id, title, prompt: 'p', label: 'webapp', path: '~/code/webapp', updated: NOW_MS / 1000 - 86400 }))
  return { exitCode: 0, stdout: JSON.stringify({ conversations, total: conversations.length }), stderr: '' }
}

const historyReads = (runs: string[]) => runs.filter(run => run.includes('"--history"')).length

test('Older conversations stays folded until clicked, then lists what isn\'t shown above and opens one', async ($, on) => {
  const record: Record_ = { runs: [], history: older(['o1', 'old checkout fix'], ['b', 'add rate limiting']) }
  engine(on, cache('working'), record)
  await start($)
  const ui = await $.ui.mount(PANE)

  expect((await ui.find({ type: 'Button', key: 'older' }))?.text).toContain('Older conversations')
  expect(historyReads(record.runs!)).toBe(0)
  await ui.press({ key: 'older' })
  expect((await ui.find({ type: 'Button', key: 'older:open:o1' }))?.text).toContain('old checkout fix')
  expect(await ui.find({ type: 'Button', key: 'older:open:b' })).toBeUndefined()
  await ui.press({ key: 'older:open:o1' })
  expect(record.runs!.some(run => run.includes('"--open","o1"'))).toBe(true)
  await ui.unmount()
})

test('the search box narrows Older conversations to what matches', async ($, on) => {
  engine(on, cache('working'), { history: older(['o1', 'old checkout fix'], ['o2', 'release notes draft']) })
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'older' })
  await ui.input({ key: 'older:search', text: 'release', kind: 'change' })
  expect(await ui.find({ type: 'Button', key: 'older:open:o1' })).toBeUndefined()
  expect(await ui.find({ type: 'Button', key: 'older:open:o2' })).toBeTruthy()
  await ui.unmount()
})

test('the number beside Older conversations leaves out the ones listed above, whatever the search says', async ($, on) => {
  const list = older(['p', 'draft release notes'], ['o1', 'old checkout fix'])
  const longer = { ...list, stdout: JSON.stringify({ ...JSON.parse(list.stdout), total: 10 }) } // than the rows it carries
  engine(on, PARKED, { history: longer }) // `p` and `q` are listed above; of the two this list holds `p` alone
  await start($)
  const ui = await $.ui.mount(PANE)
  const head = async () => (await ui.find({ type: 'Box', key: 'older' }))?.text

  await ui.press({ key: 'older' })
  expect(await head()).toMatch(/conversations\D*9$/)
  await ui.input({ key: 'older:search', text: 'nothing like it', kind: 'change' })
  expect(await head()).toMatch(/conversations\D*9$/)
  await ui.unmount()
})

test('a failed read of older conversations says so in the pane', async ($, on) => {
  engine(on, cache('working'), { history: { exitCode: 1, stdout: '', stderr: 'transcripts unreadable' } })
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'older' })
  expect((await ui.find({ type: 'Text', text: /couldn't read older conversations/ }))?.text).toContain('transcripts unreadable')
  await ui.unmount()
})

test('the open list is read again once older than older_refresh_seconds, and not before', async ($, on) => {
  const record: Record_ = { runs: [], history: older(['o1', 'old checkout fix']) }
  const clock = engine(on, cache('working'), record)
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'older' })
  await clock.advance(57_000)
  expect(historyReads(record.runs!)).toBe(1)
  await clock.advance(6_000)
  expect(historyReads(record.runs!)).toBe(2)
  await ui.unmount()
})

test('the ⚙ at the top opens Fudge\'s own settings, each with its value and help, and ✕ goes back to the list', async ($, on) => {
  engine(on, cache('working'))
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'settings' })
  expect((await ui.find({ type: 'Input', key: 'setting:fudge.older_refresh_seconds' }))?.text).toBe('60')
  expect((await ui.find({ type: 'Input', key: 'setting:fudge.park_after_seconds' }))?.text).toBe('21600')
  expect((await ui.find({ type: 'Input', key: 'setting:fudge.park_idle_after_seconds' }))?.text).toBe('3600')
  expect(await ui.find({ type: 'Text', text: 'What Safety-net check (seconds) does' })).toBeTruthy()
  expect(await ui.find({ type: 'Input', key: 'setting:theme' })).toBeUndefined()
  await ui.press({ key: 'settings:close' })
  expect(await ui.find({ type: 'Button', key: 'open:b' })).toBeTruthy()
  await ui.unmount()
})

test('a typed number is saved to the Claude Code settings; text, or a value Claude Code refuses, says why', async ($, on) => {
  const record: Record_ = { sets: [], toasts: [] }
  engine(on, cache('working'), record)
  await start($)
  const ui = await $.ui.mount(PANE)

  await ui.press({ key: 'settings' })
  await ui.input({ key: 'setting:fudge.older_refresh_seconds', text: '120' })
  await ui.input({ key: 'setting:fudge.older_refresh_seconds', text: 'soon' })
  await ui.input({ key: 'setting:fudge.older_refresh_seconds', text: '2' })
  expect(record.sets).toEqual([{ key: 'fudge.older_refresh_seconds', value: 120 }, { key: 'fudge.older_refresh_seconds', value: 2 }])
  expect(record.toasts).toEqual(['Saved.', 'Type a number of seconds.', 'Not saved: must be at least 5'])
  await ui.unmount()
})

test('with Side on Bottom, /fudge fills the band above the prompt with the list and opens no pane; ✕ puts the line back', { options: { side: 'bottom' } }, async ($, on) => {
  const record: Record_ = { opens: [] }
  engine(on, cache('done'), record)
  await start($)
  await $.command.run(FUDGE)
  expect(record.opens!.length).toBe(0)
  const band = await $.ui.mount({ ...BAND, props: { ...BAND.props, maxRows: 30 } }) // up to half the terminal
  expect((await band.find({ type: 'Button', key: 'open:b' }))?.text).toContain('add rate limiting')

  await band.press({ key: 'close' })
  expect(await band.find({ type: 'Button', key: 'open:b' })).toBeUndefined()
  expect((await band.find({ type: 'Button', key: 'band:b' }))?.text).toContain('finished')
  await band.unmount()
})

test('/fudge settings opens Fudge on its settings, ✕ Settings goes back to the list, and ✕ Fudge closes it', async ($, on) => {
  const record: Record_ = { opens: [], closes: [] }
  engine(on, cache('working'), record)
  await start($)
  await $.command.run({ ...FUDGE, args: 'settings' })
  expect(record.opens!.length).toBe(2) // the new session's own, then /fudge settings
  const ui = await $.ui.mount(PANE)
  expect(await ui.find({ type: 'Button', key: 'side:right' })).toBeTruthy()
  await ui.press({ key: 'settings:close' })
  await ui.press({ key: 'close' })
  expect(record.closes).toEqual(['fudge'])
  await ui.unmount()
})

test('picking a side saves it and moves Fudge there now: Bottom to the band, Right back to the pane', async ($, on) => {
  const record: Record_ = { sets: [], opens: [], closes: [] }
  engine(on, cache('done'), record)
  await start($)
  await $.command.run(FUDGE)
  const pane = await $.ui.mount(PANE)
  await pane.press({ key: 'settings' })
  expect((await pane.find({ type: 'Button', key: 'side:right' }))?.text).toContain('● Right')

  await pane.press({ key: 'side:bottom' })
  expect(record.closes).toEqual(['fudge'])
  const band = await $.ui.mount(BAND)
  expect(await band.find({ type: 'Button', key: 'side:bottom' })).toBeTruthy() // its settings, now above the prompt
  await band.press({ key: 'side:right' })
  expect(record.opens!.length).toBe(3) // the new session's own, /fudge, then Right
  expect(await band.find({ type: 'Button', key: 'band:b' })).toBeTruthy()
  expect(record.sets).toEqual([{ key: 'fudge.side', value: 'bottom' }, { key: 'fudge.side', value: 'right' }])
  await pane.unmount()
  await band.unmount()
})

// A snapshot of running sessions, each `working`, as of `at` seconds.
function running(at: number, ...ids: string[]) {
  return JSON.stringify({ at, iterm_panel: true, projects: [{ key: '/w', label: 'webapp', path: '~/code/webapp', sessions: ids.map(id => session(id, `session ${id}`, 'working')) }] })
}

const CACHE = `${HOME}/.cache/claude-projects/pane-state.json`
const edges = (left: number, top: number, right: number, bottom: number) => ({ left, top, right, bottom })

// iTerm2 tab 37 split in two, as the iTerm2 script maps it: this session is `me`, `places` where each split sits,
// `records` which session runs in each other split, all of them since before the tab's Fudge `claim`.
function twoSplits(me: string, places: Record<string, object>, records: Record<string, string>, claim: object): Record_ {
  const files: Record<string, string> = {
    [`${TABS}/layout.json`]: JSON.stringify({ tabs: { 'GUID-L': '37', 'GUID-R': '37' }, places, active: { 37: 'GUID-L' } }),
    [`${TABS}/tab-iterm37.json`]: JSON.stringify(claim),
  }
  for (const [split, sessionId] of Object.entries(records)) files[`${TABS}/splits/iterm37-${split}.json`] = JSON.stringify({ session: sessionId, at: NOW_MS - 20_000 })
  return { opens: [], own: me === 'GUID-R' ? 'b' : 'a', iterm: `w0t3p1:${me}`, files }
}

const SIDE_BY_SIDE = { 'GUID-L': edges(0, 0, 400, 600), 'GUID-R': edges(400, 0, 700, 600) }
const CLAIM = `${TABS}/tab-iterm37.json`

test('a new Claude session in a split right of the one showing Fudge takes it over', async ($, on) => {
  const record = twoSplits('GUID-R', SIDE_BY_SIDE, { 'GUID-L': 'a' }, { session: 'a', at: NOW_MS - 10_000 })
  engine(on, running(NOW_MS / 1000, 'a', 'b'), record)
  await start($)
  expect(record.opens!.length).toBe(1)
  expect(JSON.parse(record.files![CLAIM]!).session).toBe('b')
})

test('a new Claude session in a split left of the one showing Fudge leaves it there', async ($, on) => {
  const record = twoSplits('GUID-L', SIDE_BY_SIDE, { 'GUID-R': 'b' }, { session: 'b', at: NOW_MS - 10_000 })
  engine(on, running(NOW_MS / 1000, 'a', 'b'), record)
  await start($)
  expect(record.opens!.length).toBe(0)
  expect(JSON.parse(record.files![`${TABS}/splits/iterm37-GUID-L.json`]!).session).toBe('a')
})

test('Fudge stays where /fudge put it until the split showing it closes; then the rightmost split left takes it over', async ($, on) => {
  // /fudge put it in a's split, left of this one, once this run had joined the tab, and nothing joined since
  const record = twoSplits('GUID-R', SIDE_BY_SIDE, { 'GUID-L': 'a', 'GUID-R': 'b' }, { session: 'a', at: NOW_MS })
  engine(on, running(NOW_MS / 1000, 'a', 'b'), record)
  await start($)
  expect(record.opens!.length).toBe(0)

  record.files![CACHE] = running(NOW_MS / 1000 + 3, 'b') // a's split closed, and its session with it
  await fileChanged($, `${STATUS}/a.json`)
  expect(record.opens!.length).toBe(1)
  expect(JSON.parse(record.files![CLAIM]!).session).toBe('b')
})

test('a Fudge closed with ✕ stays closed until a new Claude session joins the tab', async ($, on) => {
  // This run of b shows Fudge, in the rightmost split; now you close it.
  const record = twoSplits('GUID-R', SIDE_BY_SIDE, { 'GUID-L': 'a', 'GUID-R': 'b' }, { session: 'b', at: NOW_MS })
  const clock = engine(on, running(NOW_MS / 1000, 'a', 'b'), record)
  await start($)
  const ui = await $.ui.mount(PANE)
  await ui.press({ key: 'close' })
  await ui.unmount()
  record.files![CACHE] = running(NOW_MS / 1000 + 10, 'a', 'b')
  await clock.advance(10_000)
  expect(record.opens!.length).toBe(0)

  record.files![`${TABS}/splits/iterm37-GUID-L.json`] = JSON.stringify({ session: 'c', at: NOW_MS + 11_000 }) // c starts left
  record.files![CACHE] = running(NOW_MS / 1000 + 11, 'b', 'c')
  await fileChanged($, `${TABS}/splits/iterm37-GUID-L.json`)
  expect(record.opens!.length).toBe(1) // back, in the rightmost split
})

test('with Side on Bottom, the bottommost split takes Fudge over', { options: { side: 'bottom' } }, async ($, on) => {
  const stacked = { 'GUID-L': edges(0, 0, 700, 300), 'GUID-R': edges(0, 300, 700, 600) } // GUID-R is the lower one
  const record = twoSplits('GUID-R', stacked, { 'GUID-L': 'a', 'GUID-R': 'b' }, { session: 'a', at: NOW_MS - 10_000 })
  engine(on, running(NOW_MS / 1000, 'a', 'b'), record)
  await start($)
  record.files![CACHE] = running(NOW_MS / 1000 + 3, 'b')
  await fileChanged($, `${STATUS}/a.json`)
  const band = await $.ui.mount({ ...BAND, props: { ...BAND.props, maxRows: 30 } })
  expect((await band.find({ type: 'Button', key: 'open:b' }))?.text).toContain('session b')
  await band.unmount()
})

test('the conversation in the split you are in is marked in the list: a bar at its edge and its name in bold', async ($, on) => {
  const record = twoSplits('GUID-R', SIDE_BY_SIDE, { 'GUID-L': 'a' }, { session: 'b', at: NOW_MS - 10_000 })
  engine(on, running(NOW_MS / 1000, 'a', 'b'), record) // GUID-L, running a, is the tab's active split
  await start($)
  const ui = await $.ui.mount(PANE)
  expect((await ui.find({ type: 'Button', key: 'open:a' }))?.text).toContain('▌')
  expect((await ui.find({ type: 'Button', key: 'open:b' }))?.text).not.toContain('▌')
  await ui.unmount()
})

test('where the terminal can\'t say which split you are in, the conversation Fudge sits in is the one marked', async ($, on) => {
  engine(on, running(NOW_MS / 1000, 'a', 'b'), { own: 'b' })
  await start($)
  const ui = await $.ui.mount(PANE)
  expect((await ui.find({ type: 'Button', key: 'open:b' }))?.text).toContain('▌')
  await ui.unmount()
})

test('in tmux, the tab is the tmux window: a new pane left of the one showing Fudge leaves it there', async ($, on) => {
  const splits = `${TABS}/splits/tmux-tmp-tmux-501-default-0-1`
  const record: Record_ = { opens: [], own: 'b', env: { TMUX_PANE: '%1', TMUX: '/tmp/tmux-501/default,812,0' },
    tmux: '$0@1 %1 1 0 0 99 49\n$0@1 %2 0 100 0 199 49\n',
    files: { [`${TABS}/tab-tmux-tmp-tmux-501-default-0-1.json`]: JSON.stringify({ session: 'a', at: NOW_MS - 5000 }), [`${splits}--2.json`]: JSON.stringify({ session: 'a', at: NOW_MS - 9000 }) } }
  engine(on, running(NOW_MS / 1000, 'a', 'b'), record)
  await start($)
  expect(record.opens!.length).toBe(0)
  expect(JSON.parse(record.files![`${splits}--1.json`]!).session).toBe('b')
})

test('in WezTerm, the tab comes from wezterm cli list, and a new tab gets Fudge', async ($, on) => {
  const panes = [{ window_id: 0, tab_id: 4, pane_id: 7, is_active: true, left_col: 0, top_row: 0, size: { cols: 120, rows: 40 } }]
  const record: Record_ = { opens: [], own: 'b', env: { WEZTERM_PANE: '7' }, wezterm: JSON.stringify(panes) }
  engine(on, running(NOW_MS / 1000, 'a', 'b'), record)
  await start($)
  expect(record.opens!.length).toBe(1)
  expect(JSON.parse(record.files![`${TABS}/tab-wezterm4.json`]!).session).toBe('b')
})

test('the usage stays on the bottom rows, under a window over the list', async ($, on) => {
  engine(on, cache('working'))
  await start($)
  const ui = await $.ui.mount({ ...PANE, props: { ...PANE.props, scroll: { offset: 0, bodyRows: 10 } } })
  expect(await ui.find({ type: 'Button', key: 'open:b' })).toBeUndefined() // below the list's window
  expect((await ui.find({ type: 'Text', text: /Week/ }))?.text).toContain('21%')
  expect(await ui.find({ type: 'Button', key: 'close' })).toBeTruthy()
  await ui.unmount()
})

// The test kit lays nothing out, so it can't send the wheel through `ui.scroll`: this is what a tick does.
test('a wheel tick moves the list a row, stops at either end, and a tick over the usage moves nothing', () => {
  const room = { rows: 7, max: 5 }
  expect(nextOffset(0, { by: 1, pointer: { row: 3 } }, room)).toBe(1)
  expect(nextOffset(0, { by: -1 }, room)).toBe(0)
  expect(nextOffset(4, { by: 7 }, room)).toBe(5)
  expect(nextOffset(99, { by: -1 }, room)).toBe(4) // a list that shrank under a scrolled window
  expect(nextOffset(2, { by: 1, pointer: { row: 8 } }, room)).toBe(2) // over the usage
})

const jsonRuns = (runs: string[]) => runs.filter(run => run.includes('"--json"')).length
const FRONT = `${TABS}/front.json`

test('Fudge asks Claude Code to watch the files that change what it shows', async ($, on) => {
  engine(on, cache('working'))
  await start($)
  const { watchPaths } = (await $.classic.SessionStart({ source: 'startup' })) as { watchPaths?: string[] }
  for (const path of ['.cache/claude-projects/status', '.cache/claude-projects/seen', '.cache/claude-projects/tabs', '.claude/.usage-cache.json', '.local/state/claude-projects/pins.json']) {
    expect(watchPaths).toContain(`${HOME}/${path}`)
  }
})

test('a session that starts waiting on you shows the moment its status changes, with no wait for a check', async ($, on) => {
  const record: Record_ = { runs: [] }
  engine(on, cache('working'), record)
  await start($)
  const ui = await $.ui.mount(PANE)
  expect(await ui.find({ type: 'Button', key: 'Needs you:open:b' })).toBeUndefined()

  record.files![CACHE] = cache('waiting') // what the status hook's write leads to
  await fileChanged($, `${STATUS}/b.json`)
  expect(await ui.find({ type: 'Button', key: 'Needs you:open:b' })).toBeTruthy()
  await ui.unmount()
})

test('while another tab is in front, this Fudge runs nothing and redraws nothing; it catches up when you come back', async ($, on) => {
  const record: Record_ = { runs: [], ...inTab37({ session: 'own-session', at: NOW_MS - 5000 }) }
  const clock = engine(on, cache('working'), record)
  await start($)
  const band = await $.ui.mount(BAND)
  await band.setWindowFocused(false) // you switched to another tab
  record.files![FRONT] = JSON.stringify({ session: 'elsewhere', tab: 'iterm99', at: NOW_MS })
  await fileChanged($, FRONT)

  record.files![CACHE] = JSON.stringify({ ...JSON.parse(cache('waiting')), at: NOW_MS / 1000 + 60 })
  await fileChanged($, `${STATUS}/b.json`)
  await clock.advance(60_000)
  expect(await band.find({ type: 'Button', key: 'band:b' })).toBeUndefined()
  expect(jsonRuns(record.runs!)).toBe(0)

  await band.setWindowFocused(true) // back in this split
  expect(await band.find({ type: 'Button', key: 'band:b' })).toBeTruthy()
  expect(JSON.parse(record.files![FRONT]!)).toEqual({ session: 'own-session', tab: 'iterm37', at: NOW_MS + 60_000 })
  await band.unmount()
})

test('the Fudge in a split you are not typing in keeps up while its tab is in front, and marks the split you are in', async ($, on) => {
  const record = twoSplits('GUID-R', SIDE_BY_SIDE, { 'GUID-L': 'a', 'GUID-R': 'b' }, { session: 'b', at: NOW_MS - 10_000 })
  engine(on, running(NOW_MS / 1000, 'a', 'b'), record)
  await start($)
  const band = await $.ui.mount(BAND)
  await band.setWindowFocused(false) // you clicked into a's split, left of this one
  record.files![FRONT] = JSON.stringify({ session: 'a', tab: 'iterm37', at: NOW_MS })
  await fileChanged($, FRONT)

  const snapshot = JSON.parse(running(NOW_MS / 1000, 'a', 'b'))
  snapshot.projects[0].sessions[1].status = 'waiting'
  record.files![CACHE] = JSON.stringify(snapshot)
  await fileChanged($, `${STATUS}/b.json`)
  const ui = await $.ui.mount(PANE)
  expect(await ui.find({ type: 'Button', key: 'Needs you:open:b' })).toBeTruthy()
  expect((await ui.find({ type: 'Button', key: 'open:a' }))?.text).toContain('▌')
  await ui.unmount()
  await band.unmount()
})

test('a conversation in another tab is never marked, even when it was the last to report focus', async ($, on) => {
  const record = twoSplits('GUID-R', SIDE_BY_SIDE, { 'GUID-L': 'a', 'GUID-R': 'b' }, { session: 'b', at: NOW_MS - 10_000 })
  const layout = `${TABS}/layout.json`
  record.files![layout] = JSON.stringify({ ...JSON.parse(record.files![layout]!), active: { 37: 'GUID-R' } })
  engine(on, running(NOW_MS / 1000, 'a', 'b', 'c'), record)
  await start($)
  const band = await $.ui.mount(BAND)
  await band.setWindowFocused(false)
  await band.setWindowFocused(true) // you're in b's split, and c's tab reports focus late
  record.files![FRONT] = JSON.stringify({ session: 'c', tab: 'iterm99', at: NOW_MS })
  await fileChanged($, FRONT)
  const ui = await $.ui.mount(PANE)
  expect((await ui.find({ type: 'Button', key: 'open:b' }))?.text).toContain('▌')
  expect((await ui.find({ type: 'Button', key: 'open:c' }))?.text).not.toContain('▌')
  await ui.unmount()
  await band.unmount()
})

test('a terminal that reports focus but can\'t name its tabs marks the conversation that last had it', async ($, on) => {
  const record: Record_ = { runs: [], own: 'a', files: {} }
  engine(on, running(NOW_MS / 1000, 'a', 'b'), record)
  await start($)
  const band = await $.ui.mount(BAND)
  await band.setWindowFocused(false) // you moved to b, which may be a split beside this one
  record.files![FRONT] = JSON.stringify({ session: 'b', tab: null, at: NOW_MS })
  await band.setWindowFocused(true)
  record.files![FRONT] = JSON.stringify({ session: 'b', tab: null, at: NOW_MS })
  await fileChanged($, FRONT)
  const ui = await $.ui.mount(PANE)
  expect((await ui.find({ type: 'Button', key: 'open:b' }))?.text).toContain('▌')
  expect((await ui.find({ type: 'Button', key: 'open:a' }))?.text).not.toContain('▌')
  await ui.unmount()
  await band.unmount()
})

test('where the terminal reports focus, the split with focus is the one marked, whatever the tab\'s layout says', async ($, on) => {
  const record = twoSplits('GUID-R', SIDE_BY_SIDE, { 'GUID-L': 'a' }, { session: 'b', at: NOW_MS - 10_000 }) // layout: a's split active
  engine(on, running(NOW_MS / 1000, 'a', 'b'), record)
  await start($)
  const band = await $.ui.mount(BAND)
  await band.setWindowFocused(false)
  await band.setWindowFocused(true) // focus comes back to this split, b's
  const ui = await $.ui.mount(PANE)
  expect((await ui.find({ type: 'Button', key: 'open:b' }))?.text).toContain('▌')
  expect((await ui.find({ type: 'Button', key: 'open:a' }))?.text).not.toContain('▌')
  await ui.unmount()
  await band.unmount()
})

test('the safety-net check runs every poll_seconds, and not before', { options: { poll_seconds: 30 } }, async ($, on) => {
  const record: Record_ = { runs: [] }
  const clock = engine(on, cache('working'), record)
  await start($)
  await clock.advance(29_000)
  expect(jsonRuns(record.runs!)).toBe(0)
  await clock.advance(1_000)
  expect(jsonRuns(record.runs!)).toBe(1) // the cache is 30 s old by now: rebuilt
})

// Rows for the parking that runs by itself. Times count back from the test's start.
const ago = (seconds: number) => NOW_MS / 1000 - seconds
const finished = (id: string, hours: number) => ({ ...session(id, id, 'done'), since: ago(hours * 3600), seen: ago(hours * 3600 + 60) })
const idle = (id: string, minutesSinceLook: number) => ({ ...session(id, id, 'idle'), since: ago(minutesSinceLook * 60 + 60), seen: ago(minutesSinceLook * 60) })
// Unequal, unlike the defaults, so a row held to the other kind's limit shows.
const LIMITS = { park_after_seconds: 21600, park_idle_after_seconds: 3600 }
const parkRuns = (runs: string[]) => runs.flatMap(run => run.match(/"--park","[\w-]+","\d+"/g) ?? [])

// A Fudge that can park, listing these rows at its start and at each rebuild after.
function listing(on: any, rows: object[], more: Record_ = {}) {
  const record: Record_ = { runs: [], toasts: [], json: parkable(rows), ...more }
  return { record, clock: engine(on, parkable(rows), record) }
}

test('the safety-net check parks what was left past its limit at two checks running, one conversation each time', { options: LIMITS }, async ($, on) => {
  const { record, clock } = listing(on, [
    { ...idle('pane', 120), conversation: 'own-session' }, // this Fudge's own
    { ...finished('busy', 7), agents: WORK },
    { ...finished('w', 7), status: 'working' },
    { ...finished('n', 7), status: 'waiting' },
    finished('recent', 5),
    { ...idle('looked', 30), since: ago(7200) }, // finished 2 hours ago, looked at 30 minutes ago
    { ...finished('nosince', 7), since: null },
    { ...idle('nolook', 120), seen: undefined },
    parked('p', 'draft release notes', 25_200, 28_800),
    { ...finished('gd', 7), background: true }, // Claude Code runs these two itself: Fudge would refuse
    { ...idle('gi', 120), background: true },
    finished('b', 7),
    idle('d', 120),
  ])
  await start($)
  await fileChanged($, `${STATUS}/b.json`)
  await clock.advance(10_000) // the first safety-net check: due, for the first time
  expect(parkRuns(record.runs!)).toEqual([])
  await clock.advance(10_000)
  expect(parkRuns(record.runs!)).toEqual(['"--park","b","21600"'])
  await clock.advance(10_000)
  expect(parkRuns(record.runs!)).toEqual(['"--park","b","21600"', '"--park","d","3600"'])
  await clock.advance(30_000)
  expect(parkRuns(record.runs!)).toHaveLength(2)
})

test('nothing is parked by itself from a list an older fudge built', { options: LIMITS }, async ($, on) => {
  const list = JSON.stringify({ ...JSON.parse(parkable([finished('b', 7)])), can_park: undefined })
  const record: Record_ = { runs: [], json: list }
  const clock = engine(on, list, record)
  await start($)
  await clock.advance(30_000)
  expect(jsonRuns(record.runs!)).toBeGreaterThan(0) // the checks did run
  expect(parkRuns(record.runs!)).toEqual([])
})

// A finish since the list was built could otherwise be let through on the idle limit (park.ts).
test('nothing is parked by itself from a list as old as a limit', { options: { park_idle_after_seconds: 60 } }, async ($, on) => {
  const record: Record_ = { runs: [] } // `fudge --json` prints nothing usable, so the first list stays
  const clock = engine(on, parkable([idle('d', 0)]), record)
  await start($)
  await clock.advance(120_000)
  expect(jsonRuns(record.runs!)).toBeGreaterThan(0)
  expect(parkRuns(record.runs!)).toEqual([])
})

test('one park at a time: checks and file changes carry on while it runs, and one that fails says nothing', { options: { park_after_seconds: 7200, park_idle_after_seconds: 60 } }, async ($, on) => {
  let fail: (error: Error) => void = () => {}
  const answers = [new Promise<Ran>((_, reject) => (fail = reject))] // the first park hangs until the test says
  const rows = [finished('b', 3), idle('d', 2)]
  const { record, clock } = listing(on, rows, { park: () => answers.shift() ?? Promise.resolve(answered(0)) })
  await start($)
  const ui = await $.ui.mount(PANE)
  await clock.advance(20_000)
  const checks = jsonRuns(record.runs!)
  await clock.advance(30_000)
  expect(jsonRuns(record.runs!)).toBeGreaterThan(checks)
  expect(parkRuns(record.runs!)).toEqual(['"--park","b","7200"'])

  record.json = parkable([...rows, session('n', 'waiting one', 'waiting')])
  await fileChanged($, `${STATUS}/n.json`)
  expect(await ui.find({ type: 'Button', key: 'Needs you:open:n' })).toBeTruthy()

  fail(new Error('timed out'))
  await clock.advance(10_000)
  expect(parkRuns(record.runs!)).toEqual(['"--park","b","7200"', '"--park","d","60"'])
  expect(record.toasts).toEqual([])
  await ui.unmount()
})

test('a park that met another one is asked again; any other refusal stands until the conversation finishes again or you look at it again', { options: LIMITS }, async ($, on) => {
  const [done, seen] = [finished('b', 7), idle('d', 120)]
  const answers = [answered(2, '', 'Another park is running.')]
  const refused = answered(1, '', 'That conversation has something scheduled.')
  const { record, clock } = listing(on, [done, seen], { park: async () => answers.shift() ?? refused })
  const asked = () => parkRuns(record.runs!).map(run => run.split('"')[3])
  await start($)
  await clock.advance(60_000) // seen due; b asked, asked again, then d, and no more
  expect(asked()).toEqual(['b', 'b', 'd'])
  const again = { ...done, since: done.since + 1 } // only the finish differs
  record.json = parkable([again, seen])
  await clock.advance(30_000)
  expect(asked()).toEqual(['b', 'b', 'd', 'b'])
  record.json = parkable([again, { ...seen, seen: seen.seen + 1 }]) // only your look differs
  await clock.advance(30_000)
  expect(asked()).toEqual(['b', 'b', 'd', 'b', 'd'])
  expect(record.toasts).toEqual([])
})

// Called directly: the engine drops a timer callback that rejects, so no test through the timer would see it.
test('parking by itself never throws, whatever fails beneath it', async () => {
  await autoPark({} as any) // nothing of the engine answers
})

test('a conversation you looked at between two checks is not parked', { options: LIMITS }, async ($, on) => {
  const { record, clock } = listing(on, [idle('d', 120), finished('b', 7)])
  await start($)
  await clock.advance(10_000) // both are due
  record.json = parkable([idle('d', 0), finished('b', 7)])
  await clock.advance(30_000)
  expect(parkRuns(record.runs!)).toEqual(['"--park","b","21600"'])
})

test('the conversation front.json names is not parked, even where this terminal never reported losing focus', { options: LIMITS }, async ($, on) => {
  const front = { [FRONT]: JSON.stringify({ session: 'b', at: NOW_MS }) }
  const { record, clock } = listing(on, [finished('b', 7), finished('c', 7)], { files: front })
  await start($)
  await clock.advance(40_000)
  expect(parkRuns(record.runs!)).toEqual(['"--park","c","21600"'])
})

test('once session.start says a person is there, only a /clear or a /resume puts the new conversation in front.json, also with no focus ever reported, and a failed write of front.json fails no hook', async ($, on) => {
  const record: Record_ = {}
  engine(on, cache('working'), record)
  const named = () => record.files![FRONT] && JSON.parse(record.files![FRONT]!).session
  // The hook's input names the new conversation. At a /resume, `$.session.id()` still answers the old one until it has run.
  const becomes = async (conversation: string, source: 'startup' | 'resume' | 'clear' | 'compact' | 'fork') => {
    if (source !== 'resume') record.own = conversation
    const hooked = (await $.classic.SessionStart({ source, session_id: conversation })) as { watchPaths?: string[] }
    record.own = conversation
    return hooked
  }
  record.files![FRONT] = JSON.stringify({ session: 'elsewhere', at: NOW_MS })
  // No session.start yet: a headless `claude -p --resume` raises this hook before it says nobody is there.
  expect((await becomes('headless', 'resume')).watchPaths).toBeTruthy()
  expect(named()).toBe('elsewhere')
  await start($) // no focus report: what the hook finds after a real /clear, which empties the plugin's atoms
  await becomes('cleared', 'clear')
  expect(named()).toBe('cleared')
  await becomes('resumed', 'resume')
  expect(named()).toBe('resumed')

  const band = await $.ui.mount(BAND) // a terminal that never reports focus leaves a split saying it has it
  record.files![FRONT] = JSON.stringify({ session: 'elsewhere', at: NOW_MS })
  for (const source of ['compact', 'startup', 'fork'] as const) await becomes('other', source)
  expect(named()).toBe('elsewhere')

  let reads = 0 // the hook's first read of the environment is for front.json's path
  Object.defineProperty(record, 'env', { get: () => { if (reads++ === 0) throw new Error('no HOME'); return undefined } })
  expect((await becomes('unwritten', 'clear')).watchPaths).toBeTruthy()
  expect(named()).toBe('elsewhere') // the write did fail
  await band.unmount()
})

test('a Fudge whose tab is in the back parks nothing until you come back to it', async ($, on) => {
  const { record, clock } = listing(on, [finished('b', 25)]) // past the default 24 hours
  await start($)
  const band = await $.ui.mount(BAND)
  await band.setWindowFocused(false)
  record.files![FRONT] = JSON.stringify({ session: 'elsewhere', at: NOW_MS })
  await clock.advance(30_000)
  expect(parkRuns(record.runs!)).toEqual([])
  await band.setWindowFocused(true)
  await clock.advance(20_000)
  expect(parkRuns(record.runs!)).toEqual(['"--park","b","86400"'])
  await band.unmount()
})

test('left past their limits, a finished conversation and an idle one are parked where they were and open from there', { options: LIMITS }, async ($, on) => {
  const [done, seen] = [parked('b', 'b', 25_200, 25_260), parked('d', 'd', 7260, 7200)]
  const lists = [parkable([done, idle('d', 120)]), parkable([done, seen])] // what fudge lists once each has closed
  const { record, clock } = listing(on, [finished('b', 7), idle('d', 120)], { park: async () => ((record.json = lists.shift()), answered(0)) })
  await start($)
  const ui = await $.ui.mount(PANE)
  const line = async (key: string) => (await ui.find({ type: 'Box', key }))?.text
  await clock.advance(40_000)
  expect(parkRuns(record.runs!)).toEqual(['"--park","b","21600"', '"--park","d","3600"'])
  expect(await line('Finished:b')).toContain('parked')
  expect(await line('Finished:d')).toBeUndefined()
  expect(await line('d')).toContain('parked')

  await ui.press({ key: 'Finished:open:b' })
  await ui.press({ key: 'resume:d' })
  expect(acted(record.runs!)).toEqual(['"--open","b"', '"--seen","b"', '"--open","d"', '"--seen","d"'])
  await ui.unmount()
})

test('without the iTerm2 script, a session that finishes while you look at it is marked seen once, not on every refresh', async ($, on) => {
  const SEEN_B = `${HOME}/.cache/claude-projects/seen/b.json`
  const record: Record_ = { own: 'b' }
  engine(on, cache('done', false), record)
  await start($)
  expect(record.files![SEEN_B]).toBeTruthy()

  delete record.files![SEEN_B]
  record.files![CACHE] = cache('working', false) // the mark cleared Finished; b went back to work
  await fileChanged($, `${STATUS}/b.json`)
  expect(record.files![SEEN_B]).toBeUndefined()
})

const SEEN_OWN = `${HOME}/.cache/claude-projects/seen/own-session.json`

test('coming to this split and leaving it each record your look, and leaving says you are away', async ($, on) => {
  const record: Record_ = {}
  const clock = engine(on, cache('working'), record)
  const look = () => record.files![SEEN_OWN] && JSON.parse(record.files![SEEN_OWN]!)
  await start($)
  const band = await $.ui.mount(BAND) // a split starts with focus
  await clock.advance(1_000)
  await band.setWindowFocused(false)
  expect(look()).toEqual({ at: NOW_MS / 1000 + 1, away: NOW_MS / 1000 + 1 })
  await clock.advance(1_000)
  await band.setWindowFocused(true)
  expect(look()).toEqual({ at: NOW_MS / 1000 + 2 })

  delete record.files![SEEN_OWN]
  await band.unmount()
  await (await $.ui.mount(BAND)).unmount() // drawn again, it reports the focus it already had
  expect(look()).toBeUndefined()
})

// `leaves`: you went to another app first, which no other split hears of, so front.json still names this one.
for (const [which, renews, row, leaves, itermPanel, options] of [
  ['idle and was looked at 13 hours ago, you elsewhere', true, { status: 'idle', seen: ago(13 * 3600) }, true, true, {}],
  ['idle and was looked at 11 hours ago', false, { status: 'idle', seen: ago(11 * 3600) }, true, true, {}],
  ['idle and was looked at 13 hours ago, under a 48 hour limit', false, { status: 'idle', seen: ago(13 * 3600) }, true, true, { park_idle_after_seconds: 172_800 }],
  ['idle and listed with no look, by an older fudge', false, { status: 'idle' }, true, true, {}],
  ['finished, you there and the iTerm2 script running', false, { status: 'done', seen: ago(13 * 3600) }, false, true, {}],
  ['finished, you elsewhere and no iTerm2 script', false, { status: 'done', seen: ago(13 * 3600) }, true, false, {}],
] as const) {
  test(`the check ${renews ? 'renews' : 'leaves'} the look of your own conversation when it is ${which}`, { options }, async ($, on) => {
    const list = JSON.stringify({ at: NOW_MS / 1000, iterm_panel: itermPanel, projects: [{ key: '/w', label: 'webapp', path: '~/code/webapp', sessions: [{ ...session('own-session', 'add rate limiting', 'idle'), ...row }] }], usage: null })
    const record: Record_ = { runs: [], json: list }
    const clock = engine(on, list, record)
    await start($)
    const band = await $.ui.mount(BAND)
    if (leaves) await band.setWindowFocused(false)
    delete record.files![SEEN_OWN] // coming and going are looks of their own
    await clock.advance(10_000) // the next check
    expect(jsonRuns(record.runs!)).toBe(1)
    const written = record.files![SEEN_OWN]
    expect(written && JSON.parse(written)).toEqual(renews ? { at: NOW_MS / 1000 + 10, away: NOW_MS / 1000 + 10 } : undefined)
    await band.unmount()
  })
}

test('a shared snapshot built before the change is rebuilt, however young', async ($, on) => {
  const record: Record_ = { runs: [], json: cache('waiting') } // what fudge --json prints now
  const clock = engine(on, cache('working'), record)
  await start($)
  await clock.advance(2_000) // the cache is 2 s old: young, but older than the change below
  await fileChanged($, `${STATUS}/b.json`)
  expect(jsonRuns(record.runs!)).toBe(1)
  const ui = await $.ui.mount(PANE)
  expect(await ui.find({ type: 'Button', key: 'Needs you:open:b' })).toBeTruthy()
  await ui.unmount()
})

test('a headless claude -p run in a split (a hook\'s or another plugin\'s) shows no Fudge, keeps no records and watches nothing', async ($, on) => {
  const MINE = `${TABS}/splits/iterm37-GUID-A.json`
  const record: Record_ = { opens: [], own: 'headless', ...inTab37({ session: 'b', at: NOW_MS - 5000 }) }
  record.files![MINE] = JSON.stringify({ session: 'b', at: NOW_MS - 9000 })
  const before = JSON.stringify(record.files)
  engine(on, cache('working'), record)
  await $.session.start({ cwd: '/', surface: null, isInteractive: false })
  const { watchPaths } = (await $.classic.SessionStart({ source: 'startup' })) as { watchPaths?: string[] }
  await fileChanged($, `${STATUS}/b.json`)
  expect(watchPaths).toBeUndefined()
  expect(record.opens!.length).toBe(0)
  const { [`${HOME}/.cache/claude-projects/pane-state.json`]: _, ...after } = record.files!
  const { [`${HOME}/.cache/claude-projects/pane-state.json`]: __, ...was } = JSON.parse(before)
  expect(after).toEqual(was)
})

test('a file change that comes before session.start says who is there is still checked', async ($, on) => {
  const record: Record_ = { runs: [] }
  const clock = engine(on, cache('working'), record)
  await clock.advance(2_000) // the cache is now older than the change below, so a check has to rebuild it
  await fileChanged($, `${STATUS}/b.json`)
  expect(jsonRuns(record.runs!)).toBe(1)
})

test('a split\'s record that something else overwrote is put right on the next check', async ($, on) => {
  const MINE = `${TABS}/splits/iterm37-GUID-A.json`
  const record = inTab37({ session: 'own-session', at: NOW_MS - 5000 })
  engine(on, cache('working'), record)
  await start($)
  expect(JSON.parse(record.files![MINE]!).session).toBe('own-session')
  record.files![MINE] = JSON.stringify({ session: 'gone', at: NOW_MS })
  await fileChanged($, MINE)
  expect(JSON.parse(record.files![MINE]!).session).toBe('own-session')
})
