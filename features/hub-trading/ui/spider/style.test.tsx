// The "spider style" switcher of the page: which style is shown, how it is picked and remembered.
// The page ships one style (globe), so it shows no switcher (style-single.test.tsx); the switcher is
// kept for the framework and tested here with stand-in styles.
import { api } from '@homehub/sdk'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mockCalendar, mockNews, mockRun, mockSources, mockSweep } from './mock'
import { tradingStorage } from '../storage'
import SpiderPage from './page'
import type * as Styles from './variants'

// Three styles on offer: the real one (the globe crawler) and two stand-ins.
vi.mock('./variants', async (original) => {
  const real = await original<typeof Styles>()
  const { plainSpider } = await import('./variants/plain')
  const extra = (id: string, name: string) => ({ id, name, description: `The ${name.toLowerCase()} of the test.`, createSpider: plainSpider.createSpider })
  const VARIANTS = [real.VARIANTS[0]!, extra('moth', 'Moth'), extra('crab', 'Crab')]
  return { ...real, VARIANTS, pickVariant: (fromUrl: string | null, remembered: string | null) => real.pickVariant(fromUrl, remembered, VARIANTS) }
})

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

const pressed = (group: { getAllByRole(role: string): HTMLElement[] }) => group.getAllByRole('button').map((b) => `${b.textContent}:${b.getAttribute('aria-pressed')}`)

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

describe('spider style switcher', () => {
  it('sits above the stage: one lettered button per style, the first one on, with its name and what it is', async () => {
    renderPage()
    const group = within(await screen.findByRole('group', { name: 'Spider style' }))
    expect(pressed(group)).toEqual(['A:true', 'B:false', 'C:false'])
    expect(group.getByRole('button', { name: 'spider style A: Globe crawler' })).toBeInTheDocument()
    expect(group.getByRole('button', { name: 'spider style B: Moth' })).toHaveAttribute('title', 'Moth. The moth of the test.')
    expect(screen.getByTestId('spider-style-name')).toHaveTextContent('Globe crawler')
    // Above the stage, below the controls.
    const switcher = screen.getByTestId('spider-style')
    const stage = screen.getByTestId('spider-stage')
    expect(switcher.compareDocumentPosition(stage) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.getByRole('button', { name: /replay|restart/ }).compareDocumentPosition(switcher) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('switches at a click, by keyboard too, keeps the show going and remembers the choice', async () => {
    const user = userEvent.setup()
    renderPage()
    const group = within(await screen.findByRole('group', { name: 'Spider style' }))
    await waitFor(() => expect(screen.getByTestId('headline-word')).toHaveTextContent('REPLAY'))
    await user.click(group.getByRole('button', { name: /style B/ }))
    expect(pressed(group)).toEqual(['A:false', 'B:true', 'C:false'])
    expect(screen.getByTestId('spider-style-name')).toHaveTextContent('Moth The moth of the test.')
    expect(tradingStorage.get('hub-trading:spider:style')).toBe('moth')
    // The show did not start over or stop.
    expect(screen.getByTestId('headline-word')).toHaveTextContent('REPLAY')
    // No style in the address: the address stays as it is.
    expect(window.location.search).toBe('')
    group.getByRole('button', { name: /style C/ }).focus()
    await user.keyboard('{Enter}')
    expect(pressed(group)).toEqual(['A:false', 'B:false', 'C:true'])
    expect(tradingStorage.get('hub-trading:spider:style')).toBe('crab')
  })

  it('comes back with the style this viewer picked last', async () => {
    tradingStorage.set('hub-trading:spider:style', 'crab')
    renderPage()
    const group = within(await screen.findByRole('group', { name: 'Spider style' }))
    expect(pressed(group)).toEqual(['A:false', 'B:false', 'C:true'])
    expect(screen.getByTestId('spider-style-name')).toHaveTextContent('Crab')
  })

  it('?style=<id> in the address wins over the remembered style, and follows the switcher', async () => {
    tradingStorage.set('hub-trading:spider:style', 'crab')
    window.history.replaceState(null, '', '/trading/spider?style=moth&x=1')
    const user = userEvent.setup()
    renderPage()
    const group = within(await screen.findByRole('group', { name: 'Spider style' }))
    expect(pressed(group)).toEqual(['A:false', 'B:true', 'C:false'])
    // Looking at a link does not change what the viewer chose for themselves.
    expect(tradingStorage.get('hub-trading:spider:style')).toBe('crab')
    await user.click(group.getByRole('button', { name: /style A/ }))
    expect(window.location.search).toBe('?style=globe&x=1')
    expect(tradingStorage.get('hub-trading:spider:style')).toBe('globe')
  })

  it('falls back to the first style for a style that does not exist (any more)', async () => {
    tradingStorage.set('hub-trading:spider:style', 'long-gone')
    window.history.replaceState(null, '', '/trading/spider?style=never-was')
    renderPage()
    const group = within(await screen.findByRole('group', { name: 'Spider style' }))
    expect(pressed(group)).toEqual(['A:true', 'B:false', 'C:false'])
  })

  it('?style=none shows the plain dot: no style is marked, the switcher still works', async () => {
    window.history.replaceState(null, '', '/trading/spider?style=none')
    const user = userEvent.setup()
    renderPage()
    const group = within(await screen.findByRole('group', { name: 'Spider style' }))
    expect(pressed(group)).toEqual(['A:false', 'B:false', 'C:false'])
    expect(screen.getByTestId('spider-style-name')).toHaveTextContent('Plain dot')
    await user.click(group.getByRole('button', { name: /style C/ }))
    expect(pressed(group)).toEqual(['A:false', 'B:false', 'C:true'])
    expect(window.location.search).toBe('?style=crab')
  })

  it('works without storage (private mode): the choice lasts for the visit', async () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('denied')
    })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('denied')
    })
    const user = userEvent.setup()
    renderPage()
    const group = within(await screen.findByRole('group', { name: 'Spider style' }))
    expect(pressed(group)).toEqual(['A:true', 'B:false', 'C:false'])
    await user.click(group.getByRole('button', { name: /style B/ }))
    expect(pressed(group)).toEqual(['A:false', 'B:true', 'C:false'])
  })
})
