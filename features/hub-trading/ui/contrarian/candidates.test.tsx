// Candidates on the mock API. The
// Watch a company dialog has its own file (dialogs/watch.test.tsx).
import { setPresentMode } from '@homehub/sdk'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it } from 'vitest'
import { fallSentence, fallWords, gaugeWords, tierGroups, tierHeading, tierWords, upsideWords, vsBuyWords } from './candidates'
import { SCENES, withoutPrices, type Scene } from './mock'
import { renderApp } from './testing'
import type { CandidateRow } from './types'
import { notValuedShort } from './words'

afterEach(() => setPresentMode(false))

const CANDIDATES = '/trading/contrarian/candidates'

/** A copy of the showroom to change: `SCENES.showroom()` hands out the recorded data itself. */
const showroom = (): Scene => structuredClone(SCENES.showroom())

/** The showroom with `n` more companies in the scanner list (made-up copies of the last one). */
function withMoreRows(n: number): Scene {
  const scene = showroom()
  const all = scene.candidates.all
  const last = all.rows.at(-1)!
  const extra: CandidateRow[] = Array.from({ length: n }, (_, i) => ({
    ...structuredClone(last),
    company: { ...last.company, id: 900 + i, symbol: `XTR${i}`, name: `Extra Company ${i}` },
    rank: (last.rank ?? 0) + i + 1,
  }))
  all.rows = [...all.rows, ...extra]
  all.total = all.rows.length
  return scene
}

describe('Candidates (8.4)', () => {
  it('shows the funnel, the gauge, the watchlist and the list with Watch as its own tab stop', async () => {
    renderApp(CANDIDATES)
    const scanner = screen.getByTestId('scanner-card')
    expect(await within(scanner).findByText('Below conservative value')).toBeInTheDocument()
    // six stats, no arrows between them
    expect(scanner.querySelectorAll('[data-stat]')).toHaveLength(6)
    expect(scanner).not.toHaveTextContent('›')
    expect(screen.getByTestId('gauge-line')).toHaveTextContent(/Shiller P\/E 37.8: higher than 100% of the last 30 years/)
    const rows = await screen.findAllByTestId('candidate-row')
    expect(rows.length).toBe(17)
    const fntx = rows.find((r) => within(r).queryByText('Fenton Textiles Inc.'))!
    // the name is the row's one link; Watch is a control of its own
    expect(within(fntx).getByRole('link')).toHaveAttribute('href', '/trading/contrarian/company/FNTX')
    expect(within(fntx).getByRole('button', { name: 'Watch FNTX' })).not.toHaveAttribute('aria-pressed')
    expect(within(fntx).getByText('After a selling panic')).toBeInTheDocument()
    expect(within(fntx).getByText('Back to its 2019 price, with 2.3 times the revenue')).toBeInTheDocument()
    expect(within(fntx).getByText('10% under the buy price')).toBeInTheDocument()
    expect(within(fntx).getByText('+152.3% to go')).toBeInTheDocument()
    // a watched company's toggle says so with the same look
    const nwtl = rows.find((r) => within(r).queryByText('Northwind Tools Ltd.') || within(r).queryByRole('button', { name: 'Watching NWTL' }))!
    expect(within(nwtl).getByRole('button', { name: 'Watching NWTL' })).not.toHaveAttribute('aria-pressed')
  }, 30_000)

  it('groups the list by tier under sentence-case headings, and the rank restarts in each', async () => {
    renderApp(CANDIDATES)
    const rows = await screen.findAllByTestId('candidate-row')
    expect(screen.getByText('In the buy zone, 7 companies')).toBeInTheDocument()
    expect(screen.getByText('Below conservative value, 4 companies')).toBeInTheDocument()
    expect(screen.getByText('Crashed, still sound, 6 companies')).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Rank' })).toBeInTheDocument()
    expect(within(rows[0]!).getAllByRole('cell')[0]).toHaveTextContent('1')
    expect(within(rows[7]!).getAllByRole('cell')[0]).toHaveTextContent('1')
    // still falling waits; the other timings are quiet labels
    const wyld = rows.find((r) => within(r).queryByRole('button', { name: /WYLD/ }))!
    expect(within(wyld).getByText('Still falling: wait').closest('[data-state]')).toHaveAttribute('data-state', 'waiting')
    // Caution and Net cash next to the ticker
    const dnvr = rows.find((r) => within(r).queryByRole('button', { name: /DNVR/ }))!
    expect(dnvr.querySelector('[data-chip="caution"]')).toHaveTextContent('Caution')
  }, 30_000)

  it('a filter chip keeps the block and narrows the list; a second press clears it', async () => {
    const { requests } = renderApp(CANDIDATES)
    await screen.findAllByTestId('candidate-row')
    expect(screen.getByRole('group', { name: 'Filter by tier' })).toBeInTheDocument()
    expect(screen.getByTestId('filter-gem')).toHaveTextContent('In the buy zone 7')
    expect(screen.getByTestId('filter-on_sale')).toHaveTextContent('Crashed, still sound 6')
    await userEvent.click(screen.getByTestId('filter-gem'))
    expect(screen.getByTestId('filter-gem')).toHaveAttribute('aria-pressed', 'true')
    await waitFor(() => expect(screen.getAllByTestId('candidate-row')).toHaveLength(7))
    expect(requests.some((r) => r.query.get('tier') === 'gem')).toBe(true)
    // the old rows stay while the new ones load: no first-load skeleton in the list
    expect(screen.getByTestId('found').querySelector('[data-first-load]')).toBeNull()
    // one chip at most: another replaces it, a second press on it clears it
    await userEvent.click(screen.getByTestId('filter-near'))
    expect(screen.getByTestId('filter-gem')).toHaveAttribute('aria-pressed', 'false')
    await waitFor(() => expect(screen.getAllByTestId('candidate-row')).toHaveLength(4))
    await userEvent.click(screen.getByTestId('filter-near'))
    expect(screen.getByTestId('filter-near')).toHaveAttribute('aria-pressed', 'false')
    await waitFor(() => expect(screen.getAllByTestId('candidate-row')).toHaveLength(17))
  }, 30_000)

  it('search: no match says so, and Clear filters brings the list back', async () => {
    const { requests } = renderApp(CANDIDATES)
    await screen.findAllByTestId('candidate-row')
    const search = screen.getByRole('searchbox', { name: 'Search the scanner list' })
    await userEvent.type(search, 'zzzz')
    expect(await screen.findByText('No company matches', {}, { timeout: 5000 })).toBeInTheDocument()
    expect(requests.some((r) => r.query.get('q') === 'zzzz')).toBe(true)
    await userEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(await screen.findAllByTestId('candidate-row')).toHaveLength(17)
    expect(search).toHaveValue('')
  }, 30_000)

  it('Watch a company: the search takes focus, and Escape gives it back to the button', async () => {
    renderApp(CANDIDATES)
    const button = await screen.findByTestId('watch-company', {}, { timeout: 5000 })
    await userEvent.click(button)
    await waitFor(() => expect(screen.getByTestId('watch-search')).toHaveFocus())
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await waitFor(() => expect(button).toHaveFocus())
  })

  it('watching optimistically, and changing back when the save fails', async () => {
    renderApp(CANDIDATES, { handler: (r) => (r.method === 'PATCH' ? { status: 500, body: { detail: 'no' } } : undefined) })
    const button = await screen.findByRole('button', { name: 'Watch FNTX' })
    await userEvent.click(button)
    expect(await screen.findByText("Couldn't save. Changed back.")).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Watch FNTX' })).toBeInTheDocument()
  }, 30_000)

  it('watching: the toggle saves at once and keeps its look', async () => {
    const { requests } = renderApp(CANDIDATES)
    await userEvent.click(await screen.findByRole('button', { name: 'Watch FNTX' }))
    expect(screen.getByRole('button', { name: 'Watching FNTX' })).toBeInTheDocument()
    await waitFor(() => expect(requests.find((r) => r.method === 'PATCH')?.body).toEqual({ watch: true }))
    expect(screen.queryByText("Couldn't save. Changed back.")).toBeNull()
  }, 30_000)

  it('the watchlist: five rows, the buy zone or the distance to it, the sell point and the way there', async () => {
    renderApp(CANDIDATES)
    const watching = screen.getByTestId('watching')
    const list = await within(watching).findByRole('list', { name: 'Watched companies' })
    expect(list.querySelectorAll(':scope > li')).toHaveLength(4)
    expect(within(watching).getByText('4 companies')).toBeInTheDocument()
    const mrdn = within(list).getByRole('link', { name: /Meridian Paper/ })
    expect(mrdn).toHaveAttribute('href', '/trading/contrarian/company/MRDN')
    expect(within(mrdn).getByText('In the buy zone')).toBeInTheDocument()
    const qrva = within(list).getByRole('link', { name: /Quarava Systems/ })
    expect(qrva).toHaveTextContent('35% above the buy price')
    expect(qrva).toHaveTextContent('$52.33')
    expect(qrva).toHaveTextContent('+68.8% to the sell point')
    // four rows: no Show all
    expect(within(watching).queryByRole('button', { name: /Show all/ })).toBeNull()
    expect(within(watching).getByTestId('watch-company')).toHaveTextContent('Watch a company')
  }, 30_000)

  it('more than five watched: Show all and Show fewer, with aria-expanded; thesis checks as a badge', async () => {
    const scene = showroom()
    const first = scene.watchlist.rows[0]!
    scene.watchlist.rows = [
      ...scene.watchlist.rows,
      ...[1, 2, 3].map((i) => ({ ...structuredClone(first), company: { ...first.company, id: 800 + i, symbol: `WAT${i}`, name: `Watched Company ${i}` } })),
    ]
    scene.watchlist.rows[1]!.checks = 2
    renderApp(CANDIDATES, { scene })
    const watching = screen.getByTestId('watching')
    const list = await within(watching).findByRole('list', { name: 'Watched companies' })
    expect(list.querySelectorAll(':scope > li')).toHaveLength(5)
    expect(within(list).getByText('2 thesis checks')).toBeInTheDocument()
    const more = within(watching).getByRole('button', { name: 'Show all 7' })
    expect(more).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(more)
    expect(list.querySelectorAll(':scope > li')).toHaveLength(7)
    const fewer = within(watching).getByRole('button', { name: 'Show fewer' })
    expect(fewer).toHaveAttribute('aria-expanded', 'true')
  }, 30_000)

  it('pages of 20 with Previous and Next', async () => {
    const { requests } = renderApp(CANDIDATES, { scene: withMoreRows(8) })
    expect(await screen.findAllByTestId('candidate-row')).toHaveLength(20)
    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    await waitFor(() => expect(screen.getAllByTestId('candidate-row')).toHaveLength(5))
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument()
    expect(requests.some((r) => r.query.get('offset') === '20')).toBe(true)
  }, 30_000)

  it('a company with no fair value says why in the price column', async () => {
    const scene = showroom()
    scene.candidates.all.rows[5]!.valuation_status = 'not_valued:losses'
    scene.candidates.all.rows[6]!.valuation_status = 'not_valued:data'
    renderApp(CANDIDATES, { scene })
    const rows = await screen.findAllByTestId('candidate-row')
    expect(within(rows[5]!).getByText('No fair value: losses')).toBeInTheDocument()
    expect(within(rows[6]!).getByText('No fair value: figures missing')).toBeInTheDocument()
  }, 30_000)

  it('loading: six stat skeletons, five watchlist rows and ten list rows, each marked as a first load', () => {
    renderApp(CANDIDATES)
    expect(screen.getByTestId('scanner-card').querySelectorAll('[data-first-load]')).toHaveLength(6)
    expect(screen.getByTestId('watching').querySelectorAll('[data-first-load]')).toHaveLength(1)
    expect(screen.getByTestId('found').querySelector('[data-first-load]')?.children).toHaveLength(10)
  })

  it('each section fails alone, with Try again', async () => {
    renderApp(CANDIDATES, { handler: (r) => (r.path.endsWith('/candidates') || r.path.endsWith('/watchlist') ? { status: 500, body: { detail: 'down' } } : undefined) })
    expect(await screen.findByText("Couldn't load the scanner")).toBeInTheDocument()
    expect(await screen.findByText("Couldn't load the watchlist")).toBeInTheDocument()
    expect(await screen.findByText("Couldn't load the scanner list")).toBeInTheDocument()
    expect(within(screen.getByTestId('found')).getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  }, 30_000)

  it('nothing passes the screen: says that it is normal', async () => {
    const scene = showroom()
    scene.candidates.all.rows = []
    scene.candidates.all.total = 0
    renderApp(CANDIDATES, { scene })
    expect(await screen.findByText('No company passes the screen today')).toBeInTheDocument()
    expect(screen.getByText('That is normal when the market is expensive.')).toBeInTheDocument()
  }, 30_000)

  it('no price source: the quality list; empty install: nothing found and an empty watchlist', async () => {
    const { unmount } = renderApp(CANDIDATES, { scene: withoutPrices(showroom()) })
    expect(await screen.findByText('The scanner needs a price source to find crashed prices.')).toBeInTheDocument()
    expect(screen.getByRole('table', { name: 'Good companies, no prices yet' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Good companies, no prices yet' })).toBeInTheDocument()
    // the env names only inside the "How to" disclosure
    expect(screen.queryByText('HUB_TRADING_EOD_PROVIDER')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'How to set a price source' }))
    expect(screen.getByText('HUB_TRADING_EOD_PROVIDER')).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'Filter by tier' })).toBeNull()
    unmount()
    renderApp(CANDIDATES, { scene: SCENES.empty() })
    // the setup state of an empty install: no price source, no list
    expect(await screen.findByText('The scanner needs a price source to find crashed prices.')).toBeInTheDocument()
    expect(screen.queryByRole('table', { name: 'Good companies, no prices yet' })).toBeNull()
    expect(await screen.findByText('Nothing on your watchlist')).toBeInTheDocument()
    expect(screen.getByText('Watch a company to follow its price.')).toBeInTheDocument()
    // no funnel of zeros on an empty install
    expect(screen.getByTestId('funnel-empty')).toHaveTextContent('No scan yet')
    expect(screen.getByTestId('funnel-empty')).toHaveTextContent('The funnel fills in after the first daily scan.')
    expect(screen.getByTestId('scanner-card').querySelector('[data-stat]')).toBeNull()
  }, 30_000)

  it('words', () => {
    expect(fallWords(0.62)).toBe('Down 62%')
    expect(vsBuyWords(-0.07)).toBe('7% under the buy price')
    expect(vsBuyWords(0.12)).toBe('12% above the buy price')
    expect(vsBuyWords(0.001)).toBe('At the buy price')
    expect(vsBuyWords(null)).toBeNull()
    expect(notValuedShort('not_valued:losses')).toBe('No fair value: losses')
    expect(notValuedShort('valued')).toBeNull()
    expect(upsideWords(1.291)).toBe('+129.1% to go')
    expect(upsideWords(-0.01)).toBe('1% under the price')
    expect(upsideWords(1.417, 'to the sell point')).toBe('+141.7% to the sell point')
    expect(upsideWords(null)).toBeNull()
    expect(fallSentence({ the_fall: 'back to its 2021 price · revenue 2.0×', revenue_multiple: 2 })).toBe('Back to its 2021 price, with 2 times the revenue')
    expect(fallSentence({ the_fall: null, revenue_multiple: 2.4 })).toBe('With 2.4 times the revenue')
    expect(fallSentence({ the_fall: null, revenue_multiple: null })).toBeNull()
    expect(gaugeWords('Shiller P/E 37.8: higher than 100 % of the last 30 years. Holding 25–30 % cash is fine.')).toBe(
      'Shiller P/E 37.8: higher than 100% of the last 30 years. Holding 25–30% cash is fine.',
    )
  })

  it('the scanner list is grouped by tier, so the rank restarts under a heading', () => {
    const g = tierGroups([{ tier: 'gem' }, { tier: 'gem' }, { tier: 'near' }, { tier: 'on_sale' }])
    expect(g.map((x) => [x.tier, x.rows.length])).toEqual([
      ['gem', 2],
      ['near', 1],
      ['on_sale', 1],
    ])
    expect(tierWords('near')).toBe('Below conservative value')
    expect(tierWords('on_sale')).toBe('Crashed, still sound')
    expect(tierHeading('gem', 6)).toBe('In the buy zone, 6 companies')
    expect(tierHeading('gem', 1)).toBe('In the buy zone, 1 company')
  })
})
