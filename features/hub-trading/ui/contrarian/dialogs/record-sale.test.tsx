import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { SCENES } from '../mock'
import { leakedAmounts, renderWith } from '../testing'
import { RecordSaleDialog } from './record-sale'

// These cases type and open Radix parts on a machine shared with other jobs: room beyond the 5 s default.
vi.setConfig({ testTimeout: 30_000 })

const row = SCENES.showroom().holdings.rows.find((r) => r.company.symbol === 'BWHL')!
const company = row.company

function open(setup = {}, signal: string | null = 'sell_point') {
  const onOpenChange = vi.fn()
  const view = renderWith(<RecordSaleDialog open onOpenChange={onOpenChange} company={company} signal={signal} />, setup)
  return { ...view, onOpenChange }
}

describe('Record a sale', () => {
  it('is titled with its verb and the ticker; the reason comes from the sell signal', async () => {
    open({}, 'thesis_break')
    expect(screen.getByRole('dialog', { name: 'Record a sale: BWHL' })).toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Reason' })).toHaveTextContent('Thesis broken')
    expect(screen.getByLabelText('Exchange rate (USD per EUR)')).toHaveAccessibleDescription(/Leave it empty/)
    // the order of the actions: Cancel first, the submit last
    const actions = screen.getByRole('button', { name: 'Record sale' }).parentElement!
    expect(within(actions).getAllByRole('button').map((b) => b.textContent)).toEqual(['Cancel', 'Record sale'])
  })

  it('validates under each field and keeps Save enabled', async () => {
    const { requests } = open()
    await userEvent.click(await screen.findByRole('button', { name: 'Record sale' }))
    expect(screen.getByText('Enter a quantity above 0.')).toBeInTheDocument()
    expect(screen.getByText('Enter a price above 0.')).toBeInTheDocument()
    expect(screen.getByText('Write why you sell.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Record sale' })).toBeEnabled()
    expect(requests.filter((r) => r.method === 'POST')).toHaveLength(0)
  })

  it('a refused save moves focus to the first field with an error; the error goes once it is fixed', async () => {
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Record sale' }))
    await waitFor(() => expect(screen.getByLabelText('Quantity')).toHaveFocus())
    await userEvent.type(screen.getByLabelText('Quantity'), '1')
    expect(screen.queryByText('Enter a quantity above 0.')).toBeNull()
    expect(screen.getByText('Enter a price above 0.')).toBeInTheDocument()
  })

  it('"All" closes the position: result box and a required lesson; posts a sell', async () => {
    const { requests, onOpenChange } = open()
    const all = await screen.findByRole('button', { name: 'All' })
    await waitFor(() => expect(all).toBeEnabled())
    await userEvent.click(all)
    expect(screen.getByLabelText('Quantity')).toHaveValue('1.5288')
    await userEvent.type(screen.getByLabelText('Price (USD)'), '90')
    await userEvent.type(screen.getByLabelText('Reasoning'), 'Sell point reached')
    expect(screen.getByTestId('sale-result')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Record sale' }))
    expect(screen.getByText('Write what this position taught you.')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Lesson'), 'Patience paid')
    await userEvent.click(screen.getByRole('button', { name: 'Record sale' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
    const post = requests.find((r) => r.method === 'POST')!
    expect(post.path).toBe('/api/trading/contrarian/transactions')
    expect(post.body).toEqual({
      kind: 'sell',
      trade_date: expect.any(String),
      company_id: company.id,
      quantity: '1.5288',
      price: 90,
      fees_eur: 0,
      sale_reason: 'sell_point',
      reasoning: 'Sell point reached',
      lesson: 'Patience paid',
    })
    await waitFor(() => expect(document.querySelector('[data-toaster]')).toHaveTextContent('Sale recorded'))
  })

  it('a partial sale is a trim without a lesson', async () => {
    const { requests } = open()
    await userEvent.type(await screen.findByLabelText('Quantity'), '1')
    await userEvent.type(screen.getByLabelText('Price (USD)'), '80')
    await userEvent.type(screen.getByLabelText('Reasoning'), 'Take some off')
    expect(screen.queryByTestId('sale-result')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Record sale' }))
    await waitFor(() => expect(requests.some((r) => r.method === 'POST')).toBe(true))
    expect(requests.find((r) => r.method === 'POST')!.body).toMatchObject({ kind: 'trim', quantity: '1' })
  })

  it('a failed save keeps what was typed and says why', async () => {
    open({ handler: (r: { method: string }) => (r.method === 'POST' ? { status: 500, body: { detail: 'Server down' } } : undefined) })
    await userEvent.type(await screen.findByLabelText('Quantity'), '1')
    await userEvent.type(screen.getByLabelText('Price (USD)'), '80')
    await userEvent.type(screen.getByLabelText('Reasoning'), 'Why')
    await userEvent.click(screen.getByRole('button', { name: 'Record sale' }))
    // a Notice tone="out" above the actions
    expect((await screen.findByText("Couldn't save. Nothing was changed. Try again.")).closest('[data-tone="out"]')).not.toBeNull()
    expect(screen.queryByText('Server down')).toBeNull()
    expect(screen.getByLabelText('Quantity')).toHaveValue('1')
  })

  it('Present mode hides the held quantity and the result', async () => {
    open({ present: true })
    const all = await screen.findByRole('button', { name: 'All' })
    await waitFor(() => expect(all).toBeEnabled())
    await userEvent.click(all)
    await userEvent.type(screen.getByLabelText('Price (USD)'), '90')
    // the kit's mask: the euro result is hidden, the percentage stays
    expect(screen.getByTestId('sale-result').querySelector('[data-masked]')).not.toBeNull()
    expect(leakedAmounts(document.body)).toEqual([])
  })
})
