// Shared fixtures and helpers for the UI tests (not a test file itself). Synthetic data only.
import { Toaster, TooltipProvider, api, dismissToast, getHubSession, setHubSession } from '@homehub/sdk'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { vi } from 'vitest'
import type { Day, History, Item, Mit, Settings, Suggestion, Today } from './api'

export const DATE = '2026-11-25'
/** 08:10 local time on the fixture date. */
export const NOW = new Date(2026, 10, 25, 8, 10)

export const settings: Settings = {
  timezone: 'Europe/Vilnius',
  nudge_morning: '08:30',
  nudge_evening: '21:00',
}

/** One thing on the fixture day; `mit(1)` is the one thing, 2 and 3 are extras. */
export function mit(id: number, over: Partial<Mit> = {}): Mit {
  return {
    id,
    item_id: 100 + id,
    date: DATE,
    rank: id,
    title: `Thing ${id}`,
    done: false,
    done_at: null,
    ...over,
  }
}

export function item(id: number, over: Partial<Item> = {}): Item {
  return {
    id,
    title: `Item ${id}`,
    state: 'inbox',
    created_at: '2026-11-24T08:00:00',
    ...over,
  }
}

export function suggestion(id: number, title: string, source: Suggestion['source'] = 'inbox'): Suggestion {
  return { item_id: id, title, source }
}

export function today(over: Partial<Today> = {}): Today {
  return {
    date: DATE,
    local_date: DATE,
    settings,
    day: null,
    mits: [],
    max_mits: 3,
    suggestions: [],
    inbox: [],
    later: [],
    showed_up: { month: 0, total: 0 },
    ...over,
  }
}

/** The day row once the one thing is picked. */
export function pickedDay(over: Partial<Day> = {}): Day {
  return {
    date: DATE,
    committed_at: '2026-11-25T06:06:00',
    evening_done_at: null,
    when: 'After lunch',
    did_it: null,
    win: null,
    ...over,
  }
}

export function history(over: Partial<History> = {}): History {
  return { date: DATE, showed_up: { month: 0, total: 0 }, highlights_done: 0, days: [], ...over }
}

/**
 * Fakes the API: GETs answer from `routes` (a function gets the query), every write resolves with
 * `{}` unless `writes` says otherwise. Returns the spies so tests can check what was sent.
 */
export function mockApi(routes: Record<string, unknown | ((q?: Record<string, unknown>) => unknown)>, writes: Partial<Record<'post' | 'put' | 'patch' | 'delete', (path: string, body?: unknown) => unknown>> = {}) {
  const get = vi.spyOn(api, 'get').mockImplementation((path: string, options?: { query?: unknown }) => {
    if (!(path in routes)) return Promise.reject(new Error(`unmocked GET ${path}`))
    const answer = routes[path]
    const value = typeof answer === 'function' ? (answer as (q?: unknown) => unknown)(options?.query) : answer
    return Promise.resolve(value as never)
  })
  // A write that throws (a refused save) is a rejected call, as the real client's would be.
  const writer = (kind: 'post' | 'put' | 'patch' | 'delete') =>
    vi.spyOn(api, kind).mockImplementation((async (path: string, body?: unknown) => (writes[kind]?.(path, body) ?? {}) as never) as never)
  return { get, post: writer('post'), put: writer('put'), patch: writer('patch'), del: writer('delete') }
}

function LocationProbe() {
  const location = useLocation()
  return <output data-testid="location" hidden>{location.pathname}</output>
}

/** Sign a synthetic person in (drafts are kept per person, so they need one). */
export function signIn(userId = 1) {
  setHubSession({
    userId,
    role: userId === 1 ? 'owner' : 'adult',
    displayName: `Person ${userId}`,
    spaces: [],
    modules: [{ name: 'morning', spaces: 'personal' }],
  })
}

/** The storage key of a draft of person `userId`. */
export const draftKey = (name: string, userId = 1) => `hub:u${userId}:morning:${name}`

export function renderAt(path: string, routes: { path: string; element: ReactNode }[]) {
  if (!getHubSession()) signIn()
  dismissToast() // a toast from the test before must not show in this one
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            {routes.map((r) => (
              <Route key={r.path} path={r.path} element={r.element} />
            ))}
            <Route path="*" element={<p>elsewhere</p>} />
          </Routes>
          <LocationProbe />
          <Toaster />
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
}

export function currentPath(): string {
  return document.querySelector('[data-testid="location"]')?.textContent ?? ''
}
