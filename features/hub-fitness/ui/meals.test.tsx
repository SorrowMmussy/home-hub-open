// Meals › Week plan: the grid, day footers, keyboard, regenerate and undo, the meal dialog.
import { api } from '@homehub/sdk'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { patchPlan } from './hooks'
import { dayFlags, regenerable } from './meals'
import { TODAY, currentUrl, fitnessApi, fx, renderFitness, setWidth } from './testing'
import type { Plan, PlanDay } from './types'

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(TODAY)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const plan = fx.plan as Plan

/** The grid renders at once (with skeleton cells); its buttons come with the plan. */
async function readyGrid() {
  const grid = await screen.findByRole('grid')
  await waitFor(() => expect(grid.querySelector('[data-cell]')).not.toBeNull())
  return grid
}

describe('plan helpers', () => {
  it('day flags read kcal first, with both in the full text', () => {
    const day = { ...(plan.days[0] as PlanDay), flags: ['under', 'protein_short'] as PlanDay['flags'], gap: { kcal: -540, protein_g: -54 } }
    expect(dayFlags(day)).toEqual({ short: '540 under', full: '540 under, 54 g protein short' })
    expect(dayFlags({ ...day, flags: [] })).toBeNull()
  })
  it('counts the meals a regenerate would change (from today, unlocked, unlogged)', () => {
    const n = plan.days.filter((d) => d.date >= '2026-11-25').reduce((a, d) => a + d.entries.filter((e) => !e.locked && !e.log).length, 0)
    expect(regenerable(plan, '2026-11-25')).toBe(n)
  })
  it('a swap moves the cell and its day total, before the server answers', () => {
    const day = plan.days[3] as PlanDay
    const e = day.entries[0]!
    const next = patchPlan(plan, { date: day.date, slot: e.slot, recipe_id: 'x', preview: { short_en: 'X', kcal: e.kcal + 100, protein_g: e.protein_g + 10 } })
    const d = next.days[3] as PlanDay
    expect(d.entries[0]?.short_en).toBe('X')
    expect(d.kcal).toBe(day.kcal + 100)
    expect(d.protein_g).toBe(day.protein_g + 10)
  })
})

describe('week grid', () => {
  it('arrow keys move between cells, Enter opens the dialog, Esc returns focus to the cell', async () => {
    fitnessApi()
    renderFitness('/fitness/meals?week=2026-W48')
    const grid = await readyGrid()
    const cells = within(grid).getAllByRole('button')
    const first = cells[0] as HTMLElement
    first.focus()
    fireEvent.keyDown(first, { key: 'ArrowRight' })
    expect(document.activeElement?.getAttribute('data-col')).toBe('1')
    fireEvent.keyDown(document.activeElement as HTMLElement, { key: 'ArrowDown' })
    expect(document.activeElement?.getAttribute('data-row')).toBe('1')
    const cell = document.activeElement as HTMLElement
    const user = userEvent.setup()
    await user.keyboard('{Enter}')
    await screen.findByRole('dialog')
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await waitFor(() => expect(document.activeElement).toBe(cell))
  })

  it('shows day totals, and the warn line only on an off-target day', async () => {
    const days = plan.days.map((d, i) => (i === 4 ? { ...d, flags: ['under'] as PlanDay['flags'], gap: { kcal: -260, protein_g: 0 } } : { ...d, flags: [] as PlanDay['flags'] }))
    fitnessApi({ '/api/fitness/plans/*': (_q, path) => (path.includes('alternatives') ? fx.alternatives : { ...plan, days }) })
    renderFitness('/fitness/meals?week=2026-W48')
    await readyGrid()
    const flags = screen.getAllByTestId('day-flag')
    expect(flags).toHaveLength(1)
    expect(flags[0]).toHaveTextContent('260 under')
    expect(flags[0]).toHaveAttribute('aria-label', '260 under')
  })

  it('regenerating keeps the old plan on screen (no skeleton) and offers Undo after', async () => {
    fitnessApi()
    let resolve: (p: unknown) => void = () => {}
    const post = vi.spyOn(api, 'post').mockImplementation(() => new Promise((r) => (resolve = r)))
    renderFitness('/fitness/meals?week=2026-W48')
    await readyGrid()
    const cellsBefore = screen.getAllByRole('button').filter((b) => b.dataset.cell).length
    fireEvent.click(screen.getByTestId('regenerate'))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/api/fitness/plans/2026-W48/generate', {}))
    expect(screen.getByRole('grid')).toBeInTheDocument()
    expect(screen.getAllByRole('button').filter((b) => b.dataset.cell)).toHaveLength(cellsBefore)
    // No skeleton (the kit's toast region is a status too, and is not one).
    expect(document.querySelectorAll('[data-skeleton]')).toHaveLength(0)
    expect(screen.queryAllByRole('status').filter((el) => !el.hasAttribute('data-toaster'))).toHaveLength(0)
    resolve({ ...plan, version: plan.version + 1 })
    expect(await screen.findByRole('button', { name: 'Undo' })).toBeInTheDocument()
    expect(screen.getByTestId('plan-live')).toHaveTextContent('Week 48 planned.')
  })

  it('changed targets show the note with the date and leave every cell as it was', async () => {
    // design v2: a cell is named by its text (WCAG 2.5.3), so its text is what is compared.
    const snapshot = (grid: HTMLElement) => [...grid.querySelectorAll<HTMLElement>('[data-cell]')].map((c) => [c.dataset.cell, c.textContent])
    fitnessApi()
    const before = renderFitness('/fitness/meals?week=2026-W48')
    const cells = snapshot(await readyGrid())
    expect(cells).toHaveLength(28)
    expect(screen.queryByTestId('targets-changed')).toBeNull()
    before.unmount()

    fitnessApi({ '/api/fitness/plans/*': (_q, path) => (path.includes('alternatives') ? fx.alternatives : { ...plan, targets_changed_since: '2026-11-24' }) })
    const writes = (['post', 'put', 'patch'] as const).map((m) => vi.spyOn(api, m))
    renderFitness('/fitness/meals?week=2026-W48')
    const grid = await readyGrid()
    expect(await screen.findByTestId('targets-changed')).toHaveTextContent('Your targets changed on 24 Nov. Regenerate the rest to use them.')
    expect(snapshot(grid)).toEqual(cells)
    for (const w of writes) expect(w).not.toHaveBeenCalled()
  })

  it('an empty week has one sentence and the screen\'s only primary button', async () => {
    fitnessApi()
    renderFitness('/fitness/meals?week=2026-W49')
    expect(await screen.findByText('No plan for Week 49 yet.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Plan this week' })).toBeInTheDocument()
    expect(screen.queryByRole('grid')).toBeNull()
  })
})

describe('meal dialog (3.4)', () => {
  it('lists alternatives with kcal, protein, time and a reason; choosing one swaps at once', async () => {
    fitnessApi()
    const patch = vi.spyOn(api, 'patch').mockImplementation(() => new Promise(() => {}))
    renderFitness('/fitness/meals?week=2026-W48')
    const grid = await readyGrid()
    const cell = within(grid).getAllByRole('button').find((b) => b.dataset.cell === '2026-11-26.dinner') as HTMLElement
    fireEvent.click(cell)
    const list = await screen.findByTestId('alternatives')
    const options = within(list).getAllByRole('button')
    expect(options.length).toBeGreaterThan(0)
    expect(options.length).toBeLessThanOrEqual(8)
    const alt = fx.alternatives.items[0]!
    expect(options[0]).toHaveTextContent(alt.short_en)
    expect(options[0]).toHaveTextContent(alt.reason)
    fireEvent.click(options[0] as HTMLElement)
    await waitFor(() => expect(screen.getByTestId('current-meal')).toHaveTextContent(alt.short_en))
    await waitFor(() => expect(patch).toHaveBeenCalledWith('/api/fitness/plans/2026-W48/entries/2026-11-26/dinner', expect.objectContaining({ recipe_id: alt.recipe_id })))
    expect(screen.getByRole('button', { name: 'Undo swap' })).toBeInTheDocument()
    expect(screen.getByText(/Costs are estimates \(prices of 1 Nov 2026\)/)).toBeInTheDocument()
  })
})

describe('phone day view', () => {
  it('day chips change `day=` with replace', async () => {
    setWidth(390)
    fitnessApi()
    renderFitness('/fitness/meals?week=2026-W48')
    const strip = await screen.findByTestId('day-strip')
    const chips = within(strip).getAllByRole('tab')
    expect(chips).toHaveLength(7)
    expect(chips[2]).toHaveAttribute('aria-selected', 'true')
    // design v2: the day strip is the kit's Tabs (Radix), which select on pointer down: a real click.
    await userEvent.click(chips[4] as HTMLElement)
    await waitFor(() => expect(screen.getByTestId('location').textContent).toContain('day=5'))
  })
})

// design v2: behaviour that changed on purpose.
describe('design v2', () => {
  it('the week picker applies on "Show this week", not on the radio', async () => {
    fitnessApi()
    const user = userEvent.setup()
    renderFitness('/fitness/meals?week=2026-W48')
    await user.click(await screen.findByTestId('week-label'))
    const dialog = await screen.findByRole('dialog', { name: 'Choose a week' })
    await user.click(within(dialog).getByRole('radio', { name: /^Week 49/ }))
    expect(currentUrl()).toBe('/fitness/meals?week=2026-W48')
    await user.click(within(dialog).getByRole('button', { name: 'Show this week' }))
    await waitFor(() => expect(currentUrl()).toBe('/fitness/meals?week=2026-W49'))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('the week cost says "over" only from €1 (never "€0 over")', async () => {
    const overBy = (over: number) => ({
      '/api/fitness/plans/*': (_q: unknown, path: string) => (path.includes('/alternatives') ? fx.alternatives : { ...plan, summary: { ...plan.summary, cost_eur: 55 + over, over_budget_eur: over } }),
    })
    fitnessApi(overBy(0.4))
    const small = renderFitness('/fitness/meals?week=2026-W48')
    expect(await screen.findByTestId('week-cost')).toHaveTextContent('Estimate')
    expect(screen.getByTestId('week-cost')).not.toHaveTextContent('over')
    small.unmount()

    fitnessApi(overBy(4))
    renderFitness('/fitness/meals?week=2026-W48')
    expect(await screen.findByTestId('week-cost')).toHaveTextContent('€4 over, estimate')
  })
})
