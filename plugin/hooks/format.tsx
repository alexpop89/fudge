import type { Limit } from '../types'

// Plain formatting for the Fudge pane: the same ages, times and usage bar as Fudge's other panels.

const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

export function usageRows(Text: any, limit: Limit, columns: number, now: number): JSX.Element[] {
  const room = Math.max(8, columns - 18)
  const filled = Math.round((room * Math.min(limit.percent, 100)) / 100)
  const tone = limit.runs_out_at || limit.percent >= 90 ? 'error' : limit.percent >= 70 ? 'warning' : 'success'
  const rows = [
    <Text key={`${limit.label}:bar`}>{limit.label.padEnd(11).slice(0, 11)}<Text color={tone}>{'█'.repeat(filled)}</Text><Text color="subtle">{'░'.repeat(room - filled)}</Text> {Math.round(limit.percent)}%</Text>,
    <Text key={`${limit.label}:reset`} color="subtle">resets {when(limit.resets_at)} · in {countdown(limit.resets_at - now)}</Text>,
  ]
  return limit.runs_out_at ? [...rows, <Text key={`${limit.label}:warn`} color="error">at this rate, runs out {when(limit.runs_out_at)}</Text>] : rows
}

export function clip(text: string, room: number): string {
  return text.length > room ? `${text.slice(0, room - 1)}…` : text
}

export function age(epochSeconds: number, now: number): string {
  const seconds = Math.max(0, now - epochSeconds)
  const unit = ([[86400, 'd'], [3600, 'h'], [60, 'm']] as const).find(([size]) => seconds >= size)
  return unit ? `${Math.floor(seconds / unit[0])}${unit[1]}` : 'now'
}

export function countdown(seconds: number): string {
  const left = Math.max(0, Math.floor(seconds))
  const [days, hours, minutes] = [Math.floor(left / 86400), Math.floor((left % 86400) / 3600), Math.floor((left % 3600) / 60)]
  return days ? `${days}d ${hours}h` : hours ? `${hours}h ${minutes}m` : `${minutes}m`
}

export function when(epochSeconds: number): string {
  const date = new Date(epochSeconds * 1000)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${DAYS[date.getDay()]} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}
