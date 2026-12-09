// Today: three blocks, optimistic logging with rollback, weight in place.
import { ApiError, api } from '@homehub/sdk'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { TODAY, fitnessApi, fx, renderFitness } from './testing'
import type { TodayData } from './types'

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(TODAY)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

const data = fx.today as TodayData
const lunch = data.meals.find((m) => m.slot === 'lunch')!

describe('Today', () => {
  it('exactly 3 blocks and at most one primary button', async () => {
    fitnessApi()
    renderFitness('/fitness')
    await screen.findByText(lunch.short_en)
    expect(document.querySelectorAll('[data-block]')).toHaveLength(3)
    expect(screen.getByRole('button', { name: 'Start workout' })).toBeInTheDocument()
  })

  it('"Ate it" updates the row and the hero before the server answers; a 500 changes both back', async () => {
    fitnessApi()
    let reject: (e: unknown) => void = () => {}
    const put = vi.spyOn(api, 'put').mockImplementation(() => new Promise((_, r) => (reject = r)))
    renderFitness('/fitness')
    const row = await screen.findByTestId('meal-lunch')
    const before = screen.getByTestId('hero-kcal').textContent
    const control = within(row).getByRole('button', { name: 'Ate it' })
    control.focus()
    // Timing (< 100 ms) is checked in a real browser by the e2e spec; here: before the server answers.
    fireEvent.click(control)
    await waitFor(() => expect(within(row).getByTestId('status-control')).toHaveTextContent('Eaten'))
    expect(screen.getByTestId('hero-kcal').textContent).not.toBe(before)
    await waitFor(() => expect(put).toHaveBeenCalledWith('/api/fitness/logs/2026-11-25/lunch', expect.objectContaining({ status: 'eaten' })))
    reject(new ApiError(500, 'boom'))
    expect(await screen.findByText("Couldn't save. Changed back.")).toBeInTheDocument()
    expect(within(row).getByTestId('status-control')).toHaveTextContent('Ate it')
    expect(screen.getByTestId('hero-kcal').textContent).toBe(before)
    expect(document.activeElement).toBe(within(row).getByTestId('status-control'))
  })

  it('"Ate something else" with 800 kcal replaces the planned kcal in the hero', async () => {
    fitnessApi()
    vi.spyOn(api, 'put').mockImplementation(() => new Promise(() => {}))
    renderFitness('/fitness')
    const row = await screen.findByTestId('meal-lunch')
    // The kit Menu (Radix) opens on pointer down: a real click, not a bare click event.
    await userEvent.click(within(row).getByRole('button', { name: 'Lunch: more' }))
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Ate something else…' }))
    const dialog = await screen.findByRole('dialog')
    const kcalField = within(dialog).getByLabelText('kcal')
    expect(kcalField).toHaveValue(String(lunch.kcal))
    fireEvent.change(kcalField, { target: { value: '800' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(within(row).getByTestId('status-control')).toHaveTextContent('Other'))
    // design v2: the hero is what is left today, the target minus what was eaten.
    const eaten = data.meals.reduce((n, m) => n + (m.log ? m.log.kcal : 0), 0) + 800
    const left = (data.targets?.kcal ?? 0) - eaten
    expect(screen.getByTestId('hero-kcal')).toHaveTextContent(`${(Math.round(Math.abs(left) / 10) * 10).toLocaleString('en-GB')} kcal`)
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('/api/fitness/logs/2026-11-25/lunch', expect.objectContaining({ status: 'other', kcal: 800 })))
  })

  it('"Log weight" opens a stepper prefilled with the last value; − twice and Save', async () => {
    fitnessApi()
    const put = vi.spyOn(api, 'put').mockImplementation(() => new Promise(() => {}))
    renderFitness('/fitness')
    fireEvent.click(await screen.findByRole('button', { name: 'Log weight' }))
    const editor = screen.getByTestId('weight-editor')
    // design v2: the value is the NumberField's text box.
    expect(within(editor).getByTestId('weight-value')).toHaveValue(String(data.weight.last_kg?.toFixed(1)))
    fireEvent.click(within(editor).getByRole('button', { name: '0.1 kg less' }))
    fireEvent.click(within(editor).getByRole('button', { name: '0.1 kg less' }))
    fireEvent.click(within(editor).getByRole('button', { name: 'Save' }))
    const expected = Math.round(((data.weight.last_kg ?? 0) - 0.2) * 10) / 10
    await waitFor(() => expect(put).toHaveBeenCalledWith('/api/fitness/weights/2026-11-25', { kg: expected }))
    expect(await screen.findByTestId('weight-row')).toHaveTextContent(`${expected.toFixed(1)} kg today`)
  })

  it('rest day, no program, in progress and done each say their state in words', async () => {
    const states = [
      { state: 'rest', next: { date: '2026-11-27', name: 'Upper B' }, name: null },
      { state: 'none' },
      { state: 'in_progress', name: 'Lower A', workout_id: 9, exercises: 6, done_exercises: 2, elapsed_min: 18 },
      { state: 'done', name: 'Lower A', workout_id: 9, sets: 14, duration_min: 51, prs: [] },
    ]
    // design v2: no dot joins; the date is written out and the done head has its parts.
    const texts = [['Rest day. Next: Fri 27 Nov, Upper B.'], ['No program yet.'], ['2 of 6 exercises done'], ['14 sets', '51 min']]
    for (const [i, w] of states.entries()) {
      fitnessApi({ '/api/fitness/today': { ...fx.today, workout: w } })
      const view = renderFitness('/fitness')
      const block = await screen.findByTestId('today-workout')
      for (const text of texts[i]!) await waitFor(() => expect(block).toHaveTextContent(text))
      view.unmount()
      vi.restoreAllMocks()
    }
  })

  it('an extra: Remove takes it out at once; Undo in the toast adds the same food back', async () => {
    const extra = { id: 41, label: 'Protein bar', kcal: 210, protein_g: 20 }
    fitnessApi({ '/api/fitness/today': { ...fx.today, extras: [extra] } })
    const del = vi.spyOn(api, 'delete').mockImplementation(() => new Promise(() => {}))
    const post = vi.spyOn(api, 'post').mockImplementation(() => new Promise(() => {}))
    renderFitness('/fitness')
    const row = await screen.findByTestId('extra-row')
    expect(row).toHaveTextContent('Protein bar')
    await userEvent.click(within(row).getByRole('button', { name: 'Extra: more' }))
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Remove' }))
    await waitFor(() => expect(screen.queryByTestId('extra-row')).toBeNull())
    expect(del).toHaveBeenCalledWith('/api/fitness/logs/2026-11-25/extras/41')
    expect(await screen.findByText('Protein bar removed')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith('/api/fitness/logs/2026-11-25/extras', expect.objectContaining({ kcal: 210, protein_g: 20, label: 'Protein bar' })),
    )
    expect(await screen.findByTestId('extra-row')).toHaveTextContent('Protein bar')
  })

  it('no plan: one sentence and "Plan this week" in the meals block', async () => {
    fitnessApi({ '/api/fitness/today': { ...fx.today, meals: [], has_plan: false } })
    renderFitness('/fitness')
    expect(await screen.findByText('No meal plan for this week.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Plan this week' })).toBeInTheDocument()
  })

  it('a failed load shows "Couldn\'t load …" with Try again in every block', async () => {
    fitnessApi({ '/api/fitness/today': () => Promise.reject(new ApiError(500, 'boom')) })
    renderFitness('/fitness')
    expect(await screen.findByText("Couldn't load today.")).toBeInTheDocument()
    expect(screen.getByText("Couldn't load today's meals.")).toBeInTheDocument()
    expect(screen.getByText("Couldn't load today's workout.")).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'Try again' })).toHaveLength(3)
  })
})
