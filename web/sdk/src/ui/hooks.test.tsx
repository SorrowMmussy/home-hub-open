import { act, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useIsDesktop, useIsPhone, useIsTouch, useIsXl } from './hooks'

function Probe() {
  const phone = useIsPhone()
  const desktop = useIsDesktop()
  const xl = useIsXl()
  const touch = useIsTouch()
  return <p data-testid="probe">{JSON.stringify({ phone, desktop, xl, touch })}</p>
}

const read = () => JSON.parse(screen.getByTestId('probe').textContent ?? '{}') as Record<string, boolean>

/** A fake `matchMedia` for a window `width` wide, with a coarse pointer or not. `resize` fires `change`. */
function fakeMedia(width: number, coarse = false) {
  const state = { width, coarse }
  const lists = new Map<string, { listeners: Set<() => void>; list: MediaQueryList }>()
  const matches = (query: string): boolean => {
    switch (query) {
      case '(width < 48rem)':
        return state.width < 768
      case '(width >= 64rem)':
        return state.width >= 1024
      case '(width >= 80rem)':
        return state.width >= 1280
      case '(pointer: coarse), (width < 48rem)':
        return state.coarse || state.width < 768
      default:
        throw new Error(`unexpected query ${query}`)
    }
  }
  const matchMedia = vi.fn((query: string): MediaQueryList => {
    const known = lists.get(query)
    if (known) return known.list
    const listeners = new Set<() => void>()
    const list = {
      media: query,
      get matches() {
        return matches(query)
      },
      addEventListener: (_: string, fn: () => void) => listeners.add(fn),
      removeEventListener: (_: string, fn: () => void) => listeners.delete(fn),
    } as unknown as MediaQueryList
    lists.set(query, { listeners, list })
    return list
  })
  vi.stubGlobal('matchMedia', matchMedia)
  return {
    resize(next: number) {
      state.width = next
      for (const { listeners } of lists.values()) for (const fn of listeners) fn()
    },
    listenerCount: () => [...lists.values()].reduce((n, l) => n + l.listeners.size, 0),
  }
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('breakpoint hooks', () => {
  it('answer as a wide desktop window with a mouse without matchMedia', () => {
    expect(typeof window.matchMedia).not.toBe('function')
    render(<Probe />)
    expect(read()).toEqual({ phone: false, desktop: true, xl: true, touch: false })
  })

  it('follow the window across a change event', () => {
    const media = fakeMedia(1100)
    const { unmount } = render(<Probe />)
    expect(read()).toEqual({ phone: false, desktop: true, xl: false, touch: false })
    act(() => media.resize(1280))
    expect(read()).toEqual({ phone: false, desktop: true, xl: true, touch: false })
    act(() => media.resize(800))
    expect(read()).toEqual({ phone: false, desktop: false, xl: false, touch: false })
    act(() => media.resize(767))
    expect(read()).toEqual({ phone: true, desktop: false, xl: false, touch: true })
    unmount()
    expect(media.listenerCount()).toBe(0)
  })

  it('reads a coarse pointer on a wide window as touch', () => {
    fakeMedia(1366, true)
    render(<Probe />)
    expect(read()).toEqual({ phone: false, desktop: true, xl: true, touch: true })
  })
})
