import type { EngineInterface } from 'claude-code'

import { togglePin } from './actions'

// What every Fudge view in the pane is drawn with: its header, a row with its figures on the right, a whole-row
// press (the terminal draws a plain Button as just its text, colours kept), the pin toggle at a row's end, and a
// blank row between sections.

export function parts($: EngineInterface, e: any) {
  const { Box, Text, Button, Input } = $.ui.resolve(e)
  const row = (key: string, left: JSX.Element, ...right: JSX.Element[]) => (
    <Box key={key} flexDirection="row">
      <Box flexGrow={1} flexShrink={1}>{left}</Box>
      <Box flexShrink={0} flexDirection="row" gap={1}>{right}</Box>
    </Box>
  )
  const press = (key: string, onPress: () => unknown, ...content: (JSX.Element | string)[]) => (
    <Button key={key} plain onPress={onPress}>{content}</Button>
  )
  const pinToggle = (conversation: string | undefined, pinned: boolean) => conversation ? (
    <Button key={`pin:${conversation}`} plain onPress={() => togglePin($, conversation, !pinned)}>
      <Text color={pinned ? 'text' : 'subtle'}>{pinned ? '⚲' : '·'}</Text>
    </Button>
  ) : <Text> </Text>
  // The top line of the pane: ✕ and the title at the left, anything else at the right.
  const header = (title: string, close: { key: string; onPress: () => unknown }, ...right: JSX.Element[]) => (
    <Box key="header" flexDirection="row">
      <Box flexGrow={1} flexShrink={1} flexDirection="row" gap={1}>
        <Button key={close.key} label="✕" onPress={close.onPress} />
        <Text bold>{title}</Text>
      </Box>
      <Box flexShrink={0} flexDirection="row">{right}</Box>
    </Box>
  )
  const gap = (key: string) => <Text key={key}> </Text>
  return { Box, Text, Button, Input, row, press, pinToggle, header, gap }
}
