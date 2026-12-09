import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { SCENES } from '../mock'
import { leakedAmounts, renderWith } from '../testing'
import { holdsAmount } from '../words'
import { RecordViewDialog, kindOf, recordTitle, ruleBreaks } from './record-view'

const scene = SCENES.showroom()
const sale = scene.journal.rows.find((r) => r.kind === 'sell')!
const note = scene.journal.rows.find((r) => r.kind === 'note')!
const cash = scene.journal.rows.find((r) => r.kind === 'cash_in')!
const closed = scene.stats.closed[0]!

describe('Record view', () => {
  it('shows the record read-only as facts with its result and lesson', () => {
    renderWith(<RecordViewDialog open onOpenChange={vi.fn()} record={sale} closed={closed} />)
    const dialog = screen.getByRole('dialog', { name: 'Sale of TRVN, 16 Mar' })
    expect(dialog).toHaveAttribute('data-testid', 'record-view')
    expect(dialog).toHaveTextContent('Trevin Chemicals Corp.')
    expect(dialog).toHaveTextContent('Sell point reached')
    expect(within(dialog).getByTestId('closed-result')).toHaveTextContent('+113.7%, +€223 after 406 days')
    expect(within(dialog).queryByRole('textbox')).toBeNull()
    // the facts are a list of label and value, the whole trade value in its own row
    const facts = dialog.querySelector('dl')!
    const value = within(facts).getByText('Value').nextElementSibling!
    expect(value).toHaveTextContent('€418.92')
    expect(value.querySelector('.whitespace-nowrap')).toBeNull()
    expect(within(facts).getByText('Shares').nextElementSibling).toHaveTextContent('7.1124')
    expect(within(facts).getByText('Price').nextElementSibling).toHaveTextContent('$58.90')
    expect(within(facts).getByText('Date').nextElementSibling).toHaveTextContent('16 March 2026')
    expect(within(dialog).getByRole('button', { name: 'Correct this record' })).toHaveAttribute('data-variant', 'secondary')
  })

  it('Correct this record needs a reason, then posts the new record', async () => {
    const onOpenChange = vi.fn()
    const { requests } = renderWith(<RecordViewDialog open onOpenChange={onOpenChange} record={cash} />)
    await userEvent.click(screen.getByRole('button', { name: 'Correct this record' }))
    expect(screen.getByRole('dialog', { name: 'Correct this record' })).toHaveTextContent('Step 2 of 2')
    // focus goes to the reason, the first field
    expect(screen.getByLabelText('Why the correction')).toHaveFocus()
    await userEvent.click(screen.getByRole('button', { name: 'Save correction' }))
    expect(screen.getByText('Say why this record is corrected.')).toBeInTheDocument()
    expect(requests).toHaveLength(0)
    await waitFor(() => expect(screen.getByLabelText('Why the correction')).toHaveFocus())
    const amount = screen.getByLabelText('Amount (EUR)')
    await userEvent.clear(amount)
    await userEvent.type(amount, '2400')
    await userEvent.type(screen.getByLabelText('Why the correction'), 'Wrong')
    await userEvent.click(screen.getByRole('button', { name: 'Save correction' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
    expect(requests[0]).toMatchObject({
      method: 'POST',
      path: `/api/trading/contrarian/transactions/${cash.id}/correct`,
      body: { reason: 'Wrong', record: { kind: 'cash_in', amount_eur: 2400, trade_date: cash.trade_date } },
    })
  })

  it('the correction step is titled with the company; Back returns to the record', async () => {
    renderWith(<RecordViewDialog open onOpenChange={vi.fn()} record={sale} closed={closed} />)
    await userEvent.click(screen.getByRole('button', { name: 'Correct this record' }))
    expect(screen.getByRole('dialog', { name: 'Correct this record: TRVN' })).toBeInTheDocument()
    expect(screen.getByLabelText('Exchange rate (USD per EUR)')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(screen.getByRole('dialog', { name: 'Sale of TRVN, 16 Mar' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Correct this record' })).toHaveFocus()
  })

  it('a failed correction keeps what was typed and says so above the actions', async () => {
    renderWith(<RecordViewDialog open onOpenChange={vi.fn()} record={note} />, { handler: () => ({ status: 500, body: {} }) })
    await userEvent.click(screen.getByRole('button', { name: 'Correct this record' }))
    await userEvent.type(screen.getByLabelText('Why the correction'), 'Typo')
    await userEvent.click(screen.getByRole('button', { name: 'Save correction' }))
    expect(await screen.findByText("Couldn't save. Nothing was changed. Try again.")).toBeInTheDocument()
    expect(screen.getByLabelText('Why the correction')).toHaveValue('Typo')
  })

  it('a note is corrected with its text', async () => {
    const { requests } = renderWith(<RecordViewDialog open onOpenChange={vi.fn()} record={note} />)
    await userEvent.click(screen.getByRole('button', { name: 'Correct this record' }))
    await userEvent.type(screen.getByLabelText('Why the correction'), 'Typo')
    await userEvent.click(screen.getByRole('button', { name: 'Save correction' }))
    await waitFor(() => expect(requests).toHaveLength(1))
    expect(requests[0]!.body).toEqual({ reason: 'Typo', text: note.reasoning })
  })

  it('a void record has no Correct this record and shows its reason', () => {
    renderWith(<RecordViewDialog open onOpenChange={vi.fn()} record={{ ...sale, void: true, voided_reason: 'Wrong day' }} />)
    expect(screen.queryByRole('button', { name: 'Correct this record' })).toBeNull()
    expect(screen.getByRole('dialog')).toHaveTextContent('Wrong day')
  })

  it('Present mode hides amounts', () => {
    renderWith(<RecordViewDialog open onOpenChange={vi.fn()} record={sale} closed={closed} />, { present: true })
    expect(screen.getByRole('dialog').querySelectorAll('[data-masked]').length).toBeGreaterThan(0)
    expect(leakedAmounts(document.body)).toEqual([])
  })
})

describe('record words', () => {
  it('names the kinds in plain words', () => {
    expect(kindOf('add').word).toBe('Buy more')
    expect(kindOf('trim').word).toBe('Partial sale')
    expect(kindOf('sell').word).toBe('Sale')
    expect(kindOf('stock_split').word).toBe('Stock split')
  })

  it('titles a record by kind, company and day', () => {
    expect(recordTitle(sale)).toBe('Sale of TRVN, 16 Mar')
    expect(recordTitle({ ...note, company: sale.company })).toBe('Note on TRVN, 20 Nov')
    expect(recordTitle(cash)).toBe('Cash in, 6 Jan 2025')
  })

  it('says the rule breaks in words', () => {
    expect(ruleBreaks({ ...sale, checklist: [{ item: 4, answer: 'no' }], rule_breaks: ['outside_plan:size'] })).toEqual(['Against checklist: 4', 'Outside the plan'])
  })

  it('finds an amount in backend text', () => {
    expect(holdsAmount('Put €500 in')).toBe(true)
    expect(holdsAmount('worst case 88 EUR')).toBe(true)
    expect(holdsAmount('bought 12 shares')).toBe(true)
    expect(holdsAmount('orders up 4 %')).toBe(false)
  })
})
