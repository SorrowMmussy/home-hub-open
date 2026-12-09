// Progress › Strength and Sets per muscle, weeks as planned and the effort line;
// Workouts › the level suggestion and the "Tomorrow" line. The blocks keep their
// place while the range loads; no red number, nothing says "missed".
import { api } from '@homehub/sdk'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effortWords, strengthChange, strengthValue, weekSpan } from './progress'
import { TODAY, fitnessApi, fx, renderFitness } from './testing'
import type { Insights } from './types'

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(TODAY)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

const rated: Insights = { ...fx.insights, effort: { ...fx.insights.effort, last_week: { week: '2026-W48', word: 'normal', text: 'a normal week', ratio: 1.02 } } }

describe('words', () => {
  it('formats strength values and changes, never as a colour', () => {
    expect(strengthValue(96, 'kg')).toBe('96 kg')
    expect(strengthValue(36.67, 'kg')).toBe('37 kg')
    expect(strengthValue(12, 'reps')).toBe('12 reps')
    expect(strengthValue(45, 's')).toBe('45 s')
    // design v2: no "—" for a missing number.
    expect(strengthValue(null, 'kg')).toBe('Not enough data')
    expect(strengthChange(10, 'kg')).toBe('+10 kg')
    expect(strengthChange(-2.5, 'kg')).toBe('−2.5 kg')
    expect(strengthChange(0, 'kg')).toBe('same')
    expect(strengthChange(1, 'reps')).toBe('+1 rep')
  })

  it('says the effort in words, with the week', () => {
    expect(weekSpan('2026-W48')).toBe('23–29 Nov')
    expect(effortWords(rated.effort)).toBe('Effort last week (23–29 Nov): a normal week')
    expect(effortWords(fx.insights.effort)).toBe('Effort: answer “How hard was it?” after a session to see it here.')
  })
})

describe('Progress', () => {
  it('the strength table has every main lift with now, 4 and 12 weeks and the trend word', async () => {
    fitnessApi()
    renderFitness('/fitness/progress')
    const block = await screen.findByTestId('strength-block')
    const table = await within(block).findByRole('table')
    expect(within(table).getAllByRole('columnheader').map((h) => h.textContent)).toEqual(['Lift', 'Now', '4 weeks', '12 weeks'])
    const rows = within(table).getAllByRole('row').slice(1)
    expect(rows).toHaveLength(fx.insights.strength.length)
    const row = within(block).getByTestId('strength-barbell-row')
    expect(row).toHaveTextContent('Barbell bent-over row')
    expect(row).toHaveTextContent('37 kg')
    expect(row).toHaveTextContent('+10 kg')
    // design v2: no space before the percent sign.
    expect(row).toHaveTextContent('+37.5%')
    expect(row).toHaveTextContent('Going up')
    const squat = within(block).getByTestId('strength-back-squat')
    expect(squat).toHaveTextContent('Stalled')
    expect(squat).toHaveTextContent('no session then')
    expect(within(squat).getByRole('link', { name: /^Barbell back squat/ })).toHaveAttribute('href', '/fitness/workouts/exercises/back-squat')
  })

  it('sets per muscle has ten rows of eight weeks, each ending in a number and a word', async () => {
    fitnessApi()
    renderFitness('/fitness/progress')
    const block = await screen.findByTestId('weeks-block')
    // design v2: the chart and the table have their own heads, so the section title is the level 2 one.
    expect(within(block).getByRole('heading', { level: 2 })).toHaveTextContent('Sets per muscle, last 8 weeks')
    const points = await within(block).findAllByTestId(/^weeks-/)
    expect(points.filter((p) => p.hasAttribute('data-chart-point'))).toHaveLength(10)
    // design v2: the kit RankBars is one tab stop (the first bar) and each bar is named by its
    // valueText; the week numbers live in the table twin under the chart.
    const chest = within(block).getByTestId('weeks-chest')
    expect(chest).toHaveAttribute('tabindex', '0')
    expect(chest).toHaveAccessibleName('Chest: 9.5 a week, below your range of 10 to 20')
    expect(within(block).getByTestId('weeks-back')).toHaveAccessibleName(/in your range/)
    // The table twin has every week, a number in every cell.
    const table = within(block).getByTestId('sets-weeks-table').querySelector('table')!
    expect(table.querySelectorAll('thead th')).toHaveLength(1 + 8 + 2)
    expect(table.querySelectorAll('tbody tr')).toHaveLength(10)
    const chestRow = [...table.querySelectorAll('tbody tr')].find((tr) => tr.textContent?.startsWith('Chest'))!
    expect([...chestRow.querySelectorAll('td')].map((td) => td.textContent)).toEqual(['Chest', '0', '0', '0', '9.5', '9.5', '9.5', '9.5', '0', '9.5', 'Below'])
  })

  it('weeks as planned and the effort line sit under the 7-day stats', async () => {
    fitnessApi({ '/api/fitness/progress/insights': rated as unknown as Record<string, unknown> })
    renderFitness('/fitness/progress')
    const block = await screen.findByTestId('adherence-block')
    const planned = await within(block).findByTestId('as-planned')
    expect(planned).toHaveTextContent('Weeks as planned4 of 4')
    expect(within(planned).getByTestId('effort-line')).toHaveTextContent('Effort last week (23–29 Nov): a normal week')
  })

  it('no number in the new blocks is red and nothing says "missed"', async () => {
    fitnessApi()
    renderFitness('/fitness/progress')
    for (const id of ['strength-block', 'weeks-block', 'adherence-block']) {
      const block = await screen.findByTestId(id)
      await within(block).findAllByText(/\d/)
      expect(block.querySelector('.text-out')).toBeNull()
      expect(block.textContent).not.toMatch(/missed/i)
    }
  })

  it('the two blocks stay mounted with their data while the range changes', async () => {
    let slow = false
    fitnessApi({ '/api/fitness/progress': () => (slow ? new Promise(() => {}) : fx.progress) })
    renderFitness('/fitness/progress')
    const strength = await screen.findByTestId('strength-block')
    const weeks = screen.getByTestId('weeks-block')
    await within(strength).findByRole('table')
    slow = true
    // design v2: range options in words.
    await userEvent.click(screen.getByRole('radio', { name: '4 weeks' }))
    expect(screen.getByTestId('strength-block')).toBe(strength)
    expect(screen.getByTestId('weeks-block')).toBe(weeks)
    expect(within(strength).getByRole('table')).toBeInTheDocument()
    expect(within(weeks).queryByRole('status')).toBeNull()
  })
})

describe('Workouts', () => {
  it('the level suggestion: "12 weeks in. Move to Intermediate?" → Review → Apply → a new program?', async () => {
    // Applied, the server lists it no more: the line goes, and the next step still shows.
    let pending = [fx.levelSuggestion]
    fitnessApi({ '/api/fitness/suggestions': () => ({ items: pending }) })
    const post = vi.spyOn(api, 'post').mockImplementationOnce(() => {
      pending = []
      return Promise.resolve({ profile: fx.profile, program_outdated: true } as never)
    }).mockResolvedValueOnce({})
    renderFitness('/fitness/workouts')
    const line = await screen.findByTestId('level-line')
    expect(line).toHaveTextContent('12 weeks in. Move to Intermediate?')
    await userEvent.click(within(line).getByRole('button', { name: 'Review' }))
    const dialog = await screen.findByRole('dialog', { name: 'Move to Intermediate?' })
    expect(dialog).toHaveTextContent('You have trained 12 weeks and finished 24 sessions as a Beginner.')
    expect(dialog).toHaveTextContent('A new program uses exercises up to intermediate.')
    expect(dialog).toHaveTextContent('Weekly volume aims at 10 to 20 sets a week per muscle.')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Move to Intermediate' }))
    expect(post).toHaveBeenCalledWith('/api/fitness/suggestions/7/apply', {})
    const next = await screen.findByRole('dialog', { name: 'You are Intermediate now' })
    await waitFor(() => expect(screen.queryByTestId('level-line')).toBeNull())
    expect(next).toBeInTheDocument()
    await userEvent.click(within(next).getByRole('button', { name: /^New program from/ }))
    await waitFor(() => expect(post).toHaveBeenLastCalledWith('/api/fitness/program/generate', { starts_on: '2026-11-30' }))
  })

  it('"Not now" snoozes it (optimistic)', async () => {
    fitnessApi({ '/api/fitness/suggestions': { items: [fx.levelSuggestion] } })
    const post = vi.spyOn(api, 'post').mockReturnValue(new Promise(() => {}) as never)
    renderFitness('/fitness/workouts')
    await userEvent.click(within(await screen.findByTestId('level-line')).getByRole('button', { name: 'Review' }))
    await userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Not now' }))
    expect(post).toHaveBeenCalledWith('/api/fitness/suggestions/7/dismiss', {})
    await waitFor(() => expect(screen.queryByTestId('level-line')).toBeNull())
  })

  it('a lighter week goes first: one attention line at most', async () => {
    fitnessApi({ '/api/fitness/suggestions': { items: [fx.levelSuggestion, ...fx.suggestions.items] } })
    renderFitness('/fitness/workouts')
    expect(await screen.findByTestId('deload-line')).toBeInTheDocument()
    expect(screen.queryByTestId('level-line')).toBeNull()
  })

  it('names tomorrow\'s session when tomorrow is a training day', async () => {
    fitnessApi({ '/api/fitness/workouts/preview': fx.tomorrowPlanned as unknown as Record<string, unknown> })
    renderFitness('/fitness/workouts')
    const card = await screen.findByTestId('session-card')
    // design v2: no dot joins.
    expect(await within(card).findByTestId('tomorrow-line')).toHaveTextContent('Tomorrow: Lower A, 6 exercises')
  })

  it('no "Tomorrow" line before a rest day', async () => {
    fitnessApi()
    renderFitness('/fitness/workouts')
    const card = await screen.findByTestId('session-card')
    await within(card).findByRole('button', { name: 'Start workout' })
    expect(within(card).queryByTestId('tomorrow-line')).toBeNull()
  })
})
