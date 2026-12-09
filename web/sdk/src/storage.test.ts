import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setHubSession } from './session'
import { setActiveSpace } from './spaces'
import { userStorage } from './storage'
import { session } from './testing'

beforeEach(() => localStorage.clear())
afterEach(() => {
  setHubSession(null)
  vi.restoreAllMocks()
})

describe('userStorage', () => {
  it('prefixes every key with the person and the module', () => {
    setHubSession(session())
    const store = userStorage('budget')
    store.set('view', 'month')
    expect(localStorage.getItem('hub:u1:budget:view')).toBe('month')
    expect(store.get('view')).toBe('month')
    expect(store.key('view')).toBe('hub:u1:budget:view')
    store.remove('view')
    expect(localStorage.getItem('hub:u1:budget:view')).toBeNull()
  })

  it('with perSpace, uses the active space at the time of each call', () => {
    setHubSession(session())
    const store = userStorage('budget', { perSpace: true })
    store.set('filter', 'private one')
    expect(store.key('filter')).toBe('hub:u1:budget:sp:filter')
    setActiveSpace('budget', 20)
    expect(store.key('filter')).toBe('hub:u1:budget:s20:filter')
    expect(store.get('filter')).toBeNull()
    store.set('filter', 'home one')
    setActiveSpace('budget', null)
    expect(store.get('filter')).toBe('private one')
    expect(localStorage.getItem('hub:u1:budget:s20:filter')).toBe('home one')
  })

  it('without a session reads nothing and writes nothing', () => {
    localStorage.setItem('view', 'old unprefixed value')
    const store = userStorage('budget')
    expect(store.get('view')).toBeNull()
    expect(store.key('view')).toBeNull()
    store.set('view', 'x')
    store.remove('view')
    expect(localStorage.length).toBe(1)
    expect(localStorage.getItem('view')).toBe('old unprefixed value')
  })

  it('swallows storage errors (private mode, quota)', () => {
    setHubSession(session())
    const boom = () => {
      throw new DOMException('full', 'QuotaExceededError')
    }
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(boom)
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(boom)
    vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(boom)
    const store = userStorage('budget')
    expect(() => store.set('a', 'b')).not.toThrow()
    expect(store.get('a')).toBeNull()
    expect(() => store.remove('a')).not.toThrow()
  })

  it('two people on one device do not see each other\'s values', () => {
    setHubSession(session({ userId: 1 }))
    userStorage('tasks').set('draft', 'alice draft')
    setHubSession(session({ userId: 2, displayName: 'Ana' }))
    expect(userStorage('tasks').get('draft')).toBeNull()
    userStorage('tasks').set('draft', 'ana draft')
    setHubSession(session({ userId: 1 }))
    expect(userStorage('tasks').get('draft')).toBe('alice draft')
  })
})
