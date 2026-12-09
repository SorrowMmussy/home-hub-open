// The logger: sets through the offline queue, the rest timer, weight carry, wake lock.
import { api } from '@homehub/sdk'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mergeSets } from './logger'
import { queue } from './queue'
import { TODAY, fitnessApi, fx, renderFitness, setWidth } from './testing'
import { getRest, resetRestCache, skipRest } from './timer'
import type { Workout } from './types'

const w = fx.workout as Workout
const we = w.exercises[0]!

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(TODAY)
  queue.reset()
  resetRestCache()
})
afterEach(() => {
  skipRest()
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  queue.reset()
})

describe('logger', () => {
  it('64 px set rows with 48 px value and done buttons, prefilled from last time', async () => {
    setWidth(390)
    fitnessApi()
    renderFitness(`/fitness/workouts/session/${w.id}`)
    const card = await screen.findByTestId('exercise-card-1')
    const done = within(card).getByTestId('set-1-done')
    expect(done.className).toContain('h-12 w-12')
    expect(done).toHaveAttribute('aria-pressed', 'false')
    expect(within(card).getByTestId('set-1-weight_kg')).toHaveTextContent(String(we.sets[0]?.weight_kg))
    expect(within(card).getByTestId('set-row-1').className).toContain('min-h-16')
  })

  it('✓ marks the set at once, queues a PUT with a client id and starts the rest timer', async () => {
    fitnessApi()
    const put = vi.spyOn(api, 'put').mockResolvedValue({ set: {}, prs: [], exercise_done: false })
    renderFitness(`/fitness/workouts/session/${w.id}`)
    const card = await screen.findByTestId('exercise-card-1')
    fireEvent.click(within(card).getByTestId('set-1-done'))
    expect(within(card).getByTestId('set-1-done')).toHaveAttribute('aria-pressed', 'true')
    expect(getRest()?.total).toBe(we.rest_s)
    expect(await screen.findByTestId('rest-bar')).toHaveTextContent('Rest')
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith(
        `/api/fitness/workouts/${w.id}/sets/${we.sets[0]?.client_id}`,
        expect.objectContaining({ workout_exercise_id: we.id, set_index: 0, done: true }),
      ),
    )
  })

  it('an edited weight carries to the later, untouched sets; reps do not', async () => {
    fitnessApi()
    renderFitness(`/fitness/workouts/session/${w.id}`)
    const card = await screen.findByTestId('exercise-card-1')
    fireEvent.click(within(card).getByTestId('set-1-weight_kg'))
    fireEvent.click(within(card).getByRole('button', { name: /^Minus/ }))
    fireEvent.click(within(card).getByRole('button', { name: 'OK' }))
    const lower = String((we.sets[0]?.weight_kg ?? 0) - we.step_kg)
    expect(within(card).getByTestId('set-1-weight_kg')).toHaveTextContent(lower)
    expect(within(card).getByTestId('set-2-weight_kg')).toHaveTextContent(lower)
    expect(within(card).getByTestId('set-3-weight_kg')).toHaveTextContent(lower)
  })

  it('pending sets from the queue are merged over the server (F3)', () => {
    const rows = mergeSets(we, [
      { key: `set:${w.id}:${w.id}:${we.id}:1`, kind: 'set', scope: String(w.id), path: '', body: { workout_exercise_id: we.id, set_index: 1, weight_kg: 72.5, reps: 7, seconds: null, done: true, client_ts: 9 } },
    ], new Map(), [])
    // Server-made client ids contain ':' ("workout:exercise:index").
    const server = { ...we, sets: we.sets.map((s) => ({ ...s, client_id: `${w.id}:${we.id}:${s.set_index}` })) }
    const again = mergeSets(server, [
      { key: `set:${w.id}:${w.id}:${we.id}:1`, kind: 'set', scope: String(w.id), path: '', body: { workout_exercise_id: we.id, set_index: 1, weight_kg: 72.5, reps: 7, seconds: null, done: true, client_ts: 9 } },
    ], new Map(), [])
    expect(again).toHaveLength(server.sets.length)
    expect(again[1]).toMatchObject({ weight_kg: 72.5, reps: 7, done: true })
    expect(rows).toHaveLength(we.sets.length + 1)
    expect(rows[0]?.done).toBe(false)
  })

  it('an exercise row says its state in words: "Done", "1 of 3 sets" or "Not started"', async () => {
    fitnessApi()
    renderFitness(`/fitness/workouts/session/${w.id}`)
    await screen.findByTestId('exercise-card-1')
    const rows = w.exercises.map((_, i) => screen.getByTestId(`exercise-row-${i + 1}`))
    for (const row of rows) expect(row.textContent).toMatch(/Done|\d+ of \d+ sets?|Not started/)
    expect(rows.map((r) => r.textContent).join(' ')).not.toMatch(/\d\/\d|✓/)
    // Each row opens in place; the open one's card is inside it.
    expect(rows[0]).toHaveAttribute('aria-expanded', 'true')
  })

  it('the rest row: "Skip rest" ends the rest at once', async () => {
    fitnessApi()
    vi.spyOn(api, 'put').mockResolvedValue({ set: {}, prs: [], exercise_done: false })
    renderFitness(`/fitness/workouts/session/${w.id}`)
    const card = await screen.findByTestId('exercise-card-1')
    fireEvent.click(within(card).getByTestId('set-1-done'))
    const rest = await screen.findByTestId('rest-bar')
    expect(within(screen.getByTestId('session-bar')).getByTestId('rest-bar')).toBe(rest)
    expect(within(rest).getByRole('timer')).toHaveTextContent(/^\d+:\d\d$/)
    fireEvent.click(within(rest).getByRole('button', { name: 'Skip rest' }))
    await waitFor(() => expect(screen.queryByTestId('rest-bar')).toBeNull())
  })

  it('on a phone a tapped value opens "Set 1" as a sheet with the steps and OK', async () => {
    setWidth(390)
    fitnessApi()
    renderFitness(`/fitness/workouts/session/${w.id}`)
    const card = await screen.findByTestId('exercise-card-1')
    fireEvent.click(within(card).getByTestId('set-1-weight_kg'))
    const sheet = await screen.findByRole('dialog', { name: 'Set 1' })
    fireEvent.click(within(sheet).getByRole('button', { name: /^Plus/ }))
    fireEvent.click(within(sheet).getByRole('button', { name: 'OK' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(within(card).getByTestId('set-1-weight_kg')).toHaveTextContent(String((we.sets[0]?.weight_kg ?? 0) + we.step_kg))
  })

  // design v2: the exercise and its logged sets cannot be put back as they were, so
  // Remove from today asks in a dialog instead of a second menu question.
  it('"Remove … from today?": Cancel keeps it; Remove deletes the exercise with its sets', async () => {
    fitnessApi()
    const del = vi.spyOn(api, 'delete').mockResolvedValue({ ...w, exercises: w.exercises.slice(1) })
    renderFitness(`/fitness/workouts/session/${w.id}`)
    const card = await screen.findByTestId('exercise-card-1')
    await userEvent.click(within(card).getByRole('button', { name: `${we.name_en}: more` }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Remove from today' }))
    let dialog = await screen.findByRole('dialog', { name: `Remove ${we.name_en} from today?` })
    expect(dialog).toHaveTextContent('The sets you logged for it are removed too. The rest of the session stays.')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(del).not.toHaveBeenCalled()
    await userEvent.click(within(card).getByRole('button', { name: `${we.name_en}: more` }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Remove from today' }))
    dialog = await screen.findByRole('dialog', { name: `Remove ${we.name_en} from today?` })
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(del).toHaveBeenCalledWith(`/api/fitness/workouts/${w.id}/exercises/${we.id}`))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('holds a Screen Wake Lock while the session is open and releases it on leaving', async () => {
    const release = vi.fn().mockResolvedValue(undefined)
    const request = vi.fn().mockResolvedValue({ release })
    Object.defineProperty(navigator, 'wakeLock', { value: { request }, configurable: true })
    fitnessApi()
    const view = renderFitness(`/fitness/workouts/session/${w.id}`)
    await screen.findByTestId('exercise-card-1')
    await waitFor(() => expect(request).toHaveBeenCalledWith('screen'))
    view.unmount()
    await waitFor(() => expect(release).toHaveBeenCalled())
  })
})
