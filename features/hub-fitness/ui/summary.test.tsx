// The Hub Home widget: one figure and three rows in the kit Widget, which
// draws loading, error and empty.
import { ApiError } from '@homehub/sdk'
import { screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import FitnessSummary, { trendWords, widgetParts } from './summary'
import { fitnessApi, fx, renderUi } from './testing'
import type { TodayData } from './types'

afterEach(() => vi.restoreAllMocks())

describe('Home card', () => {
  // design v2: a Stat and three Rows instead of four dotted lines (section 7 summary.test:15-19).
  it('writes the figure and the three rows', () => {
    const t = fx.today as TodayData
    const p = widgetParts(t)
    expect(p.figure.label).toBe('Left today')
    expect(p.figure.value).toMatch(/^[\d,]+ kcal$/)
    expect(p.figure.note).toMatch(/^\d+ g protein to go$/)
    expect(p.meal).toEqual({ description: 'Lunch', value: expect.any(String) })
    expect(p.workout).toEqual({ state: 'planned', description: 'About 50 min', value: 'Lower A' })
    expect(p.weight).toEqual({ description: 'Not logged today' })
    const nothing = widgetParts({ ...t, meals: t.meals.map((m) => ({ ...m, status: 'planned', log: null })), eaten: { ...t.eaten, kcal: 0, protein_g: 0 } })
    expect(nothing.figure).toEqual({ label: 'Left today', value: '2,350 kcal', note: '170 g protein today' })
    expect(widgetParts({ ...t, weight: { ...t.weight, today_kg: 85.8, rate_kg_week: -0.2 } }).weight).toEqual({ description: 'Trend 0.2 kg a week down', value: '85.8 kg' })
    expect(trendWords(0.04)).toBe('Trend steady')
  })

  it('renders one Stat and three rows, each title a label', async () => {
    fitnessApi()
    renderUi(FitnessSummary)
    const card = await screen.findByTestId('fitness-card')
    expect(await within(card).findByText('Left today')).toBeInTheDocument()
    expect(card.querySelectorAll('[data-stat]')).toHaveLength(1)
    expect([...card.querySelectorAll('li')].map((li) => li.querySelector('.font-medium')?.textContent)).toEqual(['Next meal', 'Workout', 'Weight'])
    expect(within(card).queryAllByRole('button')).toHaveLength(0)
  })

  // design v2: the kit Widget draws every state in the space the content takes; no CARD_H.
  it('data, no profile and error each draw their own state in the Widget', async () => {
    const states: [unknown, string][] = [
      [fx.today, 'Left today'],
      [{ date: '2026-11-25', profile: null }, 'Set up Fitness to get a plan.'],
      [() => Promise.reject(new ApiError(500, 'x')), "Couldn't load Fitness."],
    ]
    for (const [answer, text] of states) {
      fitnessApi({ '/api/fitness/today': answer as never })
      const view = renderUi(FitnessSummary)
      const card = await screen.findByTestId('fitness-card')
      expect(card).toHaveAttribute('data-widget')
      expect(await within(card).findByText(text)).toBeInTheDocument()
      expect(card.style.height).toBe('')
      view.unmount()
      vi.restoreAllMocks()
    }
  })

  it('shows its error line with Try again', async () => {
    fitnessApi({ '/api/fitness/today': () => Promise.reject(new ApiError(500, 'x')) })
    renderUi(FitnessSummary)
    expect(await screen.findByText("Couldn't load Fitness.")).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })

  it('no profile: the empty state links to setup', async () => {
    fitnessApi({ '/api/fitness/today': { date: '2026-11-25', profile: null } })
    renderUi(FitnessSummary)
    expect(await screen.findByText('Set up Fitness to get a plan.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Set up' })).toHaveAttribute('href', '/fitness/setup')
  })
})
