// Fetched Maxima prices say so:
// "Maxima price, checked ‹date›" instead of the estimate wording, no "≈" on a fetched or own
// price, and a total that mixes sources keeps "≈" and the word "estimate".
import { screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { weekPriceLine } from './meals'
import { costNote, listCaption } from './recipes'
import { priceNow, provenance } from './shopping'
import { TODAY, fitnessApi, fx, renderFitness, setWidth } from './testing'
import type { Plan, RecipeRow, ShoppingItem, ShoppingOut } from './types'
import { checkedAt } from './weeks'

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(TODAY)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

const CHECKED = '2026-11-30'
const base = fx.shopping as ShoppingOut

/** The fixture list at Maxima with every row's price fetched (`all`), or only the first one. */
function maximaList(all: boolean): ShoppingOut {
  let n = 0
  const sections = base.sections.map((s) => ({
    ...s,
    items: s.items.map((i) => (all || n++ === 0 ? { ...i, price_source: 'observed' as const, price_as_of: CHECKED } : i)),
  }))
  const items = base.totals.items
  return {
    ...base,
    shop_id: 'maxima',
    sections,
    totals: { ...base.totals, estimate: !all, estimate_share: all ? 0 : 0.9, observed_prices: all ? items : 1, observed_on: CHECKED },
  }
}

describe('the words', () => {
  it('checkedAt names the shop and the day', () => {
    expect(checkedAt('Maxima', CHECKED)).toBe('Maxima price, checked 30 Nov 2026')
    expect(checkedAt('Maxima', CHECKED, true)).toBe('Maxima prices, checked 30 Nov 2026')
  })

  it('the shopping caption: estimates, all fetched, or a mix that keeps "estimate"', () => {
    const t = base.totals
    // design v2: the source in words people know.
    expect(provenance(t, 'Lidl', 'rough estimate', '1 Nov 2026')).toBe(`Prices from a rough estimate, 1 Nov 2026. 0 of ${t.items} prices are yours.`)
    const all = maximaList(true).totals
    expect(provenance(all, 'Maxima', 'rough estimate', '1 Nov 2026')).toBe('Maxima prices, checked 30 Nov 2026.')
    expect(provenance({ ...all, own_prices: 2 }, 'Maxima', 'rough estimate', '1 Nov 2026')).toBe(`Maxima prices, checked 30 Nov 2026. 2 of ${t.items} prices are yours.`)
    const mixed = maximaList(false).totals
    const text = provenance({ ...mixed, own_prices: 2 }, 'Maxima', 'rough estimate', '1 Nov 2026')
    // design v2: the same source words as the estimates-only caption.
    expect(text).toBe(`Maxima prices, checked 30 Nov 2026, for 1 of ${t.items} items, yours for 2; the others are estimates (Prices from a rough estimate, 1 Nov 2026).`)
  })

  it('the price dialog says what the list uses now', () => {
    const row = base.sections[0]!.items[0]! as ShoppingItem
    expect(priceNow({ ...row, unit_price_eur: 6.98, price_source: 'observed', price_as_of: CHECKED }, 'Maxima', 'a kg')).toBe('Now: €6.98 a kg, Maxima price, checked 30 Nov 2026.')
    expect(priceNow({ ...row, unit_price_eur: 8.49, price_source: 'estimate', price_as_of: '2026-11-01' }, 'Lidl', 'a kg')).toBe('Now: ≈ €8.49 a kg, an estimate (prices of 1 Nov 2026).')
    expect(priceNow({ ...row, unit_price_eur: 7.29, price_source: 'owner' }, 'Lidl', 'a kg')).toBe('Now: €7.29 a kg, your price.')
  })

  it('recipes: the list caption and the cost line', () => {
    const row = (estimate: boolean, checked: string | null) => ({ cost_is_estimate: estimate, cost_checked_on: checked }) as RecipeRow
    expect(listCaption([row(true, null)], 'Lidl', '1 Nov 2026')).toBe('Per portion. Costs are estimates (prices of 1 Nov 2026).')
    expect(listCaption([], 'Lidl', '')).toBe('Per portion. Costs are estimates.')
    expect(listCaption([row(false, CHECKED), row(false, '2026-11-23')], 'Maxima', '1 Nov 2026')).toBe('Per portion. Maxima prices, checked 23 Nov 2026.')
    expect(listCaption([row(false, CHECKED), row(true, CHECKED)], 'Maxima', '1 Nov 2026')).toBe('Per portion. Maxima prices, checked 30 Nov 2026; ≈ marks an estimate (1 Nov 2026).')
    expect(costNote(true, CHECKED, 'Maxima', '1 Nov 2026')).toBe('estimate, prices of 1 Nov 2026')
    expect(costNote(false, CHECKED, 'Maxima', '1 Nov 2026')).toBe('Maxima prices, checked 30 Nov 2026')
    expect(costNote(false, null, 'Lidl', '1 Nov 2026')).toBe('')
  })

  // design v2: the week cost's tooltip became a caption line under the stats, written as a sentence.
  it('meals: the week price line', () => {
    const s = (fx.plan as Plan).summary
    expect(weekPriceLine(s, 'Lidl', '1 Nov 2026', 0)).toBe('Prices: Lidl estimates of 1 Nov 2026.')
    expect(weekPriceLine(s, 'Lidl', '1 Nov 2026', 3)).toBe('Prices: Lidl estimates of 1 Nov 2026, 3 of your own.')
    const some = { ...s, observed_prices: 20, observed_on: CHECKED }
    expect(weekPriceLine(some, 'Maxima', '1 Nov 2026', 1)).toBe('Maxima prices, checked 30 Nov 2026 for 20 items, estimates of 1 Nov 2026 for the rest, 1 of your own.')
    expect(weekPriceLine({ ...some, estimate: false }, 'Maxima', '1 Nov 2026', 2)).toBe('Maxima prices, checked 30 Nov 2026 for 20 items, 2 of your own.')
  })
})

describe('the screens', () => {
  it('a list priced by fetched Maxima prices drops "≈" and "(estimate)"', async () => {
    setWidth(1280)
    const list = maximaList(true)
    fitnessApi({ '/api/fitness/shopping/*': list as unknown as Record<string, unknown> })
    renderFitness('/fitness/shopping?week=2026-W48')
    const first = list.sections[0]!.items[0]!
    const row = await screen.findByTestId(`item-${first.ingredient_id}`)
    expect(row.textContent).toContain('€')
    expect(row.textContent).not.toContain('≈ €')
    expect(screen.getByTestId('list-total')).toHaveTextContent(/^€\d/)
    expect(screen.getByText('At Maxima')).toBeInTheDocument()
    expect(screen.getByTestId('price-provenance')).toHaveTextContent('Maxima prices, checked 30 Nov 2026.')
    expect(screen.getByTestId('price-provenance')).not.toHaveTextContent('Mostly estimates')
  })

  it('a list that mixes fetched prices and estimates keeps "≈" and "estimate"', async () => {
    setWidth(1280)
    const list = maximaList(false)
    fitnessApi({ '/api/fitness/shopping/*': list as unknown as Record<string, unknown> })
    renderFitness('/fitness/shopping?week=2026-W48')
    const items = list.sections.flatMap((s) => s.items)
    const fetched = await screen.findByTestId(`item-${items[0]!.ingredient_id}`)
    const estimated = screen.getByTestId(`item-${items[1]!.ingredient_id}`)
    expect(fetched.textContent).not.toContain('≈ €')
    expect(estimated.textContent).toContain('≈ €')
    expect(screen.getByTestId('list-total')).toHaveTextContent(/^≈ €/)
    expect(screen.getByText('At Maxima (estimate)')).toBeInTheDocument()
    // design v2: the source in words people know; "estimate" stays.
    expect(screen.getByTestId('price-provenance')).toHaveTextContent(/the others are estimates \(Prices from a rough estimate, 1 Nov 2026\)\./)
  })

  it('the recipe page says when Maxima was checked', async () => {
    setWidth(1280)
    const detail = { recipe: { id: 'x', name_en: 'X', name_lt: 'X', short_en: 'X', meal_types: [], active_min: 10, total_min: 10, servings: 1, steps: [], tags: [], fridge_days: 0, diet: 'omnivore', easy: true, retired: false }, portions: 1, cook_note: null, ingredients: [], per_portion: { kcal: 0, protein_g: 0, fat_g: 0, carbs_g: 0, fibre_g: 0 }, cost_per_portion_eur: 1.85, cost_is_estimate: false, cost_checked_on: CHECKED, as_of: '2026-11-01', shop_id: 'maxima', entry: null }
    fitnessApi({ '/api/fitness/recipes/*': detail })
    renderFitness('/fitness/meals/recipes/x')
    expect(await screen.findByTestId('portion-cost')).toHaveTextContent('€1.85 a portion (Maxima prices, checked 30 Nov 2026). Typical values; brands differ.')
    expect(screen.getByTestId('portion-cost')).not.toHaveTextContent('≈')
  })
})
