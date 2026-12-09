// Pure helpers: the morning form's slots, the words on screen and the small time maths. No React
// here, so it is easy to test.
import type { HistoryDay, Mit, Plan, Settings, Suggestion, Today } from './api'

/* ------------------------------------------------------------------------- the morning form */

/** One line of the morning form: what is typed, and the backlog item it was picked from (if any). */
export type Slot = { title: string; itemId?: number }

/** The one thing and two extras. */
export const MAX_SLOTS = 3

const filled = (slot: Slot) => slot.title.trim() !== ''

/** The form's first state: today's plan when there is one, else one empty line (with any draft). */
export function slotsOf(t: Today, draft = ''): Slot[] {
  if (t.mits.length > 0) return t.mits.map((m) => ({ title: m.title, itemId: m.item_id }))
  return [{ title: draft }]
}

export const isPicked = (slots: Slot[], s: Suggestion) => slots.some((slot) => slot.itemId === s.item_id)

/** No line is free and no more can be added. */
export const isFull = (slots: Slot[]) => slots.length >= MAX_SLOTS && slots.every(filled)

/**
 * A tap on a suggestion. It takes the first free line, so the first tap is the one thing and the
 * next ones are extras; a tap on a picked one takes it out again.
 */
export function toggleSuggestion(slots: Slot[], s: Suggestion): Slot[] {
  const at = slots.findIndex((slot) => slot.itemId === s.item_id)
  if (at === 0) return [{ title: '' }, ...slots.slice(1)]
  if (at > 0) return slots.filter((_, i) => i !== at)
  const picked: Slot = { title: s.title, itemId: s.item_id }
  const free = slots.findIndex((slot) => !filled(slot))
  if (free >= 0) return slots.map((slot, i) => (i === free ? picked : slot))
  return slots.length < MAX_SLOTS ? [...slots, picked] : slots
}

/** What the form sends: the first filled line is the one thing. Null while nothing is written. */
export function planOf(slots: Slot[], when: string): Plan | null {
  const [highlight, ...extras] = slots.filter(filled).map((slot) => {
    const title = slot.title.trim()
    return slot.itemId === undefined ? { title } : { item_id: slot.itemId, title }
  })
  if (!highlight) return null
  return { highlight, extras, when: when.trim() || null }
}

export const WHEN_CHIPS = ['Morning', 'After lunch', 'Evening']

const SOURCE_LABELS: Record<Suggestion['source'], string> = {
  yesterday: 'From yesterday',
  earlier: 'From last time',
  inbox: 'From your inbox',
}

/** One-tap picks in the order the server sends them, grouped under plain labels. */
export function suggestionGroups(list: Suggestion[]): { label: string; items: Suggestion[] }[] {
  const groups: { label: string; items: Suggestion[] }[] = []
  for (const s of list) {
    const label = SOURCE_LABELS[s.source]
    const last = groups[groups.length - 1]
    if (last && last.label === label) last.items.push(s)
    else groups.push({ label, items: [s] })
  }
  return groups
}

/* ------------------------------------------------------------------------------- the day */

/** What Today shows: the question, the day with its one thing, or a closed day. */
export function dayPhase(t: Today): 'pick' | 'day' | 'closed' {
  if (t.day?.evening_done_at) return 'closed'
  return t.mits.length > 0 ? 'day' : 'pick'
}

/**
 * The one thing and the extras the day shows. A closed day is a done-list: it keeps what got done
 * and says nothing of the rest (that is back in the inbox).
 */
export function dayParts(t: Today): { one: Mit | undefined; extras: Mit[] } {
  if (dayPhase(t) !== 'closed') return { one: t.mits[0], extras: t.mits.slice(1) }
  const done = t.mits.filter((m) => m.done)
  return { one: done.find((m) => m.rank === 1), extras: done.filter((m) => m.rank !== 1) }
}

/** "1 of 3 done" for a day with extras; nothing when the one thing stands alone. */
export function doneText(mits: Mit[]): string | undefined {
  if (mits.length < 2) return undefined
  return `${mits.filter((m) => m.done).length} of ${mits.length} done`
}

/** The quiet count. It only grows, and a month without a day yet says nothing. */
export function showedUpText(days: number): string | undefined {
  if (days <= 0) return undefined
  return days === 1 ? 'Showed up 1 day this month' : `Showed up ${days} days this month`
}

export function toMinutes(hhmm: string): number {
  const [h, m] = hhmm.split(':').map(Number)
  return (h ?? 0) * 60 + (m ?? 0)
}

const EVENING_FROM = 17 * 60

/** From 17:00, or from two hours before the evening nudge when that comes first. */
export function isEvening(settings: Pick<Settings, 'nudge_evening'>, now: Date): boolean {
  const minutes = now.getHours() * 60 + now.getMinutes()
  const nudge = settings.nudge_evening ? toMinutes(settings.nudge_evening) - 120 : EVENING_FROM
  return minutes >= Math.min(nudge, EVENING_FROM)
}

/* ---------------------------------------------------------------------------- two minutes */

export const TWO_MINUTES_MS = 2 * 60 * 1000

/** "1:42" for what is left of the two minutes. */
export function clockText(ms: number): string {
  const seconds = Math.max(0, Math.ceil(ms / 1000))
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

/* -------------------------------------------------------------------------------- history */

/** The one word a past day gets, if any: no word for a day the one thing stayed open. */
export function outcomeWord(day: Pick<HistoryDay, 'done' | 'did_it'>): 'Done' | 'Partly' | null {
  if (day.done) return 'Done'
  return day.did_it === 'partly' ? 'Partly' : null
}

/** "2 extras done" when some got done; a day without them, or with none done, says nothing. */
export function extrasText(day: Pick<HistoryDay, 'extras_done'>): string | undefined {
  if (day.extras_done <= 0) return undefined
  return day.extras_done === 1 ? '1 extra done' : `${day.extras_done} extras done`
}
