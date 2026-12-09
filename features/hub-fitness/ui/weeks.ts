// Calendar dates and ISO weeks. Dates are Europe/Vilnius calendar dates as
// "YYYY-MM-DD" strings; weeks are ISO weeks "YYYY-Www", Monday first. All arithmetic is in UTC
// on the date string, so the browser's own time zone never shifts a day. Dates are written by the
// Hub kit's `formatDate`, so Fitness keeps no month names of its own.
import { formatDate } from '@homehub/sdk'

export const TZ = 'Europe/Vilnius'

const DOW = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'] as const
const DOW_LONG = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'] as const

/** Today's date in Vilnius ("2026-11-25"). */
export function todayIso(now: Date = new Date()): string {
  // en-CA formats as YYYY-MM-DD.
  return new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' }).format(now)
}

function toUtc(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(Date.UTC(y ?? 1970, (m ?? 1) - 1, d ?? 1))
}

function fromUtc(d: Date): string {
  return d.toISOString().slice(0, 10)
}

export function isIsoDate(s: string | null | undefined): s is string {
  if (!s || !/^\d{4}-\d{2}-\d{2}$/.test(s)) return false
  return fromUtc(toUtc(s)) === s
}

export function addDays(iso: string, n: number): string {
  const d = toUtc(iso)
  d.setUTCDate(d.getUTCDate() + n)
  return fromUtc(d)
}

/** ISO weekday, 1 = Monday … 7 = Sunday. */
export function weekday(iso: string): number {
  const w = toUtc(iso).getUTCDay()
  return w === 0 ? 7 : w
}

export function dayShort(iso: string): string {
  return DOW[weekday(iso) - 1] ?? ''
}

export function dayLong(iso: string): string {
  return DOW_LONG[weekday(iso) - 1] ?? ''
}

export const WEEKDAY_SHORT = DOW

/** "Wed 25 Nov". */
export function dateLabel(iso: string): string {
  return formatDate(iso, 'day')
}

/** "25 Nov" (the year is never written: the week or the caption around it says it). */
export function dayMonth(iso: string): string {
  return formatDate(iso, 'medium').replace(/ \d{4}$/, '')
}

/** "25 Nov 2026". */
export function longDate(iso: string): string {
  return formatDate(iso, 'medium')
}

/** "25 November 2026", for captions. */
export function fullDate(iso: string): string {
  return formatDate(iso, 'long')
}

/** Where fetched shop prices come from: "Maxima price, checked
 * 30 Nov 2026"; `many` for a cost made of several ("Maxima prices, checked …"). */
export function checkedAt(shop: string, iso: string, many = false): string {
  return `${shop} ${many ? 'prices' : 'price'}, checked ${longDate(iso)}`
}

/** Day of the month as a number. */
export function dayOfMonth(iso: string): number {
  return toUtc(iso).getUTCDate()
}

/* ------------------------------------------------------------------------ weeks */

const WEEK_RE = /^(\d{4})-W(\d{2})$/

/** The ISO week of a date: "2026-W48". */
export function weekOf(iso: string): string {
  const d = toUtc(iso)
  const day = weekday(iso)
  d.setUTCDate(d.getUTCDate() + 4 - day) // the Thursday decides the year
  const year = d.getUTCFullYear()
  const jan1 = Date.UTC(year, 0, 1)
  const week = Math.floor((d.getTime() - jan1) / 86_400_000 / 7) + 1
  return `${year}-W${String(week).padStart(2, '0')}`
}

/** Monday of an ISO week, or null for a malformed one ("2026-W60", "2026-49"). */
export function mondayOf(week: string): string | null {
  const m = WEEK_RE.exec(week)
  if (!m) return null
  const year = Number(m[1])
  const n = Number(m[2])
  if (n < 1 || n > 53) return null
  // Monday of week 1 = the Monday on or before 4 January.
  const jan4 = `${year}-01-04`
  const monday = addDays(addDays(jan4, 1 - weekday(jan4)), (n - 1) * 7)
  return weekOf(monday) === week ? monday : null
}

export function isWeek(s: string | null | undefined): s is string {
  return !!s && mondayOf(s) !== null
}

/** The 7 dates of a week, Monday first. */
export function weekDates(week: string): string[] {
  const monday = mondayOf(week)
  if (!monday) return []
  return Array.from({ length: 7 }, (_, i) => addDays(monday, i))
}

export function shiftWeek(week: string, n: number): string {
  const monday = mondayOf(week)
  return monday ? weekOf(addDays(monday, n * 7)) : week
}

/** Weeks from a to b (b − a). */
export function weeksBetween(a: string, b: string): number {
  const ma = mondayOf(a)
  const mb = mondayOf(b)
  if (!ma || !mb) return 0
  return Math.round((toUtc(mb).getTime() - toUtc(ma).getTime()) / (7 * 86_400_000))
}

export function weekNumber(week: string): number {
  return Number(week.slice(6))
}

/** "Week 49: 30 Nov – 6 Dec". */
export function weekLabel(week: string): string {
  const dates = weekDates(week)
  if (!dates.length) return week
  return `Week ${weekNumber(week)}: ${dayMonth(dates[0] as string)} – ${dayMonth(dates[6] as string)}`
}

/** "Week 49". */
export function weekShort(week: string): string {
  return `Week ${weekNumber(week)}`
}

/** The default week of Meals and Shopping: this week Mon–Fri, next week on Sat and Sun. */
export function defaultWeek(today: string): string {
  const week = weekOf(today)
  return weekday(today) >= 6 ? shiftWeek(week, 1) : week
}

export type WeekBounds = { first: string; last: string }

/** Bounds before the server has said: this week to 4 weeks ahead. */
export function fallbackBounds(today: string): WeekBounds {
  const week = weekOf(today)
  return { first: week, last: shiftWeek(week, 4) }
}

export function clampWeek(week: string, bounds: WeekBounds): string {
  if (weeksBetween(bounds.first, week) < 0) return bounds.first
  if (weeksBetween(week, bounds.last) < 0) return bounds.last
  return week
}

/**
 * The week a URL asks for: no `week` = the default; a malformed one = the default, fixed in
 * the URL; one outside the bounds = the nearest bound, fixed. `fixed` is the corrected value or null.
 */
export function readWeek(param: string | null, today: string, bounds: WeekBounds | null): { week: string; fixed: string | null } {
  const fallback = defaultWeek(today)
  if (param === null) {
    const week = bounds ? clampWeek(fallback, bounds) : fallback
    return { week, fixed: null }
  }
  if (!isWeek(param)) {
    const week = bounds ? clampWeek(fallback, bounds) : fallback
    return { week, fixed: week }
  }
  if (!bounds) return { week: param, fixed: null }
  const week = clampWeek(param, bounds)
  return { week, fixed: week === param ? null : week }
}

/* ------------------------------------------------------------------------- days */

/** Days of a week to shop for (`days=1-7` or `days=4,5,6,7`); null when the text is not valid. */
export function parseDays(text: string | null): number[] | null {
  if (!text) return null
  const range = /^([1-7])-([1-7])$/.exec(text)
  if (range) {
    const a = Number(range[1])
    const b = Number(range[2])
    if (a > b) return null
    return Array.from({ length: b - a + 1 }, (_, i) => a + i)
  }
  if (!/^[1-7](,[1-7])*$/.test(text)) return null
  const days = [...new Set(text.split(',').map(Number))].sort((x, y) => x - y)
  return days
}

/** A contiguous run as "4-7", else "1,3,5". */
export function formatDays(days: number[]): string {
  const sorted = [...new Set(days)].sort((a, b) => a - b)
  if (sorted.length > 1 && sorted.every((d, i) => i === 0 || d === (sorted[i - 1] as number) + 1))
    return `${sorted[0]}-${sorted[sorted.length - 1]}`
  return sorted.join(',')
}

/** "Mon–Sun", "Thu–Sun", "Mon, Wed, Fri". */
export function daysLabel(days: number[]): string {
  const sorted = [...new Set(days)].sort((a, b) => a - b)
  if (sorted.length === 0) return 'No days'
  const name = (d: number) => DOW[d - 1] ?? ''
  if (sorted.length === 1) return name(sorted[0] as number)
  const contiguous = sorted.every((d, i) => i === 0 || d === (sorted[i - 1] as number) + 1)
  if (contiguous) return `${name(sorted[0] as number)}–${name(sorted[sorted.length - 1] as number)}`
  return sorted.map(name).join(', ')
}

/** The default shopping days (3.7 step 0): today..Sunday this week, all 7 for a future week. */
export function defaultDays(week: string, today: string): number[] {
  const thisWeek = weekOf(today)
  if (week === thisWeek) {
    const from = weekday(today)
    return Array.from({ length: 8 - from }, (_, i) => from + i)
  }
  return [1, 2, 3, 4, 5, 6, 7]
}
