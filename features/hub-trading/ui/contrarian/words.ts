// The words of the Contrarian screens. The API and the recorded mock
// data keep their own text; everything here runs on display only. `plain()` rewrites backend text
// into the Hub's words: no ids, no accession numbers, no arrows, no dot-joined facts, the glossary's
// names. Pure functions, tested one rule at a time in words.test.ts.
import { MINUS, count, price, times, when } from './format'

/* ---------------------------------------------------------------------- plain */

/** The alert kinds the Telegram lines start with, in capitals, and their words here. */
const ALERT_KINDS: [RegExp, string][] = [
  [/^THESIS BREAK\b/, 'Thesis broken:'],
  [/^THESIS CHECK\b/, 'Thesis check:'],
  [/^TAKE-PROFIT CHECK\b/, 'Take-profit check:'],
  [/^SELL POINT\b/, 'Sell point reached:'],
  [/^NEAR TARGET\b/, 'Near target:'],
  [/^LARGE POSITION\b/, 'Large position:'],
  [/^BUY ZONE again\b/, 'In the buy zone again:'],
  [/^BUY ZONE\b/, 'In the buy zone:'],
  [/^TRANCHE (\d+) open\b/, 'Step $1 open:'],
  [/^TARGET\b/, 'New sell point:'],
  [/^STOP\b/, 'Stop hit:'],
  [/^RISK\b/, 'Risk:'],
  [/^GEM\b/, 'In the buy zone:'],
]

const EMOJI = /\p{Extended_Pictographic}|\u{FE0F}|\u{200D}|\u{20E3}/gu
const NUMBER = String.raw`\d[\d,]*(?:\.\d+)?`

/** A number from backend text ("1,234.50") as a number. */
function num(text: string): number {
  return Number(text.replace(/,/g, ''))
}

/** "2.0" reads "2", "2.4" stays. */
function short(text: string): string {
  const n = num(text)
  return Number.isInteger(n) ? String(n) : String(Math.round(n * 10) / 10)
}

export type PlainOptions = {
  /** The instrument's currency, for bare sell-point levels ("sell point 48.85" becomes "$48.85"). */
  currency?: string
}

/**
 * Backend text in the Hub's words. Rules, in order: no emoji; no SEC accession number; a valuation
 * cause with its id ("Proposal proposal:2:") as a phrase ("From the proposal:"); other ids out;
 * capital alert kinds in sentence case; sell-point levels in the currency; arrows and "≤" as words;
 * " · " as a comma; "×" as "times"; Sleeve D as Contrarian; tranche as step; EPS spelled out.
 */
export function plain(text: string | null | undefined, { currency = 'USD' }: PlainOptions = {}): string {
  if (!text) return ''
  let t = text.replace(EMOJI, '').replace(/\s{2,}/g, ' ').trim()

  // ids and accession numbers
  t = t.replace(/ \(\d{10}-\d{2}-\d{6}\)/g, '')
  t = t.replace(/^Proposal proposal:\d+:\s*/, 'From the proposal: ')
  t = t.replace(/^Override override:\d+ cleared:\s*/, 'Input cleared: ')
  t = t.replace(/^Override override:\d+:\s*/, 'New input: ')
  t = t.replace(/^Manual override:\d+ cleared:\s*/, 'Fair value by hand cleared: ')
  t = t.replace(/^Manual override:\d+:\s*/, 'Fair value set by hand: ')
  t = t.replace(/^Correction record:\d+:\s*/, 'After a corrected record: ')
  t = t.replace(/\bAccepted proposal \d+\b/g, 'Accepted the proposal')
  t = t.replace(/\b(?:proposal|override|record|price|split|flag):\d+\b/g, '')
  t = t.replace(/\b[Pp]roposal \d+\b/g, (m) => (m[0] === 'P' ? 'The proposal' : 'the proposal'))

  // the alert kind at the start
  for (const [pattern, words] of ALERT_KINDS) {
    if (pattern.test(t)) {
      t = t.replace(pattern, words)
      break
    }
  }

  // levels and arrows
  t = t.replace(new RegExp(`\\bsell point (${NUMBER}) \\u2192 (${NUMBER})`, 'g'), (_, a: string, b: string) => `sell point ${price(num(a), currency)} to ${price(num(b), currency)}`)
  t = t.replace(new RegExp(`\\bsell point (${NUMBER})(?![\\d%])`, 'g'), (_, a: string) => `sell point ${price(num(a), currency)}`)
  t = t.replace(/\s*→\s*/g, ' to ')
  t = t.replace(/\s*≤\s*/g, ' at or below ')
  t = t.replace(/\s*≥\s*/g, ' at or above ')

  // the fall: "Back to its March 2019 price · revenue 2.4×"
  t = t.replace(new RegExp(` \\u00b7 revenue (at least )?(${NUMBER})\\u00d7`, 'g'), (_, least: string | undefined, n: string) => `, with ${least ?? ''}${times(num(n))} the revenue`)
  t = t.replace(new RegExp(`(${NUMBER})×`, 'g'), (_, n: string) => `${short(n)} times`)
  t = t.replace(/\s*·\s*/g, ', ')

  // the glossary
  t = t.replace(/\b[Ss]leeve D\b/g, 'Contrarian').replace(/\bthe sleeve\b/g, 'Contrarian')
  t = t.replace(/\btranches\b/g, 'steps').replace(/\btranche\b/g, 'step').replace(/\bTranches\b/g, 'Steps').replace(/\bTranche\b/g, 'Step')
  t = t.replace(/\bEPS base\b/g, 'earnings per share').replace(/\bEPS\b/g, 'earnings per share')
  t = t.replace(/\bP\/L\b/g, 'profit or loss')
  t = t.replace(/\bnew gems\b/g, 'new in the buy zone').replace(/\bnew gem\b/g, 'new in the buy zone')

  t = tidyAmounts(t)

  return t.replace(/\s{2,}/g, ' ').replace(/\s+([,:.])/g, '$1').trim()
}

/* ------------------------------------------------------------------- timing */

const TIMING: Record<string, string> = {
  'Mid-fall: wait': 'Still falling: wait',
  'After capitulation': 'After a selling panic',
  'Double bottom': 'Bounced twice off a low',
  'Channel low': 'At the low of its range',
}

/** The chart's timing hint in plain words; an unknown value as sent. */
export function timingWords(timing: string | null | undefined): string | null {
  if (!timing) return null
  return TIMING[timing] ?? timing
}

/** True for the one timing that says to wait (still falling). */
export function timingWaits(timing: string | null | undefined): boolean {
  return Boolean(timing && timing.startsWith('Mid-fall'))
}

/* ------------------------------------------------------------ the sleeve's notes */

/** "Budget is EUR 5,000, cash rows add up to EUR 4,000" as the two numbers; null for another form. */
export function budgetHint(text: string | null | undefined): { budget: number; recorded: number } | null {
  if (!text) return null
  const m = new RegExp(`Budget is EUR (${NUMBER}), cash rows add up to EUR (${NUMBER})`).exec(text)
  return m ? { budget: num(m[1]!), recorded: num(m[2]!) } : null
}

/** The API's `note` when no budget is set. */
export const NO_BUDGET_NOTE = "Set the sleeve's budget to see cash, sizes and risk checks."

/** The words of the sleeve's setup note: the budget one with its help, any other as a general line. */
export function setupNote(note: string | null | undefined): { text: string; budget: boolean } | null {
  if (!note) return null
  if (note.trim() === NO_BUDGET_NOTE) return { text: 'No budget set for Contrarian, so cash, sizes and risk checks are off.', budget: true }
  return { text: 'Contrarian has a setup note on the server.', budget: false }
}

/** "down 25% from its peak: no new buys until `risk reset D`" as one sentence. */
export function pausedWords(reason: string | null | undefined): string {
  const m = reason ? /down (\d+(?:\.\d+)?)\s?% from its peak/.exec(reason) : null
  if (!m) return 'Contrarian is paused. New buys wait until you restart it.'
  return `Contrarian is paused: down ${short(m[1]!)}% from its peak. New buys wait until you restart it.`
}

/* ------------------------------------------------------------------ scanner */

export type ScannerLook = { label: string; state: 'ok' | 'warning' | 'error' | 'scheduled' }

const SCANNER: Record<string, ScannerLook> = {
  ok: { label: 'OK', state: 'ok' },
  idle: { label: 'Not run yet', state: 'scheduled' },
  late: { label: 'Late', state: 'warning' },
  failing: { label: 'Failing', state: 'error' },
}

/** The scanner's state as a badge: word and kit state. An unknown state reads as sent, quiet. */
export function scannerLook(state: string | null | undefined): ScannerLook {
  return SCANNER[state ?? ''] ?? { label: state ? state.charAt(0).toUpperCase() + state.slice(1) : 'Not known', state: 'scheduled' }
}

/**
 * The scanner line from the API ("Scanned 1842 companies · daily scan 2025-11-21 07:12 UTC") as a
 * sentence in local time: "Scanned 1,842 companies today at 07:12".
 */
export function scannedSentence(line: string | null | undefined, now: Date = new Date()): string {
  if (!line) return ''
  const n = /Scanned (\d[\d,]*) compan/.exec(line)
  const at = /(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}) UTC/.exec(line)
  return scannedWords(n ? num(n[1]!) : null, at ? `${at[1]} ${at[2]}` : null, now)
}

/** "Scanned 1,842 companies today at 07:12" from the count and the daily scan's start (UTC). */
export function scannedWords(companies: number | null, startedAt: string | null | undefined, now: Date = new Date()): string {
  if (!companies) return 'No companies scanned yet'
  const head = `Scanned ${count(companies)} ${companies === 1 ? 'company' : 'companies'}`
  return startedAt ? `${head} ${when(startedAt, now)}` : head
}

/** The price source's note in plain words. */
export function priceNote(note: string | null | undefined): string | null {
  if (!note) return null
  if (note.trim() === 'Prices: typed in') return 'Prices are typed in by hand.'
  const text = plain(note)
  return /[.!?]$/.test(text) ? text : `${text}.`
}

/** Hosts of the request budget as the names of what they are. */
const SOURCES: Record<string, string> = {
  'api.gdeltproject.org': 'News search',
  'data.sec.gov': 'SEC filings',
  'www.sec.gov': 'SEC website',
  provider: 'Price provider',
}

export function sourceName(host: string): string {
  return SOURCES[host] ?? host
}

/** An alert's sending state. */
export function alertStatus(status: string, attempts = 0): string {
  if (status === 'sent') return 'Sent'
  if (status === 'failed') return "Couldn't send"
  if (status === 'pending') return attempts > 1 ? `${attempts} tries` : 'Waiting to send'
  if (status === 'stale') return 'Too old to send'
  if (status === 'suppressed') return 'Not sent'
  return status.charAt(0).toUpperCase() + status.slice(1).replace(/_/g, ' ')
}

/** A job's counts ("companies: 1842, gems: 6") as a sentence: "1,842 companies, 6 in the buy zone". */
export function runCounts(counts: Record<string, unknown>): string {
  return Object.entries(counts)
    .filter((entry): entry is [string, number] => typeof entry[1] === 'number')
    .map(([key, value]) => {
      const words = key === 'gems' || key === 'gem' ? 'in the buy zone' : key.replace(/_/g, ' ')
      return `${count(value)} ${words}`
    })
    .join(', ')
}

/* ------------------------------------------------------------- not valued */

/** A candidate's valuation status as the price column's words; null when valued. */
export function notValuedShort(status: string | null | undefined): string | null {
  if (!status || !status.startsWith('not_valued')) return null
  const why = status.split(':')[1] ?? ''
  return why === 'losses' ? 'No fair value: losses' : 'No fair value: figures missing'
}

/**
 * The ladder's sentence for a company with no fair value, from what the valuation lacks:
 * "No fair value yet: revenue for 2022 is missing from the filings."
 */
export function notValuedSentence(missing: readonly string[], status: string | null | undefined): string {
  if (missing.length > 0) {
    const list = missing.length === 1 ? missing[0]! : `${missing.slice(0, -1).join(', ')} and ${missing[missing.length - 1]!}`
    return `No fair value yet: ${list} ${missing.length === 1 ? 'is' : 'are'} missing from the filings.`
  }
  if (status === 'not_scanned') return 'No fair value yet: the company has not been screened yet.'
  return 'No fair value yet: the company makes losses.'
}

/* ------------------------------------------------------------- the screen */

export type CriterionWords = { name: string; result: string; needs: string }

type Rule = { name: string; value: (v: number) => string; needs: (t: number) => string }

const pctOf = (v: number) => `${Math.round(v * 100)}%`

const RULES: Record<string, Rule> = {
  C1: { name: 'Price fell a lot', value: (v) => `down ${pctOf(v)}`, needs: (t) => `down ${pctOf(t)} or more` },
  C2: { name: 'Revenue still growing', value: (v) => `${pctOf(v)} a year`, needs: (t) => `${pctOf(t)} a year or more` },
  C3: { name: 'Real cash now', value: (v) => (v > 0 ? 'free cash flow above zero' : 'no free cash flow'), needs: () => 'free cash flow above zero' },
  C3b: { name: 'Cash flow not falling', value: (v) => `${times(v)} what it was`, needs: (t) => `${times(t)} or more` },
  C4: { name: 'Real cash before', value: (v) => `${Math.round(v)} of 5 years`, needs: (t) => `${Math.round(t)} of 5 years or more` },
  C5: { name: 'Debt manageable', value: (v) => `${(Math.round(v * 10) / 10).toFixed(1)} years of operating profit`, needs: (t) => `${t} years or less` },
  C6: { name: 'More cash than debt', value: (v) => `${times(v)} the debt`, needs: (t) => `${times(t)} the debt or more` },
  C7: { name: 'Debt not rising', value: (v) => `${times(v)} what it was`, needs: (t) => `${times(t)} or less` },
  C8: { name: 'Not hype', value: (v) => `${times(v)} its earnings`, needs: (t) => `${times(t)} or less` },
  C9: { name: 'Back to an old price', value: (v) => `${times(v)} the revenue then`, needs: (t) => `${times(t)} or more` },
  C10: { name: 'Earnings backed by cash', value: (v) => `${pctOf(v)} of earnings`, needs: (t) => `${pctOf(t)} or more` },
  C11: { name: 'Fair value worked out', value: (v) => (v >= 1 ? 'Yes' : 'No'), needs: () => 'Yes' },
  C12: { name: 'No signs of distress', value: (v) => (v === 0 ? 'None' : v === 1 ? '1 sign' : `${Math.round(v)} signs`), needs: () => 'None' },
  C13: { name: 'Returns on capital', value: (v) => `${pctOf(v)} a year`, needs: (t) => `${pctOf(t)} a year or more` },
}

/** One test of the screen in words: its plain name, the company's result and what it needs. Never a raw value. */
export function criterionWords(c: { id: string; name: string; value: number | null; threshold: number | null; note?: string }): CriterionWords {
  const rule = RULES[c.id]
  const note = c.note ? plain(c.note) : ''
  const name = rule?.name ?? c.name
  const result = c.value === null || c.value === undefined || !rule ? (note ? note.charAt(0).toUpperCase() + note.slice(1) : 'Not known') : rule.value(c.value)
  const needs = c.threshold === null || c.threshold === undefined || !rule ? 'Not set' : rule.needs(c.threshold)
  return { name, result, needs }
}

/**
 * Checklist evidence from the API ("C1 Crashed: pass (0.62); C2 Revenue still growing: fail (0.01)")
 * as one line per test: "Price fell a lot: passes (down 62%)".
 */
export function evidenceLines(text: string | null | undefined): string[] {
  if (!text) return []
  return text
    .split(/;\s*/)
    .map((part) => {
      const m = /^(C\d+b?) [^:]*: (pass|fail)(?: \((-?[\d.]+)\))?$/.exec(part.trim())
      if (!m) return plain(part)
      const rule = RULES[m[1]!]
      const name = rule?.name ?? m[1]!
      const verdict = m[2] === 'pass' ? 'passes' : 'does not pass'
      const value = m[3] !== undefined && rule ? ` (${rule.value(Number(m[3]))})` : ''
      return `${name}: ${verdict}${value}`
    })
    .filter(Boolean)
}

/* --------------------------------------------------------------- amounts in text */

/**
 * Euro amounts and percents in the Hub's form: "-EUR 88" as "−€88", "EUR 120" as "€120", a real
 * minus before a number, and no space before a percent sign ("30 %" as "30%").
 */
export function tidyAmounts(text: string): string {
  return text
    .replace(/-EUR\s?(\d)/g, `${MINUS}€$1`)
    .replace(/EUR\s?(\d)/g, '€$1')
    .replace(/(^|[\s(])-(\d)/g, `$1${MINUS}$2`)
    .replace(/(\d)[\s\u00a0]+%/g, '$1%')
}

/** A euro amount or a share count in a sentence ("€88", "88 EUR", "12 shares"). */
const AMOUNT_IN_TEXT = /(?:EUR|€)\s?[−-]?\d|\d\s?(?:EUR|€)|\b\d[\d,.]*\s?shares?\b/

/**
 * True when text names an amount that Present mode hides. Such a text is hidden whole, never amount
 * by amount: no digit of it reaches the page.
 */
export function holdsAmount(text: string): boolean {
  return AMOUNT_IN_TEXT.test(text)
}
