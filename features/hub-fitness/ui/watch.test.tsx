// The session view's watch block and upload, and "How hard was it?" in the finish
// dialog and on a finished session. Zones as numbers and words, the effort row can
// be skipped with no extra tap, two rows of five at phone width.
import { ApiError, api } from '@homehub/sdk'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effortLabel } from './effort'
import { queue } from './queue'
import { TODAY, fitnessApi, fx, renderFitness } from './testing'
import { resetRestCache, skipRest } from './timer'
import type { DeviceActivity, Workout } from './types'
import { ZONE_COLORS, ZONE_WORDS, watchFacts, watchTime } from './watch'

const finished = fx.workoutWithWatch as Workout
const device = finished.device as DeviceActivity
const bare: Workout = { ...finished, device: null }
const PATH = `/fitness/workouts/session/${finished.id}`

function session(w: Workout) {
  return fitnessApi({ '/api/fitness/workouts/*': w as unknown as Record<string, unknown> })
}

function deferred<T>() {
  let resolve!: (v: T) => void
  let reject!: (e: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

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

describe('words', () => {
  // design v2: the block is kit Facts (a label and a value each), not dot-joined lines.
  it('writes the block\'s facts in the bot\'s order', () => {
    expect(watchTime(825)).toBe('13:45')
    expect(watchTime(3900)).toBe('1:05:00')
    expect(watchFacts(device)).toEqual([
      { label: 'Time', value: '13:45' },
      { label: 'Heart rate', value: '118 on average, 156 at most' },
      { label: 'Sets on the watch', value: '4' },
      { label: 'Rest', value: '2:00 on average (planned 2:06)' },
      { label: 'Training effect', value: '2.4 aerobic, 1.1 anaerobic' },
      { label: 'Energy', value: 'About 310 kcal (rough)' },
    ])
    expect(watchFacts({ ...device, avg_hr: null, max_hr: null, kcal: null, aerobic_te: null, anaerobic_te: null, sets_n: null })).toEqual([
      { label: 'Time', value: '13:45' },
      { label: 'Heart rate', value: 'Not in the file' },
    ])
    expect(effortLabel(7)).toBe('7 of 10, very hard')
  })

  // design v2: the zones are ordered steps, the kit's sequential chart tokens (no colour mixing).
  it('uses the kit\'s sequential chart tokens for the five zones', () => {
    expect(ZONE_COLORS).toEqual(['viz-seq-1', 'viz-seq-2', 'viz-seq-3', 'viz-seq-4', 'viz-seq-5'])
    expect(ZONE_WORDS).toHaveLength(5)
  })
})

describe('the watch block', () => {
  it('device, time, heart rate, five zones with numbers and words, sets and rest, rough kcal', async () => {
    session(finished)
    renderFitness(PATH)
    const block = await screen.findByTestId('watch-block')
    expect(block).toHaveTextContent('Garmin Forerunner 265')
    // design v2: Facts values, not a dot-joined line.
    expect(block).toHaveTextContent('Time13:45')
    expect(block).toHaveTextContent('Heart rate118 on average, 156 at most')
    const zones = within(block).getByTestId('zones')
    // design v2: the kit StackedBar names its bar "<value> <label>" for each part.
    expect(within(zones).getByRole('img')).toHaveAccessibleName('Time in heart-rate zones: 4:00 Zone 1 warm-up, 5:00 Zone 2 easy, 3:00 Zone 3 aerobic, 1:00 Zone 4 threshold, 0:00 Zone 5 maximum')
    for (const [i, word] of ZONE_WORDS.entries()) {
      const z = within(zones).getByTestId(`zone-${i + 1}`)
      expect(z).toHaveTextContent(`Zone ${i + 1}`)
      expect(z).toHaveTextContent(word)
      expect(z).toHaveTextContent(watchTime(device.zones![i]!))
    }
    // A zone at 0 draws no part of the bar; the others share it by their seconds.
    // design v2: the kit's five [data-segment] parts, the one at 0 with no width.
    const parts = [...zones.querySelectorAll<HTMLElement>('[data-segment]')]
    expect(parts).toHaveLength(5)
    expect(parts.filter((p) => p.style.width !== '0px')).toHaveLength(4)
    expect(block).toHaveTextContent('Sets on the watch4')
    expect(block).toHaveTextContent('Rest2:00 on average (planned 2:06)')
    expect(block).toHaveTextContent('About 310 kcal (rough)')
    expect(block.querySelector('.text-out')).toBeNull()
  })

  it('"Not this session" takes it off at once and puts it back when the request fails', async () => {
    session(finished)
    const post = deferred<unknown>()
    const spy = vi.spyOn(api, 'post').mockReturnValue(post.promise as never)
    renderFitness(PATH)
    const block = await screen.findByTestId('watch-block')
    await userEvent.click(within(block).getByRole('button', { name: 'Not this session' }))
    expect(spy).toHaveBeenCalledWith(`/api/fitness/devices/activities/${device.id}/match`, { workout_id: null })
    expect(screen.queryByTestId('watch-block')).toBeNull()
    expect(screen.getByTestId('watch-upload')).toBeInTheDocument()
    post.reject(new ApiError(500, 'x'))
    expect(await screen.findByTestId('watch-block')).toHaveTextContent("Couldn't save. Changed back.")
  })

  // design v2: the second question is a dialog (the file is not kept, so it cannot come back).
  it('Delete asks in a dialog: Cancel sends nothing, "Delete watch data" deletes', async () => {
    session(finished)
    const spy = vi.spyOn(api, 'delete').mockResolvedValue(undefined)
    renderFitness(PATH)
    const block = await screen.findByTestId('watch-block')
    await userEvent.click(within(block).getByRole('button', { name: 'Delete' }))
    let dialog = await screen.findByRole('dialog', { name: 'Delete this watch data?' })
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(spy).not.toHaveBeenCalled()
    await userEvent.click(within(block).getByRole('button', { name: 'Delete' }))
    dialog = await screen.findByRole('dialog', { name: 'Delete this watch data?' })
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete watch data' }))
    expect(spy).toHaveBeenCalledWith(`/api/fitness/devices/activities/${device.id}`)
  })
})

describe('the upload', () => {
  it('with watch data off: the yes first, then the file goes up as the raw bytes', async () => {
    let watchOn = false
    fitnessApi({
      '/api/fitness/workouts/*': bare as unknown as Record<string, unknown>,
      '/api/fitness/devices/watch': () => ({ ...fx.watchOn, on: watchOn }),
    })
    vi.spyOn(api, 'put').mockImplementation(() => {
      watchOn = true
      return Promise.resolve({ ...fx.watchOn, on: true } as never)
    })
    const fetchSpy = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ...device, workout_id: bare.id }), { status: 201 }))
    vi.stubGlobal('fetch', fetchSpy)
    renderFitness(PATH)
    const block = await screen.findByTestId('watch-upload')
    const add = within(block).getByRole('button', { name: /Add the watch file/ })
    await waitFor(() => expect(add).toBeEnabled())
    await userEvent.click(add)
    const dialog = await screen.findByRole('dialog', { name: 'Keep watch data?' })
    expect(dialog).toHaveTextContent('Not the file, not where you were.')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Yes, keep it' }))
    expect(await within(dialog).findByRole('button', { name: 'Choose the file' })).toBeInTheDocument()
    const input = within(block).getByTestId('watch-file') as HTMLInputElement
    const file = new File([new Uint8Array([14, 16, 0, 0])], 'activity.fit')
    fireEvent.change(input, { target: { files: [file] } })
    await waitFor(() => expect(fetchSpy).toHaveBeenCalled())
    const [url, init] = fetchSpy.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/fitness/devices/activities')
    expect(init.method).toBe('POST')
    expect((init.headers as Record<string, string>)['Content-Type']).toBe('application/octet-stream')
    expect(init.body).toBe(file)
  })

  it('a file of another time says so and offers "Put it on this session"', async () => {
    fitnessApi({ '/api/fitness/workouts/*': bare as unknown as Record<string, unknown> })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(fx.activityElsewhere), { status: 201 })))
    const post = vi.spyOn(api, 'post').mockResolvedValue(fx.activityElsewhere)
    renderFitness(PATH)
    const block = await screen.findByTestId('watch-upload')
    await waitFor(() => expect(within(block).getByRole('button', { name: /Add the watch file/ })).toBeEnabled())
    fireEvent.change(within(block).getByTestId('watch-file'), { target: { files: [new File([new Uint8Array(4)], 'a.fit')] } })
    const note = await within(block).findByTestId('watch-elsewhere')
    expect(note).toHaveTextContent('It is from Thu 26 Nov, 19:00.')
    await userEvent.click(within(note).getByRole('button', { name: 'Put it on this session' }))
    expect(post).toHaveBeenCalledWith(`/api/fitness/devices/activities/${fx.activityElsewhere.id}/match`, { workout_id: bare.id })
  })

  it('refusals are said in words (not a FIT file, too big)', async () => {
    fitnessApi({ '/api/fitness/workouts/*': bare as unknown as Record<string, unknown> })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: { code: 'not_a_fit_file', message: 'This is not a FIT file' } }), { status: 400 })))
    renderFitness(PATH)
    const block = await screen.findByTestId('watch-upload')
    await waitFor(() => expect(within(block).getByRole('button', { name: /Add the watch file/ })).toBeEnabled())
    fireEvent.change(within(block).getByTestId('watch-file'), { target: { files: [new File([new Uint8Array(4)], 'a.fit')] } })
    expect(await within(block).findByRole('alert')).toHaveTextContent('This is not a FIT file.')
    const big = new File([new Uint8Array(4)], 'b.fit')
    Object.defineProperty(big, 'size', { value: 9 * 1024 * 1024 })
    fireEvent.change(within(block).getByTestId('watch-file'), { target: { files: [big] } })
    expect(await within(block).findByRole('alert')).toHaveTextContent('The file is larger than 8 MB.')
  })

  it('an in-progress session has no upload yet', async () => {
    fitnessApi()
    renderFitness(`/fitness/workouts/session/${fx.workout.id}`)
    await screen.findByTestId('exercise-card-1')
    expect(screen.queryByTestId('watch-upload')).toBeNull()
    expect(screen.queryByTestId('effort-row')).toBeNull()
  })
})

describe('How hard was it?', () => {
  async function openFinish() {
    renderFitness(`/fitness/workouts/session/${fx.workout.id}`)
    await screen.findByTestId('exercise-card-1')
    await userEvent.click(screen.getByRole('button', { name: 'Finish' }))
    return screen.findByRole('dialog', { name: 'Finish the session?' })
  }

  it('ten buttons, none chosen; Finish without one sends no answer', async () => {
    fitnessApi()
    const post = vi.spyOn(api, 'post').mockResolvedValue({ workout: { ...fx.workout, status: 'finished' }, summary: { duration_min: 50, sets: 0, volume_kg: 0, prs: [], unfinished: [] } })
    const dialog = await openFinish()
    const radios = within(within(dialog).getByTestId('effort')).getAllByRole('radio')
    expect(radios.map((r) => r.textContent)).toEqual(['1', '2', '3', '4', '5', '6', '7', '8', '9', '10'])
    for (const r of radios) expect(r).toHaveAttribute('aria-checked', 'false')
    await userEvent.click(within(dialog).getByRole('button', { name: /^Finish/ }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(`/api/fitness/workouts/${fx.workout.id}/finish`, {}))
  })

  it('a chosen number goes with Finish; tapping it again takes it back', async () => {
    fitnessApi()
    const post = vi.spyOn(api, 'post').mockResolvedValue({ workout: { ...fx.workout, status: 'finished' }, summary: { duration_min: 50, sets: 0, volume_kg: 0, prs: [], unfinished: [] } })
    const dialog = await openFinish()
    const seven = within(dialog).getByRole('radio', { name: '7 of 10, very hard' })
    await userEvent.click(seven)
    expect(seven).toHaveAttribute('aria-checked', 'true')
    await userEvent.click(within(dialog).getByRole('radio', { name: '8 of 10' }))
    expect(seven).toHaveAttribute('aria-checked', 'false')
    await userEvent.click(within(dialog).getByRole('button', { name: /^Finish/ }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(`/api/fitness/workouts/${fx.workout.id}/finish`, { rpe: 8 }))
  })

  // design v2: the kit Scale draws the rows and sizes; the e2e touch test measures two rows of five
  // and 44 px boxes at 390. Here: one group of ten radios.
  it('one radio group of ten boxes, named 1 to 10', async () => {
    fitnessApi()
    const dialog = await openFinish()
    const group = within(within(dialog).getByTestId('effort')).getByRole('radiogroup')
    const radios = within(group).getAllByRole('radio')
    expect(radios).toHaveLength(10)
    expect(radios.map((r) => r.getAttribute('data-testid'))).toEqual(Array.from({ length: 10 }, (_, i) => `effort-${i + 1}`))
  })

  it('a finished session can be answered later, optimistic with rollback', async () => {
    session(bare)
    const patch = deferred<unknown>()
    const spy = vi.spyOn(api, 'patch').mockReturnValue(patch.promise as never)
    renderFitness(PATH)
    const row = await screen.findByTestId('effort-row')
    const six = within(row).getByRole('radio', { name: '6 of 10' })
    await userEvent.click(six)
    expect(spy).toHaveBeenCalledWith(`/api/fitness/workouts/${bare.id}`, { rpe: 6 })
    expect(six).toHaveAttribute('aria-checked', 'true')
    patch.reject(new ApiError(500, 'x'))
    await waitFor(() => expect(six).toHaveAttribute('aria-checked', 'false'))
    expect(within(row).getByRole('alert')).toHaveTextContent("Couldn't save. Changed back.")
  })
})
