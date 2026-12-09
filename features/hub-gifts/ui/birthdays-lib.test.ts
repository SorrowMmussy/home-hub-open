import { describe, expect, it } from 'vitest'
import {
  birthdayDate,
  daysInMonth,
  dueCount,
  emptyFilterTitle,
  filterPeople,
  MONTHS,
  personBody,
  personChanges,
  personForm,
  relativeDay,
  starHint,
  starLabel,
  tickLabel,
  turnsLabel,
  windowLabel,
  windowOptions,
  type PersonForm,
} from './birthdays-lib'
import { people, person } from './testing'

describe('words', () => {
  it('says how far a birthday is, in days and then in months', () => {
    expect(relativeDay(0)).toBe('Today')
    expect(relativeDay(1)).toBe('Tomorrow')
    expect(relativeDay(2)).toBe('in 2 days')
    expect(relativeDay(12)).toBe('in 12 days')
    expect(relativeDay(59)).toBe('in 59 days')
    expect(relativeDay(60)).toBe('in 2 mo')
    expect(relativeDay(95)).toBe('in 3 mo')
    expect(relativeDay(364)).toBe('in 12 mo')
  })

  it('says how long ago a birthday with no gift passed', () => {
    expect(relativeDay(-1)).toBe('Yesterday')
    expect(relativeDay(-2)).toBe('2 days ago')
    expect(relativeDay(-7)).toBe('7 days ago')
  })

  it('writes the date with its weekday, and the real day of a 29 February kept on the 28th', () => {
    expect(birthdayDate(person(1, 'Robin'))).toBe('Sun 20 Dec')
    const leap = person(2, 'Ted', { birth_day: 29, birth_month: 2, birthday: { date: '2027-02-28', year: 2027, moved: true } })
    expect(birthdayDate(leap)).toBe('Sun 28 Feb (29 Feb)')
    const itsOwnDay = person(2, 'Ted', { birth_day: 29, birth_month: 2, birthday: { date: '2028-02-29', year: 2028 } })
    expect(birthdayDate(itsOwnDay)).toBe('Tue 29 Feb')
  })

  it('says the age only when the birth year is known', () => {
    expect(turnsLabel(person(1, 'Robin'))).toBeNull()
    expect(turnsLabel(person(1, 'Robin', { birthday: { turns: 30 } }))).toBe('turns 30')
    expect(tickLabel('Robin')).toBe('Gift for Robin bought')
  })

  it('names the star by what a tap does, also before the person has a name', () => {
    expect(starLabel('Mila', false)).toBe('Star Mila')
    expect(starLabel('Mila', true)).toBe('Unstar Mila')
    expect(starLabel('  ', false)).toBe('Star this person')
    expect(starLabel('', true)).toBe('Unstar this person')
  })

  it("says what a star does, with the giver's own windows", () => {
    const settings = { window_days: 30, star_window_days: 180 }
    expect(starHint(false, settings)).toBe('Star to show on Home 6 months ahead, not 30 days.')
    expect(starHint(true, settings)).toBe('Starred: on Home 6 months ahead, not 30 days.')
    expect(starHint(true, { window_days: 14, star_window_days: 45 })).toBe('Starred: on Home 45 days ahead, not 2 weeks.')
  })
})

describe('filters', () => {
  it('keeps the order and shows one group, or the starred people', () => {
    const names = (filter: Parameters<typeof filterPeople>[1]) => filterPeople(people(), filter).map((p) => p.name)
    expect(names('all')).toEqual(['Robin', 'Mila', 'Sam', 'Kim', 'Grandpa Ted'])
    expect(names('family')).toEqual(['Robin', 'Mila', 'Grandpa Ted'])
    expect(names('friends')).toEqual(['Sam'])
    expect(names('other')).toEqual(['Kim'])
    expect(names('starred')).toEqual(['Mila', 'Grandpa Ted'])
  })

  it('says what is missing when a filter leaves nobody', () => {
    expect(emptyFilterTitle('friends')).toBe('Nobody in Friends yet')
    expect(emptyFilterTitle('starred')).toBe('Nobody is starred yet')
    expect(emptyFilterTitle('all')).toBe('No birthdays yet')
  })

  it('counts the gifts to buy soon', () => {
    expect(dueCount(people())).toBe(2)
    expect(dueCount([])).toBe(0)
  })
})

describe('settings', () => {
  it('names the windows in days, weeks and months', () => {
    expect(windowLabel(30)).toBe('30 days')
    expect(windowLabel(180)).toBe('6 months')
    expect(windowLabel(45)).toBe('45 days')
    expect(windowOptions(30).map((o) => o.label)).toEqual([
      '1 week ahead',
      '2 weeks ahead',
      '30 days ahead',
      '2 months ahead',
      '3 months ahead',
      '6 months ahead',
      '1 year ahead',
    ])
  })

  it('offers a window that was set through the API, in its place', () => {
    expect(windowOptions(45).map((o) => o.value)).toEqual(['7', '14', '30', '45', '60', '90', '180', '365'])
  })
})

describe('person form', () => {
  const form = (over: Partial<PersonForm> = {}): PersonForm => ({ ...personForm(), name: 'Robin', day: '20', month: '12', ...over })

  it('has twelve months in words and knows their lengths', () => {
    expect(MONTHS.map((m) => m.label)).toEqual([
      'January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December',
    ]) // prettier-ignore
    expect(daysInMonth(2, null)).toBe(29)
    expect(daysInMonth(2, 1993)).toBe(28)
    expect(daysInMonth(4, null)).toBe(30)
  })

  it('starts empty, in the group it is told, with a gift planned', () => {
    expect(personForm()).toEqual({ name: '', group: 'family', day: '', month: '', year: '', starred: false, gift_on: true, gift: '', ideas: '' })
    expect(personForm(undefined, 'friends').group).toBe('friends')
  })

  it('is filled from a person, with the gift of the birthday the row is about', () => {
    expect(personForm(people()[1])).toEqual({
      name: 'Mila',
      group: 'family',
      day: '3',
      month: '12',
      year: '2017',
      starred: true,
      gift_on: true,
      gift: 'Brick set',
      ideas: 'Likes dinosaurs',
    })
  })

  it('becomes the body the server takes', () => {
    expect(personBody(form({ name: '  Robin   B. ', year: ' 1996 ', ideas: ' Tea \n', starred: true }), 2026)).toEqual({
      body: { name: 'Robin B.', group: 'family', birth_day: 20, birth_month: 12, birth_year: 1996, starred: true, gift_on: true, ideas: 'Tea' },
    })
    expect(personBody(form(), 2026).body).toMatchObject({ birth_year: null, ideas: null })
  })

  it('says what is missing, per field', () => {
    expect(personBody(personForm(), 2026).errors).toEqual({ name: 'Enter a name.', day: 'Pick the day.', month: 'Pick the month.' })
  })

  it('refuses a day that is not in its month', () => {
    expect(personBody(form({ day: '31', month: '4' }), 2026).errors).toEqual({ day: 'April has 30 days.' })
    expect(personBody(form({ day: '30', month: '2' }), 2026).errors).toEqual({ day: 'February has 29 days.' })
    expect(personBody(form({ day: '29', month: '2' }), 2026).body).toMatchObject({ birth_day: 29, birth_month: 2, birth_year: null })
    expect(personBody(form({ day: '29', month: '2', year: '1992' }), 2026).body).toMatchObject({ birth_year: 1992 })
    expect(personBody(form({ day: '29', month: '2', year: '1993' }), 2026).errors).toEqual({ year: '1993 had no 29 February.' })
  })

  it('refuses a year that is not a year, is too old or has not come', () => {
    const error = { year: 'Enter a year like 1990, or leave it empty.' }
    for (const year of ['96', '19960', 'abcd', '1899', '2027']) {
      expect(personBody(form({ year }), 2026).errors).toEqual(error)
    }
    expect(personBody(form({ year: '2026' }), 2026).body).toMatchObject({ birth_year: 2026 })
  })

  it('sends only what changed when a person is edited', () => {
    const mila = people()[1]!
    const same = personBody(personForm(mila), 2026).body!
    expect(personChanges(same, mila)).toEqual({})
    const edited = personBody({ ...personForm(mila), name: 'Mila R.', year: '', gift_on: false }, 2026).body!
    expect(personChanges(edited, mila)).toEqual({ name: 'Mila R.', birth_year: null, gift_on: false })
  })
})
