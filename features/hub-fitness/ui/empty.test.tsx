// each block's empty state is one sentence and at most one action (no €0 tiles, no open
// forms). Today's meals block and the empty Meals week are in today.test and meals.test.
import { screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import FitnessSummary from './summary'
import { TODAY, fitnessApi, fx, renderFitness, renderUi, setWidth } from './testing'
import type { ProgressOut, ShoppingOut, WorkoutWeek } from './types'

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(TODAY)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

/**
 * The block's body, without its header row: the title and the block-wide controls there (a range
 * switch, "All exercises") belong to the block in every state, not to its empty state.
 */
function body(block: HTMLElement): HTMLElement[] {
  // design v2: the head is the kit's section header (a SheetSection) or a Cell's title row, found by
  // its heading element; the old Block's `div > h2` row matches the same way.
  const header = [...block.children].find((c) => c.querySelector(':scope > [data-section-header], :scope > h2, :scope > h3, :scope > h4'))
  return [...block.children].filter((c): c is HTMLElement => c !== header && c instanceof HTMLElement)
}

/** The kit ChartFrame inside a block: its first child row is the frame's head. */
function chartFrame(block: HTMLElement): HTMLElement {
  return block.querySelector<HTMLElement>('[data-chart-frame]') ?? block
}

/** Exactly `sentence` (one sentence) and, when given, the one action named `action`. */
function expectEmpty(parts: HTMLElement[], sentence: string, action?: string) {
  expect(sentence).toMatch(/^[^.!?]+[.!?]$/)
  const actions = parts.flatMap((p) => [...p.querySelectorAll<HTMLElement>('button, a[href]')])
  expect(actions.map((a) => a.textContent)).toEqual(action ? [action] : [])
  expect(parts.flatMap((p) => [...p.querySelectorAll('input, select, textarea')])).toHaveLength(0)
  const squash = (t: string) => t.replace(/\s+/g, '')
  expect(squash(parts.map((p) => p.textContent ?? '').join(''))).toBe(squash(sentence + (action ?? '')))
}

/** After `ready` shows: the screen's blocks by test id, which must be exactly `ids`. */
async function blocks(ready: RegExp, ids: string[]) {
  await screen.findByText(ready)
  for (const id of ids) await screen.findByTestId(id)
  // Every block on the screen is one of these (none left out by accident).
  const shown = [...document.querySelectorAll<HTMLElement>('[data-block]')].map((b) => b.dataset.testid)
  expect(shown.sort()).toEqual([...ids].sort())
  return Object.fromEntries(ids.map((id) => [id, screen.getByTestId(id)]))
}

describe('empty states', () => {
  it('Shopping, week without a plan: the summary only, one sentence and "Plan the week"', async () => {
    setWidth(1280)
    const data = fx.shopping as ShoppingOut
    const none: ShoppingOut = { ...data, week: '2026-W49', has_plan: false, sections: [], cupboard: [], at_home: [], totals: { ...data.totals, to_buy_eur: 0, items: 0, checked: 0, at_home: 0, own_prices: 0 } }
    fitnessApi({ '/api/fitness/shopping/*': none as never })
    renderFitness('/fitness/shopping?week=2026-W49')
    const b = await blocks(/^Nothing to buy/, ['shopping-summary'])
    expectEmpty(body(b['shopping-summary']!), 'Nothing to buy: Week 49 has no meal plan.', 'Plan the week')
  })

  it('Workouts without a program: one line per block, the only action is "Create program"', async () => {
    setWidth(1280)
    const week = fx.workoutWeek as WorkoutWeek
    fitnessApi({
      '/api/fitness/program': { program: null, warnings: [] },
      '/api/fitness/workouts/plan': { state: 'none' },
      '/api/fitness/workouts/week': { ...week, days: week.days.map((d) => ({ ...d, name: null, state: 'rest', workout_id: null })) },
      '/api/fitness/suggestions': { items: [] },
    })
    renderFitness('/fitness/workouts')
    const b = await blocks(/^Exercises appear/, ['session-card', 'this-week', 'program-card', 'exercises-card'])
    await waitFor(() => expect(b['this-week']).toHaveTextContent('No sessions this week.'))
    expectEmpty(body(b['session-card']!), 'No program yet.', 'Create program')
    expectEmpty(body(b['this-week']!), 'No sessions this week.')
    // design v2: the program block says what is missing.
    expectEmpty(body(b['program-card']!), 'No program yet.')
    expectEmpty(body(b['exercises-card']!), 'Exercises appear after your first session.')
  })

  it('Progress with no weigh-ins and no sets: one sentence per block, only "Log weight"', async () => {
    setWidth(1280)
    const p = fx.progress as ProgressOut
    const empty: ProgressOut = {
      ...p,
      weight: { ...p.weight, items: [], trend: null, last_kg: null, rate_kg_week: null, status: 'unknown', enough_data: false, weighins_in_window: 0, weighins_missing: 8, days_missing: 21 },
      volume: { ...p.volume, groups: p.volume.groups.map((g) => ({ ...g, done: 0, planned_rest: 0 })) },
      adherence: { ...p.adherence, meals_eaten: 0, meals_planned: 0, protein_days: 0, workouts_done: 0, workouts_planned: 0, avg_kcal: 0, vs_last_week: 0 },
      records: [],
    }
    const i = fx.insights
    const none = { ...i, strength: [], volume: { ...i.volume, groups: i.volume.groups.map((g) => ({ ...g, sets: g.sets.map(() => 0), avg_4w: null, word: null })) }, as_planned: { weeks: 0, as_planned: 0, items: [] }, effort: { ...i.effort, last_week: null } }
    fitnessApi({ '/api/fitness/progress': empty as never, '/api/fitness/suggestions': { items: [] }, '/api/fitness/progress/insights': none as never })
    renderFitness('/fitness/progress')
    const b = await blocks(/^Records appear/, ['weight-hero', 'weight-chart-block', 'volume-block', 'adherence-block', 'strength-block', 'weeks-block', 'records-block'])
    expectEmpty(body(await screen.findByTestId('strength-block')), 'Your main lifts show here once you have a program.')
    await within(b['weeks-block']!).findByText('No sets in the last 8 weeks.')
    expectEmpty(body(b['weeks-block']!), 'No sets in the last 8 weeks.')
    expectEmpty(body(b['weight-hero']!), 'No weigh-ins yet.', 'Log weight')
    // design v2: these two blocks are a kit ChartFrame; its head (title, range, "Show as table") is the block's head.
    expectEmpty(body(chartFrame(b['weight-chart-block']!)), 'No weigh-ins in this range.')
    expectEmpty(body(chartFrame(b['volume-block']!)), 'No sets logged this week.')
    expectEmpty(body(b['adherence-block']!), 'No meal plan in the last 7 days.')
    expectEmpty(body(b['records-block']!), 'Records appear after your first sessions.')
  })

  it('Progress, no sets yet but sets planned: the sentence over the week\'s plan, no action', async () => {
    setWidth(1280)
    const p = fx.progress as ProgressOut
    fitnessApi({ '/api/fitness/progress': { ...p, volume: { ...p.volume, groups: p.volume.groups.map((g) => ({ ...g, done: 0 })) } } as never })
    renderFitness('/fitness/progress')
    const volume = await screen.findByTestId('volume-block')
    expect(await within(volume).findByText('No sets logged this week.')).toBeInTheDocument()
    expect(body(chartFrame(volume)).flatMap((x) => [...x.querySelectorAll('button, a[href], input')])).toHaveLength(0)
  })

  it('Profile without own prices: one sentence and no prices button', async () => {
    setWidth(1280)
    fitnessApi({ '/api/fitness/prices': { items: [] } })
    renderFitness('/fitness/profile')
    const card = await screen.findByTestId('card-shops')
    const line = await within(card).findByText(/^No prices of your own yet/)
    expectEmpty([line], 'No prices of your own yet: set one from any shopping row.')
    expect(within(card).queryByTestId('own-prices')).toBeNull()
  })

  it('an exercise with no sessions: the chart and the session list say so in one sentence', async () => {
    setWidth(1280)
    const history = { sessions: [], e1rm: [], records: { best_e1rm: null, heaviest: null, most_reps: null }, trend: 'new' }
    const detail = {
      exercise: { id: 'barbell-curl', name_en: 'Barbell curl', name_lt: 'Bicepso lenkimas su štanga', pattern: 'biceps', equipment: ['barbell'], level: 'beginner', measure: 'reps', load: 'external', unilateral: false, step_kg: 2.5, primary_muscles: ['biceps'], secondary_muscles: [], cues: [], alternatives: [], next: null, prev: null, retired: false },
      prefs: { step_kg: null, rep_lo: null, rep_hi: null, rest_s: null },
    }
    fitnessApi({ '/api/fitness/exercises/*': (_q, path) => (path.endsWith('/history') ? history : detail) })
    renderFitness('/fitness/workouts/exercises/barbell-curl')
    const chart = await screen.findByTestId('e1rm-block')
    await within(chart).findByText(/^No sessions yet/)
    expectEmpty(body(chart), 'No sessions yet: your first set starts the chart.')
    expectEmpty(body(screen.getByTestId('sessions')), 'No sessions yet.')
  })

  it('the Home card without a profile: one sentence and its "Set up" link', async () => {
    fitnessApi({ '/api/fitness/today': { date: '2026-11-25', profile: null } })
    renderUi(FitnessSummary)
    const card = await screen.findByTestId('fitness-card')
    await within(card).findByText(/Set up Fitness/)
    expectEmpty([card], 'Set up Fitness to get a plan.', 'Set up')
  })
})
