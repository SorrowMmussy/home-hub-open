import { describe, expect, it } from 'vitest'
import {
  formatAgo,
  formatCents,
  formatDate,
  formatDuration,
  formatMoney,
  formatNumber,
  formatPercent,
  formatTime,
} from './format'

const M = '−'
const NBSP = ' '

describe('formatCents and formatMoney: the Formatters table', () => {
  it('writes cents by default, from minor and from major units', () => {
    expect(formatCents(128450)).toBe('€1,284.50')
    expect(formatMoney(1284.5)).toBe('€1,284.50')
  })

  it('whole rounds to the nearest unit, half away from zero', () => {
    expect(formatCents(128450, { whole: true })).toBe('€1,285')
    expect(formatCents(-150, { whole: true })).toBe(`${M}€2`)
    expect(formatMoney(2.5, { whole: true })).toBe('€3')
  })

  it('sign always writes both signs, decided after rounding', () => {
    expect(formatMoney(-212, { sign: 'always', whole: true })).toBe(`${M}€212`)
    expect(formatCents(211600, { sign: 'always', whole: true })).toBe('+€2,116')
    expect(formatCents(-40, { whole: true })).toBe('€0')
    expect(formatCents(-40, { whole: true, sign: 'always' })).toBe('€0')
  })

  it('sign auto writes a real minus only; never writes none', () => {
    expect(formatCents(-2490)).toBe(`${M}€24.90`)
    expect(formatCents(2490)).toBe('€24.90')
    expect(formatCents(-2490, { sign: 'never' })).toBe('€24.90')
  })

  it('other currencies read as en-GB writes them; short writes "$"', () => {
    expect(formatMoney(182.34, { currency: 'USD' })).toBe('US$182.34')
    expect(formatMoney(182.34, { currency: 'USD', symbol: 'short' })).toBe('$182.34')
    expect(formatCents(1050, { currency: 'GBP' })).toBe('£10.50')
  })

  it('writes an unknown currency code after the number', () => {
    expect(formatMoney(1284.5, { currency: 'XYZ' })).toBe('1,284.50 XYZ')
    expect(formatCents(-128450, { currency: 'XYZ', whole: true })).toBe(`${M}1,285 XYZ`)
    expect(formatCents(1234, { currency: 'eu' })).toBe('12.34 eu')
  })
})

// The Budget module's money cases: its formatMoney(c, cur) is
// formatCents(c, { currency, sign: 'never' }); formatWhole adds whole; formatSigned is sign 'always'.
describe('the same text as the Budget module', () => {
  const money = (c: number) => formatCents(c, { currency: 'EUR', sign: 'never' })
  const whole = (c: number) => formatCents(c, { currency: 'EUR', sign: 'never', whole: true })
  const signed = (c: number) => formatCents(c, { currency: 'EUR', sign: 'always' })
  const signedWhole = (c: number) => formatCents(c, { currency: 'EUR', sign: 'always', whole: true })

  it('payments show cents; aggregates are whole euros', () => {
    expect(money(-123456)).toBe('€1,234.56')
    expect(whole(-123456)).toBe('€1,235')
    expect(whole(49)).toBe('€0')
  })

  it('signs only where direction is mixed, with a real minus', () => {
    expect(signed(-2490)).toBe(`${M}€24.90`)
    expect(signed(120000)).toBe('+€1,200.00')
    expect(signed(0)).toBe('€0.00')
    expect(signedWhole(-864000)).toBe(`${M}€8,640`)
    expect(signedWhole(72049)).toBe('+€720')
    expect(signedWhole(-40)).toBe('€0')
    expect(signedWhole(-7600)).toBe(`${M}€76`)
  })

  it('does not throw on an unknown currency code', () => {
    expect(formatCents(1234, { currency: 'ZZZ', sign: 'never' })).toBe('12.34 ZZZ')
    expect(formatCents(1234, { currency: 'ZZZ', sign: 'never', whole: true })).toBe('12 ZZZ')
  })
})

// The trading module's money cases: major units, "$" for dollars (`symbol: 'short'`).
describe('the same text as the trading module', () => {
  const usd = { currency: 'USD', symbol: 'short' } as const

  it('prices: 2 decimals, 4 under 1', () => {
    expect(formatMoney(36.9, usd)).toBe('$36.90')
    expect(formatMoney(1234.5, usd)).toBe('$1,234.50')
    expect(formatMoney(0.4567, { ...usd, digits: 4 })).toBe('$0.4567')
    expect(formatMoney(25.585, usd)).toBe('$25.59')
    expect(formatMoney(12, { currency: 'EUR', symbol: 'short' })).toBe('€12.00')
  })

  it('EUR totals: whole euros, signed where asked', () => {
    expect(formatMoney(2498.4, { whole: true })).toBe('€2,498')
    expect(formatMoney(186, { whole: true, sign: 'always' })).toBe('+€186')
    expect(formatMoney(-8.2, { whole: true, sign: 'always' })).toBe(`${M}€8`)
    expect(formatMoney(0, { whole: true, sign: 'always' })).toBe('€0')
  })

  it('EUR in a single record: cents', () => {
    expect(formatMoney(97)).toBe('€97.00')
    expect(formatMoney(-3.456)).toBe(`${M}€3.46`)
  })
})

describe('formatNumber and formatPercent', () => {
  it('writes the table examples', () => {
    expect(formatNumber(1840)).toBe('1,840')
    expect(formatNumber(75.8, { digits: 1 })).toBe('75.8')
    expect(formatPercent(0.62)).toBe('62%')
    expect(formatPercent(-0.12)).toBe(`${M}12%`)
  })

  it('uses a real minus, no minus zero, and a plus on request', () => {
    expect(formatNumber(-1234.5)).toBe(`${M}1,235`)
    expect(formatNumber(-0.2)).toBe('0')
    expect(formatPercent(0.185, { digits: 1, sign: 'always' })).toBe('+18.5%')
    expect(formatPercent(0)).toBe('0%')
  })
})

describe('formatDate', () => {
  const now = new Date(2026, 11, 3, 12)

  it('short: "2 Dec", with the year when it is not this year', () => {
    expect(formatDate('2026-12-02', 'short', { now })).toBe('2 Dec')
    expect(formatDate('2025-12-02', 'short', { now })).toBe('2 Dec 2025')
  })

  it('writes every kind of the table', () => {
    const d = '2026-12-02'
    expect(formatDate(d, 'medium')).toBe('2 Dec 2026')
    expect(formatDate(d)).toBe('2 Dec 2026')
    expect(formatDate(d, 'long')).toBe('2 December 2026')
    expect(formatDate(d, 'day')).toBe('Wed 2 Dec')
    expect(formatDate(d, 'weekday')).toBe('Wednesday 2 December')
    expect(formatDate(d, 'month')).toBe('December 2026')
    expect(formatDate(d, 'month-short')).toBe('Dec 2026')
    expect(formatDate(d, 'month-name')).toBe('December')
    expect(formatDate(d, 'month-axis')).toBe('Dec')
    expect(formatDate(new Date(2026, 11, 2, 14, 5), 'time')).toBe('2 Dec 2026, 14:05')
  })

  it('months are always three letters: "Sep", never "Sept"', () => {
    expect(formatDate('2026-09-14', 'medium')).toBe('14 Sep 2026')
    expect(formatDate('2026-09-14', 'month-axis')).toBe('Sep')
  })

  it('takes a Date, milliseconds and a string with its offset', () => {
    const at = new Date(2026, 11, 2, 14, 5)
    expect(formatDate(at.getTime(), 'medium')).toBe('2 Dec 2026')
    expect(formatDate('2026-12-02T14:05:00+00:00', 'time', { timeZone: 'UTC' })).toBe('2 Dec 2026, 14:05')
    expect(formatDate('2026-12-02T23:30:00Z', 'time', { timeZone: 'Europe/Helsinki' })).toBe('3 Dec 2026, 01:30')
  })

  it('a date-only string never shifts with the time zone', () => {
    for (const timeZone of ['Pacific/Kiritimati', 'Pacific/Pago_Pago', 'Europe/Helsinki']) {
      expect(formatDate('2026-12-03', 'day', { timeZone })).toBe('Thu 3 Dec')
    }
  })

  it('gives "" for a date it cannot read', () => {
    expect(formatDate('not a date')).toBe('')
  })

  it('writes plain spaces only', () => {
    expect(formatDate('2026-12-02', 'weekday')).not.toContain(NBSP)
  })
})

describe('formatTime', () => {
  it('writes 24-hour time', () => {
    expect(formatTime(new Date(2026, 11, 2, 14, 5))).toBe('14:05')
    expect(formatTime(new Date(2026, 11, 2, 9, 0))).toBe('09:00')
    expect(formatTime('2026-12-02T14:05:00Z', { timeZone: 'Europe/Helsinki' })).toBe('16:05')
  })
})

describe('formatAgo', () => {
  const now = new Date(2026, 11, 3, 12, 0, 0)
  const before = (ms: number) => new Date(now.getTime() - ms)
  const MIN = 60_000
  const HOUR = 60 * MIN

  it('counts up the way the table says', () => {
    expect(formatAgo(before(30_000), { now })).toBe('just now')
    expect(formatAgo(before(3 * MIN), { now })).toBe('3 min ago')
    expect(formatAgo(before(HOUR), { now })).toBe('1 hour ago')
    expect(formatAgo(before(2 * HOUR), { now })).toBe('2 hours ago')
    expect(formatAgo(new Date(2026, 11, 2, 9), { now })).toBe('yesterday')
    expect(formatAgo(new Date(2026, 10, 30, 9), { now })).toBe('3 days ago')
    expect(formatAgo(new Date(2026, 10, 27, 9), { now })).toBe('6 days ago')
    expect(formatAgo(new Date(2026, 10, 26, 9), { now })).toBe('26 Nov')
    expect(formatAgo(new Date(2025, 10, 26, 9), { now })).toBe('26 Nov 2025')
  })

  it('counts a live check in seconds', () => {
    expect(formatAgo(before(12_000), { now, seconds: true })).toBe('12 s ago')
    expect(formatAgo(before(400), { now, seconds: true })).toBe('just now')
    expect(formatAgo(before(2 * MIN), { now, seconds: true })).toBe('2 min ago')
  })

  it('reads a time in the future as just now', () => {
    expect(formatAgo(new Date(now.getTime() + 5 * MIN), { now })).toBe('just now')
  })
})

describe('formatDuration', () => {
  it('writes hours and minutes from minutes', () => {
    expect(formatDuration(190)).toBe('3 h 10 min')
    expect(formatDuration(60)).toBe('1 h')
    expect(formatDuration(45)).toBe('45 min')
    expect(formatDuration(0)).toBe('0 min')
  })

  it('takes seconds with unit s', () => {
    expect(formatDuration(95, { unit: 's' })).toBe('1 min 35 s')
    expect(formatDuration(3725, { unit: 's' })).toBe('1 h 2 min 5 s')
    expect(formatDuration(0, { unit: 's' })).toBe('0 s')
  })
})
