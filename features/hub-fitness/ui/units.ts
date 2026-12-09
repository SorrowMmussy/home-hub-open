// Number, unit and date formatting. The Hub kit's
// formatters write every number, amount and percent: en-GB, "€" first, a real
// minus sign (U+2212) and no space before "%". The words around them are Fitness's own.
import { formatMoney, formatNumber } from '@homehub/sdk'

export const MINUS = '−'

/** The training level in words (the stored values stay `new`, `some`, `experienced`). Every
 * screen uses this table and no other; the backend's copy is `services/common.LEVEL_WORDS`
 * (`tests/test_levels.py` keeps the two the same). */
export const LEVEL_WORDS = { new: 'Beginner', some: 'Intermediate', experienced: 'Advanced' } as const

/** The word for a stored level. */
export function levelWord(experience: keyof typeof LEVEL_WORDS): string {
  return LEVEL_WORDS[experience]
}

/**
 * A lift's trend as a badge (the exercise rows; 3.11a: Progress, Strength): the word,
 * and either a plain icon (a label) or the `warning` state (a stalled lift needs a look).
 */
export const TREND_WORDS: Record<string, { text: string; icon?: string; state?: 'warning' }> = {
  up: { text: 'Going up', icon: 'trending-up' },
  steady: { text: 'Steady' },
  stalled: { text: 'Stalled', state: 'warning' },
  new: { text: 'New' },
}

/** Half up to a multiple of `step`, like the backend's `round_to`. */
export function roundTo(x: number, step: number): number {
  return step * Math.floor(x / step + 0.5 + 1e-9)
}

/** "1,234" or "−1,234". */
export function int(n: number): string {
  return formatNumber(Math.round(n) || 0)
}

/** A number with up to `digits` decimals, no trailing zeros: "82.5", "80", "−0.4". */
export function num(n: number, digits = 1): string {
  const r = Number(n.toFixed(digits)) || 0
  // As many decimals as the rounded value needs, so "80" never reads "80.0".
  const needed = (String(Math.abs(r)).split('.')[1] ?? '').length
  return formatNumber(r, { digits: Math.min(needed, digits) })
}

/** kcal rounded to 10: "2,350". */
export function kcalNum(n: number): string {
  return int(roundTo(n, 10))
}

/** "2,350 kcal". */
export function kcal(n: number): string {
  return `${kcalNum(n)} kcal`
}

/** Whole grams: "170 g". */
export function grams(n: number): string {
  return `${int(n)} g`
}

/** Body weight, one decimal: "85.6 kg". */
export function bodyKg(n: number): string {
  return `${bodyNum(n)} kg`
}

/** Body weight without the unit, one decimal: "85.6". */
export function bodyNum(n: number): string {
  return formatNumber(n, { digits: 1 })
}

/** A lifting load, up to one decimal, no trailing ".0": "82.5", "80". */
export function load(n: number): string {
  return num(n, 1)
}

/** A weekly rate in words: "−0.4 kg a week", "+0.2 kg a week", "0.0 kg a week". */
export function rate(n: number): string {
  const r = Number(n.toFixed(1))
  const sign = r < 0 ? MINUS : r > 0 ? '+' : ''
  return `${sign}${Math.abs(r).toFixed(1)} kg a week`
}

/** Money: "€47.80" (cents) or "€52" (whole euros, half up). */
export function money(n: number, cents = true): string {
  return formatMoney(n, { whole: !cents })
}

/** An estimated amount: "≈ €7.49"; an owner price has no "≈". */
export function approx(n: number, estimate = true, cents = true): string {
  return estimate ? `≈ ${money(n, cents)}` : money(n, cents)
}

/* --------------------------------------------------------------------- amounts */

export type Unit = 'g' | 'ml' | 'pcs'

const TO_TASTE = new Set(['salt', 'black-pepper'])

/** Scaled recipe amount rounded for display and counting, as the backend's `display_amount`. */
export function displayAmount(amount: number, unit: Unit): number {
  if (amount <= 0) return 0
  if (unit === 'pcs') return Math.max(1, roundTo(amount, 1))
  if (amount < 10) return Math.max(1, roundTo(amount, 1))
  if (amount < 100) return roundTo(amount, 5)
  if (amount <= 1000) return roundTo(amount, 10)
  return roundTo(amount, 50)
}

/** "850 g", "1.2 kg", "250 ml", "1.5 l", "1 pc", "3 pcs", "to taste" (salt, pepper ≤ 3 g). */
export function formatAmount(amount: number, unit: Unit, ingredientId = ''): string {
  if (TO_TASTE.has(ingredientId) && amount <= 3) return 'to taste'
  if (unit === 'pcs') {
    const n = Math.trunc(amount)
    return n === 1 ? '1 pc' : `${n} pcs`
  }
  const big = unit === 'g' ? 'kg' : 'l'
  if (amount >= 1000) return `${num(amount / 1000, 1)} ${big}`
  return `${Math.round(amount)} ${unit}`
}

/** A display amount from an unrounded one: rounding by 6.1, then the text. */
export function amountText(amount: number, unit: Unit, ingredientId = ''): string {
  if (TO_TASTE.has(ingredientId) && amount <= 3) return 'to taste'
  return formatAmount(displayAmount(amount, unit), unit, ingredientId)
}

/** "1 × 1 kg", "2 × 400 g", "1 × 10 pcs". */
export function packLine(packs: { amount: number; count: number; label?: string }[], unit: Unit): string {
  return packs.map((p) => `${p.count} × ${p.label || formatAmount(p.amount, unit)}`).join(' + ')
}

/* ------------------------------------------------------------------------ time */

/** "25 min", "1 h 10 min", "2 h". */
export function minutes(n: number): string {
  const m = Math.max(0, Math.round(n))
  if (m < 60) return `${m} min`
  const h = Math.floor(m / 60)
  const r = m % 60
  return r ? `${h} h ${r} min` : `${h} h`
}

/** A timer: "1:42", "0:05", "12:00". */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.ceil(seconds))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

/** Estimates rounded to 5 minutes for display ("about 50 min"). */
export function aboutMinutes(n: number): string {
  return `about ${minutes(roundTo(n, 5))}`
}

/* ----------------------------------------------------------------------- input */

/** Parses "2,19", "2.19", " 85,6 " → number; undefined when it is not a plain decimal. */
export function parseDecimal(text: string): number | undefined {
  const t = text.trim().replace(/\s/g, '').replace(',', '.')
  if (!/^\d+(\.\d+)?$|^\.\d+$/.test(t)) return undefined
  const n = Number(t)
  return Number.isFinite(n) ? n : undefined
}

/** Parses a whole number ("1990"); undefined otherwise. */
export function parseWhole(text: string): number | undefined {
  const t = text.trim()
  if (!/^\d+$/.test(t)) return undefined
  return Number(t)
}

/* ----------------------------------------------------------------------- lists */

/** "chili, curry" / "chili, curry and 2 more". */
export function joinNames(names: string[], more = 0): string {
  const base = names.join(', ')
  return more > 0 ? `${base} and ${more} more` : base
}

/** "1 meal" / "3 meals". */
export function plural(n: number, one: string, many = `${one}s`): string {
  return `${int(n)} ${n === 1 ? one : many}`
}
