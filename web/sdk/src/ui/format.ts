// The kit's formatters: money, dates, durations and
// numbers written the same way in every module. en-GB forms, a real minus sign (U+2212), our own
// three-letter month names. Plain functions: they hide nothing (Present mode is `Private` and
// `usePrivateText`), read no storage and keep one `Intl` object per option set.

/** The real minus sign (U+2212) every negative number is written with. */
const MINUS = '−'

const LOCALE = 'en-GB'

/* ------------------------------------------------------------------ numbers */

/** How a number shows its sign: `auto` writes the minus only, `always` the plus too, `never` none. */
export type SignDisplay = 'auto' | 'always' | 'never'

const numberFormats = new Map<string, Intl.NumberFormat>()

function cached(key: string, make: () => Intl.NumberFormat): Intl.NumberFormat {
  let format = numberFormats.get(key)
  if (!format) {
    format = make()
    numberFormats.set(key, format)
  }
  return format
}

function plainNumberFormat(digits: number): Intl.NumberFormat {
  return cached(`n:${digits}`, () =>
    new Intl.NumberFormat(LOCALE, { minimumFractionDigits: digits, maximumFractionDigits: digits }),
  )
}

/** True when the written number has a digit other than 0 (the sign is decided after rounding). */
function nonZero(text: string): boolean {
  return /[1-9]/.test(text)
}

function signed(negative: boolean, text: string, sign: SignDisplay): string {
  if (sign === 'never' || !nonZero(text)) return text
  if (negative) return `${MINUS}${text}`
  return sign === 'always' ? `+${text}` : text
}

/**
 * A plain number with thousands separators and a real minus. `digits` keeps that many decimals
 * (0 by default); `sign: 'always'` also writes the plus.
 *
 * @example formatNumber(1840) // "1,840"; formatNumber(75.8, { digits: 1 }) // "75.8"
 */
export function formatNumber(value: number, { digits = 0, sign = 'auto' }: { digits?: number; sign?: SignDisplay } = {}): string {
  // Intl rounds half away from zero (`halfExpand`) from the shortest decimal form, so 25.585 is 25.59.
  return signed(value < 0, plainNumberFormat(digits).format(Math.abs(value)), sign)
}

/**
 * A share (0.62 is 62%) as a percent with no space before the sign. Whole by default; `digits`
 * keeps decimals, `sign: 'always'` writes the plus.
 *
 * @example formatPercent(0.62) // "62%"; formatPercent(-0.12) // "−12%"
 */
export function formatPercent(share: number, { digits = 0, sign = 'auto' }: { digits?: number; sign?: SignDisplay } = {}): string {
  return `${formatNumber(share * 100, { digits, sign })}%`
}

/* -------------------------------------------------------------------- money */

/** `Money`'s options, shared by `formatCents` and `formatMoney`. */
export type MoneyOptions = {
  /** ISO 4217 code, `EUR` by default. An unknown code is written after the number. */
  currency?: string
  /** Round to the nearest unit, half away from zero ("€1,285"). */
  whole?: boolean
  /** `auto` (the default) writes a minus for a negative amount, `always` the plus too, `never` neither. */
  sign?: SignDisplay
  /** `short` writes the narrow symbol ("$" for USD) on a page where every price is in that currency. */
  symbol?: 'standard' | 'short'
  /** Decimals to show, overriding `whole` (a price under 1 in four: "$0.4567"). */
  digits?: number
}

let knownCurrencies: Set<string> | null | undefined

function isKnownCurrency(code: string): boolean {
  if (knownCurrencies === undefined) {
    knownCurrencies = typeof Intl.supportedValuesOf === 'function' ? new Set(Intl.supportedValuesOf('currency')) : null
  }
  // Without the list, trust Intl: it still throws for a malformed code.
  return knownCurrencies === null || knownCurrencies.has(code)
}

function currencyFormat(currency: string, digits: number, symbol: 'standard' | 'short'): Intl.NumberFormat | null {
  if (!isKnownCurrency(currency)) return null
  try {
    return cached(`c:${currency}:${digits}:${symbol}`, () =>
      new Intl.NumberFormat(LOCALE, {
        style: 'currency',
        currency,
        currencyDisplay: symbol === 'short' ? 'narrowSymbol' : 'symbol',
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      }),
    )
  } catch {
    return null
  }
}

function money(major: number, { currency = 'EUR', whole = false, sign = 'auto', symbol = 'standard', digits }: MoneyOptions): string {
  const places = digits ?? (whole ? 0 : 2)
  const amount = Math.abs(major)
  const format = currencyFormat(currency, places, symbol)
  const text = format ? format.format(amount) : `${plainNumberFormat(places).format(amount)} ${currency}`
  // The sign follows the written amount: -€0.40 as a whole number is "€0", never a minus zero.
  return signed(major < 0, text, sign)
}

/**
 * Money from whole minor units (what Budget and Accounting store). Takes `Money`'s options.
 *
 * @example formatCents(128450) // "€1,284.50"; formatCents(128450, { whole: true }) // "€1,285"
 */
export function formatCents(cents: number, options: MoneyOptions = {}): string {
  return money(cents / 100, options)
}

/**
 * Money from major units (what Trading and Fitness hold). Takes `Money`'s options.
 *
 * @example formatMoney(1284.5) // "€1,284.50"; formatMoney(182.34, { currency: 'USD', symbol: 'short' }) // "$182.34"
 */
export function formatMoney(amount: number, options: MoneyOptions = {}): string {
  return money(amount, options)
}

/* -------------------------------------------------------------------- dates */

const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const WEEKDAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']

/** What `formatDate`, `formatTime` and `formatAgo` take: a `Date`, milliseconds, `2026-12-02` or an ISO string with its offset. */
export type DateInput = Date | number | string

/** The forms `formatDate` writes. */
export type DateKind =
  | 'short'
  | 'medium'
  | 'long'
  | 'day'
  | 'weekday'
  | 'month'
  | 'month-short'
  | 'month-name'
  | 'month-axis'
  | 'time'

export type DateOptions = {
  /** IANA zone to show a moment in; the device's zone by default. A date-only string never shifts. */
  timeZone?: string
  /** "Now", for the year check of `short` (and the count of `formatAgo`). */
  now?: DateInput
}

type Parts = { year: number; month: number; day: number; weekday: number; hour: number; minute: number }

const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/

const zoneFormats = new Map<string, Intl.DateTimeFormat>()

function zoneFormat(timeZone: string): Intl.DateTimeFormat {
  let format = zoneFormats.get(timeZone)
  if (!format) {
    format = new Intl.DateTimeFormat('en-US', {
      timeZone,
      year: 'numeric',
      month: 'numeric',
      day: 'numeric',
      hour: 'numeric',
      minute: 'numeric',
      hourCycle: 'h23',
    })
    zoneFormats.set(timeZone, format)
  }
  return format
}

function toDate(input: DateInput): Date {
  return input instanceof Date ? input : new Date(input)
}

/** The calendar parts of `input`; null for a date that cannot be read. */
function partsOf(input: DateInput, timeZone?: string): Parts | null {
  if (typeof input === 'string') {
    const m = DATE_ONLY.exec(input)
    if (m) {
      // A calendar day: read as UTC and shown as UTC, so no zone can move it.
      const at = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])))
      if (Number.isNaN(at.getTime())) return null
      return { year: at.getUTCFullYear(), month: at.getUTCMonth(), day: at.getUTCDate(), weekday: at.getUTCDay(), hour: 0, minute: 0 }
    }
  }
  const date = toDate(input)
  if (Number.isNaN(date.getTime())) return null
  if (!timeZone) {
    return {
      year: date.getFullYear(),
      month: date.getMonth(),
      day: date.getDate(),
      weekday: date.getDay(),
      hour: date.getHours(),
      minute: date.getMinutes(),
    }
  }
  const get = (type: Intl.DateTimeFormatPartTypes): number =>
    Number(zoneFormat(timeZone).formatToParts(date).find((p) => p.type === type)?.value ?? 0)
  const year = get('year')
  const month = get('month') - 1
  const day = get('day')
  return { year, month, day, weekday: new Date(Date.UTC(year, month, day)).getUTCDay(), hour: get('hour'), minute: get('minute') }
}

const two = (n: number): string => String(n).padStart(2, '0')
const monthLong = (p: Parts): string => MONTHS[p.month] ?? ''
const monthShort = (p: Parts): string => monthLong(p).slice(0, 3)
const weekdayLong = (p: Parts): string => WEEKDAYS[p.weekday] ?? ''
const clock = (p: Parts): string => `${two(p.hour)}:${two(p.minute)}`

/**
 * A date in one of the Hub's forms; `medium` by default. A date-only string
 * ("2026-12-02") is a calendar day and never shifts with the time zone. An unreadable date gives "".
 *
 * @example formatDate('2026-12-02', 'day') // "Wed 2 Dec"
 */
export function formatDate(input: DateInput, kind: DateKind = 'medium', options: DateOptions = {}): string {
  const p = partsOf(input, options.timeZone)
  if (!p) return ''
  switch (kind) {
    case 'short': {
      const now = partsOf(options.now ?? new Date(), options.timeZone)
      const text = `${p.day} ${monthShort(p)}`
      return now && now.year === p.year ? text : `${text} ${p.year}`
    }
    case 'medium':
      return `${p.day} ${monthShort(p)} ${p.year}`
    case 'long':
      return `${p.day} ${monthLong(p)} ${p.year}`
    case 'day':
      return `${weekdayLong(p).slice(0, 3)} ${p.day} ${monthShort(p)}`
    case 'weekday':
      return `${weekdayLong(p)} ${p.day} ${monthLong(p)}`
    case 'month':
      return `${monthLong(p)} ${p.year}`
    case 'month-short':
      return `${monthShort(p)} ${p.year}`
    case 'month-name':
      return monthLong(p)
    case 'month-axis':
      return monthShort(p)
    case 'time':
      return `${p.day} ${monthShort(p)} ${p.year}, ${clock(p)}`
  }
}

/**
 * The time of day, 24-hour, in the device's zone unless `timeZone` is given.
 *
 * @example formatTime(new Date(2026, 11, 2, 14, 5)) // "14:05"
 */
export function formatTime(input: DateInput, { timeZone }: { timeZone?: string } = {}): string {
  const p = partsOf(input, timeZone)
  return p ? clock(p) : ''
}

const MINUTE = 60_000
const HOUR = 60 * MINUTE

/** Days between two calendar days. */
function dayCount(a: Parts, b: Parts): number {
  return Math.round((Date.UTC(b.year, b.month, b.day) - Date.UTC(a.year, a.month, a.day)) / (24 * HOUR))
}

/**
 * How long ago: "just now" (under a minute), "3 min ago", "1 hour ago", "yesterday", "3 days ago",
 * then the date (`short`) from 7 days on. `seconds` counts a live check in seconds; `now` sets the
 * moment to count from. A time in the future reads "just now".
 *
 * @example formatAgo(Date.now() - 3 * 60_000) // "3 min ago"
 */
export function formatAgo(input: DateInput, options: DateOptions & { seconds?: boolean } = {}): string {
  const { seconds = false, timeZone } = options
  const nowInput = options.now ?? new Date()
  const then = typeof input === 'string' && DATE_ONLY.test(input) ? partsDate(input) : toDate(input)
  const now = toDate(nowInput)
  if (Number.isNaN(then.getTime()) || Number.isNaN(now.getTime())) return ''
  const ms = Math.max(0, now.getTime() - then.getTime())
  if (ms < MINUTE) {
    const s = Math.floor(ms / 1000)
    return seconds && s >= 1 ? `${s} s ago` : 'just now'
  }
  if (ms < HOUR) return `${Math.floor(ms / MINUTE)} min ago`
  if (ms < 24 * HOUR) {
    const h = Math.floor(ms / HOUR)
    return h === 1 ? '1 hour ago' : `${h} hours ago`
  }
  const a = partsOf(then, timeZone)
  const b = partsOf(now, timeZone)
  const days = a && b ? Math.max(1, dayCount(a, b)) : Math.floor(ms / (24 * HOUR))
  if (days === 1) return 'yesterday'
  if (days < 7) return `${days} days ago`
  return formatDate(then, 'short', { timeZone, now })
}

/** A date-only string as the start of that day on the device's clock. */
function partsDate(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y ?? NaN, (m ?? NaN) - 1, d ?? NaN)
}

/* ---------------------------------------------------------------- durations */

/**
 * A duration in hours and minutes ("3 h 10 min"). It takes minutes; with `unit: 's'` it takes
 * seconds and also writes them ("1 min 35 s"). Zero parts are left out; nothing is "0 min" or "0 s".
 *
 * @example formatDuration(190) // "3 h 10 min"; formatDuration(95, { unit: 's' }) // "1 min 35 s"
 */
export function formatDuration(value: number, { unit = 'min' }: { unit?: 'min' | 's' } = {}): string {
  const total = unit === 's' ? Math.round(Math.abs(value)) : Math.round(Math.abs(value)) * 60
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  const parts: string[] = []
  if (h) parts.push(`${formatNumber(h)} h`)
  if (m) parts.push(`${m} min`)
  if (s && unit === 's') parts.push(`${s} s`)
  if (!parts.length) return unit === 's' ? '0 s' : '0 min'
  const text = parts.join(' ')
  return value < 0 ? `${MINUS}${text}` : text
}
