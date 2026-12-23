import type { PluginOptions } from 'claude-code'

// The pane's options, set from its ⚙ or in /config. plugin.json's userConfig holds each one's default, what it does
// and its floor (`min`), which Claude Code enforces: a value below it stops the module loading, naming the field.

export type Side = 'right' | 'bottom'

export type Settings = {
  side: Side
  // F-PARK-027: plugin.json's description of each says automatic parking needs a terminal that reports focus
  parkAfterSeconds: number
  parkIdleAfterSeconds: number
  olderRefreshSeconds: number
  olderTimeoutSeconds: number
  pollSeconds: number
  terminalQuerySeconds: number
}

// The userConfig fields, as plugin.json names them; the pane's ⚙ lists these rows of /config, in this order.
export const FIELDS = ['side', 'park_after_seconds', 'park_idle_after_seconds', 'older_refresh_seconds', 'older_timeout_seconds', 'poll_seconds', 'terminal_query_seconds'] as const

let current: Settings | null = null

export function configure(options: PluginOptions): void {
  const number = (name: (typeof FIELDS)[number]) => Number(options[name])
  current = {
    side: options.side as Side, // one of plugin.json's `options`: Claude Code treats anything else as unset
    parkAfterSeconds: number('park_after_seconds'),
    parkIdleAfterSeconds: number('park_idle_after_seconds'),
    olderRefreshSeconds: number('older_refresh_seconds'),
    olderTimeoutSeconds: number('older_timeout_seconds'),
    pollSeconds: number('poll_seconds'),
    terminalQuerySeconds: number('terminal_query_seconds'),
  }
}

export function settings(): Settings {
  if (current === null) throw new Error('fudge: settings read before register configured them')
  return current
}
