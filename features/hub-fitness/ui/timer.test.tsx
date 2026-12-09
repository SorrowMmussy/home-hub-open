// The rest timer runs from a stored end time.
import { userStorage } from '@homehub/sdk'
import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DONE_SHOW_MS, REST_KEY, adjustRest, getRest, phase, remaining, resetRestCache, skipRest, startRest, useRest } from './timer'

const T0 = new Date('2026-11-25T16:00:00Z').getTime()

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval', 'setTimeout', 'clearTimeout'] })
  vi.setSystemTime(T0)
  resetRestCache()
})
afterEach(() => {
  skipRest()
  vi.useRealTimers()
})

describe('rest timer', () => {
  it('counts from timestamps, so a reload keeps the remaining time', () => {
    startRest(7, 180)
    vi.setSystemTime(T0 + 42_000)
    resetRestCache() // a reload: the timer is read back from storage
    const rest = getRest()
    expect(rest?.workoutId).toBe(7)
    expect(remaining(rest!)).toBeCloseTo(138, 5)
    expect(JSON.parse(userStorage('fitness').get(REST_KEY) ?? '{}').endsAt).toBe(T0 + 180_000)
  })

  it('−15 s and +15 s move the end time; Skip hides it', () => {
    startRest(7, 120)
    adjustRest(-15)
    expect(remaining(getRest()!)).toBe(105)
    adjustRest(15)
    adjustRest(15)
    expect(remaining(getRest()!)).toBe(135)
    skipRest()
    expect(getRest()).toBeNull()
  })

  it('shows "Rest done" for 5 s at 0, then hides', () => {
    const rest = startRest(7, 60)
    expect(phase(rest, T0 + 59_000)).toBe('running')
    expect(phase(rest, T0 + 60_000)).toBe('done')
    expect(phase(rest, T0 + 60_000 + DONE_SHOW_MS - 1)).toBe('done')
    expect(phase(rest, T0 + 60_000 + DONE_SHOW_MS)).toBe('hidden')
  })

  it('signals the end once (the vibration), then clears itself', () => {
    const onEnd = vi.fn()
    function Probe() {
      const r = useRest(7, onEnd)
      return <p data-testid="probe">{`${r.phase} ${Math.ceil(r.seconds)}`}</p>
    }
    render(<Probe />)
    act(() => {
      startRest(7, 3)
    })
    expect(screen.getByTestId('probe').textContent).toBe('running 3')
    act(() => {
      vi.advanceTimersByTime(3250)
    })
    expect(screen.getByTestId('probe').textContent).toMatch(/^done/)
    expect(onEnd).toHaveBeenCalledTimes(1)
    act(() => {
      vi.advanceTimersByTime(DONE_SHOW_MS + 500)
    })
    expect(onEnd).toHaveBeenCalledTimes(1)
    expect(getRest()).toBeNull()
  })

  it('belongs to one workout', () => {
    function Probe() {
      return <p data-testid="probe">{useRest(8).phase}</p>
    }
    render(<Probe />)
    act(() => {
      startRest(7, 60)
    })
    expect(screen.getByTestId('probe').textContent).toBe('hidden')
  })
})
