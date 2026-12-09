// Progress and charts: words for the pace, the padded weight axis, the hero and chart.
import { api } from '@homehub/sdk'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { kcalWindowWords, mealsVsLastWeek, paceWords, thinDataWords } from './progress'
import { TODAY, fitnessApi, fx, renderFitness } from './testing'

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(TODAY)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('progress words and axes', () => {
  it('names the pace by the goal', () => {
    expect(paceWords('on_pace', -0.43)).toBe('On pace')
    expect(paceWords('slower', -0.43)).toBe('Losing slower than planned')
    expect(paceWords('faster', 0.2)).toBe('Gaining faster than planned')
    expect(paceWords('unsure', -0.43)).toBe('Too early to call')
    expect(paceWords('gaining', 0)).toBe('Gaining weight')
    expect(paceWords('losing', 0)).toBe('Losing weight')
    expect(paceWords('unknown', -0.43)).toBe('')
  })
  it('PACE-05: says what the pace still needs, weigh-ins first, then days', () => {
    expect(thinDataWords({ weighins_in_window: 5, weighins_missing: 3, days_missing: 12 })).toBe('3 more weigh-ins for a pace (8 in 4 weeks)')
    expect(thinDataWords({ weighins_in_window: 7, weighins_missing: 1, days_missing: 0 })).toBe('1 more weigh-in for a pace (8 in 4 weeks)')
    expect(thinDataWords({ weighins_in_window: 0, weighins_missing: 8, days_missing: 21 })).toBe('8 more weigh-ins for a pace (8 in 4 weeks)')
    expect(thinDataWords({ weighins_in_window: 16, weighins_missing: 0, days_missing: 5 })).toBe('5 more days for a pace (3 weeks of weigh-ins)')
    expect(thinDataWords({ weighins_in_window: 20, weighins_missing: 0, days_missing: 1 })).toBe('1 more day for a pace (3 weeks of weigh-ins)')
  })
  it('PACE-06: the dialog quotes the weeks the rate was fitted on; old rows say 3 weeks of trend', () => {
    const p = { from_kg: 86.5, to_kg: 85.9, rate_kg_week: -0.2 }
    expect(kcalWindowWords({ ...p, span_days: 26 })).toBe('Over the last 4 weeks your weight went from 86.5 to 85.9 kg (−0.2 kg a week).')
    expect(kcalWindowWords({ ...p, span_days: 21 })).toBe('Over the last 3 weeks your weight went from 86.5 to 85.9 kg (−0.2 kg a week).')
    expect(kcalWindowWords(p)).toBe('Over the last 3 weeks your trend went from 86.5 to 85.9 kg (−0.2 kg a week).')
  })
  it('says changes in words', () => {
    expect(mealsVsLastWeek(2)).toBe('2 more meals than last week')
    expect(mealsVsLastWeek(-1)).toBe('1 fewer meal than last week')
    expect(mealsVsLastWeek(0)).toBe('Same number of meals as last week')
  })
})

describe('Progress screen', () => {
  it('hero, chart with legend and table, the kcal suggestion line', async () => {
    fitnessApi()
    renderFitness('/fitness/progress')
    const hero = await screen.findByTestId('weight-hero')
    expect(await within(hero).findByTestId('trend-kg')).toHaveTextContent(`${fx.progress.weight.trend?.toFixed(1)} kg`)
    expect(await within(hero).findByTestId('kcal-suggestion')).toHaveTextContent('2,200 kcal?')
    const block = screen.getByTestId('weight-chart-block')
    expect(block).toHaveTextContent('Weigh-ins')
    expect(block).toHaveTextContent('Trend')
    expect(block).toHaveTextContent('Goal pace')
    // design v2: the volume chart is the kit's RankBars; each bar carries volume-<id>.
    expect(within(screen.getByTestId('volume-block')).getAllByTestId(/^volume-/)).toHaveLength(fx.progress.volume.groups.length)
  })

  it('the weight axis is padded to the data, not zero-based, and its labels end in " kg"', async () => {
    // design v2: the axis is the kit LineChart's (`level`), so the check reads the drawn tick labels
    // instead of the old local weightAxis().
    fitnessApi()
    renderFitness('/fitness/progress')
    const chart = await screen.findByTestId('weight-chart')
    const ticks = [...chart.querySelectorAll('svg text')].map((t) => t.textContent ?? '').filter((t) => /^[\d,.]+ kg$/.test(t))
    expect(ticks.length).toBeGreaterThanOrEqual(3)
    const values = ticks.map((t) => Number(t.replace(' kg', '').replace(',', '')))
    const kg = fx.progress.weight.items.map((i) => i.kg)
    expect(Math.min(...values)).toBeGreaterThan(30)
    expect(Math.min(...values)).toBeGreaterThan(Math.min(...kg) - 10)
    expect(Math.max(...values)).toBeLessThan(Math.max(...kg) + 10)
  })

  it('All weigh-ins: Delete takes a weigh-in out at once; Undo saves the same weight for that day again', async () => {
    const items = [
      { date: '2026-11-24', kg: 86.2, trend_kg: 86.4 },
      { date: '2026-11-25', kg: 86.0, trend_kg: 86.3 },
    ]
    fitnessApi({ '/api/fitness/weights': { items, rate_kg_week: -0.2, goal_rate_kg_week: -0.43, status: 'slower' } })
    const del = vi.spyOn(api, 'delete').mockImplementation(() => new Promise(() => {}))
    const put = vi.spyOn(api, 'put').mockImplementation(() => new Promise(() => {}))
    renderFitness('/fitness/progress')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'All weigh-ins' }))
    const dialog = await screen.findByRole('dialog', { name: 'All weigh-ins' })
    await within(dialog).findByTestId('weighin-2026-11-24')
    await user.click(within(dialog).getByRole('button', { name: 'Delete Tue 24 Nov' }))
    expect(del).toHaveBeenCalledWith('/api/fitness/weights/2026-11-24')
    expect(within(dialog).queryByTestId('weighin-2026-11-24')).toBeNull()
    expect(within(dialog).getByText('Weigh-in of 24 Nov deleted.')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Undo' }))
    expect(put).toHaveBeenCalledWith('/api/fitness/weights/2026-11-24', { kg: 86.2 })
    expect(await within(dialog).findByTestId('weighin-2026-11-24')).toHaveTextContent('86.2 kg')
  })

  const kcalItem = fx.suggestions.items.find((s) => s.kind === 'kcal')!
  const withWeight = (weight: Partial<typeof fx.progress.weight>) => ({ ...fx.progress, weight: { ...fx.progress.weight, ...weight } })

  it('PACE-06: Review quotes the 4 weeks of weigh-ins from the payload', async () => {
    fitnessApi()
    renderFitness('/fitness/progress')
    await userEvent.setup().click(await within(await screen.findByTestId('kcal-suggestion')).findByRole('button', { name: 'Review' }))
    const dialog = await screen.findByRole('dialog', { name: 'Change your daily target?' })
    expect(dialog).toHaveTextContent('Over the last 4 weeks your weight went from 86.8 to 86.0 kg (−0.2 kg a week).')
  })

  it('PACE-07: a suggestion stored before the rule change (no span_days, trend values) still renders', async () => {
    const oldPayload: Record<string, unknown> = { ...kcalItem.payload, from_kg: 86.5, to_kg: 85.9 }
    delete oldPayload.span_days
    fitnessApi({ '/api/fitness/suggestions': { items: [{ ...kcalItem, payload: oldPayload }] } })
    renderFitness('/fitness/progress')
    await userEvent.setup().click(await within(await screen.findByTestId('kcal-suggestion')).findByRole('button', { name: 'Review' }))
    const dialog = await screen.findByRole('dialog', { name: 'Change your daily target?' })
    expect(dialog).toHaveTextContent('Over the last 3 weeks your trend went from 86.5 to 85.9 kg (−0.2 kg a week).')
    expect(dialog).toHaveTextContent('New target: 2,200 kcal (was 2,350). Protein stays 170 g.')
  })

  it('PACE-01: "Too early to call" sits in the pace line in plain text, even at a fast rate', async () => {
    fitnessApi({
      '/api/fitness/progress': withWeight({ status: 'unsure', rate_kg_week: -1.2 }),
      '/api/fitness/suggestions': { items: [] },
    })
    renderFitness('/fitness/progress')
    const hero = await screen.findByTestId('weight-hero')
    const words = await within(hero).findByTestId('pace-words')
    expect(words).toHaveTextContent('Too early to call')
    expect(words).toHaveClass('text-fg-2')
    expect(words).not.toHaveClass('text-warn')
    expect(within(hero).queryByTestId('thin-data')).toBeNull()
  })

  it('a pending suggestion no longer backed by a verdict asks without naming a pace', async () => {
    fitnessApi({ '/api/fitness/progress': withWeight({ status: 'unsure' }) })
    renderFitness('/fitness/progress')
    const line = await within(await screen.findByTestId('weight-hero')).findByTestId('kcal-suggestion')
    expect(line).toHaveTextContent(/^Lower to 2,200 kcal\?/)
  })

  it('PACE-05: thin data shows what is missing in words, and no pace', async () => {
    fitnessApi({
      '/api/fitness/progress': withWeight({ enough_data: false, status: 'unknown', rate_kg_week: null, weighins_in_window: 16, weighins_missing: 0, days_missing: 5 }),
      '/api/fitness/suggestions': { items: [] },
    })
    renderFitness('/fitness/progress')
    const hero = await screen.findByTestId('weight-hero')
    expect(await within(hero).findByTestId('thin-data')).toHaveTextContent('5 more days for a pace (3 weeks of weigh-ins)')
    expect(within(hero).queryByTestId('pace-words')).toBeNull()
    expect(within(hero).getByTestId('trend-rate')).toHaveTextContent('last weigh-in')
  })
})
