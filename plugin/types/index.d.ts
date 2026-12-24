export type Agent = { type: string; description: string; started: number; parked: boolean }

export type Session = {
  id: string
  name: string
  status: string
  since: number | null
  pinned: boolean
  conversation?: string
  updated?: number
  parked?: boolean // Fudge ended its process: a `closed` row, listed until it is opened again (not Agent.parked)
  seen?: number // your last look, in epoch seconds: on idle, done and parked rows
  background?: boolean // Claude Code runs it in the background, with no terminal of its own: Fudge won't close it
  agents: Agent[]
}

export type Project = { key: string; label: string; path: string; sessions: Session[] }

export type Limit = { label: string; percent: number; resets_at: number; runs_out_at: number | null }

export type Snapshot = {
  at: number
  projects: Project[]
  usage: { as_of: number; limits: Limit[] } | null
  iterm_panel?: boolean // whether the Fudge iTerm2 script is running (the field keeps its old name: older copies read it)
  can_park?: boolean // whether the installed fudge takes `--park`; an older one sends nothing
}

// A conversation that isn't open or pinned, as `fudge --history` lists it; `updated` is its transcript's last write.
export type Older = { id: string; title: string; prompt: string; label: string; path: string; updated: number }

export type History = { at: number; conversations: Older[]; total: number }

declare module 'claude-code' {
  interface PluginState {
    fudge: {
      snapshot: Shaped<Snapshot | null>
      problem: string
      collapsed: Shaped<string[]>
      history: Shaped<History | null>
      olderOpen: boolean
      olderQuery: string
      olderProblem: string
      settingsOpen: boolean
      inBand: boolean
      shownSince: number | null
      decided: boolean
      joined: boolean
      front: string | null
      listOffset: number
      knowsFocus: boolean
      focused: boolean | null
    }
  }
}
