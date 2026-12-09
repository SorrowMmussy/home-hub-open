// Holdings on the mock API.
import { setPresentMode } from '@homehub/sdk'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { attentionWords, rowChip, sellPointWords, sortHoldings, stepLine } from './holdings'
import { SCENES, withPaused, withUnpriced, withoutBudget, type Scene } from './mock'
import { leakedAmounts, renderApp } from './testing'
import { tradingStorage } from '../storage'

afterEach(() => setPresentMode(false))

// Each case renders the whole app; the first one also loads it. Give them room on a busy machine.
vi.setConfig({ testTimeout: 15_000 })

const row = (rows: HTMLElement[], symbol: string) => rows.find((r) => r.dataset.symbol === symbol)!

/** The holding rows, once they are in (the first render of a file is slow on a busy machine). */
const holdingRows = () => screen.findAllByTestId('holding-row', undefined, { timeout: 4000 })

/**
 * The open dialog's title. Found by its heading: the shared `FormDialog` passes `role={undefined}` to the
 * kit's `DialogContent`, which drops Radix's `role="dialog"`.
 */
const dialogTitled = (name: string | RegExp) => screen.findByRole('heading', { name })

/** A copy of the showroom a test may change (`SCENES` hands out the recorded answers themselves). */
const fresh = () => structuredClone(SCENES.showroom())

/** The showroom with a change to its sleeve (holdings and summary alike). */
function withSleeve(change: (s: Scene['holdings']['sleeve']) => void): Scene {
  const scene = fresh()
  change(scene.holdings.sleeve)
  change(scene.summary.sleeve)
  return scene
}

/** Makes the kit's media hooks answer as a phone (under 768px, touch) until `restore` runs. */
function asPhone() {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    value: (query: string) => ({
      matches: query.includes('width < 48rem'),
      media: query,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
    }),
  })
  return () => {
    delete (window as { matchMedia?: unknown }).matchMedia
  }
}

describe('Holdings (8.3)', () => {
  it('shows the summary, what needs you, every holding and the cash row', async () => {
    renderApp()
    const rows = await holdingRows()
    expect(rows).toHaveLength(6)
    expect(rows[0]).toHaveAttribute('data-symbol', 'BWHL') // sell signal first
    expect(screen.getByTestId('cash-row')).toHaveTextContent('€2,042.34 not invested')
    // what needs you: a notice that names the company, and "Review" to it
    expect(await screen.findByText('Bluewhale Logistics Corp. reached its sell point.')).toBeInTheDocument()
    const review = screen.getByRole('link', { name: 'Review Bluewhale Logistics Corp.' })
    expect(review).toHaveAttribute('href', '/trading/contrarian/company/BWHL')
    expect(within(screen.getByRole('group', { name: 'Contrarian summary' })).getByTestId('stat-positions')).toHaveTextContent('6 of 8')
    expect(screen.getByTestId('stat-value')).toHaveTextContent('€3,219')
    expect(screen.getByTestId('stat-cash')).toHaveTextContent('63%€2,042')
    expect(screen.getByTestId('stat-pnl')).toHaveTextContent('+€392')
    expect(screen.getByTestId('stat-pnl')).toHaveTextContent('+50.0% not sold yet')
    // a sell signal: its badge in place of the meter, and no "to go"
    const bwhl = rows[0]!
    expect(within(bwhl).getByText('Sell point reached', { selector: '[data-chip] *, [data-chip]' })).toBeInTheDocument()
    expect(within(bwhl).queryByRole('meter')).toBeNull()
    expect(within(bwhl).queryByText(/to go/)).toBeNull()
    // the company name is a link that says where it came from
    expect(within(bwhl).getByRole('link', { name: 'Bluewhale Logistics Corp.' })).toHaveAttribute('href', '/trading/contrarian/company/BWHL')
  })

  it('the weight is a number (no share bar) and the distance is a meter with words', async () => {
    renderApp()
    const rows = await holdingRows()
    const nwtl = row(rows, 'NWTL')
    expect(within(nwtl).getByText('4%')).toBeInTheDocument()
    const meter = within(nwtl).getByRole('meter', { name: 'NWTL, to the sell point' })
    expect(meter).toHaveAttribute('aria-valuetext', '99% to go, sell at $73.27')
    expect(within(nwtl).getByText('99% to go, sell at $73.27')).toBeInTheDocument()
    // the status beside the ticker: the most urgent one, never "Held"
    expect(within(row(rows, 'HLDS')).getByText('Thesis check', { selector: '[data-chip] *, [data-chip]' })).toBeInTheDocument()
    expect(within(row(rows, 'CRSN')).getByText('Near target', { selector: '[data-chip] *, [data-chip]' })).toBeInTheDocument()
    expect(screen.queryByText('Held')).toBeNull()
  })

  it('sorts by weight and profit or loss with a radio group; the cash row stays last', async () => {
    renderApp()
    await holdingRows()
    const group = screen.getByRole('radiogroup', { name: 'Sort holdings' })
    expect(within(group).getByRole('radio', { name: 'To the sell point' })).toHaveAttribute('aria-checked', 'true')
    within(group).getByRole('radio', { name: 'To the sell point' }).focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(within(group).getByRole('radio', { name: 'Weight' })).toHaveAttribute('aria-checked', 'true')
    expect(screen.getAllByTestId('holding-row')[0]).toHaveAttribute('data-symbol', 'CRSN')
    await userEvent.click(within(group).getByRole('radio', { name: 'Profit or loss' }))
    expect(within(group).getByRole('radio', { name: 'Profit or loss' })).toHaveAttribute('aria-checked', 'true')
    expect(screen.getAllByTestId('holding-row').map((r) => r.dataset.symbol)).toEqual(['CRSN', 'BWHL', 'NWTL', 'PLMR', 'OKVL', 'HLDS'])
    const body = screen.getByTestId('cash-row').closest('tbody')!
    expect(body.lastElementChild).toBe(screen.getByTestId('cash-row'))
  })

  it('a loss on paper is not red, a gain is in-ink', async () => {
    renderApp()
    const rows = await holdingRows()
    const hlds = row(rows, 'HLDS')
    expect(within(hlds).getAllByText(/−11.7/)[0]!.className).toContain('text-fg')
    expect(within(hlds).getAllByText(/−11.7/)[0]!.className).not.toContain('text-out')
    const nwtl = row(rows, 'NWTL')
    expect(within(nwtl).getAllByText(/\+18.3/)[0]!.className).toContain('text-in-ink')
  })

  it('empty install: one sheet, Record a buy and See candidates; no zero tiles', async () => {
    renderApp('/trading/contrarian', { scene: SCENES.empty() })
    const empty = await screen.findByTestId('holdings-empty')
    expect(within(empty).getByText('No holdings yet')).toBeInTheDocument()
    expect(within(empty).getByText('When you buy a company, record it here.')).toBeInTheDocument()
    expect(within(empty).getByRole('link', { name: 'See candidates' })).toHaveAttribute('href', '/trading/contrarian/candidates')
    expect(within(empty).getByTestId('record-buy')).toHaveAttribute('data-variant', 'primary')
    // the view keeps one primary: the toolbar's Record a buy is not shown
    expect(screen.getAllByTestId('record-buy')).toHaveLength(1)
    expect(screen.queryByTestId('summary')).toBeNull()
    expect(screen.queryByRole('radiogroup', { name: 'Sort holdings' })).toBeNull()
  })

  it('partial: "1 without a price", and Type a price in the row\'s own cell', async () => {
    renderApp('/trading/contrarian', { scene: withUnpriced(SCENES.showroom()) })
    expect(await screen.findByText('1 without a price', undefined, { timeout: 4000 })).toBeInTheDocument()
    const okvl = row(await holdingRows(), 'OKVL')
    // "Type a price" sits in the row's own cell, in the normal flow
    expect(within(okvl).getByText('No price yet')).toBeInTheDocument()
    expect(within(okvl).getAllByText('Not set')).toHaveLength(2) // weight and profit or loss
    const typePrice = within(okvl).getByRole('button', { name: 'Type a price' })
    expect(typePrice.closest('td')).not.toBe(within(okvl).getByText('No price yet').closest('td'))
    await userEvent.click(typePrice)
    expect(await dialogTitled(/Type a price for OKVL/)).toBeInTheDocument()
  })

  it('no budget: a notice with the way to set it, cash not set, no cash row', async () => {
    renderApp('/trading/contrarian', { scene: withoutBudget(SCENES.showroom()) })
    const note = await screen.findByTestId('setup-note', undefined, { timeout: 4000 })
    expect(note).toHaveTextContent('No budget set for Contrarian, so cash, sizes and risk checks are off.')
    expect(screen.queryByText("Set the sleeve's budget to see cash, sizes and risk checks.")).toBeNull()
    await userEvent.click(within(note).getByRole('button', { name: 'How to set the budget' }))
    expect(within(note).getByText('HUB_TRADING_D_PCT')).toBeInTheDocument()
    expect(screen.getByTestId('stat-cash')).toHaveTextContent('Not set')
    expect(screen.queryByTestId('cash-row')).toBeNull()
  })

  it('paused: an error notice in words, the command behind "How to restart"', async () => {
    renderApp('/trading/contrarian', { scene: withPaused(SCENES.showroom()) })
    const paused = await screen.findByTestId('paused', undefined, { timeout: 4000 })
    expect(paused).toHaveTextContent('Contrarian is paused: down 25% from its peak. New buys wait until you restart it.')
    expect(paused).toHaveAttribute('data-tone', 'out')
    expect(within(paused).queryByText(/risk reset D/)).toBeNull() // the command waits in "How to restart"
    await userEvent.click(within(paused).getByRole('button', { name: 'How to restart' }))
    expect(within(paused).getByText('python -m homehub_trading risk reset D')).toBeInTheDocument()
  })

  it('a setup note of another kind and a budget hint in words; the raw text never shows', async () => {
    const hint = withSleeve((s) => {
      s.budget_hint = 'Budget is EUR 5,000, cash rows add up to EUR 4,000'
      s.note = 'Something else the server says.'
    })
    renderApp('/trading/contrarian', { scene: hint })
    expect(await screen.findByTestId('setup-note', undefined, { timeout: 4000 })).toHaveTextContent('Contrarian has a setup note on the server.')
    expect(screen.queryByRole('button', { name: 'How to set the budget' })).toBeNull()
    expect(await screen.findByTestId('stat-value')).toHaveTextContent('cash recorded €4,000 of a €5,000 budget')
    expect(screen.queryByText(/EUR/)).toBeNull()
    expect(screen.queryByText(/Something else/)).toBeNull()
  })

  it('a budget hint in another form: a general fact, not the raw text', async () => {
    renderApp('/trading/contrarian', { scene: withSleeve((s) => (s.budget_hint = 'Budget and cash disagree')) })
    expect(await screen.findByTestId('stat-value', undefined, { timeout: 4000 })).toHaveTextContent('budget and recorded cash differ')
    expect(screen.queryByText(/disagree/)).toBeNull()
  })

  it('more holdings than the plan allows: a warning badge under the count', async () => {
    renderApp('/trading/contrarian', { scene: withSleeve((s) => Object.assign(s, { positions: 10, max_positions: 8 })) })
    const stat = await screen.findByTestId('stat-positions')
    await waitFor(() => expect(stat).toHaveTextContent('10 of 8'))
    expect(within(stat).getByText('2 over the limit')).toHaveAttribute('data-state', 'warning')
  })

  it('up to three notices, thesis broken as an error, the count remembered for the room', async () => {
    const scene = fresh()
    const company = (symbol: string) => scene.holdings.rows.find((r) => r.company.symbol === symbol)!.company
    scene.summary.attention = [
      { kind: 'stop', company: company('PLMR'), text: 'PLMR hit its stop: sell' },
      { kind: 'thesis_break', company: company('HLDS'), text: 'HLDS thesis break: sell' },
      { kind: 'sell_point', company: company('BWHL'), text: 'BWHL reached its sell point' },
      { kind: 'thesis_checks', company: null, text: '1 thesis check' },
    ]
    renderApp('/trading/contrarian', { scene })
    const part = await screen.findByTestId('attention')
    await within(part).findByText('Palomar Retail Group hit its stop. Sell signal.')
    const notices = within(part).getAllByRole('status')
    expect(notices).toHaveLength(3)
    expect(within(part).getByText('Harbor Lane Foods Co.: thesis broken. Sell signal.').closest('[data-tone]')).toHaveAttribute('data-tone', 'out')
    expect(within(part).getByText('Palomar Retail Group hit its stop. Sell signal.').closest('[data-tone]')).toHaveAttribute('data-tone', 'warn')
    expect(within(part).getByRole('link', { name: 'Review Harbor Lane Foods Co.' })).toHaveAttribute('href', '/trading/contrarian/company/HLDS')
    await waitFor(() => expect(tradingStorage.get('contrarian.attention')).toBe('3'))
  })

  it("a sell signal's row has Record a sale, which opens the sale for that company", async () => {
    renderApp()
    const bwhl = row(await holdingRows(), 'BWHL')
    // no other row has one
    expect(screen.getAllByRole('button', { name: 'Record a sale' })).toHaveLength(1)
    await userEvent.click(within(bwhl).getByRole('button', { name: 'Record a sale' }))
    expect(await dialogTitled(/BWHL/)).toBeInTheDocument()
  })

  it('More actions: cash in or out and a dividend', async () => {
    renderApp()
    await holdingRows()
    await userEvent.click(screen.getByRole('button', { name: 'More actions' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Record cash in or out' }))
    expect(await dialogTitled('Record cash in or out')).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('heading', { name: 'Record cash in or out' })).toBeNull())
    await userEvent.click(screen.getByRole('button', { name: 'More actions' }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Record a dividend' }))
    expect(await dialogTitled('Record a dividend')).toBeInTheDocument()
  })

  it('news on the holdings: the story is the link, with its badges', async () => {
    renderApp()
    const news = await screen.findByTestId('news')
    const story = await within(news).findByRole('link', { name: /Harbor Lane Foods cuts its guidance for 2027/ })
    expect(story).toHaveAttribute('href', 'https://news.example/hlds-guidance')
    expect(story).toHaveAttribute('target', '_blank')
    expect(story).toHaveTextContent('(opens in a new tab)')
    expect(within(story).getByText('Thesis check')).toBeInTheDocument()
    expect(within(story).getByText('guidance')).toBeInTheDocument()
    expect(within(story).getByText('HLDS')).toBeInTheDocument()
    // a mention is not a story about the holding
    expect(within(news).queryByText(/Retail sector roundup/)).toBeNull()
  })

  it('a stale price and an open next step say so', async () => {
    const scene = fresh()
    const nwtl = scene.holdings.rows.find((r) => r.company.symbol === 'NWTL')!
    nwtl.price = { ...nwtl.price!, stale: true, as_of: '2026-11-18' }
    nwtl.tranches = { ...nwtl.tranches, next_open: true }
    renderApp('/trading/contrarian', { scene })
    const r = row(await holdingRows(), 'NWTL')
    expect(within(r).getByText('Price of 18 Nov')).toHaveAttribute('data-state', 'warning')
    expect(within(r).getByText('Step 2 open at $26.52 or less')).toBeInTheDocument()
  })

  it('a failing part says so in place and the others keep working', async () => {
    renderApp('/trading/contrarian', { handler: (r) => (r.path.endsWith('/holdings') ? { status: 500, body: { detail: 'x' } } : undefined) })
    expect(await screen.findByText("Couldn't load the holdings")).toBeInTheDocument()
    expect(screen.getByText("Couldn't load the summary")).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'Try again' }).length).toBeGreaterThan(0)
    expect(await screen.findByText(/Scanned 27 companies/)).toBeInTheDocument()
  })

  it('Present mode hides every amount and keeps percentages', async () => {
    renderApp('/trading/contrarian', { present: true })
    await holdingRows()
    await screen.findByText('Harbor Lane Foods cuts its guidance for 2027')
    expect(leakedAmounts(document.body)).toEqual([])
    expect(screen.getAllByText(/\+18.3/).length).toBeGreaterThan(0)
    expect(document.querySelectorAll('[data-masked]').length).toBeGreaterThanOrEqual(3)
    // a tap shows that one amount
    const stat = screen.getByTestId('stat-value')
    await userEvent.click(within(stat).getByRole('button', { name: /Hidden/ }))
    expect(stat).toHaveTextContent(/€\d/)
  })

  it('on a phone each holding is a row: the name shortens, the profit or loss does not', async () => {
    const restore = asPhone()
    try {
      renderApp('/trading/contrarian', { scene: withUnpriced(SCENES.showroom()) })
      const rows = await holdingRows()
      expect(rows).toHaveLength(6)
      expect(screen.queryByRole('table')).toBeNull()
      const nwtl = row(rows, 'NWTL')
      expect(nwtl.tagName).toBe('A')
      expect(nwtl).toHaveAttribute('href', '/trading/contrarian/company/NWTL')
      expect(within(nwtl).getByText('Northwind Tools, Inc.')).toHaveClass('truncate')
      expect(within(nwtl).getByText('+18.3%').closest('.shrink-0')).not.toBeNull()
      expect(within(nwtl).getByText('Weight 4%')).toBeInTheDocument()
      expect(within(nwtl).getByText('99% to go')).toBeInTheDocument()
      // a row with a button is not a link itself: its name is, and the button is its action
      const okvl = row(rows, 'OKVL')
      expect(okvl.tagName).toBe('LI')
      expect(within(okvl).getByRole('link', { name: 'Oakvale Instruments Ltd.' })).toHaveAttribute('href', '/trading/contrarian/company/OKVL')
      expect(within(okvl).getByRole('button', { name: 'Type a price' })).toBeInTheDocument()
      expect(within(row(rows, 'BWHL')).getByRole('button', { name: 'Record a sale' })).toBeInTheDocument()
      expect(screen.getByTestId('cash-row')).toHaveTextContent('Weight 63%')
    } finally {
      restore()
    }
  })

  it('pure helpers: sort, status, words', () => {
    const rows = SCENES.showroom().holdings.rows
    expect(sortHoldings(rows, 'sell').map((r) => r.company.symbol).slice(0, 3)).toEqual(['BWHL', 'CRSN', 'NWTL'])
    expect(sortHoldings(rows, 'pnl')[0]!.company.symbol).toBe('CRSN')
    const hlds = rows.find((r) => r.company.symbol === 'HLDS')!
    expect(rowChip(hlds)).toBe('thesis_check')
    expect(stepLine(hlds)).toBeNull()
    expect(stepLine({ ...hlds, tranches: { ...hlds.tranches, next_open: true } })).toBe('Step 2 open at $32.81 or less')
    expect(sellPointWords(rows.find((r) => r.company.symbol === 'NWTL')!)).toBe('99% to go, sell at $73.27')
    expect(sellPointWords(rows.find((r) => r.company.symbol === 'BWHL')!)).toBe('Sell point reached, sell at $146.54')
    expect(attentionWords({ kind: 'proposals', company: null, text: '1 target proposal' }, 'Harbor Lane Foods Co.')).toBe('Lower sell point proposed for Harbor Lane Foods Co.')
    expect(attentionWords({ kind: 'proposals', company: null, text: '2 target proposals' }, null)).toBe('2 lower sell points proposed.')
    expect(attentionWords({ kind: 'thesis_checks', company: null, text: '2 thesis checks' }, 'X')).toBe('2 thesis checks to resolve.')
    expect(attentionWords({ kind: 'risk', company: null, text: 'Sleeve D is paused' }, null)).toBe('Contrarian is paused.')
  })
})
