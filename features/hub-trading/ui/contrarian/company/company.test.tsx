// The Company page (8.5) on the showroom scene: header, ladder, sections, the
// charts of Fair value and Business, the two
// confirm dialogs, states and Present mode.
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { SCENES, type Scene } from '../mock'
import { currentUrl, leakedAmounts, renderApp } from '../testing'
import type { OverrideRow, ValuationVersion } from '../types'
import { ladderMarks, placeLabels } from './ladder'

// The page renders the whole app with its dialogs; the first render of a file is slow in jsdom.
vi.setConfig({ testTimeout: 15_000 })

const P = '/api/trading/contrarian'
const page = (symbol: string, s = '') => `/trading/contrarian/company/${symbol}${s}`
const nbsp = (t: string | null | undefined) => (t ?? '').replace(/[\u00a0\u202f]/g, ' ')

function notValued(): Scene {
  const s = SCENES.showroom()
  const d = s.companies[7]!
  d.valuation.status = 'not_valued'
  d.valuation.missing = ['revenue for 2022']
  d.valuation.current = null
  Object.assign(d.levels, { buy_price: null, fair_cons: null, fair_base: null, near_target: null, sell_point: null })
  d.levels.stop = 20
  return s
}

/** HLDS with two fair-value versions: sell point 90 then 80, conservative value 50 then 45. */
function twoVersions(): Scene {
  const s = SCENES.showroom()
  const first = s.valuations[3]!.rows[0]!
  const version = (no: number, at: string, sell: number, cons: number, trigger: string): ValuationVersion => ({
    ...first,
    id: 100 + no,
    version_no: no,
    created_at: at,
    sell_point: sell,
    fair_base: sell,
    fair_cons: cons,
    trigger,
  })
  s.valuations[3] = { rows: [version(2, '2025-06-01T00:00:00Z', 80, 45, 'override'), version(1, '2025-01-01T00:00:00Z', 90, 50, 'initial')] }
  return s
}

/** HLDS with one input of the owner: a risk discount of 10%. */
function withInput(): Scene {
  const s = SCENES.showroom()
  const input: OverrideRow = {
    id: 9,
    field: 'risk_discount',
    value: 0.1,
    reason: 'Guidance cut, one weak quarter',
    source_url: 'https://news.example/hlds-guidance',
    applies_until: 'cleared',
    created_by: '1',
    created_at: '2026-11-24T08:00:00Z',
    cleared_at: null,
    cleared_by: null,
  }
  s.companies[3]!.overrides = [input]
  return s
}

/** HLDS whose last 12 months have no end date and $1.3B of revenue. */
function ttmRevenue(): Scene {
  const s = SCENES.showroom()
  const ttm = s.companies[3]!.financials.ttm!
  ttm.end = ''
  ttm.revenue = 1_300_000_000
  return s
}

describe('Company: header and ladder', () => {
  it('is its own page: the name as the h1, the meta line, one primary, back to Holdings, no Contrarian tabs', async () => {
    renderApp(page('HLDS'))
    await screen.findByTestId('company-header', undefined, { timeout: 4000 })
    expect(screen.getByRole('heading', { level: 1, name: 'Harbor Lane Foods Co.' })).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    const header = screen.getByTestId('company-header')
    expect(within(header).getByText('HLDS')).toBeInTheDocument()
    expect(within(header).getByText('NYSE')).toBeInTheDocument()
    expect(within(header).getByText('Held')).toBeInTheDocument()
    expect(nbsp(screen.getByTestId('header-price').textContent)).toBe('$34.10')
    expect(screen.getByTestId('price-day')).toHaveTextContent('20 Nov')
    expect(screen.getByTestId('primary-action')).toHaveTextContent('Record a buy')
    expect(screen.getByRole('link', { name: 'Back to Holdings' })).toHaveAttribute('href', '/trading/contrarian')
    expect(screen.queryByRole('navigation', { name: 'Contrarian' })).toBeNull()
    expect(screen.queryByTestId('scanner-line')).toBeNull()
    await waitFor(() => expect(document.title).toBe('Harbor Lane Foods Co. · Contrarian · Home Hub'))
  })

  it('actions in order: the primary, the More menu, then Present mode last; no Watch on a held company', async () => {
    renderApp(page('HLDS'))
    const primary = await screen.findByTestId('primary-action')
    const more = screen.getByTestId('company-more')
    const present = screen.getByTestId('present-toggle')
    expect(screen.queryByTestId('watch-toggle')).toBeNull()
    expect(primary.compareDocumentPosition(more) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(more.compareDocumentPosition(present) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(document.querySelectorAll('[data-page] [data-variant="primary"]')).toHaveLength(1)
  })

  it('a sell signal on a held company makes Record a sale the primary action', async () => {
    renderApp(page('BWHL'))
    expect(await screen.findByTestId('primary-action')).toHaveTextContent('Record a sale')
    expect(within(screen.getByTestId('company-header')).getByText('Sell point reached')).toBeInTheDocument()
  })

  it('the ladder names every level and the price, in a role=img and a list', async () => {
    renderApp(page('HLDS'))
    const ladder = await screen.findByTestId('ladder')
    const img = within(ladder).getByRole('img')
    const label = nbsp(img.getAttribute('aria-label'))
    for (const words of ['The price is $34.10', 'Stop $21.23', 'Buy price $40.32', 'Conservative value $47.44', 'Near target $82.43', 'Sell point $91.59', '5-year high $85.25']) expect(label).toContain(words)
    const list = within(ladder).getByRole('list', { name: 'Levels' })
    expect(within(list).getAllByRole('listitem')).toHaveLength(7)
    expect(screen.getByText('The price assumes earnings fall 6.7% a year for 5 years.')).toBeInTheDocument()
    expect(ladder.className).toContain('h-[168px]')
  })

  it('labels that would overlap go to different lanes', () => {
    const marks = ladderMarks(SCENES.showroom().companies[3]!)
    const placed = placeLabels(marks, 15, 100, 800)
    for (const a of placed)
      for (const b of placed) {
        if (a === b || a.lane !== b.lane) continue
        expect(a.left + a.w <= b.left || b.left + b.w <= a.left).toBe(true)
      }
  })

  it('not valued: price and stop only, the reason, and Set fair values by hand', async () => {
    renderApp(page('MRDN'), { scene: notValued() })
    const ladder = await screen.findByTestId('ladder')
    expect(screen.getByTestId('not-valued')).toHaveTextContent('No fair value yet: revenue for 2022 is missing from the filings.')
    expect(within(within(ladder).getByRole('list', { name: 'Levels' })).getAllByRole('listitem')).toHaveLength(2)
    await userEvent.click(screen.getByRole('button', { name: 'Set fair values by hand' }))
    expect(await screen.findByRole('dialog', { name: 'Change an input: MRDN' })).toBeInTheDocument()
  })

  it('not valued: the Fair value section says so and offers Set fair values by hand', async () => {
    renderApp(page('MRDN', '?s=fair-value'), { scene: notValued() })
    const worked = await screen.findByTestId('worked-block')
    expect(within(worked).getByText('No fair value yet')).toBeInTheDocument()
    expect(worked).toHaveTextContent('No fair value yet: revenue for 2022 is missing from the filings.')
    await userEvent.click(within(worked).getByRole('button', { name: 'Set fair values by hand' }))
    expect(await screen.findByRole('dialog', { name: 'Change an input: MRDN' })).toBeInTheDocument()
  })

  it('unknown symbol: the page No such company with the back link and Go to Holdings', async () => {
    renderApp(page('NOPE'))
    expect(await screen.findByRole('heading', { level: 1, name: 'No such company' })).toBeInTheDocument()
    expect(screen.getByTestId('no-company')).toHaveTextContent('It may have left the scanner, or the link is wrong.')
    expect(screen.getByRole('link', { name: 'Back to Holdings' })).toHaveAttribute('href', '/trading/contrarian')
    expect(screen.getByRole('link', { name: 'Go to Holdings' })).toHaveAttribute('href', '/trading/contrarian')
  })

  it('the first load shows the header line, a 168 px ladder skeleton and a section skeleton', async () => {
    renderApp(page('HLDS'))
    expect(screen.getByTestId('header-skeleton')).toBeInTheDocument()
    expect(screen.getByTestId('ladder-skeleton').className).toContain('h-[168px]')
    expect(screen.getByTestId('section-skeleton')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to Holdings' })).toBeInTheDocument()
    await screen.findByTestId('ladder')
    expect(document.querySelectorAll('[data-first-load]').length).toBe(0)
  })

  it('a failed company load says so with Try again, and keeps the back link', async () => {
    renderApp(page('HLDS'), { handler: (r) => (r.path === `${P}/companies/3` ? { status: 500, body: {} } : undefined) })
    expect(await screen.findByText("Couldn't load the company")).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to Holdings' })).toBeInTheDocument()
  })
})

describe('Company: actions', () => {
  it('Watch is optimistic and changes back on failure', async () => {
    const { requests } = renderApp(page('MRDN'), { handler: (r) => (r.method === 'PATCH' ? { status: 500, body: {} } : undefined) })
    const button = await screen.findByTestId('watch-toggle')
    expect(button).toHaveTextContent('Watching')
    expect(button).not.toHaveAttribute('aria-pressed')
    await userEvent.click(button)
    expect(await screen.findByText("Couldn't save. Changed back.")).toBeInTheDocument()
    expect(screen.getByTestId('watch-toggle')).toHaveTextContent('Watching')
    expect(requests.find((r) => r.method === 'PATCH')).toMatchObject({ path: `${P}/companies/7`, body: { watch: false } })
  })

  it('Watch turns at once, says so in a toast and keeps what the server says', async () => {
    const scene = SCENES.showroom()
    let patched = false
    const { requests } = renderApp(page('MRDN'), {
      scene,
      handler: (r) => {
        if (r.method === 'PATCH') patched = true
        if (!patched || r.method !== 'GET' || r.path !== `${P}/companies/7`) return undefined
        const d = scene.companies[7]!
        return { status: 200, body: { ...d, company: { ...d.company, tracking: 'scanner' } } }
      },
    })
    await userEvent.click(await screen.findByTestId('watch-toggle'))
    expect(await screen.findByText('Stopped watching MRDN')).toBeInTheDocument()
    expect(requests.find((r) => r.method === 'PATCH')).toMatchObject({ path: `${P}/companies/7`, body: { watch: false } })
    await waitFor(() => expect(screen.getByTestId('watch-toggle').textContent).toBe('Watch'))
    expect(screen.getByTestId('watch-toggle').textContent).toBe('Watch')
  })

  it('the More menu opens Type a price, and has the research note disabled with its reason when off', async () => {
    renderApp(page('HLDS'))
    await userEvent.click(await screen.findByRole('button', { name: 'More for HLDS' }))
    const research = screen.getByRole('menuitem', { name: /^Ask for a research note/ })
    expect(research).toHaveAttribute('aria-disabled', 'true')
    expect(research).toHaveTextContent('Turned off in the settings')
    await userEvent.click(screen.getByRole('menuitem', { name: 'Type a price' }))
    expect(await screen.findByRole('dialog', { name: 'Type a price for HLDS' })).toBeInTheDocument()
  })

  it('Refresh moved into the More menu and refetches the company', async () => {
    const { requests } = renderApp(page('HLDS'))
    await userEvent.click(await screen.findByRole('button', { name: 'More for HLDS' }))
    const items = screen.getAllByRole('menuitem').map((m) => m.textContent)
    expect(items[0]).toBe('Refresh')
    const before = requests.filter((r) => r.method === 'GET' && r.path === `${P}/companies/3`).length
    await userEvent.click(screen.getByRole('menuitem', { name: 'Refresh' }))
    await waitFor(() => expect(requests.filter((r) => r.method === 'GET' && r.path === `${P}/companies/3`).length).toBeGreaterThan(before))
  })

  it('the More menu opens Record a split and Edit names and keywords', async () => {
    renderApp(page('HLDS'))
    await userEvent.click(await screen.findByRole('button', { name: 'More for HLDS' }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Record a split' }))
    expect(await screen.findByRole('dialog', { name: 'Record a split: HLDS' })).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    await userEvent.click(screen.getByRole('button', { name: 'More for HLDS' }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Edit names and keywords' }))
    expect(await screen.findByRole('dialog', { name: 'Edit names and keywords: HLDS' })).toBeInTheDocument()
  })
})

describe('Company: sections', () => {
  it('thesis is the default; switching keeps the header and the ladder in place', async () => {
    renderApp(page('HLDS'))
    const ladder = await screen.findByTestId('ladder')
    const header = screen.getByTestId('company-header')
    const tabs = screen.getByRole('tablist', { name: 'Company sections' })
    expect(within(tabs).getByRole('tab', { name: 'Thesis' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByTestId('thesis-block')).toHaveTextContent('One weak quarter and a sector sell-off.')
    await userEvent.click(within(tabs).getByRole('tab', { name: 'Fair value' }))
    expect(currentUrl()).toBe('/trading/contrarian/company/HLDS?s=fair-value')
    expect(await screen.findByTestId('worked-block')).toBeInTheDocument()
    expect(screen.getByTestId('ladder')).toBe(ladder)
    expect(screen.getByTestId('company-header')).toBe(header)
    expect(within(tabs).getByRole('tab', { name: 'Fair value' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.queryByTestId('thesis-block')).toBeNull()
  })

  it('a deep link opens its section; the thesis versions button opens the Journal section', async () => {
    renderApp(page('HLDS', '?s=news'))
    expect(await screen.findByRole('tab', { name: 'News' })).toHaveAttribute('aria-selected', 'true')
    await userEvent.click(screen.getByRole('tab', { name: 'Thesis' }))
    expect(currentUrl()).toBe('/trading/contrarian/company/HLDS')
    await userEvent.click(within(screen.getByTestId('thesis-block')).getByRole('button', { name: '1 version' }))
    expect(currentUrl()).toBe('/trading/contrarian/company/HLDS?s=journal')
    expect(await screen.findByTestId('journal-block')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Journal' })).toHaveAttribute('aria-selected', 'true')
  })

  it('needs you: Resolve opens the thesis check, Review the proposal', async () => {
    renderApp(page('HLDS'))
    const block = await screen.findByTestId('decisions-block')
    expect(within(block).getByRole('heading', { name: 'Needs you' })).toBeInTheDocument()
    expect(block).toHaveTextContent('Thesis check: guidance cut. 1 major story, 23 Nov.')
    await userEvent.click(within(block).getByRole('button', { name: 'Resolve the thesis check: guidance cut' }))
    expect(await screen.findByRole('dialog', { name: 'Resolve the thesis check: HLDS' })).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    await userEvent.click(within(block).getByRole('button', { name: 'Review the proposal' }))
    expect(await screen.findByRole('dialog', { name: 'Review the proposal: HLDS' })).toBeInTheDocument()
  })

  it('position: the filled step and the closed next one with its reason', async () => {
    renderApp(page('HLDS'))
    expect(nbsp((await screen.findByTestId('tranche-1')).textContent)).toContain('filled 15 Jun at $38.60')
    await waitFor(() => expect(nbsp(screen.getByTestId('tranche-2').textContent)).toContain('at $32.81 or less: closed, a major thesis check is open'))
  })

  it('not held: Plan a buy with sizes, stop and the risk decision; no thesis yet', async () => {
    renderApp(page('MRDN'))
    const block = await screen.findByTestId('position-block')
    expect(within(block).getByRole('heading', { name: 'Plan a buy' })).toBeInTheDocument()
    expect(within(block).getByTestId('plan-decision')).not.toBeEmptyDOMElement()
    const empty = screen.getByTestId('no-thesis')
    expect(within(empty).getByText('No thesis yet')).toBeInTheDocument()
    expect(empty).toHaveTextContent('Write down the fear and why you think it is overblown.')
    await userEvent.click(screen.getByRole('button', { name: 'Write the thesis' }))
    expect(await screen.findByRole('dialog', { name: 'Write the thesis for MRDN' })).toBeInTheDocument()
  })

  it('thesis: Edit the thesis opens the dialog', async () => {
    renderApp(page('HLDS'))
    await userEvent.click(within(await screen.findByTestId('thesis-block')).getByRole('button', { name: 'Edit the thesis' }))
    expect(await screen.findByRole('dialog', { name: 'Edit the thesis for HLDS' })).toBeInTheDocument()
  })

  it('fair value: the table, the formulas behind the disclosure and the history', async () => {
    renderApp(page('HLDS', '?s=fair-value'))
    const worked = await screen.findByTestId('worked-block')
    expect(within(worked).getByRole('row', { name: /Fair value/ })).toHaveTextContent('$47.44$91.59')
    await userEvent.click(within(worked).getByRole('button', { name: 'How is this worked out?' }))
    expect(within(worked).getByText('Revenue (last 12 months)')).toBeInTheDocument()
    expect(await screen.findByTestId('fair-value-chart')).toBeInTheDocument()
    expect(within(await screen.findByTestId('versions')).getAllByRole('listitem')).toHaveLength(1)
    await userEvent.click(screen.getByRole('button', { name: 'Change an input' }))
    expect(await screen.findByRole('dialog', { name: 'Change an input: HLDS' })).toBeInTheDocument()
  })

  it('fair value chart: direct labels, a mark per version, the readout on the arrow keys, two tables and the years', async () => {
    renderApp(page('HLDS', '?s=fair-value'), { scene: twoVersions() })
    const chart = await screen.findByTestId('fair-value-chart')
    await waitFor(() => expect(within(chart).getAllByTestId('fair-step')).toHaveLength(2))
    expect(nbsp(within(chart).getByTestId('direct-sell').textContent)).toBe('Sell point $80.00')
    expect(nbsp(within(chart).getByTestId('direct-cons').textContent)).toBe('Conservative value $45.00')
    const readout = within(chart).getByTestId('chart-readout')
    const atRest = nbsp(readout.textContent)
    expect(atRest).toContain('Sell point $80.00')
    const stop = within(chart)
      .getAllByRole('img')
      .find((el) => el.tabIndex === 0)!
    act(() => stop.focus())
    fireEvent.keyDown(stop, { key: 'ArrowLeft' })
    await waitFor(() => expect(nbsp(within(chart).getByTestId('chart-readout').textContent)).not.toBe(atRest))
    const versions = screen.getByRole('table', { name: 'Fair-value versions' })
    expect(within(versions).getAllByRole('row')).toHaveLength(3)
    expect(screen.getByRole('table', { name: 'Price, last weekly close of each month' })).toBeInTheDocument()
    const years = within(chart)
      .getAllByTestId('year-label')
      .map((t) => t.textContent)
    expect(years.length).toBeGreaterThan(1)
    expect(new Set(years).size).toBe(years.length)
    for (const y of years) expect(y).toMatch(/^20(2[1-6])$/)
    expect([...years].sort()).toEqual(years)
  })

  it('fair value: Clear asks first; Cancel leaves the input, Clear input removes it', async () => {
    const { requests } = renderApp(page('HLDS', '?s=fair-value'), { scene: withInput() })
    const inputs = await screen.findByTestId('inputs-block')
    expect(within(inputs).getByText('Risk discount 10%')).toBeInTheDocument()
    await userEvent.click(within(inputs).getByRole('button', { name: 'Clear risk discount' }))
    let dialog = await screen.findByRole('alertdialog', { name: 'Clear the risk discount?' })
    expect(dialog).toHaveTextContent('The fair values are worked out again without it.')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(requests.some((r) => r.method === 'DELETE')).toBe(false)
    expect(within(inputs).getByText('Risk discount 10%')).toBeInTheDocument()
    await userEvent.click(within(inputs).getByRole('button', { name: 'Clear risk discount' }))
    dialog = await screen.findByRole('alertdialog', { name: 'Clear the risk discount?' })
    await userEvent.click(within(dialog).getByRole('button', { name: 'Clear input' }))
    expect(within(inputs).queryByText('Risk discount 10%')).toBeNull()
    await waitFor(() => expect(requests.some((r) => r.method === 'DELETE' && r.path.startsWith(`${P}/companies/3/overrides/9`))).toBe(true))
    expect(await screen.findByText('Input cleared')).toBeInTheDocument()
  })

  it('business: three column charts with the last 12 months, the balance sheet and the screen in words', async () => {
    renderApp(page('HLDS', '?s=business'))
    const revenue = await screen.findByTestId('column-chart-Revenue')
    expect(screen.getByTestId('column-chart-Earnings, smoothed')).toBeInTheDocument()
    expect(screen.getByTestId('column-chart-Free cash flow')).toBeInTheDocument()
    expect(within(revenue).getByText('12 mo')).toBeInTheDocument()
    expect(within(revenue).getAllByTestId('column').length).toBe(11)
    const screenBlock = screen.getByTestId('screen-block')
    expect(screenBlock).toHaveTextContent(/^The screen\s*Back to its 2018 price, with 2\.2 times the revenue\./)
    expect(screenBlock).not.toHaveTextContent('·')
    expect(within(screenBlock).getAllByText(/^(Pass|Fail)$/).length).toBeGreaterThan(0)
    expect(screenBlock).not.toHaveTextContent(/\d\.\d+ %/)
    expect(screen.getByTestId('balance-block')).toHaveTextContent('Net debt, in years of operating profit')
    expect(screen.getByTestId('balance-block')).toHaveTextContent('80 million')
    expect(screen.getByTestId('share-trend')).toHaveTextContent('Down 1% a year: buybacks')
  })

  it('business: the readout names the last 12 months at rest', async () => {
    renderApp(page('HLDS', '?s=business'), { scene: ttmRevenue() })
    const revenue = await screen.findByTestId('column-chart-Revenue')
    expect(nbsp(within(revenue).getByTestId('chart-readout').textContent)).toContain('Last 12 months: $1.3B')
    expect(within(revenue).getByText('12 mo')).toBeInTheDocument()
  })

  it('news: About by default, Filings empty, and Not about this company asks first', async () => {
    const { requests } = renderApp(page('HLDS', '?s=news'))
    const link = await screen.findByRole('link', { name: /^Harbor Lane Foods cuts its guidance for 2027/ })
    expect(link).toHaveAttribute('target', '_blank')
    expect(link.getAttribute('rel')).toContain('noreferrer')
    expect(screen.getByRole('radio', { name: 'About' })).toHaveAttribute('aria-checked', 'true')
    await userEvent.click(screen.getByRole('radio', { name: 'Filings' }))
    expect(screen.getByTestId('no-news')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('radio', { name: 'About' }))
    await userEvent.click(screen.getByRole('button', { name: /^More for: Harbor Lane/ }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Not about this company' }))
    const dialog = await screen.findByRole('alertdialog', { name: 'Not about HLDS?' })
    expect(dialog).toHaveTextContent('This story stops counting for HLDS.')
    expect(requests.some((r) => r.method === 'POST' && r.path === `${P}/company-news/1/dismiss`)).toBe(false)
    await userEvent.click(within(dialog).getByRole('button', { name: 'Not about HLDS' }))
    expect(screen.getByTestId('no-news')).toHaveTextContent('No stories about this company in the last 30 days')
    await waitFor(() => expect(requests.some((r) => r.method === 'POST' && r.path === `${P}/company-news/1/dismiss`)).toBe(true))
    expect(await screen.findByText('Marked as not about HLDS')).toBeInTheDocument()
  })

  it('news: Cancel in the confirm keeps the story', async () => {
    const { requests } = renderApp(page('HLDS', '?s=news'))
    await userEvent.click(await screen.findByRole('button', { name: /^More for: Harbor Lane/ }))
    await userEvent.click(screen.getByRole('menuitem', { name: 'Not about this company' }))
    await userEvent.click(within(await screen.findByRole('alertdialog', { name: 'Not about HLDS?' })).getByRole('button', { name: 'Cancel' }))
    expect(screen.getByRole('link', { name: /^Harbor Lane Foods cuts its guidance for 2027/ })).toBeInTheDocument()
    expect(requests.some((r) => r.method === 'POST')).toBe(false)
  })

  it('journal: the records and Add a note', async () => {
    renderApp(page('HLDS', '?s=journal'))
    expect((await screen.findAllByTestId('journal-row')).length).toBeGreaterThan(0)
    await userEvent.click(screen.getByRole('button', { name: 'Add a note' }))
    expect(await screen.findByRole('dialog', { name: 'Add a note: HLDS' })).toBeInTheDocument()
  })

  it('journal: an entry opens in place and its record opens in the record dialog', async () => {
    renderApp(page('HLDS', '?s=journal'))
    const row = (await screen.findAllByTestId('journal-row'))[0]!
    const opener = row.querySelector<HTMLButtonElement>('button[aria-expanded]')!
    expect(opener.querySelector('button')).toBeNull()
    await userEvent.click(opener)
    expect(opener).toHaveAttribute('aria-expanded', 'true')
    const open = await within(row).findByRole('button', { name: 'Open the record' })
    await userEvent.click(open)
    expect(await screen.findByTestId('record-view')).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(open).toHaveFocus())
  })
})

describe('Company: Present mode', () => {
  for (const s of ['', '?s=journal', '?s=fair-value', '?s=business']) {
    it(`leaks no amount on ${s || 'thesis'} (held)`, async () => {
      renderApp(page('HLDS', s), { present: true })
      await screen.findByTestId('ladder')
      await new Promise((r) => setTimeout(r, 50))
      expect(leakedAmounts(document.body)).toEqual([])
      expect(screen.getByTestId('ladder')).toHaveTextContent('$34.10')
    })
  }

  it('leaks no amount in the buy plan of a company not held', async () => {
    renderApp(page('MRDN'), { present: true })
    await screen.findByTestId('plan-decision')
    expect(leakedAmounts(document.body)).toEqual([])
  })
})
