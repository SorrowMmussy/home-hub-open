// Record a buy on the mock API. The dialog's own behaviour is
// tested on its own (renderWith); one case opens it from Holdings in the whole app.
import { setPresentMode } from '@homehub/sdk'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SCENES } from '../mock'
import { leakedAmounts, renderApp, renderWith } from '../testing'
import { RecordBuyDialog, validateBuy, type BuyForm } from './record-buy'

// These cases type and open Radix parts on a machine shared with other jobs: room beyond the 5 s default.
vi.setConfig({ testTimeout: 30_000 })

afterEach(() => setPresentMode(false))

const ref = (id: number) => {
  const c = SCENES.showroom().companies[id]!.company
  return { id: c.id, symbol: c.symbol, name: c.name, exchange: c.exchange, currency: c.currency }
}

/** Types a long text in one go (a paste): the same text reaches the form, without a keystroke each. */
async function fill(field: HTMLElement, text: string) {
  await userEvent.click(field)
  await userEvent.paste(text)
}

/** What the toast says (the kit's Toaster, role="status"). */
const toast = () => document.querySelector('[data-toaster]')

async function pickMeridian() {
  const search = await screen.findByTestId('buy-search')
  await userEvent.type(search, 'MRDN')
  await userEvent.click(await screen.findByRole('button', { name: /Meridian Paper/ }, { timeout: 3000 }))
  return screen.findByRole('dialog', { name: 'Record a buy of MRDN' })
}

describe('Record a buy (4.3, 8.7)', () => {
  it('from Holdings: Escape closes it and focus goes back to Record a buy', async () => {
    renderApp()
    await screen.findAllByTestId('holding-row', {}, { timeout: 5000 })
    const button = screen.getAllByTestId('record-buy')[0]!
    await userEvent.click(button)
    await screen.findByRole('dialog', { name: 'Record a buy' })
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await waitFor(() => expect(button).toHaveFocus())
  })

  it('from a company page: the first field takes focus, and Escape gives it back to Record a buy', async () => {
    renderApp('/trading/contrarian/company/MRDN')
    const button = await screen.findByTestId('primary-action', {}, { timeout: 5000 })
    await userEvent.click(button)
    const dialog = await screen.findByRole('dialog', { name: 'Record a buy of MRDN' })
    await waitFor(() => expect(dialog.contains(document.activeElement)).toBe(true))
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await waitFor(() => expect(button).toHaveFocus())
  })

  it('from Holdings: search, plan check, checklist radio groups, thesis; records the buy', async () => {
    const { requests } = renderApp()
    await screen.findAllByTestId('holding-row', {}, { timeout: 5000 })
    await userEvent.click(screen.getAllByTestId('record-buy')[0]!)
    const dialog = await screen.findByRole('dialog', { name: 'Record a buy' })
    await userEvent.type(within(dialog).getByTestId('buy-search'), 'MRDN')
    await userEvent.click(await within(dialog).findByRole('button', { name: /Meridian Paper/ }, { timeout: 3000 }))
    expect(await screen.findByRole('dialog', { name: 'Record a buy of MRDN' })).toBeInTheDocument()
    expect(await screen.findByTestId('plan-decision')).toHaveTextContent('Within the plan')
    expect(screen.getByTestId('check-7')).toHaveTextContent('Can I sleep')
    // the size radio group: Half only with a caution flag
    expect(within(screen.getByTestId('buy-size')).getByRole('radio', { name: 'Half' })).toBeDisabled()
    // record without a thesis: the message sits under the field, the submit stays enabled
    await userEvent.click(screen.getByTestId('buy-save'))
    expect(await screen.findByText('Write down the fear and why you think it is overblown.')).toBeInTheDocument()
    expect(screen.getByTestId('buy-save')).toBeEnabled()
    for (const item of [2, 6, 7]) await userEvent.click(within(screen.getByTestId(`check-${item}`)).getByRole('radio', { name: 'Yes' }))
    await fill(screen.getByTestId('buy-thesis'), 'Paper demand is steady; the fear is one mill closing.')
    await fill(screen.getByTestId('buy-reasoning'), 'In the buy zone after capitulation.')
    await userEvent.click(screen.getByTestId('buy-save'))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    const sent = requests.find((r) => r.method === 'POST' && r.path.endsWith('/transactions'))!
    expect(sent.body).toMatchObject({ kind: 'buy', company_id: 7, price: 33.8, size: 'full', thesis: { thesis: 'Paper demand is steady; the fear is one mill closing.' } })
    expect((sent.body as { checklist: unknown[] }).checklist).toHaveLength(7)
    await waitFor(() => expect(toast()).toHaveTextContent('Buy recorded'))
    expect(requests.some((r) => r.method === 'POST' && r.path.endsWith('/plan'))).toBe(true)
    // the whole app renders here: more room than the file's 30 s
  }, 60_000)

  it('search, plan check, checklist and thesis; records the buy with its verdict and says so', async () => {
    const onOpenChange = vi.fn()
    const { requests } = renderWith(<RecordBuyDialog open onOpenChange={onOpenChange} />)
    expect(screen.getByRole('dialog', { name: 'Record a buy' })).toHaveTextContent('Step 1 of 2')
    const dialog = await pickMeridian()
    expect(dialog).toHaveTextContent('Step 2 of 2')
    expect(await screen.findByTestId('plan-decision')).toHaveTextContent('Within the plan')
    expect(screen.getByTestId('check-7')).toHaveTextContent('Can I sleep')
    expect(within(screen.getByTestId('buy-size')).getByRole('radio', { name: 'Half' })).toBeDisabled()
    expect(within(screen.getByTestId('buy-size')).getByRole('radio', { name: 'Half' })).toHaveAccessibleDescription('Only with a caution flag')
    await userEvent.click(screen.getByTestId('buy-save'))
    expect(await screen.findByText('Write down the fear and why you think it is overblown.')).toBeInTheDocument()
    expect(screen.getByTestId('buy-save')).toBeEnabled()
    for (const item of [2, 6, 7]) await userEvent.click(within(screen.getByTestId(`check-${item}`)).getByRole('radio', { name: 'Yes' }))
    await fill(screen.getByTestId('buy-thesis'), 'Paper demand is steady; the fear is one mill closing.')
    await fill(screen.getByTestId('buy-reasoning'), 'In the buy zone after capitulation.')
    await userEvent.click(screen.getByRole('button', { name: 'Record the buy' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
    const sent = requests.find((r) => r.method === 'POST' && r.path.endsWith('/transactions'))!
    expect(sent.body).toMatchObject({ kind: 'buy', company_id: 7, price: 33.8, size: 'full', thesis: { thesis: 'Paper demand is steady; the fear is one mill closing.' } })
    expect((sent.body as { checklist: unknown[] }).checklist).toHaveLength(7)
    await waitFor(() => expect(toast()).toHaveTextContent('Buy recorded'))
    expect(requests.some((r) => r.method === 'POST' && r.path.endsWith('/plan'))).toBe(true)
  })

  it('a refused save moves focus to the first field with an error', async () => {
    renderWith(<RecordBuyDialog open onOpenChange={vi.fn()} company={ref(7)} />)
    await screen.findByTestId('plan-decision')
    await userEvent.click(screen.getByTestId('buy-save'))
    // the first problem is question 2 (no answer yet): its first radio takes focus
    await waitFor(() => expect(within(screen.getByTestId('check-2')).getByRole('radio', { name: 'Yes' })).toHaveFocus())
    expect(within(screen.getByTestId('check-2')).getByRole('radiogroup')).toHaveAttribute('aria-invalid', 'true')
    expect(within(screen.getByTestId('check-2')).getByText('Choose an answer. Not sure is one too.')).toBeInTheDocument()
  })

  it('Back to the search keeps what was typed', async () => {
    renderWith(<RecordBuyDialog open onOpenChange={vi.fn()} />)
    await pickMeridian()
    await userEvent.click(screen.getByRole('button', { name: 'Back to the search' }))
    expect(await screen.findByRole('dialog', { name: 'Record a buy' })).toHaveTextContent('Step 1 of 2')
    expect(screen.getByTestId('buy-search')).toHaveValue('MRDN')
  })

  it('opened from a company: no search step; an add outside the plan shows why and is still recorded', async () => {
    const { requests } = renderWith(<RecordBuyDialog open onOpenChange={vi.fn()} company={ref(1)} />, {
      handler: (r) =>
        r.method === 'POST' && r.path.endsWith('/transactions')
          ? { status: 201, body: { record: { id: 999 }, position: null, risk_check: { allowed: false, rule: 'tranche_plan', reason: 'outside' }, closed: false, stage_events: [], alerts: [] } }
          : undefined,
    })
    const dialog = await screen.findByRole('dialog', { name: 'Record a buy of NWTL' })
    expect(dialog).not.toHaveTextContent('Step 1 of 2')
    // NWTL is held: an add has no thesis field and no size
    expect(await screen.findByLabelText('What changed, and why add now')).toBeInTheDocument()
    expect(screen.queryByTestId('buy-thesis')).toBeNull()
    expect(screen.queryByTestId('buy-size')).toBeNull()
    const decision = await screen.findByTestId('plan-decision')
    expect(decision).toHaveTextContent('Outside the plan')
    expect(decision).toHaveTextContent('Step 2 needs a price at or below the buy price $32.26.')
    // a "No" is an answer: the buy is recorded with its verdict, never refused
    for (const radio of screen.getAllByRole('radiogroup').filter((g) => g.closest('[data-testid^="check-"]'))) {
      const checked = within(radio).getAllByRole('radio').some((r) => (r as HTMLInputElement).checked)
      if (!checked) await userEvent.click(within(radio).getByRole('radio', { name: 'No' }))
    }
    await fill(screen.getByTestId('buy-reasoning'), 'Adding at a lower price.')
    await userEvent.click(screen.getByTestId('buy-save'))
    await waitFor(() => expect(requests.some((r) => r.method === 'POST' && r.path.endsWith('/transactions'))).toBe(true))
    expect(requests.find((r) => r.path.endsWith('/transactions'))!.body).not.toHaveProperty('thesis')
    await waitFor(() => expect(toast()).toHaveTextContent('Buy recorded, outside the plan'))
  })

  it('a failed save keeps the form and says why above the actions', async () => {
    renderWith(<RecordBuyDialog open onOpenChange={vi.fn()} company={ref(7)} />, {
      handler: (r) => (r.method === 'POST' && r.path.endsWith('/transactions') ? { status: 500, body: { detail: 'Server down' } } : undefined),
    })
    await screen.findByTestId('plan-decision')
    for (const item of [2, 6, 7]) await userEvent.click(within(screen.getByTestId(`check-${item}`)).getByRole('radio', { name: 'Not sure' }))
    await fill(screen.getByTestId('buy-thesis'), 'Steady demand.')
    await fill(screen.getByTestId('buy-reasoning'), 'Cheap.')
    await userEvent.click(screen.getByTestId('buy-save'))
    expect((await screen.findByText("Couldn't save. Nothing was changed. Try again.")).closest('[data-tone="out"]')).not.toBeNull()
    expect(screen.queryByText('Server down')).toBeNull()
    expect(screen.getByTestId('buy-reasoning')).toHaveValue('Cheap.')
  })

  it('in Present mode the plan check and the checklist evidence show no amount', async () => {
    renderWith(<RecordBuyDialog open onOpenChange={vi.fn()} />, { present: true })
    await pickMeridian()
    await screen.findByTestId('plan-decision')
    expect(leakedAmounts(screen.getByRole('dialog'))).toEqual([])
    expect(screen.getByTestId('plan-check').querySelector('[data-masked]')).not.toBeNull()
  })

  it('in Present mode, from Holdings, the checklist evidence shows no amount', async () => {
    renderApp('/trading/contrarian', { present: true })
    await screen.findAllByTestId('holding-row', {}, { timeout: 5000 })
    await userEvent.click(screen.getAllByTestId('record-buy')[0]!)
    await userEvent.type(await screen.findByTestId('buy-search'), 'MRDN')
    await userEvent.click(await screen.findByRole('button', { name: /Meridian Paper/ }, { timeout: 3000 }))
    await screen.findByTestId('plan-decision')
    expect(leakedAmounts(screen.getByRole('dialog'))).toEqual([])
  })
})

describe('validateBuy', () => {
  const base: BuyForm = { day: '2026-11-20', quantity: '3', price: '30.1', fees: '', fx: '1.08', size: 'full', answers: { 1: 'yes' }, thesis: 'T', fear: '', reasoning: 'R' }
  it('words each problem as what to do', () => {
    expect(validateBuy(base, true)).toEqual({})
    const e = validateBuy({ ...base, quantity: '', price: '0', fx: '', fees: '-1', thesis: '', reasoning: '', answers: { 1: null } }, true)
    expect(e).toEqual({
      quantity: 'Enter the number of shares, for example 3.4.',
      price: 'Enter the price per share, for example 30.10.',
      fees: 'Enter the fees in EUR, or leave it empty.',
      fx: 'Enter the exchange rate of the trade, for example 1.08.',
      thesis: 'Write down the fear and why you think it is overblown.',
      reasoning: 'Say why you bought.',
      answers: 'Answer every question (Not sure is an answer).',
    })
    expect(validateBuy({ ...base, thesis: '', reasoning: '' }, false)).toEqual({ reasoning: 'Say what changed and why you added.' })
  })
})
