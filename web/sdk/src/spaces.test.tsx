import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, renderHook, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from './api'
import { useApi } from './query'
import { setHubSession } from './session'
import {
  WidgetSpaceContext,
  getActiveSpace,
  onActiveSpaceChange,
  resolveSpace,
  setActiveSpace,
  useModuleSpace,
  useWidgetSpace,
} from './spaces'
import { session, space } from './testing'

const json = (body: unknown) =>
  new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })

function headersOf(call: unknown[]): Record<string, string> {
  return ((call[1] as RequestInit).headers ?? {}) as Record<string, string>
}

beforeEach(() => {
  localStorage.clear()
  setHubSession(session())
})
afterEach(() => {
  setHubSession(null)
  onActiveSpaceChange(undefined)
  vi.unstubAllGlobals()
})

describe('active space', () => {
  it('is null (private) by default and remembers a shared space per person and module', () => {
    expect(getActiveSpace('budget')).toBeNull()
    setActiveSpace('budget', 20)
    expect(getActiveSpace('budget')).toBe(20)
    expect(getActiveSpace('gifts')).toBeNull()
    expect(localStorage.getItem('hub:u1:hub:space:budget')).toBe('20')
    setActiveSpace('budget', null)
    expect(getActiveSpace('budget')).toBeNull()
    expect(localStorage.getItem('hub:u1:hub:space:budget')).toBeNull()
  })

  it('treats a stored id that is not one of my shared spaces as private', () => {
    localStorage.setItem('hub:u1:hub:space:budget', '99')
    expect(getActiveSpace('budget')).toBeNull()
    localStorage.setItem('hub:u1:hub:space:budget', '10') // my private space is never "active"
    expect(getActiveSpace('budget')).toBeNull()
    localStorage.setItem('hub:u1:hub:space:budget', '20')
    setHubSession(session({ spaces: [] })) // I left Home
    expect(getActiveSpace('budget')).toBeNull()
  })

  it('runs the shell handler once per real change', () => {
    const handler = vi.fn()
    onActiveSpaceChange(handler)
    setActiveSpace('budget', 20)
    setActiveSpace('budget', 20)
    setActiveSpace('budget', null)
    expect(handler).toHaveBeenCalledTimes(2)
  })
})

describe('resolveSpace', () => {
  it('uses an explicit number as given and private as no space', () => {
    setActiveSpace('budget', 20)
    expect(resolveSpace('/api/budget/x', 33)).toBe(33)
    expect(resolveSpace('/api/budget/x', 'private')).toBeNull()
  })

  it('a shared module follows its active space', () => {
    expect(resolveSpace('/api/budget/expenses?month=1')).toBeNull()
    setActiveSpace('budget', 20)
    expect(resolveSpace('/api/budget/expenses?month=1')).toBe(20)
    expect(resolveSpace('/api/budget')).toBe(20)
  })

  it('a personal or unknown module, core calls and no session give null', () => {
    localStorage.setItem('hub:u1:hub:space:tasks', '20')
    expect(resolveSpace('/api/tasks/x')).toBeNull()
    expect(resolveSpace('/api/auth/me')).toBeNull()
    expect(resolveSpace('/elsewhere')).toBeNull()
    setActiveSpace('budget', 20)
    setHubSession(null)
    expect(resolveSpace('/api/budget/x')).toBeNull()
  })

  it('ignores a stale stored id', () => {
    localStorage.setItem('hub:u1:hub:space:budget', '77')
    expect(resolveSpace('/api/budget/x')).toBeNull()
  })
})

describe('X-Hub-Space header', () => {
  it('is sent only when the request resolves to a space', async () => {
    const fetchMock = vi.fn(() => Promise.resolve(json({})))
    vi.stubGlobal('fetch', fetchMock)
    await api.get('/api/budget/x')
    setActiveSpace('budget', 20)
    await api.get('/api/budget/x')
    await api.get('/api/budget/x', { space: 'private' })
    await api.post('/api/tasks/x', {}, { space: 7 })
    await api.get('/api/auth/me')
    const sent = fetchMock.mock.calls.map((call) => headersOf(call)['X-Hub-Space'])
    expect(sent).toEqual([undefined, '20', undefined, '7', undefined])
  })
})

describe('useApi and spaces', () => {
  function wrapper(client: QueryClient) {
    return ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>
  }

  it('keys answers per space, so a switch never shows the other space\'s data', async () => {
    const fetchMock = vi.fn((_url: string, init?: RequestInit) => {
      const spaceId = (init?.headers as Record<string, string>)['X-Hub-Space'] ?? 'private'
      return Promise.resolve(json({ from: spaceId }))
    })
    vi.stubGlobal('fetch', fetchMock)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const { result } = renderHook(() => useApi<{ from: string }>('/api/budget/x'), { wrapper: wrapper(client) })
    await waitFor(() => expect(result.current.data).toEqual({ from: 'private' }))

    act(() => setActiveSpace('budget', 20))
    // At once: not the private answer under the new space.
    expect(result.current.data).not.toEqual({ from: 'private' })
    await waitFor(() => expect(result.current.data).toEqual({ from: '20' }))

    const keys = client.getQueryCache().getAll().map((q) => q.queryKey)
    expect(keys).toEqual([
      ['/api/budget/x', null, null],
      ['/api/budget/x', null, 20],
    ])
  })

  it('a widget passes its card\'s space', async () => {
    const fetchMock = vi.fn(() => Promise.resolve(json({})))
    vi.stubGlobal('fetch', fetchMock)
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    setActiveSpace('budget', 20) // the module page is on Home; this card is pinned to private
    function Card() {
      const q = useApi('/api/budget/summary', { space: useWidgetSpace() })
      return <p>{q.isSuccess ? 'ok' : '...'}</p>
    }
    render(
      <QueryClientProvider client={client}>
        <Card />
        <WidgetSpaceContext.Provider value={20}>
          <Card />
        </WidgetSpaceContext.Provider>
      </QueryClientProvider>,
    )
    await waitFor(() => expect(screen.getAllByText('ok')).toHaveLength(2))
    expect(fetchMock.mock.calls.map((c) => headersOf(c)['X-Hub-Space'])).toEqual([undefined, '20'])
  })
})

describe('useModuleSpace', () => {
  it('gives the active space, the choices and whether I can write', () => {
    setHubSession(session({ spaces: [session().spaces[0]!, space(20, 'Home'), space(21, 'Trip', { role: 'viewer', can_write: false })] }))
    const { result } = renderHook(() => useModuleSpace('budget'))
    expect(result.current).toMatchObject({ active: null, canWrite: true })
    expect(result.current.shared.map((s) => s.name)).toEqual(['Home', 'Trip'])
    act(() => result.current.setActive(21))
    expect(result.current.active?.name).toBe('Trip')
    expect(result.current.canWrite).toBe(false)
  })
})
