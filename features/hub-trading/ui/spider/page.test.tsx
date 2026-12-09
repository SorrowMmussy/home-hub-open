import { api } from '@homehub/sdk'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import trading from '../index'
import { mockCalendar, mockNews, mockRun, mockRunningRun, mockSources, mockSweep } from './mock'
import { tradingStorage } from '../storage'
import SpiderPage from './page'
import type { NewsItem } from './types'

const NOW = Date.now()
const run = mockRun(NOW, 150_000)
const sweep = mockSweep(NOW, run)

function mockApi(overrides: Record<string, unknown> = {}) {
  const routes: Record<string, unknown> = {
    '/api/trading/sources': mockSources(NOW, run),
    '/api/trading/news': mockNews(NOW),
    '/api/trading/calendar': mockCalendar(NOW),
    '/api/trading/crawl/latest': run,
    '/api/trading/crawl/sweep': sweep,
    '/api/trading/crawl/live': { run_id: run.run_id, running: false, last_event_id: 0, events: [] },
    ...overrides,
  }
  return vi.spyOn(api, 'get').mockImplementation((path: string) => {
    if (!(path in routes)) return Promise.reject(new Error(`unmocked GET ${path}`))
    const value = routes[path]
    return value instanceof Error ? Promise.reject(value) : Promise.resolve(value as never)
  })
}

function setReducedMotion(reduced: boolean) {
  window.matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches: reduced && query.includes('reduce'),
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  })) as never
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
  // jsdom has no 2D canvas; the stage then shows a note and the panels carry everything.
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  localStorage.clear()
})

afterEach(() => {
  vi.restoreAllMocks()
  // @ts-expect-error: jsdom has no matchMedia; tests add one
  delete window.matchMedia
})

describe('feature module', () => {
  it('adds a Spider nav item and routes /trading to /trading/spider', async () => {
    expect(trading.nav.filter((item) => item.path.startsWith('/trading/spider'))).toEqual([{ label: 'Spider', path: '/trading/spider', icon: 'activity' }])
    const Home = trading.routes.find((r) => r.path === '/trading')!.component
    render(
      <MemoryRouter initialEntries={['/trading']}>
        <Routes>
          <Route path="/trading" element={<Home />} />
          <Route path="/trading/spider" element={<p>spider page</p>} />
        </Routes>
      </MemoryRouter>,
    )
    expect(await screen.findByText('spider page')).toBeInTheDocument()
  })
})

describe('spider page, reduced motion (static graph)', () => {
  beforeEach(() => setReducedMotion(true))

  it('shows the last full sweep at once: every source with what it last fetched', async () => {
    mockApi()
    renderPage()
    const status = await screen.findByTestId('status-line')
    await waitFor(() => expect(status).toHaveTextContent(/last fetch \d\d:\d\d · 42\/44 ok · 97 new · next in \d+m/))
    expect(screen.getByTestId('headline-word')).toHaveTextContent('DONE')
    expect(screen.getByText(/Last sweep: 42 of 44 sources answered, 1326 items, 97 new\. 1 failed\. Newest fetch \dm ago\./)).toBeInTheDocument()
    expect(screen.getByTestId('step-title')).toHaveTextContent('05 REST')
    expect(screen.getByText('last sweep')).toBeInTheDocument()

    const log = screen.getByTestId('crawl-log')
    expect(within(log).getByText('88 requests')).toBeInTheDocument()
    expect(within(log).getAllByText('www.bea.gov/news/schedule/ical')).toHaveLength(1)

    const health = within(screen.getByTestId('source-health'))
    // Grouped like the clusters on the map.
    for (const name of ['US Fed & agencies', 'Central banks', 'Macro calendar', 'Energy', 'Filings', 'US news', 'World news']) {
      expect(health.getByRole('rowheader', { name })).toBeInTheDocument()
    }
    // A source the newest run skipped as "not due" still shows its last real fetch.
    const gdelt = health.getByRole('button', { name: 'gdelt' }).closest('tr')!
    expect(gdelt).toHaveTextContent('done')
    expect(gdelt).toHaveTextContent('164 +12')
    expect(gdelt).toHaveTextContent(/\d+m ago/)
    expect(gdelt).not.toHaveTextContent('skipped')
    const investing = health.getByRole('button', { name: 'investing-stocks' }).closest('tr')!
    expect(investing).toHaveTextContent('failed')
    expect(investing).toHaveTextContent('HTTP 429 from www.investing.com')
    const treasury = health.getByRole('button', { name: 'treasury' }).closest('tr')!
    expect(treasury).toHaveTextContent('blocked')
    expect(treasury).toHaveTextContent('robots.txt')
    const speeches = health.getByRole('button', { name: 'fed-speeches' }).closest('tr')!
    expect(speeches).toHaveTextContent('unchanged')
    expect(speeches).toHaveTextContent('15')
    expect(health.getByRole('button', { name: 'bls' }).closest('tr')).toHaveTextContent('off')

    const events = within(screen.getByTestId('next-events'))
    expect(events.getAllByRole('listitem')).toHaveLength(5)
    expect(events.getByText('Gross Domestic Product (GDP), 2nd estimate')).toBeInTheDocument()
    expect(events.getAllByText(/ET/).length).toBeGreaterThan(0)
    expect(events.getAllByText(/ local$/).length).toBe(5)
  })

  it('offers "latest run only": there most sources are not due, which is not a failure', async () => {
    mockApi()
    const user = userEvent.setup()
    renderPage()
    await waitFor(() => expect(screen.getByTestId('headline-word')).toHaveTextContent('DONE'))
    const sweepButton = screen.getByRole('button', { name: 'last full sweep' })
    const latest = screen.getByRole('button', { name: 'latest run only' })
    expect(sweepButton).toHaveAttribute('aria-pressed', 'true')
    await user.click(latest)
    expect(latest).toHaveAttribute('aria-pressed', 'true')
    expect(tradingStorage.get('hub-trading:spider:view')).toBe('latest')
    expect(screen.getByText(/Last crawl finished at \d\d:\d\d\. 19 of 44 sources answered, 55 new items, 24 not due\. 1 failed\./)).toBeInTheDocument()
    const gdelt = within(screen.getByTestId('source-health')).getByRole('button', { name: 'gdelt' }).closest('tr')!
    expect(gdelt).toHaveTextContent('not due')
    expect(gdelt).not.toHaveTextContent('failed')
    expect(screen.getByRole('button', { name: 'show last crawl' })).toBeEnabled()
    await user.click(sweepButton)
    expect(screen.getByText(/Last sweep: 42 of 44 sources answered/)).toBeInTheDocument()
  })

  it('announces the crawl to screen readers', async () => {
    mockApi()
    renderPage()
    await waitFor(() =>
      expect(screen.getByTestId('announcer')).toHaveTextContent('Crawl finished. 42 of 44 sources ok, 1 failed, 1 blocked, 1326 items read, 97 new.'),
    )
  })

  it('offers "show last sweep" instead of an animation: no pause, no speed, no skip', async () => {
    mockApi()
    renderPage()
    await waitFor(() => expect(screen.getByRole('button', { name: 'show last sweep' })).toBeEnabled())
    expect(screen.queryByRole('button', { name: /pause motion/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Speed' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'skip to end' })).not.toBeInTheDocument()
  })

  it('opens news in a new tab and never follows a non-http link', async () => {
    const news: NewsItem[] = [
      ...mockNews(NOW).slice(0, 2),
      { ...mockNews(NOW)[2]!, id: 1, title: 'Sneaky story', url: 'javascript:alert(1)', importance: 'high' },
    ]
    mockApi({ '/api/trading/news': news })
    renderPage()
    const wire = await screen.findByRole('region', { name: 'news wire' })
    const link = await within(wire).findByRole('link', { name: 'FOMC: meeting dates and minutes schedule' })
    expect(link).toHaveAttribute('href', 'https://news.example.com/story/500')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(within(wire).getByText('Sneaky story').closest('a')).toBeNull()
  })

  it('keeps low-importance stories off the wire (they only feed the tag chips)', async () => {
    mockApi()
    renderPage()
    const wire = await screen.findByRole('region', { name: 'news wire' })
    await within(wire).findByText('FOMC: meeting dates and minutes schedule')
    expect(within(wire).queryByText('European shares close higher')).not.toBeInTheDocument()
    expect(within(wire).getAllByRole('listitem')).toHaveLength(6)
  })

  it('rests calmly before the first crawl', async () => {
    mockApi({ '/api/trading/crawl/latest': null, '/api/trading/crawl/sweep': { sources: [] } })
    renderPage()
    await waitFor(() => expect(screen.getByTestId('headline-word')).toHaveTextContent('IDLE'))
    expect(screen.getByText('No crawl recorded yet. The spider waits for its first run.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'show last sweep' })).toBeDisabled()
    expect(screen.getByText(/No requests yet/)).toBeInTheDocument()
    expect(screen.getByTestId('step-title')).toHaveTextContent('05 REST')
  })

  it('still shows the newest run when the hub has no sweep endpoint yet', async () => {
    mockApi({ '/api/trading/crawl/sweep': new Error('Not found') })
    const user = userEvent.setup()
    renderPage()
    await waitFor(() => expect(screen.getByTestId('headline-word')).toHaveTextContent('IDLE'))
    await user.click(screen.getByRole('button', { name: 'latest run only' }))
    expect(screen.getByTestId('headline-word')).toHaveTextContent('DONE')
    expect(screen.getByText(/19 of 44 sources answered/)).toBeInTheDocument()
  })

  it('says so when the crawl cannot load', async () => {
    mockApi({ '/api/trading/crawl/latest': new Error('Could not reach the server.'), '/api/trading/crawl/sweep': new Error('Could not reach the server.') })
    renderPage()
    await waitFor(() => expect(screen.getByTestId('headline-word')).toHaveTextContent('OFFLINE'))
    expect(screen.getByText('Could not load the crawl: Could not reach the server.')).toBeInTheDocument()
  })
})

describe('spider page, with motion', () => {
  beforeEach(() => setReducedMotion(false))

  it('starts replaying the sweep, can skip to the end, and keeps the controls on the keyboard', async () => {
    mockApi()
    const user = userEvent.setup()
    renderPage()
    await waitFor(() => expect(screen.getByTestId('headline-word')).toHaveTextContent('REPLAY'))
    expect(screen.getByText(/replay · 1×/)).toBeInTheDocument()
    expect(screen.getByText(/Replaying the last sweep: 0 of 44 sources so far/)).toBeInTheDocument()
    expect(screen.getByTestId('waiting')).toHaveTextContent('44 waiting')

    const skip = screen.getByRole('button', { name: 'skip to end' })
    skip.focus()
    await user.keyboard('{Enter}')
    await waitFor(() => expect(screen.getByTestId('headline-word')).toHaveTextContent('DONE'))
    expect(screen.queryByRole('button', { name: 'skip to end' })).not.toBeInTheDocument()
    expect(screen.queryByTestId('waiting')).not.toBeInTheDocument()

    const replay = screen.getByRole('button', { name: 'replay sweep' })
    replay.focus()
    await user.keyboard(' ')
    await waitFor(() => expect(screen.getByTestId('headline-word')).toHaveTextContent('REPLAY'))
  })

  it('loops by default, remembers the choice, and toggles motion with aria-pressed', async () => {
    mockApi()
    const user = userEvent.setup()
    renderPage()
    const loop = await screen.findByRole('checkbox', { name: 'loop' })
    expect(loop).toBeChecked()
    await user.click(loop)
    expect(loop).not.toBeChecked()
    expect(tradingStorage.get('hub-trading:spider:loop')).toBe('0')

    const pause = screen.getByRole('button', { name: 'pause motion' })
    expect(pause).toHaveAttribute('aria-pressed', 'false')
    await user.click(pause)
    expect(screen.getByRole('button', { name: 'resume motion' })).toHaveAttribute('aria-pressed', 'true')
    // Pausing freezes the show where it is; it does not jump to the end.
    expect(screen.getByTestId('headline-word')).toHaveTextContent('REPLAY')
  })

  it('has a speed control: 1× by default, remembered', async () => {
    mockApi()
    const user = userEvent.setup()
    renderPage()
    const speed = within(await screen.findByRole('group', { name: 'Speed' }))
    expect(speed.getByRole('button', { name: 'speed 1×' })).toHaveAttribute('aria-pressed', 'true')
    await user.click(speed.getByRole('button', { name: 'speed 2×' }))
    expect(speed.getByRole('button', { name: 'speed 2×' })).toHaveAttribute('aria-pressed', 'true')
    expect(speed.getByRole('button', { name: 'speed 1×' })).toHaveAttribute('aria-pressed', 'false')
    expect(tradingStorage.get('hub-trading:spider:speed')).toBe('2')
    await waitFor(() => expect(screen.getByText(/replay · 2×/)).toBeInTheDocument())
    expect(speed.getByRole('button', { name: 'speed 0.5×' })).toBeInTheDocument()
  })

  it('opened while a crawl runs: plays what that crawl has fetched so far, live, on top of the sweep', async () => {
    // Run-start, nine sources "not due", then two real fetches (fed-press, fed-speeches).
    const going = mockRunningRun(NOW, 27)
    mockApi({ '/api/trading/crawl/latest': going, '/api/trading/crawl/live': { run_id: going.run_id, running: true, last_event_id: 0, events: [] } })
    renderPage()
    await waitFor(() => expect(screen.getByTestId('headline-word')).toHaveTextContent('LIVE'))
    expect(screen.getByTestId('status-line')).toHaveTextContent(/crawl running · last fetch \d\d:\d\d/)
    // The two fetches wait for the spider: they are in the queue, not on the page yet.
    expect(screen.getByText(/Crawling now: 42 of 44 sources read/)).toBeInTheDocument()
    expect(screen.getByTestId('waiting')).toHaveTextContent('2 waiting')
    expect(screen.getByRole('button', { name: 'replay sweep' })).toBeDisabled()
  })

  it('opened while a crawl runs that has fetched nothing yet: replays the sweep meanwhile and says a crawl is running', async () => {
    // Run-start and "not due" skips only: the spider used to wait at the hub in "LIVE" for the first fetch.
    const going = mockRunningRun(NOW, 8)
    mockApi({ '/api/trading/crawl/latest': going, '/api/trading/crawl/live': { run_id: going.run_id, running: true, last_event_id: 0, events: [] } })
    renderPage()
    await waitFor(() => expect(screen.getByTestId('headline-word')).toHaveTextContent('REPLAY'))
    expect(screen.getByTestId('status-line')).toHaveTextContent(/crawl running · replaying · last fetch/)
    expect(screen.getByRole('button', { name: 'restart replay' })).toBeEnabled()
  })
})
