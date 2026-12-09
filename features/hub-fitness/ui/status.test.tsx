// every status (eaten, skipped, locked, leftover, ticked, at home, stalled, off target)
// shows an icon and a word or an accessible name, so it reads in a greyscale screenshot.
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { queue } from './queue'
import { TODAY, fitnessApi, fx, renderFitness, setWidth } from './testing'
import type { Plan, PlanDay, PlanEntry, ShoppingOut, TodayData } from './types'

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

// SDK icon name -> the lucide class it renders (an unknown name would draw the neutral circle).
const LUCIDE: Record<string, string> = { tick: 'check', x: 'x', lock: 'lock', repeat: 'repeat', house: 'house', alert: 'triangle-alert', 'circle-check': 'circle-check' }

function expectIcon(el: Element, icon: string) {
  const classes = [...el.querySelectorAll('svg')].map((s) => s.getAttribute('class') ?? '')
  expect(classes.some((c) => c.split(' ').includes(`lucide-${LUCIDE[icon]}`)), `${icon} icon in ${classes.join(' | ')}`).toBe(true)
}

/** The fixture week with one day's entry changed (the fixture itself stays a real response). */
function planWith(date: string, slot: string, change: Partial<PlanEntry>, day: Partial<PlanDay> = {}): Plan {
  const plan = fx.plan as Plan
  return {
    ...plan,
    days: plan.days.map((d) => (d.date === date ? { ...d, ...day, entries: d.entries.map((e) => (e.slot === slot ? { ...e, ...change } : e)) } : d)),
  }
}

function mealsWith(plan: Plan) {
  fitnessApi({ '/api/fitness/plans/*': (_q, path) => (path.includes('/alternatives') ? fx.alternatives : plan) })
}

async function cell(key: string) {
  const grid = await screen.findByRole('grid')
  await waitFor(() => expect(grid.querySelector(`[data-cell="${key}"]`)).not.toBeNull())
  return grid.querySelector<HTMLElement>(`[data-cell="${key}"]`)!
}

/** The phone day view of the fixture week, on `day` (1 = Monday 23 Nov). */
async function phoneRow(day: number, slot: string) {
  setWidth(390)
  renderFitness(`/fitness/meals?week=2026-W48&day=${day}`)
  const list = await screen.findByTestId('day-list')
  await waitFor(() => expect(list.querySelector('[data-cell]')).not.toBeNull())
  return list.querySelector<HTMLElement>(`[data-cell$=".${slot}"]`)!
}

const skipped: PlanEntry['log'] = { status: 'skipped', kcal: 0, protein_g: 0 }

describe('statuses carry an icon and a word', () => {
  it('eaten: in the week grid, the phone day view and on Today', async () => {
    setWidth(1280)
    fitnessApi()
    const view = renderFitness('/fitness/meals?week=2026-W48')
    // design v2: Eaten is a Badge state="ok", so it carries the kit's state icon (circle-check).
    const mark = within(await cell('2026-11-23.breakfast')).getByText('Eaten')
    expectIcon(mark, 'circle-check')
    view.unmount()

    const row = await phoneRow(1, 'breakfast')
    expect(row).toHaveTextContent('Eaten')
    expectIcon(row, 'circle-check')
  })

  it('eaten and skipped on Today: the status control shows both and names them', async () => {
    const today = fx.today as TodayData
    fitnessApi({ '/api/fitness/today': { ...today, meals: today.meals.map((m) => (m.slot === 'lunch' ? { ...m, status: 'skipped' as const, log: { kcal: 0, protein_g: 0, label: null } } : m)) } as never })
    renderFitness('/fitness')
    const controls = await screen.findAllByTestId('status-control')
    const eaten = controls.find((c) => c.textContent === 'Eaten')!
    expect(eaten).toHaveAccessibleName(/^Eaten\./)
    expectIcon(eaten, 'tick')
    const skip = controls.find((c) => c.textContent === 'Skipped')!
    expect(skip).toHaveAccessibleName(/^Skipped\./)
    expectIcon(skip, 'x')
  })

  it('skipped: in the week grid and the phone day view', async () => {
    setWidth(1280)
    mealsWith(planWith('2026-11-25', 'lunch', { log: skipped }))
    const view = renderFitness('/fitness/meals?week=2026-W48')
    expectIcon(within(await cell('2026-11-25.lunch')).getByText('Skipped'), 'x')
    view.unmount()

    const row = await phoneRow(3, 'lunch')
    expect(row).toHaveTextContent('Skipped')
    expectIcon(row, 'x')
  })

  // design v2: "Locked" is called "Kept" (glossary); beside a second badge it is a lock image named
  // "Kept" (a badge is always a word), not an icon with a title.
  it('kept: the lock and its word; with a second mark the lock is an image named "Kept"', async () => {
    setWidth(1280)
    mealsWith(planWith('2026-11-27', 'dinner', { locked: true }))
    const view = renderFitness('/fitness/meals?week=2026-W48')
    expectIcon(within(await cell('2026-11-27.dinner')).getByText('Kept'), 'lock')
    view.unmount()

    mealsWith(planWith('2026-11-25', 'dinner', { locked: true })) // also "Makes leftovers": the lock goes icon-only
    const both = renderFitness('/fitness/meals?week=2026-W48')
    const c = await cell('2026-11-25.dinner')
    expect(within(c).queryByText('Kept')).toBeNull()
    expectIcon(within(c).getByRole('img', { name: 'Kept' }), 'lock')
    expect(c).toHaveAccessibleName(/kept/i)
    both.unmount()

    const row = await phoneRow(3, 'dinner')
    expect(row).toHaveTextContent('Kept')
    expectIcon(row, 'lock')
  })

  it('leftover: the repeat mark is an image named "Leftover from …"', async () => {
    setWidth(1280)
    fitnessApi()
    const view = renderFitness('/fitness/meals?week=2026-W48')
    const mark = within(await cell('2026-11-24.lunch')).getByRole('img', { name: 'Leftover from Mon' })
    expectIcon(mark, 'repeat')
    view.unmount()

    const row = await phoneRow(2, 'lunch')
    expectIcon(within(row).getByRole('img', { name: 'Leftover from Mon' }), 'repeat')
  })

  it('ticked and at home: the shopping row\'s tick or house, a checked state and the words', async () => {
    setWidth(390)
    const data = fx.shopping as ShoppingOut
    const [first, second] = data.sections[0]!.items
    const home = { ...second!, at_home: true }
    const answer: ShoppingOut = {
      ...data,
      sections: data.sections.map((s, i) => (i === 0 ? { ...s, items: s.items.filter((x) => x !== second).map((x) => (x === first ? { ...x, checked: true, checked_amount: x.bought } : x)) } : s)),
      at_home: [home],
    }
    fitnessApi({ '/api/fitness/shopping/*': answer as never })
    const view = renderFitness('/fitness/shopping?week=2026-W48&mode=shop')
    const ticked = within(await screen.findByTestId(`item-${first!.ingredient_id}`)).getByRole('checkbox')
    // design v2: kit Checkbox and Switch are native inputs: checked state instead of aria-checked, the tick
    // drawn beside the input, and the name is the row's text (it ends in the row's "At home").
    expect(ticked).toBeChecked()
    expect(ticked).toHaveAccessibleName(new RegExp(`^${first!.name_lt}`))
    expectIcon(ticked.parentElement!, 'tick')
    const group = screen.getByTestId('group-at-home')
    fireEvent.click(within(group).getByRole('button', { name: 'At home (1)' }))
    const inShop = await within(group).findByRole('switch', { name: /At home$/ })
    expect(inShop).toBeChecked()
    expectIcon(within(inShop.closest('li')!).getByText('At home'), 'house')
    view.unmount()

    renderFitness('/fitness/shopping?week=2026-W48&mode=pantry')
    const inPantry = within(await screen.findByTestId(`item-${home.ingredient_id}`)).getByRole('switch')
    expect(inPantry).toBeChecked()
    expect(inPantry).toHaveAccessibleName(/At home$/)
    expectIcon(within(inPantry.closest('li')!).getByText('At home'), 'house')
  })

  it('stalled: the exercise row says "Stalled" with the alert icon', async () => {
    setWidth(1280)
    const stalled = { sessions: [], e1rm: [], records: { best_e1rm: null, heaviest: null, most_reps: null }, trend: 'stalled' }
    fitnessApi({ '/api/fitness/exercises/*': stalled })
    renderFitness('/fitness/workouts')
    const words = await screen.findAllByText('Stalled')
    expect(words.length).toBeGreaterThan(0)
    for (const w of words) expectIcon(w, 'alert')
  })

  it('off target: the day footer, the phone day and its chip say it in words', async () => {
    setWidth(1280)
    const off = planWith('2026-11-26', 'dinner', {}, { flags: ['under'], gap: { kcal: -260, protein_g: 0 } })
    mealsWith(off)
    const view = renderFitness('/fitness/meals?week=2026-W48')
    await cell('2026-11-26.dinner')
    const flag = screen.getByTestId('day-flag')
    expect(flag).toHaveTextContent('260 under')
    expect(flag).toHaveAccessibleName('260 under')
    expectIcon(flag, 'alert')
    view.unmount()

    // design v2: the phone day says it in a warn Notice sentence, and its tab carries the kit's
    // warning mark named "Off target".
    setWidth(390)
    renderFitness('/fitness/meals?week=2026-W48&day=4')
    const list = await screen.findByTestId('day-list')
    const line = await within(list).findByText('260 kcal under the target.')
    expectIcon(line.closest('[data-tone]')!, 'alert')
    expect(within(screen.getByTestId('day-strip')).getByRole('tab', { name: /Off target/ })).toBeInTheDocument()
  })
})
