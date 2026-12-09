// Shared helpers for the shell's page tests: a fake hub (routes -> answers) and a render with the
// providers the app uses. Synthetic data only.
import type { FeatureModule } from '@homehub/sdk'
import { TooltipProvider, setHubSession } from '@homehub/sdk'
import { QueryClientProvider, type QueryClient } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import { AppRoutes, makeQueryClient } from './App'
import type { Me } from './auth'
import { ThemeProvider } from './theme'

export const json = (status: number, body?: unknown, headers: Record<string, string> = {}) =>
  new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })

export type Call = { method: string; url: string; body: unknown; headers: Record<string, string> }
type Handler = Response | ((call: Call) => Response)

/**
 * Stubs fetch. Keys are "METHOD /path" (query string included when the call has one). Unknown
 * calls answer 404. Returns the list of calls made.
 */
export function fakeHub(routes: Record<string, Handler>) {
  const calls: Call[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const call: Call = {
        method: init?.method ?? 'GET',
        url,
        body: init?.body ? JSON.parse(String(init.body)) : undefined,
        headers: (init?.headers ?? {}) as Record<string, string>,
      }
      calls.push(call)
      const handler = routes[`${call.method} ${url}`] ?? routes[`${call.method} ${url.split('?')[0]}`]
      if (!handler) return json(404, { detail: 'not_found' })
      return typeof handler === 'function' ? handler(call) : handler.clone()
    }),
  )
  return calls
}

export function makeMe(extra: Partial<Me> = {}): Me {
  return {
    id: 1,
    username: 'alice',
    display_name: 'Alice',
    role: 'owner',
    modules: [{ name: 'demo', spaces: 'shared' }],
    spaces: [{ id: 10, kind: 'personal', name: '', role: 'manager', can_write: true, members: [] }],
    space_invites: [],
    ...extra,
  }
}

export const demo: FeatureModule = {
  id: 'demo',
  name: 'Demo',
  nav: [{ label: 'Demo', path: '/demo', icon: 'wallet' }],
  routes: [{ path: '/demo', component: () => <p>demo page</p> }],
  panels: [{ id: 'p', title: 'Demo panel', component: () => <p>panel body</p> }],
}

export function renderApp(path: string, modules: FeatureModule[] = [demo], client: QueryClient = makeQueryClient()) {
  const result = render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <TooltipProvider>
          <MemoryRouter initialEntries={[path]}>
            <AppRoutes modules={modules} />
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  )
  return { ...result, client }
}

/** Everything the query cache holds, as one string (to prove a token never got in). */
export function cacheDump(client: QueryClient): string {
  const queries = client.getQueryCache().getAll().map((q) => [q.queryKey, q.state.data])
  const mutations = client.getMutationCache().getAll().map((m) => [m.state.variables, m.state.data])
  return JSON.stringify([queries, mutations])
}

/** After each test: signed out, no stubs. (Each test file clears browser storage itself.) */
export function resetHub() {
  setHubSession(null)
  vi.unstubAllGlobals()
}
