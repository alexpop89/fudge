import { atom, read, update } from 'claude-code'
import type { EngineInterface } from 'claude-code'

// Fudge's list scrolls under its usage, which stays on the bottom rows. Claude Code scrolls a pane's body as one
// piece, so Fudge draws exactly as tall as the body (leaving the engine nothing to scroll) and moves its own window
// over the list instead: every line of it is one row, and the wheel or a page key over it arrives as `ui.scroll`.

// The engine lists the state each file touches, so each file declares the slots it uses (same key, same slot).
const listOffset = atom({ plugin: 'fudge', key: 'listOffset' } as const, 0)

type $ = EngineInterface

let room = { rows: 0, max: 0 } // the list's window as last drawn: how many rows it shows, and how far it scrolls

export async function scrolled($: $, e: any, lines: JSX.Element[], footer: JSX.Element[]): Promise<JSX.Element> {
  const { Box } = $.ui.resolve(e)
  const height = bodyHeight(e, lines.length + footer.length)
  const rows = Math.max(1, height - footer.length)
  room = { rows, max: Math.max(0, lines.length - rows) }
  const offset = Math.min(await read($, listOffset), room.max)
  const one = (line: JSX.Element, at: number) => <Box key={`line:${at}`} height={1} overflow="hidden" flexDirection="column">{line}</Box>
  return (
    <Box flexDirection="column" height={height}>
      <Box key="list" flexDirection="column" height={rows}>{lines.slice(offset, offset + rows).map((line, index) => one(line, offset + index))}</Box>
      {footer.map((line, index) => one(line, lines.length + index))}
    </Box>
  )
}

// The pane fills its body, so the usage sits at the bottom however short the list; the band above the prompt
// takes what the list needs, up to what it may.
function bodyHeight(e: any, wanted: number): number {
  return typeof e.props.maxRows === 'number' ? Math.min(e.props.maxRows, wanted) : (e.props.scroll?.bodyRows ?? wanted)
}

// The wheel or a scroll key over the list moves Fudge's window by `e.by`. Over the usage it does nothing, and a
// tree the engine can scroll itself (the settings) is the engine's.
export async function scrollList($: $, e: any, next: (e: any) => Promise<any>): Promise<any> {
  if (e.contentRows > e.bodyRows) return next(e)
  await update($, listOffset, at => nextOffset(at, e, room))
  return {}
}

type Tick = { by: number; pointer?: { row: number } }

// Where a tick leaves the list's window: `by` rows on, within the list, and nowhere for a tick over the usage.
export function nextOffset(at: number, tick: Tick, window: { rows: number; max: number }): number {
  const overList = tick.pointer === undefined || (tick.pointer.row >= 0 && tick.pointer.row < window.rows)
  const from = Math.min(at, window.max) // the list may have shrunk since the window last moved
  return overList ? Math.max(0, Math.min(from + tick.by, window.max)) : at
}
