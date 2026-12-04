import type { EngineInterface } from 'claude-code'

// The folder every Fudge on this Mac shares its tab records in, and reading one of its files.

const TABS = '.cache/claude-projects/tabs'

export async function tabsDir($: EngineInterface): Promise<string> {
  return `${(await $.env.get('HOME')) ?? ''}/${TABS}`
}

export async function readJson<T>($: EngineInterface, path: string): Promise<T | null> {
  try {
    return JSON.parse(String(await $.fs.read(path))) as T
  } catch {
    return null // not written yet, or being replaced right now
  }
}

// A name safe for a file: tmux and WezTerm ids carry `%`, `$`, `@` and socket paths.
export function fileSafe(text: string): string {
  return text.replace(/[^A-Za-z0-9-]/g, '-')
}
