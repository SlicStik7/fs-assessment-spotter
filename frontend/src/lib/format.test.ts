import { describe, expect, it } from 'vitest'
import { formatDateTime, formatDuration, formatForecastHour, formatMiles, localInputToIso, nextWholeHourInput } from './format.ts'

// vite.config.ts runs the tests in America/Denver (UTC−7 in winter, UTC−6 in summer).

const spaces = (text: string) => text.replace(/\s/g, ' ')

describe('formatDuration', () => {
  it('shows hours and zero-padded minutes', () => {
    expect(formatDuration(51_060)).toBe('14 h 11 m')
    expect(formatDuration(88_888)).toBe('24 h 41 m')
    expect(formatDuration(3_600)).toBe('1 h 00 m')
  })

  it('shows minutes alone under an hour and rounds to the nearest minute', () => {
    expect(formatDuration(0)).toBe('0 m')
    expect(formatDuration(2_700)).toBe('45 m')
    expect(formatDuration(3_599.6)).toBe('1 h 00 m')
    expect(formatDuration(89)).toBe('1 m')
  })
})

describe('formatMiles', () => {
  it('uses whole miles with grouping from 10 miles up', () => {
    expect(formatMiles(1003.1)).toBe('1,003 mi')
    expect(formatMiles(25)).toBe('25 mi')
  })

  it('uses one decimal for short distances, but not for zero', () => {
    expect(formatMiles(2.54)).toBe('2.5 mi')
    expect(formatMiles(0)).toBe('0 mi')
  })
})

describe('formatDateTime', () => {
  it('shows the time in the given zone with its short name', () => {
    expect(spaces(formatDateTime('2026-12-19T06:00:00Z', 'America/Denver'))).toBe('Fri, Dec 18, 11:00 PM MST')
    expect(spaces(formatDateTime('2026-12-19T06:00:00Z', 'America/Chicago'))).toBe('Sat, Dec 19, 12:00 AM CST')
  })

  it('defaults to the local zone', () => {
    expect(spaces(formatDateTime('2026-12-19T06:00:00Z'))).toBe('Fri, Dec 18, 11:00 PM MST')
  })
})

describe('formatForecastHour', () => {
  const noonInDenver = Date.UTC(2026, 11, 19, 19) / 1000

  it('shows the offset, weekday, 24-hour time and zone', () => {
    expect(formatForecastHour(6, noonInDenver)).toBe('+6 h · Sat 12:00 MST')
    expect(formatForecastHour(0, noonInDenver + 12 * 3600)).toBe('+0 h · Sun 00:00 MST')
  })

  it('uses a given time zone', () => {
    expect(formatForecastHour(6, noonInDenver, 'America/Chicago')).toBe('+6 h · Sat 13:00 CST')
  })
})

describe('nextWholeHourInput', () => {
  it('rounds up to the next whole hour in local time', () => {
    expect(nextWholeHourInput(new Date(2026, 11, 18, 9, 41, 30))).toBe('2026-12-18T10:00')
  })

  it('moves on an hour when already on the hour', () => {
    expect(nextWholeHourInput(new Date(2026, 11, 18, 9, 0, 0))).toBe('2026-12-18T10:00')
  })

  it('rolls over midnight and the year', () => {
    expect(nextWholeHourInput(new Date(2026, 11, 31, 23, 30))).toBe('2027-01-01T00:00')
  })
})

describe('localInputToIso', () => {
  it("adds the browser's offset for that date", () => {
    expect(localInputToIso('2026-12-19T06:00')).toBe('2026-12-19T06:00:00-07:00')
    expect(localInputToIso('2026-07-04T06:00')).toBe('2026-07-04T06:00:00-06:00')
  })

  it('names the same instant as the local time', () => {
    const iso = localInputToIso('2026-12-19T06:00')!
    expect(new Date(iso).toISOString()).toBe('2026-12-19T13:00:00.000Z')
  })

  it('accepts seconds', () => {
    expect(localInputToIso('2026-12-19T06:00:30')).toBe('2026-12-19T06:00:30-07:00')
  })

  it('returns null for an empty or malformed value', () => {
    expect(localInputToIso('')).toBeNull()
    expect(localInputToIso('2026-12-19')).toBeNull()
    expect(localInputToIso('tomorrow 6am')).toBeNull()
  })
})
