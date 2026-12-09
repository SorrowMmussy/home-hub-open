// Shopping: ticks through the offline queue, rows never move, pantry, the shop comparison.
import { api, userStorage } from '@homehub/sdk'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { queue } from './queue'
import { REFRESH } from './hooks'
import { mergeAtHome, overlayTicks } from './shopping'
import { TODAY, fitnessApi, fx, renderFitness, setWidth } from './testing'
import type { OwnPrice, ShoppingOut } from './types'

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(TODAY)
  queue.reset()
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  queue.reset()
})

const data = fx.shopping as ShoppingOut
const first = data.sections[0]!.items[0]!

describe('shopping list', () => {
  it('Lithuanian name first, English second, whole packs, sections in walking order', async () => {
    setWidth(390)
    fitnessApi()
    renderFitness('/fitness/shopping?week=2026-W48')
    const row = await screen.findByTestId(`item-${first.ingredient_id}`)
    // design v2: the checkbox is a native input named by the row's label, so the order is read on the row's text.
    expect(within(row).getByRole('checkbox')).toHaveAccessibleName(new RegExp(`^${first.name_lt}`))
    const text = row.textContent ?? ''
    expect(text.indexOf(first.name_lt)).toBeGreaterThanOrEqual(0)
    expect(text.indexOf(first.name_lt)).toBeLessThan(text.indexOf(first.name_en))
    const ids = [...document.querySelectorAll('[data-testid^="section-"]')].map((s) => s.getAttribute('data-testid'))
    expect(ids).toEqual(data.sections.map((s) => `section-${s.id}`))
    expect(screen.getByTestId('group-cupboard')).toBeInTheDocument()
  })

  it('a tick is local first, sent by PUT, and no row moves', async () => {
    setWidth(390)
    fitnessApi()
    const put = vi.spyOn(api, 'put').mockResolvedValue({})
    renderFitness('/fitness/shopping?week=2026-W48')
    const row = await screen.findByTestId(`item-${first.ingredient_id}`)
    const order = () => [...document.querySelectorAll('[data-testid^="item-"]')].map((r) => r.getAttribute('data-testid'))
    const before = order()
    fireEvent.click(within(row).getByRole('checkbox'))
    // design v2: a native checkbox (kit Checkbox) has no aria-checked; its checked state is the same fact.
    expect(within(row).getByRole('checkbox')).toBeChecked()
    expect(order()).toEqual(before)
    expect(screen.getByTestId('basket-count')).toHaveTextContent(`1 of ${data.totals.items}`)
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith(`/api/fitness/shopping/2026-W48/items/${first.ingredient_id}`, expect.objectContaining({ checked: true, checked_amount: first.bought })),
    )
  })

  it('offline ticks stay ticked and wait in the queue', async () => {
    setWidth(390)
    fitnessApi()
    vi.spyOn(api, 'put').mockRejectedValue(Object.assign(new Error('offline'), { status: 0 }))
    renderFitness('/fitness/shopping?week=2026-W48')
    const row = await screen.findByTestId(`item-${first.ingredient_id}`)
    fireEvent.click(within(row).getByRole('checkbox'))
    await waitFor(() => expect(queue.getState().failingSince).not.toBeNull())
    // design v2: a native checkbox (kit Checkbox) has no aria-checked; its checked state is the same fact.
    expect(within(row).getByRole('checkbox')).toBeChecked()
    expect(JSON.parse(userStorage('fitness').get('queue') ?? '[]')).toHaveLength(1)
  })

  it('pending ticks are merged over the server list (newest local write wins)', () => {
    const merged = overlayTicks(data, [
      { key: `shopping:2026-W48:${first.ingredient_id}`, kind: 'shopping', scope: '2026-W48', path: '', body: { checked: true, checked_amount: 1000, client_ts: 5 } },
    ])
    expect(merged.sections[0]?.items[0]?.checked).toBe(true)
    expect(merged.totals.checked).toBe(1)
  })

  it('Pantry marks "At home" and lowers the total by the item\'s price', async () => {
    fitnessApi()
    vi.spyOn(api, 'put').mockImplementation(() => new Promise(() => {}))
    renderFitness('/fitness/shopping?week=2026-W48&mode=pantry')
    const row = await screen.findByTestId(`item-${first.ingredient_id}`)
    fireEvent.click(within(row).getByRole('switch'))
    // design v2: a native switch (kit Switch) has no aria-checked; its checked state is the same fact.
    await waitFor(() => expect(within(row).getByRole('switch')).toBeChecked())
    const expected = Math.round((data.totals.to_buy_eur - first.price_eur) * 100) / 100
    expect(screen.getByTestId('list-total')).toHaveTextContent(`€${expected.toFixed(2)}`)
  })

  it('Pantry keeps at-home items in their sections, in the same order', () => {
    const atHome = { ...first, at_home: true }
    const d = { ...data, sections: data.sections.map((s, i) => (i === 0 ? { ...s, items: s.items.slice(1) } : s)), at_home: [atHome] }
    expect(mergeAtHome(d)[0]?.items.map((i) => i.ingredient_id)).toEqual(data.sections[0]?.items.map((i) => i.ingredient_id))
  })

  it('every preferred shop with a total and a safe leaflet link', async () => {
    fitnessApi()
    renderFitness('/fitness/shopping?week=2026-W48')
    const list = await screen.findByTestId('shop-comparison')
    const links = within(list).getAllByRole('link')
    expect(links).toHaveLength(data.shops.length)
    for (const l of links) {
      expect(l).toHaveAttribute('target', '_blank')
      expect(l).toHaveAttribute('rel', 'noopener noreferrer')
    }
    const cheapest = data.shops.find((s) => s.cheapest)
    // design v2: a Badge "Cheapest" in the comparison table; the column header says "Total (estimate)".
    if (cheapest) expect(list).toHaveTextContent('Cheapest')
  })

  // design v2: "Remove my price" removes at once (no inline confirm); Undo in the toast puts it back.
  it('Remove my price: gone at once, and Undo in the toast puts the same price back with its date', async () => {
    setWidth(1280)
    const own: OwnPrice = { ingredient_id: first.ingredient_id, name_lt: first.name_lt, name_en: first.name_en, shop_id: data.shop_id, price_eur: 1.29, amount: 1000, unit: first.unit, unit_price_eur: 1.29, observed_on: '2026-11-20' }
    fitnessApi({ '/api/fitness/prices': { items: [own] } })
    const del = vi.spyOn(api, 'delete').mockResolvedValue({})
    const put = vi.spyOn(api, 'put').mockImplementation(() => new Promise(() => {}))
    renderFitness('/fitness/shopping?week=2026-W48')
    const row = await screen.findByTestId(`item-${first.ingredient_id}`)
    await userEvent.click(within(row).getByRole('button', { name: `${first.name_en}: more` }))
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Set my price…' }))
    const dialog = await screen.findByRole('dialog', { name: 'Set my price' })
    fireEvent.click(await within(dialog).findByRole('button', { name: 'Remove my price' }))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Set my price' })).toBeNull())
    expect(del).toHaveBeenCalledWith(`/api/fitness/prices/${first.ingredient_id}`, { query: { shop_id: data.shop_id } })
    expect(await screen.findByText(`Your price for ${first.name_en.toLowerCase()} removed`)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith(`/api/fitness/prices/${first.ingredient_id}`, { shop_id: data.shop_id, price_eur: 1.29, amount: 1000, unit: first.unit, observed_on: '2026-11-20' }),
    )
  })

  it('an unknown shop and bad days are removed from the URL with replace', async () => {
    fitnessApi()
    renderFitness('/fitness/shopping?week=2026-W48&shop=nope&days=9')
    await waitFor(() => expect(screen.getByTestId('location').textContent).toBe('/fitness/shopping?week=2026-W48'))
  })

  it('loose produce counts pieces in the singular for one ("≈ 1 pc")', async () => {
    setWidth(390)
    const one = { ...data.sections[0]!, items: [{ ...data.sections[0]!.items.find((x) => x.ingredient_id === 'bananas')!, bought: 110, need: 100 }] }
    fitnessApi({ '/api/fitness/shopping/*': { ...data, sections: [one] } })
    renderFitness('/fitness/shopping?week=2026-W48')
    const row = await screen.findByTestId('item-bananas')
    expect(row.textContent).toContain('110 g (≈ 1 pc)')
    expect(row.textContent).not.toContain('pcs')
  })

  it("switching the week's shop also refreshes the Meals plan (it is priced at that shop)", () => {
    expect(REFRESH.shopPrefs).toContain('plans')
  })
})
