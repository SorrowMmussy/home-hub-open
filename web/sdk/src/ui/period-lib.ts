// The period in the URL: `?m=2026-10`, `?y=2026`, `?all=1` and `?from=…&to=…`; the current month is the bare
// URL. Plain functions of the query and "today", so the bar, the pages and the tests read it the same way.
import { formatDate } from './format'

/* --------------------------------------------------------------------- dates */

/** Two calendar days, `YYYY-MM-DD`, both included. */
export type DateRange = { from: string; to: string }

const pad = (n: number): string => String(n).padStart(2, '0')

/** `YYYY-MM-DD` from the local calendar fields of a date. */
export function toIsoDate(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

/** The whole calendar month. `monthIndex` is 0-based and may overflow (-1 is December before). */
export function monthRange(year: number, monthIndex: number): DateRange {
  const first = new Date(year, monthIndex, 1)
  const last = new Date(year, monthIndex + 1, 0)
  return { from: toIsoDate(first), to: toIsoDate(last) }
}

const ISO = /^\d{4}-\d{2}-\d{2}$/

function isIsoDate(value: string): boolean {
  if (!ISO.test(value)) return false
  const [y, m, d] = value.split('-').map(Number) as [number, number, number]
  const date = new Date(y, m - 1, d)
  return date.getFullYear() === y && date.getMonth() === m - 1 && date.getDate() === d
}

/** True when both dates are real ISO dates and `from` is not after `to`. */
export function isValidRange(from: string, to: string): boolean {
  return isIsoDate(from) && isIsoDate(to) && from <= to
}

/** "Nov" for `2026-11`: the kit's own three letters ("Sep", never "Sept"). */
export function monthShort(key: string): string {
  return formatDate(`${key}-01`, 'month-axis')
}

/** "November 2026" for `2026-11`. */
export function monthLong(key: string): string {
  return formatDate(`${key}-01`, 'month')
}

/**
 * "Nov 2026" for `2026-11`: the name of a month button that shows "Nov". A name starts with the words on
 * screen, so a person who speaks to the page can say what they see (WCAG 2.5.3, label in name).
 */
export function monthName(key: string): string {
  return formatDate(`${key}-01`, 'month-short')
}

/** "1 Nov 2026 to 15 Nov 2026" (or one date when both ends are the same day). */
export function rangeLabel(range: DateRange): string {
  const a = formatDate(range.from, 'medium')
  const b = formatDate(range.to, 'medium')
  return a === b ? a : `${a} to ${b}`
}

/* -------------------------------------------------------------------- period */

/** What a time-based page shows: one month, a whole year, all time, or a date range. */
export type Period =
  | { kind: 'month'; month: string }
  | { kind: 'year'; year: number }
  | { kind: 'all' }
  | { kind: 'range'; from: string; to: string }

export type PeriodMode = Period['kind']

/** The modes a page offers, and how many months after this one it may show (a plan page: 12). */
export type PeriodRules = { modes: readonly PeriodMode[]; ahead: number }

const MONTH = /^(\d{4})-(0[1-9]|1[0-2])$/
const YEAR = /^\d{4}$/
/** Query keys that belong to the period; everything else in the URL is left alone. */
export const PERIOD_KEYS = ['m', 'y', 'all', 'from', 'to'] as const
/** "All" starts here: older than anything a module holds. */
export const ALL_FROM = '2000-01-01'

/** `YYYY-MM` of the month `today` is in. */
export function currentMonth(today: Date): string {
  return `${today.getFullYear()}-${pad(today.getMonth() + 1)}`
}

/** The month `delta` months after `key` (before, when negative), across years. */
export function shiftMonth(key: string, delta: number): string {
  const i = Number(key.slice(0, 4)) * 12 + Number(key.slice(5, 7)) - 1 + delta
  return `${String(Math.floor(i / 12)).padStart(4, '0')}-${String((i % 12) + 1).padStart(2, '0')}`
}

/** The latest month a page may show. */
export function latestMonth(rules: PeriodRules, today: Date): string {
  return shiftMonth(currentMonth(today), rules.ahead)
}

export function isAllowedMonth(key: string, rules: PeriodRules, today: Date): boolean {
  return key <= latestMonth(rules, today)
}

/** The 12 `YYYY-MM` keys of a year. */
export function yearMonths(year: number): string[] {
  return Array.from({ length: 12 }, (_, i) => `${year}-${pad(i + 1)}`)
}

/** The latest month of `year` the page allows, never in the future unless the page plans ahead. */
function lastMonthOf(year: number, rules: PeriodRules, today: Date, planAhead = false): string {
  const cap = planAhead ? latestMonth(rules, today) : currentMonth(today)
  const dec = `${year}-12`
  return dec < cap ? dec : cap
}

/**
 * The period a page can show for any period: a month is clamped to the latest allowed month, a
 * year becomes the latest month of that year (not in the future) where there is no Year mode,
 * and All or a range becomes the current month where the page does not offer them.
 */
export function fitPeriod(period: Period, rules: PeriodRules, today: Date): Period {
  const has = (mode: PeriodMode) => rules.modes.includes(mode)
  const latest = latestMonth(rules, today)
  const here: Period = { kind: 'month', month: currentMonth(today) }
  switch (period.kind) {
    case 'month':
      return { kind: 'month', month: period.month > latest ? latest : period.month }
    case 'year': {
      const maxYear = Number(currentMonth(today).slice(0, 4))
      const year = Math.min(period.year, maxYear)
      return has('year') ? { kind: 'year', year } : { kind: 'month', month: lastMonthOf(year, rules, today) }
    }
    case 'all':
      return has('all') ? period : here
    case 'range':
      return has('range') ? period : here
  }
}

/**
 * Reads the period from the URL (`?m=`, `?y=`, `?all=1`, `?from=&to=`) and corrects it to what the
 * page allows. `fixed` is the corrected query (other parameters kept) when the URL has to be
 * rewritten, so the address always matches what is shown; null when it is already right.
 */
export function readPeriod(
  params: URLSearchParams,
  rules: PeriodRules,
  today: Date,
): { period: Period; fixed: URLSearchParams | null } {
  const m = params.get('m')
  const y = params.get('y')
  const all = params.get('all')
  const from = params.get('from')
  const to = params.get('to')
  let asked: Period | null = null
  if (m !== null) asked = MONTH.test(m) ? { kind: 'month', month: m } : null
  else if (y !== null) asked = YEAR.test(y) ? { kind: 'year', year: Number(y) } : null
  else if (all !== null) asked = all === '1' ? { kind: 'all' } : null
  else if (from !== null || to !== null)
    asked = from !== null && to !== null && isValidRange(from, to) ? { kind: 'range', from, to } : null
  const anyPeriodKey = PERIOD_KEYS.some((k) => params.has(k))
  if (!anyPeriodKey) return { period: { kind: 'month', month: currentMonth(today) }, fixed: null }
  const period = fitPeriod(asked ?? { kind: 'month', month: currentMonth(today) }, rules, today)
  const fixed = withPeriod(params, period, today)
  return { period, fixed: fixed.toString() === params.toString() ? null : fixed }
}

/** The query for a period. The current month is the bare URL (no query). */
export function periodParams(period: Period, today: Date): Record<string, string> {
  switch (period.kind) {
    case 'month':
      return period.month === currentMonth(today) ? {} : { m: period.month }
    case 'year':
      return { y: String(period.year) }
    case 'all':
      return { all: '1' }
    case 'range':
      return { from: period.from, to: period.to }
  }
}

/** `params` with its period keys replaced by `period`'s; other keys keep their place. */
export function withPeriod(params: URLSearchParams, period: Period, today: Date): URLSearchParams {
  const next = new URLSearchParams()
  for (const [k, v] of params) if (!(PERIOD_KEYS as readonly string[]).includes(k)) next.append(k, v)
  for (const [k, v] of Object.entries(periodParams(period, today))) next.set(k, v)
  return next
}

/** The days a period covers, for an API query. All time ends today. */
export function periodRange(period: Period, today: Date): DateRange {
  switch (period.kind) {
    case 'month': {
      const [y, m] = period.month.split('-').map(Number) as [number, number]
      return monthRange(y, m - 1)
    }
    case 'year':
      return { from: `${period.year}-01-01`, to: `${period.year}-12-31` }
    case 'all':
      return { from: ALL_FROM, to: toIsoDate(today) }
    case 'range':
      return { from: period.from, to: period.to }
  }
}

/** "November 2026", "2026", "All time", "1 Jan 2026 to 31 Mar 2026": names, titles, the announcement. */
export function periodLabel(period: Period): string {
  switch (period.kind) {
    case 'month':
      return monthLong(period.month)
    case 'year':
      return String(period.year)
    case 'all':
      return 'All time'
    case 'range':
      return rangeLabel(period)
  }
}

/**
 * The short form for the phone's period button, so the row fits 390px: "Nov 2026", "2026",
 * "All time", "1 Nov to 14 Dec" (a range day carries its year when it is not this year's).
 */
export function periodShortLabel(period: Period, today: Date): string {
  switch (period.kind) {
    case 'month':
      return monthName(period.month)
    case 'range': {
      const a = formatDate(period.from, 'short', { now: today })
      const b = formatDate(period.to, 'short', { now: today })
      return a === b ? a : `${a} to ${b}`
    }
    default:
      return periodLabel(period)
  }
}

/** The year the month buttons show. */
export function periodYear(period: Period, today: Date): number {
  switch (period.kind) {
    case 'month':
      return Number(period.month.slice(0, 4))
    case 'year':
      return period.year
    case 'all':
      return today.getFullYear()
    case 'range':
      return Number(period.to.slice(0, 4))
  }
}

/** The selected month, or null in Year, All and Range. */
export function periodMonth(period: Period): string | null {
  return period.kind === 'month' ? period.month : null
}

/**
 * The phone stepper and swipes: the previous/next month across years, or the previous/next year
 * in Year mode. Null when the step would pass the latest allowed month (or there is nothing to step).
 */
export function stepPeriod(period: Period, delta: -1 | 1, rules: PeriodRules, today: Date): Period | null {
  if (period.kind === 'month') {
    const month = shiftMonth(period.month, delta)
    return isAllowedMonth(month, rules, today) ? { kind: 'month', month } : null
  }
  if (period.kind === 'year') {
    const year = period.year + delta
    return year <= Number(latestMonth(rules, today).slice(0, 4)) ? { kind: 'year', year } : null
  }
  return null
}

/**
 * The desktop year stepper and PageUp/PageDown: the same month in the other year, clamped to the
 * latest allowed month; a year stays a year. All and Range switch to Year mode for the shown year.
 */
export function stepYear(period: Period, delta: -1 | 1, rules: PeriodRules, today: Date): Period | null {
  const year = periodYear(period, today) + delta
  if (year > Number(latestMonth(rules, today).slice(0, 4))) return null
  if (period.kind === 'month') {
    const month = `${year}${period.month.slice(4)}`
    const latest = latestMonth(rules, today)
    return { kind: 'month', month: month > latest ? latest : month }
  }
  if (period.kind === 'year' || rules.modes.includes('year')) return { kind: 'year', year }
  return null
}

/** The month that "Month" opens from another mode: the latest started month of the shown year. */
export function monthModeOf(period: Period, rules: PeriodRules, today: Date): Period {
  if (period.kind === 'month') return period
  if (period.kind === 'all') return { kind: 'month', month: currentMonth(today) }
  const year = periodYear(period, today)
  const month = period.kind === 'range' ? period.to.slice(0, 7) : lastMonthOf(year, rules, today)
  return fitPeriod({ kind: 'month', month }, rules, today)
}
