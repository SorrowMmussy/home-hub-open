// The period in the URL: dates, stepping, filters next to it. The rules are three sample screens.
import { describe, expect, it } from 'vitest'
import {
  fitPeriod,
  isValidRange,
  monthLong,
  monthModeOf,
  monthRange,
  monthShort,
  periodLabel,
  periodParams,
  periodRange,
  periodShortLabel,
  readPeriod,
  shiftMonth,
  stepPeriod,
  stepYear,
  toIsoDate,
  withPeriod,
  type Period,
  type PeriodRules,
} from './period-lib'

const TODAY = new Date(2026, 10, 24, 12) // 24 Nov 2026

// An overview, a plan and a payments screen.
const MONTH_YEAR: PeriodRules = { modes: ['month', 'year'], ahead: 0 }
const MONTH_AHEAD: PeriodRules = { modes: ['month'], ahead: 12 }
const PAYMENTS_PERIODS: PeriodRules = { modes: ['month', 'year', 'all', 'range'], ahead: 0 }

describe('dates', () => {
  it('formats local dates without a timezone shift', () => {
    expect(toIsoDate(new Date(2026, 0, 5, 23, 59))).toBe('2026-01-05')
  })

  it('covers a whole month, including leap February and 31-day months', () => {
    expect(monthRange(2028, 1)).toEqual({ from: '2028-02-01', to: '2028-02-29' })
    expect(monthRange(2026, 11)).toEqual({ from: '2026-12-01', to: '2026-12-31' })
    expect(monthRange(2026, -1)).toEqual({ from: '2025-12-01', to: '2025-12-31' })
  })

  it('a range needs two real dates in order', () => {
    expect(isValidRange('2026-11-03', '2026-11-09')).toBe(true)
    expect(isValidRange('2026-11-09', '2026-11-03')).toBe(false)
    expect(isValidRange('2026-02-30', '2026-03-01')).toBe(false)
    expect(isValidRange('', '2026-03-01')).toBe(false)
  })

  it('month names are three letters (never "Sept"), and the long form has the year', () => {
    expect(monthShort('2026-09')).toBe('Sep')
    expect(monthShort('2026-06')).toBe('Jun')
    expect(monthLong('2026-09')).toBe('September 2026')
  })
})

describe('period in the URL (4.5)', () => {
  const read = (q: string, rules = MONTH_YEAR) => readPeriod(new URLSearchParams(q), rules, TODAY)

  it('no query is the current month, and needs no rewrite', () => {
    expect(read('')).toEqual({ period: { kind: 'month', month: '2026-11' }, fixed: null })
  })

  it('reads a month, a year, all time and a range', () => {
    expect(read('m=2026-10').period).toEqual({ kind: 'month', month: '2026-10' })
    expect(read('y=2025').period).toEqual({ kind: 'year', year: 2025 })
    expect(read('all=1', PAYMENTS_PERIODS).period).toEqual({ kind: 'all' })
    expect(read('from=2026-01-01&to=2026-03-31', PAYMENTS_PERIODS).period).toEqual({
      kind: 'range',
      from: '2026-01-01',
      to: '2026-03-31',
    })
    expect(read('m=2026-10').fixed).toBeNull()
  })

  it('a future month on Overview becomes the current month, and the URL is rewritten to it', () => {
    const r = read('m=2027-06')
    expect(r.period).toEqual({ kind: 'month', month: '2026-11' })
    expect(r.fixed?.toString()).toBe('')
  })

  it('Plan allows up to 12 months ahead and clamps beyond', () => {
    expect(read('m=2027-06', MONTH_AHEAD)).toEqual({ period: { kind: 'month', month: '2027-06' }, fixed: null })
    expect(read('m=2028-06', MONTH_AHEAD).period).toEqual({ kind: 'month', month: '2027-11' })
  })

  it('bad values are corrected, other parameters are kept', () => {
    expect(read('m=2026-13&review=1').fixed?.toString()).toBe('review=1')
    expect(read('y=20x6').period).toEqual({ kind: 'month', month: '2026-11' })
    expect(read('from=2026-05-01&to=2026-04-01', PAYMENTS_PERIODS).period).toEqual({ kind: 'month', month: '2026-11' })
    expect(read('m=2026-11').fixed?.toString()).toBe('') // the current month is the bare URL
  })

  it('a screen without the mode gets the nearest one', () => {
    // Year opening Plan: the latest month of that year that is not in the future.
    expect(read('y=2025', MONTH_AHEAD).period).toEqual({ kind: 'month', month: '2025-12' })
    expect(read('y=2026', MONTH_AHEAD).period).toEqual({ kind: 'month', month: '2026-11' })
    // All or a range opening Overview: the current month.
    expect(read('all=1').period).toEqual({ kind: 'month', month: '2026-11' })
    expect(read('from=2026-01-01&to=2026-03-31').period).toEqual({ kind: 'month', month: '2026-11' })
    expect(fitPeriod({ kind: 'year', year: 2030 }, MONTH_YEAR, TODAY)).toEqual({ kind: 'year', year: 2026 })
  })

  it('writes the period back to the query and keeps other keys', () => {
    const p = (period: Period) => withPeriod(new URLSearchParams('sub=10&m=2026-01'), period, TODAY).toString()
    expect(p({ kind: 'month', month: '2026-10' })).toBe('sub=10&m=2026-10')
    expect(p({ kind: 'year', year: 2026 })).toBe('sub=10&y=2026')
    expect(p({ kind: 'all' })).toBe('sub=10&all=1')
    expect(p({ kind: 'month', month: '2026-11' })).toBe('sub=10')
    expect(periodParams({ kind: 'range', from: '2026-01-01', to: '2026-01-31' }, TODAY)).toEqual({ from: '2026-01-01', to: '2026-01-31' })
  })

  it('leaves a query that already holds the period in its order (one rewrite, not two)', () => {
    // Filters first, other keys, then the period.
    const query = new URLSearchParams('sub=7&q=rent&other=1&m=2026-10')
    expect(withPeriod(query, { kind: 'month', month: '2026-10' }, TODAY).toString()).toBe(query.toString())
  })

  it('ranges and labels', () => {
    expect(periodRange({ kind: 'month', month: '2026-02' }, TODAY)).toEqual({ from: '2026-02-01', to: '2026-02-28' })
    expect(periodRange({ kind: 'year', year: 2025 }, TODAY)).toEqual({ from: '2025-01-01', to: '2025-12-31' })
    expect(periodRange({ kind: 'all' }, TODAY).to).toBe('2026-11-24')
    expect(periodLabel({ kind: 'month', month: '2026-10' })).toBe('October 2026')
    expect(periodLabel({ kind: 'year', year: 2026 })).toBe('2026')
    expect(periodLabel({ kind: 'all' })).toBe('All time')
    expect(periodLabel({ kind: 'range', from: '2026-01-01', to: '2026-03-31' })).toBe('1 Jan 2026 to 31 Mar 2026')
    // The kit's month names; Intl writes "Sept" here.
    expect(periodLabel({ kind: 'range', from: '2026-09-01', to: '2026-09-01' })).toBe('1 Sep 2026')
  })

  it('the phone button writes the period short, so the row fits 390px', () => {
    expect(periodShortLabel({ kind: 'month', month: '2026-12' }, TODAY)).toBe('Dec 2026')
    expect(periodShortLabel({ kind: 'year', year: 2026 }, TODAY)).toBe('2026')
    expect(periodShortLabel({ kind: 'all' }, TODAY)).toBe('All time')
    expect(periodShortLabel({ kind: 'range', from: '2026-11-01', to: '2026-12-14' }, TODAY)).toBe('1 Nov to 14 Dec')
    expect(periodShortLabel({ kind: 'range', from: '2025-11-01', to: '2026-01-14' }, TODAY)).toBe('1 Nov 2025 to 14 Jan')
  })
})

describe('stepping (4.3)', () => {
  const month = (m: string): Period => ({ kind: 'month', month: m })

  it('the phone stepper crosses years and stops at the latest allowed month', () => {
    expect(stepPeriod(month('2026-01'), -1, MONTH_YEAR, TODAY)).toEqual(month('2025-12'))
    expect(stepPeriod(month('2025-12'), 1, MONTH_YEAR, TODAY)).toEqual(month('2026-01'))
    expect(stepPeriod(month('2026-11'), 1, MONTH_YEAR, TODAY)).toBeNull()
    expect(stepPeriod(month('2026-11'), 1, MONTH_AHEAD, TODAY)).toEqual(month('2026-12'))
    expect(stepPeriod({ kind: 'year', year: 2026 }, 1, MONTH_YEAR, TODAY)).toBeNull()
    expect(stepPeriod({ kind: 'year', year: 2026 }, -1, MONTH_YEAR, TODAY)).toEqual({ kind: 'year', year: 2025 })
    expect(stepPeriod({ kind: 'all' }, 1, PAYMENTS_PERIODS, TODAY)).toBeNull()
  })

  it('the year stepper keeps the month and clamps the next year to the latest month', () => {
    expect(stepYear(month('2026-03'), -1, MONTH_YEAR, TODAY)).toEqual(month('2025-03'))
    expect(stepYear(month('2025-12'), 1, MONTH_YEAR, TODAY)).toEqual(month('2026-11'))
    expect(stepYear(month('2026-03'), 1, MONTH_YEAR, TODAY)).toBeNull()
    expect(stepYear(month('2026-03'), 1, MONTH_AHEAD, TODAY)).toEqual(month('2027-03'))
    expect(stepYear({ kind: 'year', year: 2026 }, -1, MONTH_YEAR, TODAY)).toEqual({ kind: 'year', year: 2025 })
    expect(stepYear({ kind: 'all' }, -1, PAYMENTS_PERIODS, TODAY)).toEqual({ kind: 'year', year: 2025 })
  })

  it('"Month" from another mode opens the latest started month of the shown year', () => {
    expect(monthModeOf({ kind: 'year', year: 2025 }, MONTH_YEAR, TODAY)).toEqual(month('2025-12'))
    expect(monthModeOf({ kind: 'year', year: 2026 }, MONTH_YEAR, TODAY)).toEqual(month('2026-11'))
    expect(monthModeOf({ kind: 'all' }, PAYMENTS_PERIODS, TODAY)).toEqual(month('2026-11'))
    expect(monthModeOf({ kind: 'range', from: '2026-01-01', to: '2026-03-31' }, PAYMENTS_PERIODS, TODAY)).toEqual(month('2026-03'))
    expect(shiftMonth('2026-01', -1)).toBe('2025-12')
    expect(shiftMonth('2026-11', 14)).toBe('2028-01')
  })
})
