// Numbers and dates of the Contrarian screens: thin wrappers over the kit's formatters, so every figure reads as it does in the rest of the Hub: en-GB, no space before a
// percent sign, a real minus sign, three-letter months. Euro amounts are not formatted here: they
// are a kit `Money` (it hides itself in Present mode). Prices are not private and never hidden.
import { formatDate, formatMoney, formatNumber, formatPercent, formatTime } from '@homehub/sdk'

/** The real minus sign (U+2212). */
export const MINUS = '−'
/** What a missing value reads as: a word, never a dash. */
export const NOT_SET = 'Not set'
export const NOT_KNOWN = 'Not known'

function bad(value: number | null | undefined): value is null | undefined {
  return value === null || value === undefined || !Number.isFinite(value)
}

/** Currencies whose short symbol cannot be mistaken on these pages ("$" is the US dollar here). */
const SHORT_SYMBOL = new Set(['USD', 'EUR', 'GBP', 'JPY'])

/** A price or a level in the instrument's currency: 2 decimals, 4 under 1 ("$36.90", "$0.4567"). */
export function price(value: number | null | undefined, currency = 'USD'): string {
  if (bad(value)) return NOT_SET
  const digits = Math.abs(value) < 1 && value !== 0 ? 4 : 2
  return formatMoney(value, { currency, digits, symbol: SHORT_SYMBOL.has(currency) ? 'short' : 'standard' })
}

/** A profit or loss or a change in percent: one decimal, signed ("+18.5%", "−8.1%"). 0.185 is 18.5%. */
export function pct(share: number | null | undefined, { signed = true }: { signed?: boolean } = {}): string {
  if (bad(share)) return NOT_KNOWN
  return formatPercent(share, { digits: 1, sign: signed ? 'always' : 'auto' })
}

/** A weight or a share: whole ("5%"), and "<1%" for a small one. */
export function weight(share: number | null | undefined): string {
  if (bad(share)) return NOT_SET
  if (share > 0 && Math.round(share * 100) < 1) return '<1%'
  return formatPercent(share)
}

/** How far the price still has to rise to the sell point ("99% to go"); none left: "reached". */
export function toGo(share: number | null | undefined): string {
  if (bad(share)) return NOT_KNOWN
  if (share <= 0) return 'reached'
  return `${formatPercent(share)} to go`
}

/** A P/E or another plain ratio: one decimal ("6.4"). */
export function ratio(value: number | null | undefined): string {
  if (bad(value)) return NOT_KNOWN
  return formatNumber(value, { digits: 1 })
}

/** A multiple inside a worked-out table ("13.3x"). In a sentence use `times`. */
export function multiple(value: number | null | undefined): string {
  if (bad(value)) return NOT_KNOWN
  return `${ratio(value)}x`
}

/** A multiple in words: "2 times", "2.4 times", "1 time". */
export function times(value: number | null | undefined): string {
  if (bad(value)) return NOT_KNOWN
  // under 1 a ratio keeps two decimals ("0.46 times"), so it never reads "0 times" when it is not 0
  const small = Math.abs(value) < 1
  const rounded = small ? Math.round(value * 100) / 100 : Math.round(value * 10) / 10
  if (rounded === 0) return `${formatNumber(0)} times`
  const digits = Number.isInteger(rounded) ? 0 : Number.isInteger(Math.round(rounded * 1000) / 100) ? 1 : 2
  const text = digits ? formatNumber(rounded, { digits }) : formatNumber(rounded)
  return `${text} ${rounded === 1 ? 'time' : 'times'}`
}

/** A quantity: up to 4 decimals, trailing zeros dropped ("3.4 shares", "1 share"). Wrap it in `Private`. */
export function shares(quantity: string | number | null | undefined, { unit = true }: { unit?: boolean } = {}): string {
  if (quantity === null || quantity === undefined || quantity === '') return NOT_SET
  const n = typeof quantity === 'number' ? quantity : Number(quantity)
  if (!Number.isFinite(n)) return NOT_SET
  const decimals = Math.min(4, (String(Math.abs(n)).split('.')[1] ?? '').replace(/0+$/, '').length)
  const text = formatNumber(Math.round(n * 1e4) / 1e4, { digits: decimals })
  if (!unit) return text
  return `${text} ${Math.abs(n) === 1 ? 'share' : 'shares'}`
}

/** "25 Nov", and "3 Feb 2025" when it is not this year. A day is a calendar day; it never shifts. */
export function day(iso: string | null | undefined): string {
  if (!iso) return NOT_KNOWN
  const date = iso.slice(0, 10)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return NOT_KNOWN
  return formatDate(date, 'short')
}

/** "2 December 2026". */
export function longDay(iso: string | null | undefined): string {
  if (!iso) return NOT_KNOWN
  const date = iso.slice(0, 10)
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return NOT_KNOWN
  return formatDate(date, 'long')
}

/** Today in the browser, as YYYY-MM-DD (local). */
export function todayIso(now: Date = new Date()): string {
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}-${m}-${d}`
}

/** A moment from the server (ISO with an offset, or "2026-11-21 07:12" in UTC) as a `Date`. */
export function parseMoment(text: string | null | undefined): Date | null {
  if (!text) return null
  const plain = /^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)$/.exec(text.trim())
  const date = plain ? new Date(`${plain[1]}T${plain[2]}Z`) : new Date(text)
  return Number.isNaN(date.getTime()) ? null : date
}

/**
 * A moment in the person's local time, said for a sentence: "today at 05:12", "yesterday at 05:12",
 * "on 28 Nov at 05:12" (with the year when it is not this year).
 */
export function when(moment: Date | string | null | undefined, now: Date = new Date()): string {
  const at = typeof moment === 'string' || moment === null || moment === undefined ? parseMoment(moment ?? null) : moment
  if (!at) return NOT_KNOWN
  const time = formatTime(at)
  const today = todayIso(now)
  const yesterday = todayIso(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1))
  const onDay = todayIso(at)
  if (onDay === today) return `today at ${time}`
  if (onDay === yesterday) return `yesterday at ${time}`
  return `on ${formatDate(onDay, 'short')} at ${time}`
}

/** A count with thousands separators ("1,842"). */
export function count(n: number | null | undefined): string {
  if (bad(n)) return NOT_KNOWN
  return formatNumber(n)
}

/** A big company figure in millions or billions of its currency ("$4.0B", "$467M"). */
export function big(value: number | null | undefined, currency = 'USD'): string {
  if (bad(value)) return NOT_KNOWN
  const a = Math.abs(value)
  const unit = a >= 1e9 ? { by: 1e9, digits: 1, tail: 'B' } : a >= 1e6 ? { by: 1e6, digits: 0, tail: 'M' } : { by: 1, digits: 0, tail: '' }
  const money = formatMoney(value / unit.by, { currency, digits: unit.digits, symbol: SHORT_SYMBOL.has(currency) ? 'short' : 'standard' })
  return `${money}${unit.tail}`
}

/** "1 thesis check", "2 thesis checks". */
export function plural(n: number, one: string, many = `${one}s`): string {
  return `${count(n)} ${n === 1 ? one : many}`
}

/**
 * The risk layer's reasons name levels as bare numbers ("needs a price at or below the buy price
 * 32.26"): shown in the instrument's currency like every other level ("… the buy price $32.26").
 */
export function levelsIn(text: string, currency = 'USD'): string {
  return text.replace(/\b(at or below(?: the buy price)?) (\d+(?:\.\d+)?)\b/g, (_, words: string, n: string) => `${words} ${price(Number(n), currency)}`)
}
