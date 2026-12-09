// The Trading UI keeps its browser settings per person: the Spider page's view and the
// Holdings attention row, under the signed-in person's id, never under the old shared keys.
import { api, setHubSession } from '@homehub/sdk'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mockCalendar, mockNews, mockRun, mockSources, mockSweep } from './spider/mock'
import SpiderPage from './spider/page'
import { tradingStorage } from './storage'

const NOW = Date.now()
const SPEED = 'hub-trading:spider:speed'
const VIEW = 'hub-trading:spider:view'

function person(userId: number) {
  setHubSession({ userId, role: userId === 1 ? 'owner' : 'adult', displayName: `P${userId}`, spaces: [], modules: [{ name: 'trading', spaces: 'none' }] })
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <SpiderPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  localStorage.clear()
  const run = mockRun(NOW, 150_000)
  const routes: Record<string, unknown> = {
    '/api/trading/sources': mockSources(NOW, run),
    '/api/trading/news': mockNews(NOW),
    '/api/trading/calendar': mockCalendar(NOW),
    '/api/trading/crawl/latest': run,
    '/api/trading/crawl/sweep': mockSweep(NOW, run),
    '/api/trading/crawl/live': { run_id: run.run_id, running: false, last_event_id: 0, events: [] },
  }
  vi.spyOn(api, 'get').mockImplementation((path: string) =>
    path in routes ? Promise.resolve(routes[path] as never) : Promise.reject(new Error(`unmocked GET ${path}`)),
  )
})

afterEach(() => vi.restoreAllMocks())

describe('per-person browser storage', () => {
  it('keys carry the person and the module; the old shared key is not read', () => {
    window.localStorage.setItem(SPEED, '2') // a value from before: nobody's, so nobody's now
    expect(tradingStorage.get(SPEED)).toBeNull()
    tradingStorage.set(SPEED, '3')
    expect(window.localStorage.getItem(`hub:u1:trading:${SPEED}`)).toBe('3')
    person(2)
    expect(tradingStorage.get(SPEED)).toBeNull()
    setHubSession(null)
    tradingStorage.set(SPEED, '4') // no session: kept nowhere
    expect(tradingStorage.get(SPEED)).toBeNull()
    expect(Object.keys(window.localStorage).sort()).toEqual([SPEED, `hub:u1:trading:${SPEED}`])
  })

  it("the Spider page's view choice is one person's: another person on the device starts fresh", async () => {
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByRole('button', { name: 'latest run only' }))
    await waitFor(() => expect(tradingStorage.get(VIEW)).toBe('latest'))
    expect(window.localStorage.getItem(VIEW)).toBeNull()
    expect(window.localStorage.getItem(`hub:u1:trading:${VIEW}`)).toBe('latest')
    person(2)
    expect(tradingStorage.get(VIEW)).toBeNull()
    person(1)
    expect(tradingStorage.get(VIEW)).toBe('latest')
  })
})
