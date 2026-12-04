import type { EngineInterface } from 'claude-code'

// Runs the fudge command the pane relies on: the installed copy, wherever the README put it.

const FUDGE_PATHS = ['.config/fudge/fudge', '.config/claude-projects/fudge']

type $ = EngineInterface

export async function runFudge($: $, args: string[], timeoutMs = 20_000) {
  const path = await fudgePath($, (await $.env.get('HOME')) ?? '')
  return path === null ? null : $.process.run(['/usr/bin/python3', path, ...args], { timeoutMs })
}

export async function fudgePath($: $, home: string): Promise<string | null> {
  for (const relative of FUDGE_PATHS) {
    if (await $.fs.exists(`${home}/${relative}`)) return `${home}/${relative}`
  }
  return null
}

export async function copyResume($: $, id: string): Promise<void> {
  const ran = await runFudge($, ['--resume', id])
  if (ran === null || ran.exitCode !== 0) return void $.ui.toast(ran?.stderr.trim() || "Fudge isn't installed.")
  await $.process.run(['/usr/bin/pbcopy'], { stdin: ran.stdout.trim() })
  $.ui.toast(`Copied, paste it into a terminal: ${ran.stdout.trim()}`)
}
