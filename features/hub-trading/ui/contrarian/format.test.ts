// The number formats of the Contrarian screens, on the kit's formatters:
// no space before a percent sign, a real minus, words instead of a dash. Euro amounts are the kit's
// `Money` and its own tests cover them and their Present-mode mask.
import { describe, expect, it } from 'vitest'
import { MINUS, big, count, day, levelsIn, longDay, multiple, parseMoment, pct, plural, price, ratio, shares, times, toGo, weight, when } from './format'

describe('numbers', () => {
  it('prices and levels: instrument currency, 2 decimals, 4 under 1', () => {
    expect(price(36.9, 'USD')).toBe('$36.90')
    expect(price(1234.5, 'USD')).toBe('$1,234.50')
    expect(price(0.4567, 'USD')).toBe('$0.4567')
    expect(price(25.585, 'USD')).toBe('$25.59')
    expect(price(12, 'EUR')).toBe('€12.00')
    expect(price(null)).toBe('Not set')
  })

  it('profit or loss in percent: one decimal, signed, the true minus, no space', () => {
    expect(pct(0.185)).toBe('+18.5%')
    expect(pct(-0.081)).toBe(`${MINUS}8.1%`)
    expect(pct(0)).toBe('0.0%')
    expect(pct(0.116, { signed: false })).toBe('11.6%')
  })

  it('weights: whole, and <1% for a small share', () => {
    expect(weight(0.046)).toBe('5%')
    expect(weight(0.004)).toBe('<1%')
    expect(weight(0)).toBe('0%')
    expect(weight(null)).toBe('Not set')
  })

  it('to the sell point: whole', () => {
    expect(toGo(0.986)).toBe('99% to go')
    expect(toGo(-0.02)).toBe('reached')
  })

  it('ratios: one decimal; "x" only in a table, "times" in a sentence', () => {
    expect(ratio(6.42)).toBe('6.4')
    expect(multiple(13.31)).toBe('13.3x')
    expect(times(2.04)).toBe('2 times')
    expect(times(2.44)).toBe('2.4 times')
    expect(times(1)).toBe('1 time')
    expect(times(0.46)).toBe('0.46 times')
    expect(times(0.5)).toBe('0.5 times')
    expect(times(0)).toBe('0 times')
    expect(times(-0.02)).toBe('−0.02 times')
  })

  it('quantities: up to 4 decimals, trailing zeros dropped', () => {
    expect(shares('3.4000')).toBe('3.4 shares')
    expect(shares('1.90509')).toBe('1.9051 shares')
    expect(shares('1')).toBe('1 share')
    expect(shares('13.8613')).toBe('13.8613 shares')
    expect(shares('3.4', { unit: false })).toBe('3.4')
    expect(shares(null)).toBe('Not set')
  })

  it('counts and big figures', () => {
    expect(count(1842)).toBe('1,842')
    expect(big(4_000e6)).toBe('$4.0B')
    expect(big(467.4e6)).toBe('$467M')
    expect(big(-12e6)).toBe(`${MINUS}$12M`)
    expect(plural(1, 'thesis check')).toBe('1 thesis check')
    expect(plural(2, 'thesis check')).toBe('2 thesis checks')
  })
})

describe('dates and times', () => {
  it('a day: this year without the year, words instead of a dash', () => {
    const year = new Date().getFullYear()
    expect(day(`${year}-11-25`)).toBe('25 Nov')
    expect(day('2025-02-03')).toBe('3 Feb 2025')
    expect(day(`${year}-12-02T05:12:00+00:00`)).toBe('2 Dec')
    expect(day(null)).toBe('Not known')
    expect(longDay('2026-12-02')).toBe('2 December 2026')
  })

  it('a moment from the server: UTC without an offset, or with one', () => {
    expect(parseMoment('2025-11-21 07:12')?.toISOString()).toBe('2025-11-21T07:12:00.000Z')
    expect(parseMoment('2025-11-21T07:12:00+00:00')?.toISOString()).toBe('2025-11-21T07:12:00.000Z')
    expect(parseMoment('nonsense')).toBeNull()
  })

  it('a moment in a sentence, in local time', () => {
    const now = new Date(2026, 11, 2, 18, 0)
    expect(when(new Date(2026, 11, 2, 5, 12), now)).toBe('today at 05:12')
    expect(when(new Date(2026, 11, 1, 5, 12), now)).toBe('yesterday at 05:12')
    expect(when(new Date(2026, 10, 28, 5, 12), now)).toBe('on 28 Nov at 05:12')
    expect(when(new Date(2025, 10, 21, 7, 12), now)).toBe('on 21 Nov 2025 at 07:12')
    expect(when(null, now)).toBe('Not known')
  })

  it('never breaks a number from its unit with a plain space where none belongs', () => {
    for (const s of [pct(0.1), weight(0.2), price(12.5)]) expect(s).not.toMatch(/\s/)
  })
})

describe("levels in the risk layer's words", () => {
  it('gets the currency symbol and two decimals', () => {
    expect(levelsIn('tranche 2 needs a price at or below the buy price 32.26', 'USD')).toBe('tranche 2 needs a price at or below the buy price $32.26')
    expect(levelsIn('tranche 2 needs a price at or below 25.59', 'USD')).toBe('tranche 2 needs a price at or below $25.59')
    expect(levelsIn('Within the plan', 'USD')).toBe('Within the plan')
  })
})
