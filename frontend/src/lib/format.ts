// Display helpers. Times are shown in the browser's time zone with its short name.

const wholeNumber = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 })
const oneDecimal = new Intl.NumberFormat('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 })

/** "1,003 mi"; one decimal between 0 and 10 miles ("2.5 mi"); "0 mi". */
export function formatMiles(miles: number): string {
  const short = miles > 0 && miles < 10
  return `${short ? oneDecimal.format(miles) : wholeNumber.format(miles)} mi`
}

/** Whole pounds with grouping: "35,000 lb". */
export function formatPounds(pounds: number): string {
  return `${wholeNumber.format(pounds)} lb`
}

/** "14 h 11 m", "45 m", "0 m". Rounded to the nearest minute. */
export function formatDuration(seconds: number): string {
  const totalMinutes = Math.max(0, Math.round(seconds / 60))
  const hours = Math.floor(totalMinutes / 60)
  const minutes = totalMinutes % 60
  if (hours === 0) return `${minutes} m`
  return `${hours} h ${String(minutes).padStart(2, '0')} m`
}

/** "Sat, Dec 19, 6:00 AM MST" in the browser's (or the given) time zone. */
export function formatDateTime(iso: string, timeZone?: string): string {
  return new Intl.DateTimeFormat('en-US', {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
    timeZone,
  }).format(new Date(iso))
}

/** A forecast hour (unix seconds) on the heatmap slider: "+6 h · Sat 12:00 MST", 24-hour clock. */
export function formatForecastHour(hour: number, unixSeconds: number, timeZone?: string): string {
  const time = new Intl.DateTimeFormat('en-US', {
    weekday: 'short',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
    timeZoneName: 'short',
    timeZone,
  }).format(new Date(unixSeconds * 1000))
  return `+${hour} h · ${time.replace(',', '')}`
}

const pad = (n: number) => String(n).padStart(2, '0')

/** The next whole hour after `now`, as a datetime-local value ("2026-12-19T06:00"), in local time. */
export function nextWholeHourInput(now: Date = new Date()): string {
  const next = new Date(now)
  next.setMinutes(0, 0, 0)
  next.setHours(next.getHours() + 1)
  return `${next.getFullYear()}-${pad(next.getMonth() + 1)}-${pad(next.getDate())}T${pad(next.getHours())}:${pad(next.getMinutes())}`
}

/**
 * A datetime-local value ("2026-12-19T06:00"), read as the browser's local time, as ISO 8601
 * with the browser's offset at that moment: "2026-12-19T06:00:00-07:00". Null if not valid.
 */
export function localInputToIso(value: string): string | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(value)
  if (!match) return null
  const [year, month, day, hour, minute, second] = match.slice(1).map((part) => Number(part ?? 0))
  const date = new Date(year, month - 1, day, hour, minute, second)
  if (Number.isNaN(date.getTime())) return null
  const offset = -date.getTimezoneOffset()
  const sign = offset >= 0 ? '+' : '-'
  const abs = Math.abs(offset)
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}` +
    `${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`
  )
}
