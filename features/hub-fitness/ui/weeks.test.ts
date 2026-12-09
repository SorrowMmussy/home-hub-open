// ISO weeks, the default week and URL rules.
import { describe, expect, it } from 'vitest'
import { addDays, clampWeek, dateLabel, daysLabel, defaultDays, defaultWeek, formatDays, isWeek, mondayOf, parseDays, readWeek, shiftWeek, todayIso, weekLabel, weekOf } from './weeks'

describe('ISO weeks', () => {
  it('finds the week of a date, Monday first', () => {
    expect(weekOf('2026-11-25')).toBe('2026-W48')
    expect(weekOf('2026-11-30')).toBe('2026-W49')
    expect(weekOf('2026-12-31')).toBe('2026-W53')
    expect(weekOf('2027-01-03')).toBe('2026-W53')
    expect(weekOf('2027-01-04')).toBe('2027-W01')
  })
  it('finds the Monday of a week and rejects bad weeks', () => {
    expect(mondayOf('2026-W49')).toBe('2026-11-30')
    expect(mondayOf('2027-W01')).toBe('2027-01-04')
    expect(mondayOf('2027-W53')).toBeNull()
    expect(isWeek('2026-49')).toBe(false)
    expect(shiftWeek('2026-W53', 1)).toBe('2027-W01')
  })
  it('labels weeks and dates', () => {
    expect(weekLabel('2026-W49')).toBe('Week 49: 30 Nov – 6 Dec')
    expect(dateLabel('2026-11-25')).toBe('Wed 25 Nov')
    expect(addDays('2026-11-30', -1)).toBe('2026-11-29')
  })
  it('uses Vilnius dates', () => {
    expect(todayIso(new Date('2026-11-24T22:30:00Z'))).toBe('2026-11-25')
  })
})

describe('the default week (2.5)', () => {
  it('is this week Monday to Friday and next week on Saturday and Sunday', () => {
    expect(defaultWeek('2026-11-23')).toBe('2026-W48')
    expect(defaultWeek('2026-11-27')).toBe('2026-W48')
    expect(defaultWeek('2026-11-28')).toBe('2026-W49')
    expect(defaultWeek('2026-11-29')).toBe('2026-W49')
  })
})

describe('reading the week from the URL', () => {
  const bounds = { first: '2026-W44', last: '2026-W52' }
  it('defaults without a week and keeps a valid one', () => {
    expect(readWeek(null, '2026-11-25', bounds)).toEqual({ week: '2026-W48', fixed: null })
    expect(readWeek('2026-W50', '2026-11-25', bounds)).toEqual({ week: '2026-W50', fixed: null })
  })
  it('corrects a malformed week to the default and an out-of-range one to the nearest bound', () => {
    expect(readWeek('2026-49', '2026-11-25', bounds)).toEqual({ week: '2026-W48', fixed: '2026-W48' })
    expect(readWeek('2027-W10', '2026-11-25', bounds)).toEqual({ week: '2026-W52', fixed: '2026-W52' })
    expect(readWeek('2026-W30', '2026-11-25', bounds)).toEqual({ week: '2026-W44', fixed: '2026-W44' })
    expect(clampWeek('2026-W53', bounds)).toBe('2026-W52')
  })
  it('waits for the bounds before correcting a well-formed week', () => {
    expect(readWeek('2027-W10', '2026-11-25', null)).toEqual({ week: '2027-W10', fixed: null })
  })
})

describe('shopping days (3.7)', () => {
  it('parses and writes ranges and lists', () => {
    expect(parseDays('1-7')).toEqual([1, 2, 3, 4, 5, 6, 7])
    expect(parseDays('4,5,6,7')).toEqual([4, 5, 6, 7])
    expect(parseDays('7-4')).toBeNull()
    expect(parseDays('0,9')).toBeNull()
    expect(formatDays([4, 5, 6, 7])).toBe('4-7')
    expect(formatDays([1, 3, 5])).toBe('1,3,5')
    expect(daysLabel([1, 2, 3, 4, 5, 6, 7])).toBe('Mon–Sun')
    expect(daysLabel([4, 5, 6, 7])).toBe('Thu–Sun')
    expect(daysLabel([1, 3])).toBe('Mon, Wed')
  })
  it('defaults to today..Sunday this week and all 7 days for a future week', () => {
    expect(defaultDays('2026-W48', '2026-11-25')).toEqual([3, 4, 5, 6, 7])
    expect(defaultDays('2026-W49', '2026-11-25')).toEqual([1, 2, 3, 4, 5, 6, 7])
  })
})
