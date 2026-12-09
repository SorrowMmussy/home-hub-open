import { describe, expect, it } from 'vitest'
import {
  NO_SHOP,
  PRICE_ERROR,
  addDays,
  budgetOf,
  buyByLabel,
  centsToInput,
  doorForm,
  doorPatch,
  formatDay,
  giftRef,
  giveLine,
  dateRange,
  markLabel,
  hasBegun,
  isWeekend,
  moveTarget,
  nextEmptyDay,
  nextStatus,
  onTheWay,
  parseEuros,
  prepLine,
  roundMoney,
  shoppingGroups,
  spentLine,
  spokenDay,
  startsLine,
  swapDoors,
  tickLabel,
  tileLabel,
  todaySummary,
  weekLabel,
  weekdayDay,
  weekdayIndex,
  weeksOf,
} from './lib'
import { door, doors, line, todayOut } from './testing'

describe('money', () => {
  it('parses euros typed in many ways into cents', () => {
    expect(parseEuros('12')).toEqual({ ok: true, cents: 1200 })
    expect(parseEuros('12.5')).toEqual({ ok: true, cents: 1250 })
    expect(parseEuros('12,50')).toEqual({ ok: true, cents: 1250 })
    expect(parseEuros(' € 0.99 ')).toEqual({ ok: true, cents: 99 })
    expect(parseEuros('12.')).toEqual({ ok: true, cents: 1200 })
    expect(parseEuros('')).toEqual({ ok: true, cents: null })
  })

  it('refuses what is not an amount', () => {
    for (const bad of ['abc', '12.345', '-5', '1.2.3', '12,5,0', '.5']) expect(parseEuros(bad)).toEqual({ ok: false })
  })

  it('shows cents back in an input and as money', () => {
    expect(centsToInput(1200)).toBe('12')
    expect(centsToInput(1250)).toBe('12.50')
    expect(centsToInput(null)).toBe('')
    // The meter's words: the money spent exactly, the budget round when it is whole.
    expect(spentLine(4000, 20000, 'EUR')).toBe('€40.00 of €200 spent')
    expect(spentLine(4250, 15050, 'EUR')).toBe('€42.50 of €150.50 spent')
    expect(spentLine(4000, null, 'EUR')).toBe('€40.00 spent')
    expect(roundMoney(25000, 'EUR')).toBe('€250')
  })
})

describe('labels', () => {
  it('formats days and buy-by dates without a time zone moving them', () => {
    expect(formatDay('2026-12-03')).toBe('3 Dec')
    expect(formatDay('2025-12-03')).toBe('3 Dec') // a day of a calendar: its year goes without saying
    expect(buyByLabel('2026-11-29')).toBe('by 29 Nov')
  })

  it('names a tile', () => {
    expect(tileLabel(door(3, { gift_name: 'Scarf', status: 'wrapped' }))).toBe('Day 3: Scarf, Wrapped')
    expect(tileLabel(door(9))).toBe('Day 9: no gift yet')
  })

  it('moves a gift one tick, like the server', () => {
    expect(nextStatus('idea', 'shop')).toBe('arrived')
    expect(nextStatus('to_buy', 'online')).toBe('ordered')
    expect(nextStatus('ordered', 'online')).toBe('arrived')
    expect(nextStatus('arrived', 'shop')).toBe('wrapped')
    expect(nextStatus('wrapped', 'shop')).toBe('given')
    expect(nextStatus('given', 'shop')).toBe('given')
    expect(tickLabel('to_buy', 'shop')).toBe('Bought')
    expect(tickLabel('idea', 'online')).toBe('Ordered')
    expect(tickLabel('ordered', 'online')).toBe('Arrived')
    expect(markLabel('to_buy', 'shop')).toBe('Mark bought')
    expect(markLabel('idea', 'online')).toBe('Mark ordered')
    expect(markLabel('ordered', 'online')).toBe('Mark arrived')
  })

  it('refers to a gift by its day', () => {
    expect(giftRef({ day: 6, gift_name: 'Scarf' })).toBe('Day 6: Scarf')
    expect(giftRef({ day: 6, gift_name: null })).toBe('Day 6')
  })
})

describe('today lines', () => {
  const all = doors()

  it('says what to give, with the hiding place, and never reads as done', () => {
    expect(giveLine(line(all[2]!, { status: 'wrapped' }))).toBe('Give today: Scarf (under the pillow)')
    expect(giveLine(line(all[4]!))).toBe('Give today: Chocolate')
    expect(giveLine(line(all[0]!))).toBe('Give today: Warm socks')
    // Stored as given from 00:00, but not handed over yet: the line still says what to do.
    expect(giveLine(line(all[2]!))).toBe('Give today: Scarf (under the pillow)')
    expect(giveLine(line(all[10]!))).toBe('Day 11 has no gift yet')
  })

  it('says what tomorrow still needs', () => {
    const prep = (day: number, action: 'plan' | 'buy' | 'wait' | 'wrap' | 'ready') => prepLine({ ...line(all[day - 1]!), action })
    expect(prep(4, 'wait')).toBe('For tomorrow: Candle is still ordered')
    expect(prep(4, 'wrap')).toBe('Wrap tonight: Candle')
    expect(prep(5, 'buy')).toBe('For tomorrow: Chocolate is still to buy')
    expect(prep(4, 'ready')).toBe('For tomorrow: Candle is ready')
    expect(prep(11, 'plan')).toBe('Tomorrow, day 11, has no gift yet')
  })

  it('sums the day up in one line', () => {
    expect(todaySummary(todayOut(), '2026-12-01')).toBe('Give today: Scarf (under the pillow)')
    const before = todayOut(all, { phase: 'before', starts_in_days: 2, give: null })
    expect(startsLine(before, '2026-12-01')).toBe('Starts Tue 1 Dec, in 2 days')
    expect(todaySummary({ ...before, starts_in_days: 1 }, '2026-12-01')).toBe('Starts tomorrow, Tue 1 Dec')
    expect(todaySummary(todayOut(all, { phase: 'after', give: null }), '2026-12-01')).toBe('All days are done')
  })
})

describe('shopping', () => {
  it('groups what is not bought by shop, nearest buy-by date first', () => {
    const all = [...doors(), door(25, { gift_name: 'Pen', status: 'to_buy', shop: 'market', buy_by: '2026-12-01' })]
    const groups = shoppingGroups(all)
    expect(groups.map((g) => [g.shop, g.doors.map((d) => d.day), g.cents])).toEqual([
      ['Bookshop', [6], 1500],
      ['market', [25, 5], 450],
      [NO_SHOP, [8], 0],
    ])
  })

  it('leaves out bought gifts and days without a gift', () => {
    expect(shoppingGroups([door(1), door(2, { gift_name: 'Tea', status: 'arrived' })])).toEqual([])
    expect(onTheWay(doors()).map((d) => d.day)).toEqual([4])
  })

  it('finds the next day without a gift', () => {
    expect(nextEmptyDay(doors(), 3)).toBe(7)
    expect(nextEmptyDay(doors(), 24)).toBe(24)
    expect(nextEmptyDay([door(1, { gift_name: 'a' }), door(2)], 3)).toBe(2)
    expect(nextEmptyDay([door(1, { gift_name: 'a' })])).toBeNull()
  })
})

describe('budget', () => {
  it('splits the plan into spent and still planned, so no money counts twice', () => {
    expect(budgetOf(5000, 10000, 20000)).toEqual({ spent: 5000, planned: 10000, stillPlanned: 5000, budget: 20000, left: 10000 })
    // Over the budget: "left" goes negative.
    expect(budgetOf(5000, 25000, 20000)).toMatchObject({ stillPlanned: 20000, left: -5000 })
    expect(budgetOf(0, 0, null)).toMatchObject({ stillPlanned: 0, left: null })
    expect(budgetOf(3000, 6000, null)).toMatchObject({ stillPlanned: 3000, left: null })
  })
})

describe('autosave diff', () => {
  const saved = doorForm(door(4, { gift_name: 'Candle', price_cents: 1250, shop: 'Market', status: 'to_buy', buy_by: '2026-12-02' }))

  it('sends nothing when nothing changed', () => {
    expect(doorPatch(saved, saved)).toEqual({ body: {}, keys: [], error: null })
  })

  it('sends only the changed fields, empty text as null', () => {
    const out = doorPatch({ ...saved, gift_name: 'Big candle', shop: ' ', status: 'ordered', source: 'online' }, saved)
    expect(out.body).toEqual({ gift_name: 'Big candle', shop: null, status: 'ordered', source: 'online' })
    expect(out.keys.sort()).toEqual(['gift_name', 'shop', 'source', 'status'])
  })

  it('turns the price into cents and a cleared buy-by date into "use the default"', () => {
    expect(doorPatch({ ...saved, price: '19,90', buy_by: '' }, saved).body).toEqual({ price_cents: 1990, buy_by: null })
    expect(doorPatch({ ...saved, buy_by: '2026-11-30' }, saved).body).toEqual({ buy_by: '2026-11-30' })
    expect(doorPatch({ ...saved, price: '' }, saved).body).toEqual({ price_cents: null })
  })

  it('keeps a bad price as a draft and says so', () => {
    const out = doorPatch({ ...saved, price: 'ten', notes: 'under the pillow' }, saved)
    expect(out).toEqual({ body: { notes: 'under the pillow' }, keys: ['notes'], error: PRICE_ERROR })
  })
})

describe('swap', () => {
  /** The fixture's day: days 1 to 3 have begun. */
  const TODAY = '2026-12-03'

  it('adds days across months and years', () => {
    expect(addDays('2026-12-03', -7)).toBe('2026-11-26')
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01')
    expect(addDays('2028-02-28', 1)).toBe('2028-02-29')
  })

  it('has a day begin on its own date', () => {
    expect(hasBegun(door(3), '2026-12-02')).toBe(false)
    expect(hasBegun(door(3), '2026-12-03')).toBe(true)
    expect(hasBegun(door(3), '2026-12-04')).toBe(true)
  })

  it('trades everything but the number and date, as the server does', () => {
    const all = doors()
    const after = swapDoors(all, 6, 8, TODAY)
    const six = after[5]!
    const eight = after[7]!
    expect([six.day, six.date, eight.day, eight.date]).toEqual([6, '2026-12-06', 8, '2026-12-08'])
    expect([six.gift_name, six.status, six.price_cents, six.shop]).toEqual(['Mug', 'to_buy', null, null])
    expect([eight.gift_name, eight.link_url, eight.source, eight.photo_id]).toEqual(['Book', 'https://books.example/1', 'online', null])
    // The default buy-by follows the new date: an online order 7 days before Dec 8.
    expect([eight.buy_by, eight.buy_by_auto]).toEqual(['2026-12-01', true])
    expect(six.buy_by).toBe('2026-12-04') // a shop: 2 days before Dec 6
    expect(after.filter((d) => d.day !== 6 && d.day !== 8)).toEqual(all.filter((d) => d.day !== 6 && d.day !== 8))
    // The same swap again puts it back.
    expect(swapDoors(after, 6, 8, TODAY).map((d) => [d.gift_name, d.status, d.photo_id])).toEqual(
      all.map((d) => [d.gift_name, d.status, d.photo_id]),
    )
  })

  it('moves the gift of a day that has begun and leaves both statuses where they are', () => {
    const all = doors()
    // Day 3 (today, given) and day 5 (to buy): the chocolate was handed over today.
    const after = swapDoors(all, 3, 5, TODAY)
    const three = after[2]!
    const five = after[4]!
    expect([three.gift_name, three.price_cents, three.status]).toEqual(['Chocolate', 450, 'given'])
    expect([five.gift_name, five.price_cents, five.notes, five.status]).toEqual(['Scarf', 2100, 'under the pillow\nblue paper', 'to_buy'])
    expect([three.date, five.date]).toEqual(['2026-12-03', '2026-12-05'])
    // Either way round, and the same swap again puts it back.
    expect(swapDoors(all, 5, 3, TODAY)).toEqual(after)
    expect(swapDoors(after, 3, 5, TODAY).map((d) => [d.gift_name, d.status])).toEqual(all.map((d) => [d.gift_name, d.status]))
    // Two days that have begun: both stay given.
    const both = swapDoors(all, 1, 2, TODAY)
    expect(both.slice(0, 2).map((d) => [d.gift_name, d.status])).toEqual([
      ['Tea sampler', 'given'],
      ['Warm socks', 'given'],
    ])
    // Before the calendar starts no day has begun, so the status moves with the gift.
    expect(swapDoors(all, 3, 5, '2026-11-30').slice(2, 5).map((d) => d.status)).toEqual(['to_buy', 'ordered', 'given'])
  })

  it('drops an own buy-by date that would fall after the new day, keeps one that fits', () => {
    const all = doors()
    all[19] = door(20, { gift_name: 'Late', buy_by: '2026-12-15', buy_by_auto: false })
    all[20] = door(21, { gift_name: 'Early', buy_by: '2026-12-02', buy_by_auto: false })
    const late = swapDoors(all, 20, 10, TODAY)[9]!
    expect([late.gift_name, late.buy_by, late.buy_by_auto]).toEqual(['Late', '2026-12-08', true])
    const early = swapDoors(all, 21, 2, TODAY)[1]!
    expect([early.gift_name, early.buy_by, early.buy_by_auto]).toEqual(['Early', '2026-12-02', false])
  })

  it('leaves the days alone for one day or an unknown one', () => {
    const all = doors()
    expect(swapDoors(all, 5, 5, TODAY)).toBe(all)
    expect(swapDoors(all, 5, 40, TODAY)).toBe(all)
  })

  it('moves the keyboard target over every day, begun or not', () => {
    const days = Array.from({ length: 24 }, (_, i) => i + 1)
    expect(moveTarget(days, 5, 'ArrowRight', 6)).toBe(6)
    expect(moveTarget(days, 5, 'ArrowLeft', 6)).toBe(4)
    expect(moveTarget(days, 4, 'ArrowLeft', 6)).toBe(3)
    expect(moveTarget(days, 1, 'ArrowLeft', 6)).toBe(1) // nothing before day 1
    expect(moveTarget(days, 5, 'ArrowDown', 6)).toBe(11)
    expect(moveTarget(days, 11, 'ArrowUp', 6)).toBe(5)
    expect(moveTarget(days, 8, 'ArrowUp', 6)).toBe(2)
    expect(moveTarget(days, 3, 'ArrowUp', 6)).toBe(3) // no row above
    expect(moveTarget(days, 22, 'ArrowDown', 6)).toBe(22) // no row below
    expect(moveTarget(days, 24, 'ArrowRight', 6)).toBe(24)
    expect(moveTarget(days, 12, 'Home', 6)).toBe(1)
    expect(moveTarget(days, 12, 'End', 6)).toBe(24)
    expect(moveTarget(days, 40, 'ArrowRight', 6)).toBe(40) // an unknown day stays
  })

  it('moves by calendar week in the 7-day grid', () => {
    const days = Array.from({ length: 24 }, (_, i) => i + 1)
    expect(moveTarget(days, 4, 'ArrowDown', 7)).toBe(11) // Friday to Friday
    expect(moveTarget(days, 11, 'ArrowUp', 7)).toBe(4)
    expect(moveTarget(days, 6, 'ArrowRight', 7)).toBe(7) // Sunday to the next Monday
    expect(moveTarget(days, 17, 'ArrowDown', 7)).toBe(24)
    expect(moveTarget(days, 18, 'ArrowDown', 7)).toBe(18) // nothing under Friday Dec 18
    expect(moveTarget(days, 9, 'ArrowUp', 7)).toBe(2)
  })
})

describe('weeks', () => {
  /** `count` days from `start`, the way the server numbers them. */
  const run = (start: string, count = 24) => Array.from({ length: count }, (_, i) => ({ day: i + 1, date: addDays(start, i) }))
  /** A week as text: "x" a day, "." an empty slot, Monday first. */
  const shape = (start: string, count?: number) =>
    weeksOf(run(start, count)).map((w) => w.slots.map((slot) => (slot ? 'x' : '.')).join(''))

  it('reads the weekday from the date itself, Monday first', () => {
    expect(['2026-11-30', '2026-12-01', '2026-12-05', '2026-12-06'].map(weekdayIndex)).toEqual([0, 1, 5, 6])
    expect(weekdayIndex('2028-02-29')).toBe(1) // a leap day, a Tuesday
    expect(weekdayIndex('2027-12-01')).toBe(2)
    expect(['2026-12-04', '2026-12-05', '2026-12-06', '2026-12-07'].map(isWeekend)).toEqual([false, true, true, false])
    expect(weekdayDay('2026-12-01')).toBe('Tue 1 Dec')
    expect(spokenDay('2026-12-05')).toBe('Saturday 5 December')
  })

  it('does not let the browser time zone move a day', () => {
    const before = process.env.TZ
    try {
      for (const zone of ['Pacific/Kiritimati', 'Pacific/Pago_Pago', 'America/Los_Angeles', 'Europe/Vilnius']) {
        process.env.TZ = zone
        expect([weekdayIndex('2026-12-01'), weekdayIndex('2026-12-24')], zone).toEqual([1, 3])
        expect(weeksOf(run('2026-12-01'))[0]!.slots[1]?.day, zone).toBe(1)
      }
    } finally {
      if (before === undefined) delete process.env.TZ
      else process.env.TZ = before
    }
  })

  it('lays Advent 2026 out as Monday-first weeks: day 1 is a Tuesday, day 24 a Thursday', () => {
    const weeks = weeksOf(doors())
    expect(weeks.map(weekLabel)).toEqual(['Week 1: 1–6 Dec', 'Week 2: 7–13 Dec', 'Week 3: 14–20 Dec', 'Week 4: 21–24 Dec'])
    const days = weeks.map((w) => w.slots.map((slot) => slot?.day ?? null))
    expect(days[0]).toEqual([null, 1, 2, 3, 4, 5, 6])
    expect(days[1]).toEqual([7, 8, 9, 10, 11, 12, 13])
    expect(days[3]).toEqual([21, 22, 23, 24, null, null, null])
  })

  it('works out the offset for any start date and year', () => {
    expect(shape('2025-12-01')).toEqual(['xxxxxxx', 'xxxxxxx', 'xxxxxxx', 'xxx....']) // a Monday: no gap
    expect(shape('2024-12-01')).toEqual(['......x', 'xxxxxxx', 'xxxxxxx', 'xxxxxxx', 'xx.....']) // a Sunday
    expect(shape('2027-12-01')).toEqual(['..xxxxx', 'xxxxxxx', 'xxxxxxx', 'xxxxx..']) // a Wednesday
    expect(weeksOf(run('2024-12-01')).map(weekLabel)[0]).toBe('Week 1: 1 Dec')
    // Across a month and a year end.
    expect(weeksOf(run('2026-11-26')).map(weekLabel).slice(0, 2)).toEqual(['Week 1: 26–29 Nov', 'Week 2: 30 Nov – 6 Dec'])
    expect(weeksOf(run('2026-12-28', 10)).map(weekLabel)).toEqual(['Week 1: 28 Dec – 3 Jan', 'Week 2: 4–6 Jan'])
  })

  it('does not depend on the order it is given, and has no weeks without days', () => {
    const all = run('2026-12-01')
    expect(weeksOf([...all].reverse())).toEqual(weeksOf(all))
    expect(weeksOf([])).toEqual([])
    expect(dateRange('2026-12-06', '2026-12-06')).toBe('6 Dec')
  })
})
