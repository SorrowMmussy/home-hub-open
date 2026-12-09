// Shared helpers for the UI tests (not a test file itself).
import { Toaster, TooltipProvider, api, dismissToast } from '@homehub/sdk'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ComponentType } from 'react'
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { vi } from 'vitest'
import * as fx from './fixtures'
import { FitnessApp } from './app'

function LocationProbe() {
  const location = useLocation()
  const navigate = useNavigate()
  return (
    <>
      <output data-testid="location" hidden>{`${location.pathname}${location.search}`}</output>
      <button type="button" hidden data-testid="history-back" onClick={() => void navigate(-1)} />
    </>
  )
}

/** The current URL (path and query) of a rendered tree. */
export function currentUrl(): string {
  return document.querySelector('[data-testid="location"]')?.textContent ?? ''
}

/** The whole Fitness app at `path`, after `entries` in history. */
export function renderFitness(path = '/fitness', entries: string[] = []) {
  // The shell draws the one Toaster; a toast left by the last test is gone.
  dismissToast()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[...entries, path]} initialIndex={entries.length}>
          <Routes>
            <Route path="/fitness/*" element={<FitnessApp />} />
            <Route path="*" element={<p>Outside Fitness</p>} />
          </Routes>
          <LocationProbe />
        </MemoryRouter>
        <Toaster />
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return { ...view, client }
}

/** One component inside a router and a query client. */
export function renderUi(Component: ComponentType, path = '/fitness') {
  dismissToast()
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[path]}>
          <Component />
          <LocationProbe />
        </MemoryRouter>
        <Toaster />
      </TooltipProvider>
    </QueryClientProvider>,
  )
}

/**
 * Pretends the window is `width` px wide (with a mouse) for the matchMedia-driven layouts. It reads
 * the kit's queries (`(width < 48rem)`, `(width >= 64rem)`, `(pointer: coarse), (width < 48rem)`)
 * and the old `(min-width: 768px)` form.
 */
export function setWidth(width: number) {
  const px = (value: string, unit: string) => Number(value) * (unit === 'rem' ? 16 : 1)
  const one = (part: string): boolean => {
    const min = /min-width:\s*([\d.]+)(px|rem)/.exec(part)
    if (min) return width >= px(min[1] as string, min[2] as string)
    const range = /width\s*(<=|>=|<|>)\s*([\d.]+)(px|rem)/.exec(part)
    if (range) {
      const at = px(range[2] as string, range[3] as string)
      return { '<': width < at, '<=': width <= at, '>': width > at, '>=': width >= at }[range[1] as '<' | '<=' | '>' | '>=']
    }
    return false
  }
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.split(',').some(one),
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    onchange: null,
  }))
}

type AnswerFn = (query: Record<string, unknown> | undefined, path: string) => unknown
type Answer = AnswerFn | Record<string, unknown> | unknown[] | null

/** Answers `api.get` by path (exact, then the longest matching prefix ending in `*`). */
export function mockGet(routes: Record<string, Answer>) {
  return vi.spyOn(api, 'get').mockImplementation((path: string, options?: { query?: unknown }) => {
    let answer: Answer | undefined = routes[path]
    if (answer === undefined) {
      const prefix = Object.keys(routes)
        .filter((k) => k.endsWith('*') && path.startsWith(k.slice(0, -1)))
        .sort((a, b) => b.length - a.length)[0]
      answer = prefix ? routes[prefix] : undefined
    }
    if (answer === undefined) return Promise.reject(new Error(`unmocked GET ${path}`))
    const value = typeof answer === 'function' ? answer(options?.query as Record<string, unknown> | undefined, path) : answer
    return Promise.resolve(value as never)
  })
}

/** Every GET the screens make, answered with the fixtures; `over` replaces any of them. */
export function fitnessApi(over: Record<string, Answer> = {}) {
  return mockGet({
    '/api/fitness/profile': { profile: fx.profile },
    '/api/fitness/today': fx.today as unknown as Record<string, unknown>,
    '/api/fitness/catalog/meta': fx.meta as unknown as Record<string, unknown>,
    '/api/fitness/targets': fx.targets as unknown as Record<string, unknown>,
    '/api/fitness/targets/history': { items: [] },
    '/api/fitness/prices': { items: [] },
    '/api/fitness/plans/*': (_q, path) => (path.includes('/alternatives') ? fx.alternatives : path.endsWith('2026-W48') ? fx.plan : { ...fx.emptyPlan, week: path.split('/').pop() }),
    '/api/fitness/shopping/*': (q) => ({ ...fx.shopping, ...(q?.shop ? { shop_id: String(q.shop) } : {}) }),
    '/api/fitness/program': fx.program as unknown as Record<string, unknown>,
    '/api/fitness/workouts/plan': fx.workoutPlan as unknown as Record<string, unknown>,
    '/api/fitness/workouts/week': fx.workoutWeek as unknown as Record<string, unknown>,
    '/api/fitness/workouts/*': fx.workout as unknown as Record<string, unknown>,
    '/api/fitness/exercises/*': { sessions: [], e1rm: [], records: { best_e1rm: null, heaviest: null, most_reps: null }, trend: 'new' },
    '/api/fitness/progress': fx.progress as unknown as Record<string, unknown>,
    // Insights, watch and notification reads (fixtures dumped from the demo seed on 30 Nov).
    '/api/fitness/progress/insights': fx.insights as unknown as Record<string, unknown>,
    '/api/fitness/workouts/preview': fx.tomorrowRest as unknown as Record<string, unknown>,
    '/api/fitness/notify': fx.notify as unknown as Record<string, unknown>,
    '/api/fitness/notify/email': fx.notifyEmail as unknown as Record<string, unknown>,
    '/api/fitness/exercise-swaps': fx.swaps as unknown as Record<string, unknown>,
    '/api/fitness/devices/watch': fx.watchOn as unknown as Record<string, unknown>,
    '/api/fitness/catalog/credits': fx.credits as unknown as Record<string, unknown>,
    '/api/fitness/suggestions': fx.suggestions as unknown as Record<string, unknown>,
    // Profile's Telegram group card: no bot yet (its own tests answer the other states).
    '/api/fitness/group/me': fx.groupMeNoBot as unknown as Record<string, unknown>,
    '/api/fitness/recipes/*': { recipe: { id: 'x', name_en: 'X', name_lt: 'X', short_en: 'X', meal_types: [], active_min: 10, total_min: 10, servings: 1, steps: [], tags: [], fridge_days: 0, diet: 'omnivore', easy: true, retired: false }, portions: 1, cook_note: null, ingredients: [], per_portion: { kcal: 0, protein_g: 0, fat_g: 0, carbs_g: 0, fibre_g: 0 }, cost_per_portion_eur: 1, cost_is_estimate: true, cost_checked_on: null, as_of: '2026-11-25', shop_id: 'lidl', entry: null },
    ...over,
  })
}

/** 25 Nov 2026, a Wednesday, noon in Vilnius: the day the fixtures were made. */
export const TODAY = new Date('2026-11-25T10:00:00Z')

export { fx }
