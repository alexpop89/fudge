import type { ConfigRow, EngineInterface } from 'claude-code'

import { chooseSide, saveSetting, toggleSettings } from './actions'
import { parts } from './parts'
import type { Side } from './settings'
import { FIELDS } from './settings'

// What ⚙ Settings opens: each of the plugin's /config options, changed in place. Labels, help and current values
// come from Claude Code's own settings, so they read exactly as /config shows them.

const ANCHOR = 'older_refresh_seconds' // a field name only Fudge has, to tell which plugin key prefix is Fudge's

export async function options($: EngineInterface, e: any): Promise<JSX.Element> {
  const { Box, Text, Input, press, header, gap } = parts($, e)
  const rows = ours(await $.config.list())
  const side = (one: ConfigRow) => (
    <Box key="choices" flexDirection="row" gap={2}>
      {(one.options ?? []).map(choice => press(`side:${choice}`, () => chooseSide($, one.key, choice as Side),
        choice === one.value ? <Text bold color="success">● {title(choice)}</Text> : <Text color="subtle">○ {title(choice)}</Text>))}
    </Box>
  )
  const number = (one: ConfigRow) => (
    <Input key={`setting:${one.key}`} value={String(one.value)} submitLabel="save" onSubmit={(text: string) => saveSetting($, one.key, text)} />
  )
  return (
    <Box flexDirection="column">
      {header('Settings', { key: 'settings:close', onPress: () => toggleSettings($) })}
      {gap('gap:top')}
      {rows.map(one => (
        <Box key={one.key} flexDirection="column" marginBottom={1}>
          <Text bold>{one.label}</Text>
          {one.kind === 'choice' ? side(one) : number(one)}
          {one.description ? <Text color="subtle">{one.description}</Text> : null}
        </Box>
      ))}
      <Text color="subtle">Type a number and press Enter to save it. All of this lives in your Claude Code settings, the same as /config.</Text>
    </Box>
  )
}

// Fudge's rows, in plugin.json's order, whatever prefix this install gives them (`fudge.`, `fudge@fudge.`).
function ours(all: ConfigRow[]): ConfigRow[] {
  const anchor = all.find(one => one.key.endsWith(`.${ANCHOR}`))
  const prefix = anchor ? anchor.key.slice(0, -ANCHOR.length) : null
  return prefix === null ? [] : FIELDS.flatMap(field => all.filter(one => one.key === prefix + field))
}

function title(word: string): string {
  return word.charAt(0).toUpperCase() + word.slice(1)
}
