import { describe, expect, it } from 'vitest'
import { eveningDate, localDate } from './api'
import {
  clockText,
  dayParts,
  dayPhase,
  doneText,
  extrasText,
  isEvening,
  isFull,
  isPicked,
  outcomeWord,
  planOf,
  showedUpText,
  slotsOf,
  suggestionGroups,
  toggleSuggestion,
  type Slot,
} from './lib'
import { mit, pickedDay, suggestion, today } from './testing'

describe('the morning form', () => {
  const report = suggestion(7, 'Finish the report', 'yesterday')
  const call = suggestion(8, 'Call the bank')
  const form = suggestion(9, 'Fill in the form')
  const parcel = suggestion(10, 'Pick up the parcel')

  it('starts with one empty line, the draft, or the saved plan', () => {
    expect(slotsOf(today())).toEqual([{ title: '' }])
    expect(slotsOf(today(), 'Half typed')).toEqual([{ title: 'Half typed' }])
    const planned = today({ mits: [mit(1, { title: 'A' }), mit(2, { title: 'B' })] })
    expect(slotsOf(planned, 'ignored')).toEqual([
      { title: 'A', itemId: 101 },
      { title: 'B', itemId: 102 },
    ])
  })

  it('a tap fills the one thing first, then the extras, and three is the most', () => {
    let slots: Slot[] = [{ title: '' }]
    slots = toggleSuggestion(slots, report)
    expect(slots).toEqual([{ title: 'Finish the report', itemId: 7 }])
    slots = toggleSuggestion(slots, call)
    slots = toggleSuggestion(slots, form)
    expect(slots.map((s) => s.itemId)).toEqual([7, 8, 9])
    expect(isFull(slots)).toBe(true)
    expect(toggleSuggestion(slots, parcel)).toBe(slots) // no room: nothing changes
    expect(isPicked(slots, call)).toBe(true)
    expect(isPicked(slots, parcel)).toBe(false)
  })

  it('a tap after typing adds an extra and leaves the typed one thing alone', () => {
    const slots = toggleSuggestion([{ title: 'Typed by hand' }], call)
    expect(slots).toEqual([{ title: 'Typed by hand' }, { title: 'Call the bank', itemId: 8 }])
    expect(isFull(slots)).toBe(false)
  })

  it('a second tap takes the pick out again', () => {
    const slots = [report, call].reduce(toggleSuggestion, [{ title: '' }] as Slot[])
    expect(toggleSuggestion(slots, call)).toEqual([{ title: 'Finish the report', itemId: 7 }])
    // Out of the first line: the line stays, empty, and the next tap fills it again.
    const emptied = toggleSuggestion(slots, report)
    expect(emptied).toEqual([{ title: '' }, { title: 'Call the bank', itemId: 8 }])
    expect(toggleSuggestion(emptied, form)[0]).toEqual({ title: 'Fill in the form', itemId: 9 })
  })

  it('sends the first filled line as the one thing', () => {
    expect(planOf([{ title: '  ' }], 'Morning')).toBeNull()
    expect(planOf([{ title: ' Write the report ' }], '  ')).toEqual({ highlight: { title: 'Write the report' }, extras: [], when: null })
    const slots: Slot[] = [{ title: '' }, { title: 'Call the bank about the card', itemId: 8 }, { title: 'New one' }]
    expect(planOf(slots, ' After lunch ')).toEqual({
      highlight: { item_id: 8, title: 'Call the bank about the card' },
      extras: [{ title: 'New one' }],
      when: 'After lunch',
    })
  })

  it('groups the picks under plain labels, in the order they came', () => {
    const groups = suggestionGroups([report, suggestion(6, 'Older', 'earlier'), call, form])
    expect(groups.map((g) => [g.label, g.items.map((s) => s.title)])).toEqual([
      ['From yesterday', ['Finish the report']],
      ['From last time', ['Older']],
      ['From your inbox', ['Call the bank', 'Fill in the form']],
    ])
    expect(suggestionGroups([])).toEqual([])
  })
})

describe('the day', () => {
  it('asks, shows the day, or shows it closed', () => {
    expect(dayPhase(today())).toBe('pick')
    expect(dayPhase(today({ day: pickedDay(), mits: [mit(1)] }))).toBe('day')
    expect(dayPhase(today({ day: pickedDay({ evening_done_at: '2026-11-25T19:00:00' }), mits: [mit(1)] }))).toBe('closed')
    expect(dayPhase(today({ day: pickedDay({ committed_at: null, evening_done_at: '2026-11-25T19:00:00' }) }))).toBe('closed')
  })

  it('counts done things only when there are extras', () => {
    expect(doneText([])).toBeUndefined()
    expect(doneText([mit(1, { done: true })])).toBeUndefined()
    expect(doneText([mit(1, { done: true }), mit(2), mit(3)])).toBe('1 of 3 done')
  })

  it('says how many days the person showed up, and nothing at zero', () => {
    expect(showedUpText(0)).toBeUndefined()
    expect(showedUpText(1)).toBe('Showed up 1 day this month')
    expect(showedUpText(14)).toBe('Showed up 14 days this month')
  })

  it('knows the evening: from 17:00, or two hours before an earlier nudge', () => {
    const at = (h: number, m = 0) => new Date(2026, 10, 25, h, m)
    expect(isEvening({ nudge_evening: null }, at(16, 59))).toBe(false)
    expect(isEvening({ nudge_evening: null }, at(17))).toBe(true)
    expect(isEvening({ nudge_evening: '21:00' }, at(16, 59))).toBe(false)
    expect(isEvening({ nudge_evening: '18:00' }, at(16))).toBe(true)
    expect(isEvening({ nudge_evening: '18:00' }, at(15, 59))).toBe(false)
  })

  it('writes the two minutes as a clock', () => {
    expect(clockText(120_000)).toBe('2:00')
    expect(clockText(101_400)).toBe('1:42')
    expect(clockText(900)).toBe('0:01')
    expect(clockText(-5)).toBe('0:00')
  })
})

describe('history', () => {
  it('gives a past day one word at most, and never a word for "not done"', () => {
    expect(outcomeWord({ done: true, did_it: 'yes' })).toBe('Done')
    expect(outcomeWord({ done: true, did_it: null })).toBe('Done')
    expect(outcomeWord({ done: false, did_it: 'partly' })).toBe('Partly')
    expect(outcomeWord({ done: false, did_it: 'no' })).toBeNull()
    expect(outcomeWord({ done: false, did_it: null })).toBeNull()
  })

  it('shows a closed day as a done-list', () => {
    const mits = [mit(1), mit(2, { done: true }), mit(3)]
    expect(dayParts(today({ day: pickedDay(), mits }))).toEqual({ one: mits[0], extras: [mits[1], mits[2]] })
    const closed = pickedDay({ evening_done_at: '2026-11-25T19:00:00' })
    expect(dayParts(today({ day: closed, mits }))).toEqual({ one: undefined, extras: [mits[1]] })
    const all = [mit(1, { done: true }), mit(2, { done: true })]
    expect(dayParts(today({ day: closed, mits: all }))).toEqual({ one: all[0], extras: [all[1]] })
    expect(dayParts(today())).toEqual({ one: undefined, extras: [] })
  })

  it('counts the extras in words', () => {
    expect(extrasText({ extras_done: 1 })).toBe('1 extra done')
    expect(extrasText({ extras_done: 2 })).toBe('2 extras done')
    // Only what got done is named: no "0 of 2".
    expect(extrasText({ extras_done: 0 })).toBeUndefined()
  })
})

describe('dates', () => {
  it('works with local dates', () => {
    expect(localDate(new Date(2026, 0, 5, 23, 59))).toBe('2026-01-05')
    // An evening closed at 00:30 still closes the day before.
    expect(eveningDate(new Date(2026, 10, 26, 0, 30))).toBe('2026-11-25')
    expect(eveningDate(new Date(2026, 10, 25, 21, 0))).toBe('2026-11-25')
  })

  it('keeps the 04:00 evening cut-off on daylight-saving nights (Vilnius)', () => {
    const zone = process.env.TZ
    process.env.TZ = 'Europe/Vilnius'
    try {
      // 25 Oct 2026, clocks go back 04:00 → 03:00: 03:30 (the second one) is still the evening before.
      expect(eveningDate(new Date('2026-10-25T01:30:00Z'))).toBe('2026-10-24')
      // 29 Mar 2026, clocks jump 03:00 → 04:00: 04:30 is already the new day.
      expect(eveningDate(new Date('2026-03-29T01:30:00Z'))).toBe('2026-03-29')
      expect(eveningDate(new Date('2026-03-29T00:30:00Z'))).toBe('2026-03-28')
    } finally {
      process.env.TZ = zone
    }
  })
})
