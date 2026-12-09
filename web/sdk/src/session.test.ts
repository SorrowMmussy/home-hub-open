import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { getHubSession, setHubSession, subscribeHubSession, useHubSession } from './session'
import { session } from './testing'

afterEach(() => setHubSession(null))

describe('hub session store', () => {
  it('starts empty and is readable outside React', () => {
    expect(getHubSession()).toBeNull()
    const s = session()
    setHubSession(s)
    expect(getHubSession()).toBe(s)
  })

  it('notifies subscribers on change only, and stops after unsubscribe', () => {
    const listener = vi.fn()
    const off = subscribeHubSession(listener)
    const s = session()
    setHubSession(s)
    setHubSession(s)
    expect(listener).toHaveBeenCalledTimes(1)
    off()
    setHubSession(null)
    expect(listener).toHaveBeenCalledTimes(1)
  })

  it('useHubSession re-renders with the new session', () => {
    const { result } = renderHook(() => useHubSession())
    expect(result.current).toBeNull()
    act(() => setHubSession(session({ displayName: 'Ana' })))
    expect(result.current?.displayName).toBe('Ana')
    act(() => setHubSession(null))
    expect(result.current).toBeNull()
  })
})
