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

// True when the resume command is on the clipboard.
export async function copyResume($: $, id: string): Promise<boolean> {
  const ran = await runFudge($, ['--resume', id])
  if (ran?.exitCode === 0) return offer($, ran.stdout.trim())
  $.ui.toast(ran?.stderr.trim() || "Fudge isn't installed.")
  return false
}

// Shows the command, copied where it can be: pbcopy is macOS's, so elsewhere it is shown to be typed.
async function offer($: $, command: string): Promise<boolean> {
  const copied = await $.process.run(['/usr/bin/pbcopy'], { stdin: command }).then(ran => ran.exitCode === 0, () => false)
  $.ui.toast(copied ? `Copied, paste it into a terminal: ${command}` : `Run this in a terminal: ${command}`)
  return copied
}
