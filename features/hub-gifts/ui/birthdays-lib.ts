// Pure helpers for the Birthdays list: words, filters and the person form. No React here.
// Every date and "days until" comes from the server (the giver's own time zone); nothing here reads the clock.
import { formatDate } from '@homehub/sdk'
import type { BirthdaySettings, Group, PersonBody, PersonOut } from './api'
import { weekdayDay } from './lib'

export const GROUPS: Group[] = ['family', 'friends', 'other']

export const GROUP_LABEL: Record<Group, string> = { family: 'Family', friends: 'Friends', other: 'Other' }

/* -------------------------------------------------------------------------------- words */

/** "Today", "Tomorrow", "in 12 days", "in 3 mo"; one that passed: "Yesterday", "2 days ago". */
export function relativeDay(days: number): string {
  if (days === 0) return 'Today'
  if (days === 1) return 'Tomorrow'
  if (days === -1) return 'Yesterday'
  if (days < 0) return `${-days} days ago`
  if (days < 60) return `in ${days} days`
  return `in ${Math.floor(days / 30)} mo`
}

const pad = (n: number) => String(n).padStart(2, '0')

/** "29 Feb": a day and month as the kit writes them, with no year. */
const dayMonth = (day: number, month: number) => {
  const iso = `2024-${pad(month)}-${pad(day)}` // a leap year, so 29 February is a real date
  return formatDate(iso, 'short', { now: iso })
}

/** "Wed 16 Dec"; a 29 February birthday kept on the 28th says so: "Sun 28 Feb (29 Feb)". */
export function birthdayDate(person: Pick<PersonOut, 'birthday' | 'birth_day' | 'birth_month'>): string {
  const date = weekdayDay(person.birthday.date)
  return person.birthday.moved ? `${date} (${dayMonth(person.birth_day, person.birth_month)})` : date
}

/** "turns 30", only when the birth year is known. */
export const turnsLabel = (person: Pick<PersonOut, 'birthday'>) =>
  person.birthday.turns === null ? null : `turns ${person.birthday.turns}`

/** What a screen reader hears for the tick: "Gift for Mila bought". */
export const tickLabel = (name: string) => `Gift for ${name} bought`

/** The star button's name: "Star Mila", and "Unstar Mila" once she is starred. A new person has no name yet. */
export const starLabel = (name: string, starred: boolean) => `${starred ? 'Unstar' : 'Star'} ${name.trim() || 'this person'}`

/** What a star does, with the giver's own windows: "Starred: on Home 6 months ahead, not 30 days." One line on a phone. */
export const starHint = (starred: boolean, settings: Pick<BirthdaySettings, 'window_days' | 'star_window_days'>) =>
  `${starred ? 'Starred: on Home' : 'Star to show on Home'} ${windowLabel(settings.star_window_days)} ahead, not ${windowLabel(settings.window_days)}.`

/* ------------------------------------------------------------------------------ filters */

export type Filter = 'all' | Group | 'starred'

export const FILTERS: { value: Filter; label: string; icon?: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'family', label: 'Family' },
  { value: 'friends', label: 'Friends' },
  { value: 'other', label: 'Other' },
  { value: 'starred', label: 'Starred', icon: 'star' },
]

export function filterPeople(people: PersonOut[], filter: Filter): PersonOut[] {
  if (filter === 'all') return people
  if (filter === 'starred') return people.filter((p) => p.starred)
  return people.filter((p) => p.group === filter)
}

/** What the list says when a filter leaves nobody. */
export const emptyFilterTitle = (filter: Filter) =>
  filter === 'starred' ? 'Nobody is starred yet' : filter === 'all' ? 'No birthdays yet' : `Nobody in ${GROUP_LABEL[filter]} yet`

/** Gifts to buy soon: the number on the Birthdays tab. */
export const dueCount = (people: PersonOut[]) => people.filter((p) => p.birthday.due).length

/* ----------------------------------------------------------------------------- settings */

/** How far ahead Home can look. Another stored value (set through the API) is offered as it is. */
export const WINDOWS = [7, 14, 30, 60, 90, 180, 365]

const WINDOW_LABEL: Record<number, string> = {
  7: '1 week',
  14: '2 weeks',
  30: '30 days',
  60: '2 months',
  90: '3 months',
  180: '6 months',
  365: '1 year',
}

/** "30 days", "6 months". */
export const windowLabel = (days: number) => WINDOW_LABEL[days] ?? `${days} days`

export function windowOptions(current: number): { value: string; label: string }[] {
  const all = WINDOWS.includes(current) ? WINDOWS : [...WINDOWS, current].sort((a, b) => a - b)
  return all.map((days) => ({ value: String(days), label: `${windowLabel(days)} ahead` }))
}

/* ---------------------------------------------------------------------- the person form */

/** January to December, in the kit's words. */
export const MONTHS: { value: string; label: string }[] = Array.from({ length: 12 }, (_, i) => ({
  value: String(i + 1),
  label: formatDate(`2024-${pad(i + 1)}-01`, 'month-name'),
}))

export const DAYS: { value: string; label: string }[] = Array.from({ length: 31 }, (_, i) => ({
  value: String(i + 1),
  label: String(i + 1),
}))

/** Days in a month; without a year February has 29 (the year is not known, so 29 Feb is a real day). */
export const daysInMonth = (month: number, year: number | null) => new Date(Date.UTC(year ?? 2024, month, 0)).getUTCDate()

export type PersonForm = {
  name: string
  group: Group
  day: string
  month: string
  year: string
  starred: boolean
  gift_on: boolean
  /** The gift of the birthday the row is about. Saved with its own call (it belongs to a year). */
  gift: string
  ideas: string
}

export type PersonField = 'name' | 'day' | 'month' | 'year'
export type PersonErrors = Partial<Record<PersonField, string>>

/** The fields in the order they are drawn: a refused Save moves focus to the first one with an error. */
export const PERSON_FIELDS: PersonField[] = ['name', 'day', 'month', 'year']

export function personForm(person?: PersonOut, group: Group = 'family'): PersonForm {
  if (!person) return { name: '', group, day: '', month: '', year: '', starred: false, gift_on: true, gift: '', ideas: '' }
  return {
    name: person.name,
    group: person.group,
    day: String(person.birth_day),
    month: String(person.birth_month),
    year: person.birth_year === null ? '' : String(person.birth_year),
    starred: person.starred,
    gift_on: person.gift_on,
    gift: person.birthday.gift ?? '',
    ideas: person.ideas ?? '',
  }
}

/**
 * The form as the server takes it, or what is wrong, per field and in the field's own words.
 * `thisYear` is the server's year: a birth year cannot be after it.
 */
export function personBody(form: PersonForm, thisYear: number): { body: PersonBody; errors?: undefined } | { errors: PersonErrors; body?: undefined } {
  const errors: PersonErrors = {}
  const name = form.name.trim().replace(/\s+/g, ' ')
  if (!name) errors.name = 'Enter a name.'
  const day = Number(form.day)
  const month = Number(form.month)
  if (!form.day) errors.day = 'Pick the day.'
  if (!form.month) errors.month = 'Pick the month.'
  let year: number | null = null
  const typed = form.year.trim()
  if (typed) {
    year = /^\d{4}$/.test(typed) ? Number(typed) : NaN
    if (!Number.isInteger(year) || year < 1900 || year > thisYear) {
      errors.year = 'Enter a year like 1990, or leave it empty.'
      year = null
    }
  }
  if (!errors.day && !errors.month) {
    const monthName = MONTHS[month - 1]?.label ?? ''
    if (day > daysInMonth(month, null)) errors.day = `${monthName} has ${daysInMonth(month, null)} days.`
    else if (year !== null && day > daysInMonth(month, year)) errors.year = `${year} had no 29 February.`
  }
  if (Object.keys(errors).length > 0) return { errors }
  return {
    body: {
      name,
      group: form.group,
      birth_day: day,
      birth_month: month,
      birth_year: year,
      starred: form.starred,
      gift_on: form.gift_on,
      ideas: form.ideas.trim() || null,
    },
  }
}

/** Only the fields of `body` that differ from the person as it is stored. */
export function personChanges(body: PersonBody, person: PersonOut): Partial<PersonBody> {
  const out: Partial<PersonBody> = {}
  for (const key of Object.keys(body) as (keyof PersonBody)[]) {
    if (body[key] !== person[key]) Object.assign(out, { [key]: body[key] })
  }
  return out
}
