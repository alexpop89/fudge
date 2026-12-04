import type { EngineInterface } from 'claude-code'

// What Fudge asks Claude Code to watch, relative to your home folder. A change to any of them wakes the Fudge in
// the tab in front at once (register.tsx). These are where Fudge's own parts and Claude Code keep them, not choices.
const WATCHED = [
  '.cache/claude-projects/status', // each session's status and background agents, written by the status hook
  '.cache/claude-projects/seen', // when each conversation was last looked at: what clears Finished
  '.cache/claude-projects/tabs', // which split shows Fudge, who runs in each split, which split has focus
  '.claude/.usage-cache.json', // plan usage, written by the status line
  '.local/state/claude-projects/pins.json', // pins, from any Fudge
]

export async function watched($: EngineInterface): Promise<string[]> {
  const home = (await $.env.get('HOME')) ?? ''
  return WATCHED.map(path => `${home}/${path}`)
}
