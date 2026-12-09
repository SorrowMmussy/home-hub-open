// Pure helpers: money, dates, labels and the autosave diff. No React here, so it is easy to test.
// Money and dates are written by the kit's formatters; the module keeps no month names.
import { formatCents, formatDate } from '@homehub/sdk'
import type { DoorOut, DoorPatch, GiftLine, GiftStatus, PrepLine, Source, TodayOut } from './api'

/* -------------------------------------------------------------------------------- money */

export type Euros = { ok: true; cents: number | null } | { ok: false }

/**
 * Euros typed by a person → integer cents. Accepts "12", "12.5", "12,50", "€ 12.50"; empty is
 * `null` (no amount). Anything else, or more than 2 decimals, is not ok. No float maths.
 */
export function parseEuros(input: string): Euros {
  const text = input.replace(/€/g, '').replace(/\s+/g, '').replace(',', '.')
  if (text === '') return { ok: true, cents: null }
  const match = /^(\d{1,9})(?:\.(\d{0,2}))?$/.exec(text)
  if (!match) return { ok: false }
  const whole = Number(match[1])
  const fraction = Number((match[2] ?? '').padEnd(2, '0'))
  return { ok: true, cents: whole * 100 + fraction }
}

/** Cents → the text an input shows: "12" for whole euros, "12.50" otherwise, "" for none. */
export function centsToInput(cents: number | null | undefined): string {
  if (cents === null || cents === undefined) return ''
  const whole = Math.floor(cents / 100)
  const rest = cents % 100
  return rest === 0 ? String(whole) : `${whole}.${String(rest).padStart(2, '0')}`
}

/** A round amount such as a budget: "€200" when whole, "€150.50" otherwise. */
export const roundMoney = (cents: number, currency: string) => formatCents(cents, { currency, whole: cents % 100 === 0 })

/** The words of the money meter: "€40.00 of €200 spent", or "€40.00 spent" without a budget. */
export function spentLine(spent: number, budget: number | null, currency: string): string {
  const amount = formatCents(spent, { currency })
  return budget === null ? `${amount} spent` : `${amount} of ${roundMoney(budget, currency)} spent`
}

/* -------------------------------------------------------------------------------- dates */

/** "2026-12-03" → its parts, read as a calendar date (no time zone can move the day). */
export function dateParts(iso: string): { year: number; month: number; day: number } {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number)
  return { year: y ?? 1970, month: m ?? 1, day: d ?? 1 }
}

/**
 * "2026-12-03" → "3 Dec". A day of a calendar is written without its year (the calendar says it),
 * so the browser's own date never changes the text.
 */
export const formatDay = (iso: string) => formatDate(iso, 'short', { now: iso })

/** "2026-12-03" plus `days` (may be negative) → "2026-11-26". Pure calendar maths in UTC. */
export function addDays(iso: string, days: number): string {
  const { year, month, day } = dateParts(iso)
  return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10)
}

const utcDay = (iso: string) => {
  const { year, month, day } = dateParts(iso)
  return Date.UTC(year, month - 1, day)
}

/** Whole days from one date to another ("2026-11-30" → "2026-12-03" is 3). */
export const daysBetween = (from: string, to: string) => Math.round((utcDay(to) - utcDay(from)) / 86_400_000)

/** Weeks start on Monday: the grid's header row. */
export const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'] as const

/**
 * The weekday of a calendar date: 0 = Monday … 6 = Sunday. Read from the date the server gave (it
 * is already the calendar's own day), so the browser's time zone cannot move it.
 */
export const weekdayIndex = (iso: string) => (new Date(utcDay(iso)).getUTCDay() + 6) % 7

export const isWeekend = (iso: string) => weekdayIndex(iso) >= 5

/** "2026-12-01" → "Tue 1 Dec": the line under a day's number. */
export const weekdayDay = (iso: string) => formatDate(iso, 'day')

/** "2026-12-01" → "Tuesday 1 December": what a screen reader says. */
export const spokenDay = (iso: string) => formatDate(iso, 'weekday')

/** "1–6 Dec", "28 Nov – 4 Dec", or "6 Dec" for a single day. */
export function dateRange(from: string, to: string): string {
  if (from === to) return formatDay(from)
  if (dateParts(from).month === dateParts(to).month) return `${dateParts(from).day}–${formatDay(to)}`
  return `${formatDay(from)} – ${formatDay(to)}`
}

export type Week<T> = {
  /** 1 for the week the calendar starts in. */
  number: number
  /** Monday to Sunday; `null` where the calendar has no day (before the start, after the end). */
  slots: (T | null)[]
  first: T
  last: T
}

/**
 * The days as calendar weeks, Monday first. The first day sits in its own weekday's column (a
 * start on a Tuesday leaves Monday empty), and the last week ends with empty slots after the
 * last day. Works for any start date: the offset comes from the dates themselves.
 */
export function weeksOf<T extends { date: string }>(days: T[]): Week<T>[] {
  const sorted = [...days].sort((a, b) => a.date.localeCompare(b.date))
  const start = sorted[0]
  if (!start) return []
  const monday = addDays(start.date, -weekdayIndex(start.date))
  const rows: (T | null)[][] = []
  for (const day of sorted) {
    const at = daysBetween(monday, day.date)
    while (rows.length <= Math.floor(at / 7)) rows.push(Array<T | null>(7).fill(null))
    rows[Math.floor(at / 7)]![at % 7] = day
  }
  const weeks: Week<T>[] = []
  for (const slots of rows) {
    const filled = slots.filter((slot): slot is T => slot !== null)
    const first = filled[0]
    const last = filled[filled.length - 1]
    if (first && last) weeks.push({ number: weeks.length + 1, slots, first, last })
  }
  return weeks
}

/** "Week 1: 1–6 Dec". */
export const weekLabel = (week: Week<{ date: string }>) =>
  `Week ${week.number}: ${dateRange(week.first.date, week.last.date)}`

/* ------------------------------------------------------------------------------- labels */

export const GIFT_STATUSES: GiftStatus[] = ['idea', 'to_buy', 'ordered', 'arrived', 'wrapped', 'given']

export const STATUS_LABEL: Record<GiftStatus, string> = {
  idea: 'Idea',
  to_buy: 'To buy',
  ordered: 'Ordered',
  arrived: 'Arrived',
  wrapped: 'Wrapped',
  given: 'Given',
}

/**
 * The kit `StatusDot` tone of each status: grey, then amber while it is still to get, the accent once it
 * is home, green once given. Never `out`: "not bought yet" is a plan, not an alarm. The word always shows.
 */
export const STATUS_TONE: Record<GiftStatus, 'neutral' | 'warn' | 'accent' | 'in'> = {
  idea: 'neutral',
  to_buy: 'warn',
  ordered: 'warn',
  arrived: 'accent',
  wrapped: 'accent',
  given: 'in',
}

export const SOURCE_LABEL: Record<Source, string> = { shop: 'In a shop', online: 'Online order' }

export const isBought = (status: GiftStatus) => status !== 'idea' && status !== 'to_buy'

/** The status one tick ahead (the server does the same in `/advance`). */
export function nextStatus(status: GiftStatus, source: Source): GiftStatus {
  if (!isBought(status)) return source === 'online' ? 'ordered' : 'arrived'
  return GIFT_STATUSES[Math.min(GIFT_STATUSES.indexOf(status) + 1, GIFT_STATUSES.length - 1)] ?? status
}

/** What one step forward makes of it: "Bought", "Ordered", "Arrived", "Wrapped", "Given". */
export function tickLabel(status: GiftStatus, source: Source): string {
  if (!isBought(status)) return source === 'online' ? 'Ordered' : 'Bought'
  return STATUS_LABEL[nextStatus(status, source)]
}

/** The button that moves a gift one step: "Mark bought", "Mark ordered", "Mark arrived". */
export const markLabel = (status: GiftStatus, source: Source) => `Mark ${tickLabel(status, source).toLowerCase()}`

/** The tile's accessible name: "Day 3: Scarf, Wrapped". */
export function tileLabel(door: Pick<DoorOut, 'day' | 'gift_name' | 'status'>): string {
  return door.gift_name ? `Day ${door.day}: ${door.gift_name}, ${STATUS_LABEL[door.status]}` : `Day ${door.day}: no gift yet`
}

/** "by 3 Dec". */
export const buyByLabel = (iso: string) => `by ${formatDay(iso)}`

/* -------------------------------------------------------------------------------- today */

/** "Day 6: Scarf", or "Day 6" while it has no gift. */
export const giftRef = (line: Pick<GiftLine, 'day' | 'gift_name'>) =>
  line.gift_name ? `Day ${line.day}: ${line.gift_name}` : `Day ${line.day}`

/** The same inside a name or a sentence: "Mark bought, day 6: Scarf". */
export const giftRefInline = (line: Pick<GiftLine, 'day' | 'gift_name'>) => giftRef(line).replace(/^Day/, 'day')

/**
 * "Give today: Scarf (under the pillow)". The server stores today's day as given from 00:00, but it is
 * not handed over yet, so the line never says "given": it says what to do.
 */
export function giveLine(give: GiftLine): string {
  if (!give.gift_name) return `Day ${give.day} has no gift yet`
  return `Give today: ${give.gift_name}${give.note ? ` (${give.note})` : ''}`
}

/** "Wrap tonight: Candle", "For tomorrow: Candle is still ordered", … */
export function prepLine(prep: PrepLine): string {
  const gift = prep.gift_name ?? `day ${prep.day}`
  switch (prep.action) {
    case 'plan':
      return `Tomorrow, day ${prep.day}, has no gift yet`
    case 'buy':
      return `For tomorrow: ${gift} is still to buy`
    case 'wait':
      return `For tomorrow: ${gift} is still ordered`
    case 'wrap':
      return `Wrap tonight: ${gift}`
    default:
      return `For tomorrow: ${gift} is ready`
  }
}

/** "Starts Tue 1 Dec, in 2 days" / "Starts tomorrow, Tue 1 Dec". */
export function startsLine(today: TodayOut, startDate: string): string {
  const n = today.starts_in_days
  const day = weekdayDay(startDate)
  return n === 1 ? `Starts tomorrow, ${day}` : `Starts ${day}, in ${n} days`
}

/** The one-line summary for the calendar row and the Home widget. */
export function todaySummary(today: TodayOut, startDate: string): string {
  if (today.phase === 'before') return startsLine(today, startDate)
  if (today.phase === 'after' || !today.give) return 'All days are done'
  return giveLine(today.give)
}

/* ----------------------------------------------------------------------------- shopping */

export const NO_SHOP = 'No shop yet'

export type ShopGroup = { shop: string; doors: DoorOut[]; cents: number }

const byBuyBy = (a: DoorOut, b: DoorOut) => a.buy_by.localeCompare(b.buy_by) || a.day - b.day

/**
 * Everything named and not yet bought, grouped by shop. Inside a group the nearest buy-by date
 * comes first; groups are ordered by their nearest date too. Shop names group case-insensitively.
 */
export function shoppingGroups(doors: DoorOut[]): ShopGroup[] {
  const groups = new Map<string, ShopGroup>()
  for (const door of doors.filter((d) => d.gift_name && !isBought(d.status)).sort(byBuyBy)) {
    const shop = door.shop?.trim() || NO_SHOP
    const key = shop.toLowerCase()
    const group = groups.get(key) ?? { shop, doors: [], cents: 0 }
    group.doors.push(door)
    group.cents += door.price_cents ?? 0
    groups.set(key, group)
  }
  return [...groups.values()]
}

/** Ordered and still on its way, nearest day first. */
export const onTheWay = (doors: DoorOut[]) => doors.filter((d) => d.gift_name && d.status === 'ordered')

/** The first day without a gift, from `from` on (wrapping round); `null` when every day has one. */
export function nextEmptyDay(doors: DoorOut[], from = 1): number | null {
  const empty = doors.filter((d) => !d.gift_name).map((d) => d.day)
  return empty.find((day) => day >= from) ?? empty[0] ?? null
}

/* --------------------------------------------------------------------------------- swap */

/** Days between "buy it" and the day (the server's `rules.LEAD_DAYS`). */
export const LEAD_DAYS: Record<Source, number> = { shop: 2, online: 7 }

/**
 * A day begins at 00:00 of its date in the calendar's zone (`today` is the server's date there).
 * From then on it is given and stays given. It still swaps: only what it holds moves.
 */
export const hasBegun = (door: Pick<DoorOut, 'date'>, today: string) => door.date <= today

const DAY_CONTENT = [
  'gift_name',
  'notes',
  'shop',
  'link_url',
  'price_cents',
  'source',
  'source_auto',
  'buy_by',
  'buy_by_auto',
  'status',
  'photo_id',
] as const satisfies readonly (keyof DoorOut)[]

type DayContent = Pick<DoorOut, (typeof DAY_CONTENT)[number]>

function contentOf(door: DoorOut): DayContent {
  const out = {} as Record<string, unknown>
  for (const key of DAY_CONTENT) out[key] = door[key]
  return out as DayContent
}

/**
 * One day's content on another day: the number and date stay, the buy-by date follows. With
 * `keepStatus` the day's own status stays too.
 */
function moveTo(door: DoorOut, content: DayContent, keepStatus: boolean): DoorOut {
  const moved: DoorOut = { ...door, ...content, status: keepStatus ? door.status : content.status }
  // An own buy-by date after the new day goes back to the default; the default follows the date.
  if (!moved.buy_by_auto && moved.buy_by > moved.date) moved.buy_by_auto = true
  if (moved.buy_by_auto) moved.buy_by = addDays(moved.date, -LEAD_DAYS[moved.source])
  return moved
}

/**
 * Days `a` and `b` trade everything but their number and date: what the server's swap does, for
 * the optimistic update and the live preview while dragging. Same `a` and `b`: unchanged.
 *
 * When either day has begun (`today` is the calendar's date), no status moves: the begun day stays
 * given and the other day keeps the stage it had reached.
 */
export function swapDoors(doors: DoorOut[], a: number, b: number, today: string): DoorOut[] {
  const first = doors.find((d) => d.day === a)
  const second = doors.find((d) => d.day === b)
  if (!first || !second || a === b) return doors
  const keepStatus = hasBegun(first, today) || hasBegun(second, today)
  return doors.map((d) =>
    d.day === a ? moveTo(d, contentOf(second), keepStatus) : d.day === b ? moveTo(d, contentOf(first), keepStatus) : d,
  )
}

export type MoveKey = 'ArrowLeft' | 'ArrowRight' | 'ArrowUp' | 'ArrowDown' | 'Home' | 'End'

/**
 * The keyboard move in the grid of days: one step left or right, one row up or down (`columns`
 * days), or the first or last day. Where there is no day in that direction the target stays.
 */
export function moveTarget(days: number[], current: number, key: MoveKey, columns: number): number {
  const index = days.indexOf(current)
  if (index < 0) return current
  if (key === 'Home') return days[0] ?? current
  if (key === 'End') return days[days.length - 1] ?? current
  const step = key === 'ArrowLeft' ? -1 : key === 'ArrowRight' ? 1 : key === 'ArrowUp' ? -columns : columns
  return days[index + step] ?? current
}

/* ------------------------------------------------------------------------------- budget */

export type Budget = {
  /** Ordered or later: money that is gone. */
  spent: number
  /** Every priced gift, spent or not. */
  planned: number
  /** Priced and not bought yet (`planned - spent`), so no money is counted twice. */
  stillPlanned: number
  budget: number | null
  /** Budget minus planned; `null` without a budget. Negative: the plan is over it. */
  left: number | null
}

export function budgetOf(spent: number, planned: number, budget: number | null): Budget {
  return {
    spent,
    planned,
    stillPlanned: Math.max(0, planned - spent),
    budget,
    left: budget === null ? null : budget - planned,
  }
}

/* ------------------------------------------------------------------------------ autosave */

export const DOOR_TEXT_FIELDS = ['gift_name', 'notes', 'shop', 'link_url', 'price', 'buy_by'] as const

export type DoorTextField = (typeof DOOR_TEXT_FIELDS)[number]

/** The day editor's form: every text as a string ("" = nothing), price in euros. */
export type DoorForm = Record<DoorTextField, string> & { source: Source; status: GiftStatus }

export type DoorFormKey = keyof DoorForm

export function doorForm(door: DoorOut): DoorForm {
  return {
    source: door.source,
    status: door.status,
    gift_name: door.gift_name ?? '',
    notes: door.notes ?? '',
    shop: door.shop ?? '',
    link_url: door.link_url ?? '',
    price: centsToInput(door.price_cents),
    buy_by: door.buy_by,
  }
}

export const PRICE_ERROR = 'Enter the price in euros, like 12.50.'

/**
 * What to send for autosave: only the fields that differ from what was last saved. Empty text is
 * `null` (an empty buy-by date means "back to the default"). A price that does not parse is left
 * out and reported in `error` (the draft stays).
 */
export function doorPatch(
  form: DoorForm,
  saved: DoorForm,
): { body: DoorPatch; keys: DoorFormKey[]; error: string | null } {
  const body: DoorPatch = {}
  const keys: DoorFormKey[] = []
  let error: string | null = null
  if (form.source !== saved.source) {
    body.source = form.source
    keys.push('source')
  }
  if (form.status !== saved.status) {
    body.status = form.status
    keys.push('status')
  }
  for (const key of DOOR_TEXT_FIELDS) {
    const value = form[key]
    if (value === saved[key]) continue
    if (key === 'price') {
      const euros = parseEuros(value)
      if (!euros.ok) {
        error = PRICE_ERROR
        continue
      }
      body.price_cents = euros.cents
    } else {
      body[key] = value.trim() === '' ? null : value
    }
    keys.push(key)
  }
  return { body, keys, error }
}
