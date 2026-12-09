// Workouts: the session card in every state, the week, the program and the deload line.
import { screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { lastWeight, sets } from './workouts'
import { TODAY, fitnessApi, fx, renderFitness } from './testing'

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(TODAY)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('Workouts', () => {
  it('formats sets and reads the last weight', () => {
    expect(sets({ sets: 3, rep_lo: 6, rep_hi: 8 })).toBe('3 × 6–8')
    expect(sets({ sets: 2, rep_lo: 30, rep_hi: 60, measure: 'seconds' })).toBe('2 × 30–60 s')
    expect(lastWeight('80 × 8, 8, 8')).toBe(80)
    expect(lastWeight(null)).toBeNull()
  })

  it('shows today\'s session with Start, the week and the deload line', async () => {
    fitnessApi()
    renderFitness('/fitness/workouts')
    const card = await screen.findByTestId('session-card')
    expect(await within(card).findByRole('button', { name: 'Start workout' })).toBeInTheDocument()
    expect(within(card).getByText('Barbell back squat')).toBeInTheDocument()
    expect(await screen.findByTestId('deload-line')).toHaveTextContent('stalled for 3 sessions. Take a lighter week?')
  })

  it('a finished day (the plan carries only the name) shows "done" and the next session, without crashing', async () => {
    fitnessApi({
      '/api/fitness/workouts/plan': (q) =>
        q?.date ? fx.workoutPlan : { state: 'done', workout_id: 19, day: { name: 'Lower A' }, next: { date: '2026-11-27', name: 'Upper B' } },
    })
    renderFitness('/fitness/workouts')
    const card = await screen.findByTestId('session-card')
    expect(await within(card).findByText("Today's session is done")).toBeInTheDocument()
    // design v2: no dot joins; the date is written out.
    expect(within(card).getByRole('heading')).toHaveTextContent('Next: Fri 27 Nov, Upper B')
    expect(within(card).getByRole('link', { name: "See today's session" })).toHaveAttribute('href', '/fitness/workouts/session/19')
  })

  it('a session in progress lists its exercises and offers Continue', async () => {
    fitnessApi({ '/api/fitness/workouts/plan': { state: 'in_progress', workout_id: fx.workout.id, day: { name: 'Upper A' }, next: null } })
    renderFitness('/fitness/workouts')
    const card = await screen.findByTestId('session-card')
    expect(await within(card).findByRole('button', { name: 'Continue' })).toBeInTheDocument()
    expect(await within(card).findByText(fx.workout.exercises[0]!.name_en)).toBeInTheDocument()
  })

  it('an exercise done only above 12 reps explains the empty e1RM chart instead of "No sessions yet"', async () => {
    const history = { sessions: [{ date: '2026-11-23', workout_id: 17, is_deload: false, sets: [{ weight_kg: 30, reps: 15, seconds: null }], text: '30 × 15' }], e1rm: [], records: { best_e1rm: null, heaviest: null, most_reps: null }, trend: 'up' }
    const detail = {
      exercise: { id: 'barbell-curl', name_en: 'Barbell curl', name_lt: 'Bicepso lenkimas su štanga', pattern: 'biceps', equipment: ['barbell'], level: 'beginner', measure: 'reps', load: 'external', unilateral: false, step_kg: 2.5, primary_muscles: ['biceps'], secondary_muscles: ['forearms'], cues: [], alternatives: [], next: null, prev: null, retired: false },
      prefs: { step_kg: null, rep_lo: null, rep_hi: null, rest_s: null },
    }
    fitnessApi({ '/api/fitness/exercises/*': (_q, path) => (path.endsWith('/history') ? history : detail) })
    renderFitness('/fitness/workouts/exercises/barbell-curl')
    const block = await screen.findByTestId('e1rm-block')
    expect(await within(block).findByText(/12 reps or fewer/)).toBeInTheDocument()
    expect(within(block).queryByText(/No sessions yet/)).toBeNull()
  })
})
