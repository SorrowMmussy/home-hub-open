import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, describe, expect, it, vi } from 'vitest'
import { leakedAmounts, renderWith } from '../testing'
import { CashDialog } from './cash'

// These cases type and open Radix parts on a machine shared with other jobs: room beyond the 5 s default.
vi.setConfig({ testTimeout: 30_000 })

// Radix Select uses pointer capture and scrolls the chosen item into view; jsdom has neither.
beforeAll(() => {
  Element.prototype.hasPointerCapture = () => false
  Element.prototype.setPointerCapture = () => {}
  Element.prototype.releasePointerCapture = () => {}
  Element.prototype.scrollIntoView = () => {}
})

const toast = () => document.querySelector('[data-toaster]')

describe('Cash and dividends', () => {
  it('records cash in with the amount in EUR', async () => {
    const onOpenChange = vi.fn()
    const { requests } = renderWith(<CashDialog open onOpenChange={onOpenChange} />)
    expect(screen.getByRole('dialog', { name: 'Record cash in or out' })).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'Cash in' })).toBeChecked()
    await userEvent.type(screen.getByLabelText('Amount (EUR)'), '1,250.50')
    // the note is optional: the kit writes "Optional" beside its label
    expect(screen.getByLabelText('Note')).toHaveAccessibleDescription('Optional')
    await userEvent.type(screen.getByLabelText('Note'), 'Top up')
    await userEvent.click(screen.getByRole('button', { name: 'Record cash' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
    const post = requests.find((r) => r.method === 'POST')!
    expect(post.path).toBe('/api/trading/contrarian/transactions')
    expect(post.body).toEqual({ kind: 'cash_in', trade_date: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/), amount_eur: 1250.5, reasoning: 'Top up' })
    await waitFor(() => expect(toast()).toHaveTextContent('Cash recorded'))
  })

  it('validates the amount and keeps Save enabled', async () => {
    renderWith(<CashDialog open onOpenChange={vi.fn()} kind="cash_out" />)
    expect(screen.getByRole('radio', { name: 'Cash out' })).toBeChecked()
    await userEvent.click(screen.getByRole('button', { name: 'Record cash' }))
    expect(screen.getByText('Enter an amount above 0.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Record cash' })).toBeEnabled()
    await waitFor(() => expect(screen.getByLabelText('Amount (EUR)')).toHaveFocus())
  })

  it('a dividend needs the company', async () => {
    const { requests } = renderWith(<CashDialog open onOpenChange={vi.fn()} />)
    await userEvent.click(screen.getByRole('radio', { name: 'Dividend' }))
    // the title and the submit follow the kind
    expect(screen.getByRole('dialog', { name: 'Record a dividend' })).toBeInTheDocument()
    expect(screen.getByLabelText('Company')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Amount (EUR)'), '3.40')
    await userEvent.click(screen.getByRole('button', { name: 'Record dividend' }))
    expect(screen.getByText('Choose the company that paid it.')).toBeInTheDocument()
    expect(requests.filter((r) => r.method === 'POST')).toHaveLength(0)
  })

  it('records a dividend of a holding and says so', async () => {
    const onOpenChange = vi.fn()
    const { requests } = renderWith(<CashDialog open onOpenChange={onOpenChange} kind="dividend" />)
    expect(screen.getByRole('dialog', { name: 'Record a dividend' })).toBeInTheDocument()
    const company = screen.getByRole('combobox', { name: 'Company' })
    company.focus()
    await userEvent.keyboard('{Enter}')
    await userEvent.click(await screen.findByRole('option', { name: 'Harbor Lane Foods Co. (HLDS)' }))
    await userEvent.type(screen.getByLabelText('Amount (EUR)'), '3.40')
    await userEvent.click(screen.getByRole('button', { name: 'Record dividend' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
    expect(requests.find((r) => r.method === 'POST')!.body).toMatchObject({ kind: 'dividend', amount_eur: 3.4, company_id: 3 })
    await waitFor(() => expect(toast()).toHaveTextContent('Dividend recorded'))
  })

  it('in Present mode the typed amount is masked while the field has no focus', async () => {
    renderWith(<CashDialog open onOpenChange={vi.fn()} />, { present: true })
    const amount = screen.getByLabelText('Amount (EUR)')
    await userEvent.type(amount, '1250')
    await userEvent.click(screen.getByLabelText('Note'))
    expect(amount).toHaveValue('')
    expect(amount).toHaveAttribute('data-masked')
    expect(leakedAmounts(document.body)).toEqual([])
  })
})
