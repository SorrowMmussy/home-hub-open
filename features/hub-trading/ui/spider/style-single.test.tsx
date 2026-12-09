// The page as it ships: one spider style (the globe crawler), so no switcher. The switcher itself is
// tested with stand-in styles in style.test.tsx.
import { api } from '@homehub/sdk'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mockCalendar, mockNews, mockRun, mockSources, mockSweep } from './mock'
import { tradingStorage } from '../storage'
import SpiderPage from './page'

const NOW = Date.now()
const run = mockRun(NOW, 150_000)

function mockApi() {
  const routes: Record<string, unknown> = {
    '/api/trading/sources': mockSources(NOW, run),
    '/api/trading/news': mockNews(NOW),
    '/api/trading/calendar': mockCalendar(NOW),
    '/api/trading/crawl/latest': run,
    '/api/trading/crawl/sweep': mockSweep(NOW, run),
    '/api/trading/crawl/live': { run_id: run.run_id, running: false, last_event_id: 0, events: [] },
  }
  return vi.spyOn(api, 'get').mockImplementation((path: string) => (path in routes ? Promise.resolve(routes[path] as never) : Promise.reject(new Error(`unmocked GET ${path}`))))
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

/** The style on the stage, once the page is up and replaying. */
async function shownStyle() {
  await waitFor(() => expect(screen.getByTestId('headline-word')).toHaveTextContent('REPLAY'))
  return screen.getByTestId('spider-stage').closest('[data-spider-style]')?.getAttribute('data-spider-style')
}

beforeEach(() => {
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  localStorage.clear()
  window.history.replaceState(null, '', '/trading/spider')
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({ matches: false, media: query, addEventListener: vi.fn(), removeEventListener: vi.fn() })) as never
  mockApi()
})

afterEach(() => {
  vi.restoreAllMocks()
  window.history.replaceState(null, '', '/')
  // @ts-expect-error: jsdom has no matchMedia; tests add one
  delete window.matchMedia
})

describe('spider page with its one style', () => {
  it('shows the globe crawler and no style switcher', async () => {
    renderPage()
    expect(await shownStyle()).toBe('globe')
    expect(screen.queryByRole('group', { name: 'Spider style' })).not.toBeInTheDocument()
    expect(screen.queryByTestId('spider-style')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /spider style/ })).not.toBeInTheDocument()
  })

  it.each(['v5', 'swinger', 'walker', 'never-was'])('ignores ?style=%s and a stale remembered pick: the globe, the address and the storage left alone', async (gone) => {
    tradingStorage.set('hub-trading:spider:style', gone)
    window.history.replaceState(null, '', `/trading/spider?style=${gone}&x=1`)
    renderPage()
    expect(await shownStyle()).toBe('globe')
    expect(screen.queryByTestId('spider-style')).not.toBeInTheDocument()
    expect(window.location.search).toBe(`?style=${gone}&x=1`)
    expect(tradingStorage.get('hub-trading:spider:style')).toBe(gone)
  })

  it('?style=none still shows the plain dot (the perf baseline), without a switcher', async () => {
    window.history.replaceState(null, '', '/trading/spider?style=none')
    renderPage()
    expect(await shownStyle()).toBe('none')
    expect(screen.queryByTestId('spider-style')).not.toBeInTheDocument()
  })

  it('works without storage (private mode)', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied')
    })
    renderPage()
    expect(await shownStyle()).toBe('globe')
  })
})
