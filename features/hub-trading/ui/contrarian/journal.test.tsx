import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { SCENES, type MockRequest } from './mock'
import { leakedAmounts, renderApp } from './testing'
import type { Transaction } from './types'

const PATH = '/trading/contrarian/journal'
const journalPath = '/api/trading/contrarian/journal'

function base(): Transaction {
  return SCENES.showroom().journal.rows.find((r) => r.kind === 'buy')!
}

function journalOf(rows: Transaction[]) {
  return (req: MockRequest) => {
    if (req.method !== 'GET' || req.path !== journalPath) return undefined
    const limit = Number(req.query.get('limit') ?? 20)
    return { status: 200, body: { total: rows.length, limit, offset: 0, rows: rows.slice(0, limit) } }
  }
}

/** The button that opens an entry in place. */
const opener = (row: HTMLElement) => within(row).getAllByRole('button')[0]!

describe('Journal', () => {
  it('first load: the stat skeletons and 5 row skeletons', () => {
    renderApp(PATH)
    const results = screen.getByTestId('journal-results')
    expect(results.querySelectorAll('[data-first-load]')).toHaveLength(4)
    const rows = screen.getByTestId('journal-log').querySelector('[data-first-load]')!
    expect(rows.children).toHaveLength(5)
  })

  it('shows the results and the log grouped by day, with the closed sale result and lesson', async () => {
    renderApp(PATH)
    const results = await screen.findByTestId('journal-results')
    await waitFor(() => expect(within(results).getByText('1 of 1')).toBeInTheDocument())
    expect(within(results).getByRole('heading', { name: 'Results' })).toBeInTheDocument()
    expect(within(results).getByText('Closed positions')).toBeInTheDocument()
    expect(within(results).getByText('Too few trades to judge (1 so far).')).toBeInTheDocument()
    expect(within(results).getByText('406 days')).toBeInTheDocument()
    expect(within(results).getByText('+113.7%')).toHaveClass('text-in-ink')
    expect(within(results).getByText('No losses yet')).toBeInTheDocument()
    const rows = await screen.findAllByTestId('journal-row')
    expect(rows).toHaveLength(15)
    // the day groups: "16 Mar", a heading over that day's entries
    expect(screen.getByText(/^16\sMar$/).tagName).toBe('H2')
    const sale = rows.find((r) => r.textContent?.includes('Sale'))!
    expect(sale).toHaveTextContent('Trevin Chemicals Corp.')
    // the kind, the trade and its value are a meta line, not a dot-joined string
    expect(opener(sale)).toHaveTextContent(/Sale7\.1124 shares at \$58\.90€418\.92/)
    expect(sale).not.toHaveTextContent('·')
    expect(within(sale).getByTestId('closed-result')).toHaveTextContent('Result +113.7%, +€223 after 406 days.')
    expect(within(sale).getByTestId('closed-result')).toHaveClass('text-in-ink')
    expect(sale).toHaveTextContent('Lesson: Adding at the second level')
    // kinds read as words: "Add" is "Buy more"
    expect(rows.some((r) => r.textContent?.includes('Buy more'))).toBe(true)
    expect(screen.getAllByText('Add a note')).toHaveLength(1)
    expect(document.title).toBe('Journal · Contrarian · Home Hub')
  })

  it('chips filter on the server without unmounting the log; exactly one is checked', async () => {
    const { requests } = renderApp(PATH)
    await screen.findAllByTestId('journal-row')
    const log = screen.getByTestId('journal-log')
    expect(screen.getByRole('radiogroup', { name: 'Show' })).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('chip-buys'))
    await waitFor(() => expect(screen.getAllByTestId('journal-row').every((r) => /Buy/.test(r.textContent ?? ''))).toBe(true))
    expect(screen.getByTestId('journal-log')).toBe(log)
    expect(log.querySelector('[data-first-load]')).toBeNull()
    expect(requests.some((r) => r.path === journalPath && r.query.get('kind') === 'buys')).toBe(true)
    const checked = screen.getAllByRole('radio', { checked: true })
    expect(checked).toHaveLength(1)
    expect(checked[0]).toHaveTextContent('Buys')
    expect(checked[0]).toHaveAttribute('data-testid', 'chip-buys')
  })

  it('search filters loaded rows; no match offers Clear filters', async () => {
    renderApp(PATH)
    await screen.findAllByTestId('journal-row')
    const search = screen.getByRole('searchbox', { name: 'Search the journal' })
    expect(search).toHaveAttribute('placeholder', 'Company, reason or lesson')
    await userEvent.type(search, 'trev')
    expect(screen.getAllByTestId('journal-row')).toHaveLength(3)
    await userEvent.clear(search)
    await userEvent.type(search, 'second')
    expect(screen.getAllByTestId('journal-row')).toHaveLength(1)
    await userEvent.type(search, 'z')
    expect(screen.getByTestId('journal-empty')).toHaveTextContent('No records match')
    await userEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(screen.getAllByTestId('journal-row')).toHaveLength(15)
    expect(search).toHaveValue('')
  })

  it('empty: the title and its body, no results section; Lessons empty', async () => {
    renderApp(PATH, { scene: SCENES.empty() })
    const empty = await screen.findByTestId('journal-empty')
    expect(within(empty).getByText('Nothing recorded yet')).toBeInTheDocument()
    expect(within(empty).getByText('Every buy and sale you record appears here with your reasoning.')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByTestId('journal-results')).toBeNull())
    await userEvent.click(screen.getByTestId('chip-lessons'))
    expect(await screen.findByText('No closed positions yet')).toBeInTheDocument()
    expect(screen.getByTestId('journal-empty')).toHaveTextContent('No closed positions yet')
  })

  it('partial: the log loads without the stats, and the other way round', async () => {
    renderApp(PATH, { handler: (r) => (r.path.endsWith('/journal/stats') ? { status: 500, body: {} } : undefined) })
    expect(await screen.findByText("Couldn't load the results")).toBeInTheDocument()
    expect(within(screen.getByTestId('journal-results')).getByRole('button', { name: 'Try again' })).toBeInTheDocument()
    expect(await screen.findAllByTestId('journal-row')).toHaveLength(15)
  })

  it('partial: the stats load without the log', async () => {
    renderApp(PATH, { handler: (r) => (r.path === journalPath ? { status: 500, body: {} } : undefined) })
    expect(await screen.findByText("Couldn't load the journal")).toBeInTheDocument()
    expect(await screen.findByText('1 of 1')).toBeInTheDocument()
  })

  it('rule breaks get a warning badge; a void row is struck with its reason', async () => {
    const broke: Transaction = {
      ...base(),
      id: 101,
      checklist: [
        { item: 3, answer: 'yes' },
        { item: 4, answer: 'no' },
        { item: 5, answer: 'not_sure' },
      ],
      rule_breaks: ['outside_plan:size'],
    }
    const voided: Transaction = { ...base(), id: 102, void: true, voided_reason: 'Wrong price typed' }
    renderApp(PATH, { handler: journalOf([broke, voided]) })
    const [a, b] = await screen.findAllByTestId('journal-row')
    expect(a).toHaveTextContent('Against checklist: 4, 5')
    expect(within(a!).getByText('Outside the plan')).toHaveAttribute('data-state', 'warning')
    expect(within(a!).getByText('Against checklist: 4, 5')).toHaveAttribute('data-state', 'warning')
    expect(b).toHaveAttribute('data-void', 'true')
    expect(b).toHaveTextContent('Corrected: Wrong price typed')
    expect(b).not.toHaveTextContent('Outside the plan')
    expect(within(b!).getByText(voided.company!.name)).toHaveClass('line-through')
  })

  it('an entry opens in place: the reasoning and "Open the record" are in the opened part', async () => {
    renderApp(PATH)
    const rows = await screen.findAllByTestId('journal-row')
    const buy = rows.find((r) => r.textContent?.includes('Northwind') && r.textContent.includes('Buy'))!
    const open = opener(buy)
    expect(open).toHaveAttribute('aria-expanded', 'false')
    // closed content is not in the page, and the opening button holds no other button
    expect(within(buy).queryByRole('button', { name: 'Open the record' })).toBeNull()
    expect(within(buy).queryByText('Crashed quality, the fear is overblown')).toBeNull()
    expect(within(open).queryAllByRole('button')).toHaveLength(0)
    await userEvent.click(open)
    expect(open).toHaveAttribute('aria-expanded', 'true')
    expect(within(buy).getByText('Crashed quality, the fear is overblown')).toBeInTheDocument()
    expect(within(buy).getByRole('button', { name: 'Open the record' })).toBeInTheDocument()
    // several entries may be open at once
    const other = rows.find((r) => r !== buy && r.textContent?.includes('Sale'))!
    await userEvent.click(opener(other))
    expect(opener(buy)).toHaveAttribute('aria-expanded', 'true')
    expect(opener(other)).toHaveAttribute('aria-expanded', 'true')
  })

  it('a note shows its text under the title', async () => {
    renderApp(PATH)
    const rows = await screen.findAllByTestId('journal-row')
    const note = rows.find((r) => r.textContent?.includes('keeping a third in cash'))!
    expect(opener(note)).toHaveTextContent(/^Note/)
  })

  it('long reasoning: open the entry, then "Show all" and "Show fewer"', async () => {
    const long: Transaction = { ...base(), id: 103, reasoning: 'A long reason. '.repeat(20) }
    renderApp(PATH, { handler: journalOf([long]) })
    const [row] = await screen.findAllByTestId('journal-row')
    expect(screen.queryByRole('button', { name: 'Show all' })).toBeNull()
    await userEvent.click(opener(row!))
    const toggle = screen.getByRole('button', { name: 'Show all' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    const reasoning = document.getElementById(toggle.getAttribute('aria-controls')!)!
    expect(reasoning).toHaveClass('line-clamp-2')
    await userEvent.click(toggle)
    expect(screen.getByRole('button', { name: 'Show fewer' })).toHaveAttribute('aria-expanded', 'true')
    expect(reasoning).not.toHaveClass('line-clamp-2')
  })

  it('20 rows, then "Show 20 more"', async () => {
    const rows = Array.from({ length: 25 }, (_, i) => ({ ...base(), id: 200 + i }))
    const { requests } = renderApp(PATH, { handler: journalOf(rows) })
    expect(await screen.findAllByTestId('journal-row')).toHaveLength(20)
    await userEvent.click(screen.getByRole('button', { name: 'Show 20 more' }))
    await waitFor(() => expect(screen.getAllByTestId('journal-row')).toHaveLength(25))
    expect(requests.some((r) => r.path === journalPath && r.query.get('limit') === '40')).toBe(true)
    expect(screen.queryByRole('button', { name: 'Show 20 more' })).toBeNull()
  })

  it('Present mode hides every amount and quantity', async () => {
    renderApp(PATH, { present: true })
    const rows = await screen.findAllByTestId('journal-row')
    await screen.findByText('1 of 1')
    expect(document.querySelectorAll('[data-masked]').length).toBeGreaterThan(0)
    expect(leakedAmounts(document.body)).toEqual([])
    // an opened entry and the record dialog leak nothing either
    const sale = rows.find((r) => r.textContent?.includes('Sale'))!
    await userEvent.click(opener(sale))
    await userEvent.click(within(sale).getByRole('button', { name: 'Open the record' }))
    await screen.findByRole('dialog')
    expect(leakedAmounts(document.body)).toEqual([])
  })

  it('Present mode hides a reasoning that holds an amount whole', async () => {
    const withAmount: Transaction = { ...base(), id: 104, reasoning: 'Put €500 in after the 10-Q.' }
    renderApp(PATH, { handler: journalOf([withAmount]), present: true })
    const [row] = await screen.findAllByTestId('journal-row')
    await userEvent.click(opener(row!))
    expect(row).not.toHaveTextContent('after the 10-Q')
    expect(leakedAmounts(row!)).toEqual([])
  })

  it('"Open the record" opens the record; Correct this record posts a correction', async () => {
    const { requests } = renderApp(PATH)
    const rows = await screen.findAllByTestId('journal-row')
    const sale = rows.find((r) => r.textContent?.includes('Sale'))!
    await userEvent.click(opener(sale))
    const button = within(sale).getByRole('button', { name: 'Open the record' })
    await userEvent.click(button)
    const dialog = await screen.findByTestId('record-view')
    expect(dialog).toHaveAttribute('role', 'dialog')
    expect(dialog).toHaveAccessibleName('Sale of TRVN, 16 Mar')
    expect(within(dialog).getByText('Adding at the second level was the right call: the fear passed within a year.')).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Correct this record' }))
    await userEvent.type(within(dialog).getByLabelText('Why the correction'), 'Typo')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save correction' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    const post = requests.find((r) => r.method === 'POST')!
    expect(post.path).toBe('/api/trading/contrarian/transactions/4/correct')
    expect(post.body).toMatchObject({ reason: 'Typo', record: { kind: 'sell', company_id: 27, price: 58.9, sale_reason: 'sell_point' } })
    await waitFor(() => expect(document.querySelector('[data-toaster]')).toHaveTextContent('Record corrected'))
  })

  it('closing the record dialog gives focus back to "Open the record"', async () => {
    renderApp(PATH)
    const rows = await screen.findAllByTestId('journal-row')
    const sale = rows.find((r) => r.textContent?.includes('Sale'))!
    await userEvent.click(opener(sale))
    const button = within(sale).getByRole('button', { name: 'Open the record' })
    await userEvent.click(button)
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(within(dialog).getAllByRole('button', { name: 'Close' })[0]!)
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await waitFor(() => expect(button).toHaveFocus())
  })

  it('Add a note opens the note dialog', async () => {
    renderApp(PATH)
    await userEvent.click(screen.getByRole('button', { name: 'Add a note' }))
    expect(await screen.findByRole('dialog', { name: 'Add a note' })).toBeInTheDocument()
  })
})
