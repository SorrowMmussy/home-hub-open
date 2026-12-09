// The Company screen's dialogs (8.7): validation under the field, the happy
// path's request body, the second step of a thesis break, and the warnings shown before saving.
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, describe, expect, it, vi } from 'vitest'
import { SCENES } from '../mock'
import { leakedAmounts, renderWith } from '../testing'
import { ChangeInputDialog } from './change-input'
import { EditThesisDialog } from './edit-thesis'
import { NamesDialog } from './names'
import { ProposalDialog, proposalLine } from './proposal'
import { SplitDialog, parseRatio } from './split'
import { ThesisCheckDialog } from './thesis-check'
import { TypePriceDialog, stageWarning } from './type-price'

// These cases type and open Radix parts on a machine shared with other jobs: room beyond the 5 s default.
vi.setConfig({ testTimeout: 30_000 })

// Radix Select uses pointer capture and scrolls the chosen item into view; jsdom has neither.
beforeAll(() => {
  Element.prototype.hasPointerCapture = () => false
  Element.prototype.setPointerCapture = () => {}
  Element.prototype.releasePointerCapture = () => {}
  Element.prototype.scrollIntoView = () => {}
})

const P = '/api/trading/contrarian'
const hlds = () => SCENES.showroom().companies[3]!
const STORY = /Harbor Lane Foods cuts its guidance for 2027/
const toast = () => document.querySelector('[data-toaster]')

/** The buttons of a dialog's action row, in order. */
const actionNames = (submit: string) =>
  within(screen.getByRole('button', { name: submit }).closest('[data-dialog-actions]') as HTMLElement)
    .getAllByRole('button')
    .map((b) => b.textContent)

describe('Proposal', () => {
  it('shows what changed and the line, accepts the edited value with the version', async () => {
    const d = hlds()
    const proposal = d.proposals[0]!
    const onOpenChange = vi.fn()
    const { requests } = renderWith(<ProposalDialog open onOpenChange={onOpenChange} proposal={proposal} currency="USD" symbol="HLDS" />)
    expect(screen.getByRole('dialog', { name: 'Review the proposal: HLDS' })).toBeInTheDocument()
    expect(screen.getByTestId('proposal-line')).toHaveTextContent('Lower sell point proposed: $91.59 to $82.43, 10% lower.')
    expect(screen.getByRole('link', { name: STORY })).toHaveAttribute('rel', 'noreferrer')
    // Cancel first, then Reject, the submit last
    expect(actionNames('Accept proposal')).toEqual(['Cancel', 'Reject proposal', 'Accept proposal'])
    const value = screen.getByLabelText('New sell point (USD)')
    expect(value).toHaveValue('82.43')
    await userEvent.clear(value)
    await userEvent.type(value, '80')
    await userEvent.click(screen.getByRole('button', { name: 'Accept proposal' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
    expect(requests[0]).toMatchObject({ method: 'POST', path: `${P}/proposals/1/accept`, body: { value: 80, note: '', version_no: 1 } })
    await waitFor(() => expect(toast()).toHaveTextContent('Proposal accepted'))
  })

  it('rejects, and a 409 says it changed meanwhile', async () => {
    const proposal = hlds().proposals[0]!
    const { requests } = renderWith(<ProposalDialog open onOpenChange={vi.fn()} proposal={proposal} currency="USD" symbol="HLDS" />, {
      handler: (r) => (r.method === 'POST' ? { status: 409, body: { detail: 'A newer valuation version exists.' } } : undefined),
    })
    await userEvent.click(screen.getByRole('button', { name: 'Reject proposal' }))
    expect(await screen.findByText('This changed meanwhile. Close the dialog and open it again.')).toBeInTheDocument()
    expect(requests[0]).toMatchObject({ path: `${P}/proposals/1/reject`, body: { version_no: 1 } })
  })

  it('Cancel closes without a request', async () => {
    const onOpenChange = vi.fn()
    const { requests } = renderWith(<ProposalDialog open onOpenChange={onOpenChange} proposal={hlds().proposals[0]!} currency="USD" symbol="HLDS" />)
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onOpenChange).toHaveBeenCalledWith(false)
    expect(requests).toHaveLength(0)
  })

  it('an empty value is refused under the field', async () => {
    const { requests } = renderWith(<ProposalDialog open onOpenChange={vi.fn()} proposal={hlds().proposals[0]!} currency="USD" symbol="HLDS" />)
    await userEvent.clear(screen.getByLabelText('New sell point (USD)'))
    await userEvent.click(screen.getByRole('button', { name: 'Accept proposal' }))
    expect(screen.getByText('Type the new value, above 0.')).toBeInTheDocument()
    expect(requests).toHaveLength(0)
    await waitFor(() => expect(screen.getByLabelText('New sell point (USD)')).toHaveFocus())
  })

  it('words the change', () => {
    expect(proposalLine({ current_value: 88, proposed_value: 79.2 }, 'USD')).toBe('Lower sell point proposed: $88.00 to $79.20, 10% lower.')
    expect(proposalLine({ current_value: 80, proposed_value: 88 }, 'USD')).toBe('Higher sell point proposed: $80.00 to $88.00, 10% higher.')
    expect(proposalLine({ current_value: null, proposed_value: 88 }, 'USD')).toBe('Sell point proposed: $88.00.')
  })
})

describe('Thesis check', () => {
  it('requires a choice and a note', async () => {
    const { requests } = renderWith(<ThesisCheckDialog open onOpenChange={vi.fn()} flag={hlds().flags[0]!} symbol="HLDS" />)
    expect(screen.getByRole('dialog', { name: 'Resolve the thesis check: HLDS' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Save answer' }))
    expect(screen.getByText('Choose what the news means for the thesis.')).toBeInTheDocument()
    expect(screen.getByText('Write a note: what you read and why you decided so.')).toBeInTheDocument()
    expect(requests).toHaveLength(0)
    // focus goes to the first answer of the group with the error
    await waitFor(() => expect(screen.getByRole('radio', { name: 'Thesis intact' })).toHaveFocus())
  })

  it('intact posts the outcome and the note', async () => {
    const onOpenChange = vi.fn()
    const { requests } = renderWith(<ThesisCheckDialog open onOpenChange={onOpenChange} flag={hlds().flags[0]!} symbol="HLDS" />)
    expect(screen.getByRole('link', { name: STORY })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('radio', { name: 'Thesis intact' }))
    await userEvent.type(screen.getByLabelText('Note'), 'One quarter')
    await userEvent.click(screen.getByRole('button', { name: 'Save answer' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
    expect(requests[0]).toMatchObject({ method: 'POST', path: `${P}/flags/1/resolve`, body: { outcome: 'intact', note: 'One quarter' } })
    await waitFor(() => expect(toast()).toHaveTextContent('Thesis check resolved'))
  })

  it('broken asks a second time in the same dialog', async () => {
    const { requests } = renderWith(<ThesisCheckDialog open onOpenChange={vi.fn()} flag={hlds().flags[0]!} symbol="HLDS" />)
    await userEvent.click(screen.getByRole('radio', { name: 'Thesis broken' }))
    expect(screen.getByRole('dialog')).toHaveTextContent('Step 1 of 2')
    await userEvent.type(screen.getByLabelText('Note'), 'Lost the contract')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByTestId('thesis-break-step')).toBeInTheDocument()
    expect(screen.getByText('This raises a sell signal for HLDS.')).toBeInTheDocument()
    expect(screen.getByRole('dialog')).toHaveTextContent('Step 2 of 2')
    expect(requests).toHaveLength(0)
    // Back keeps the answer and the note
    await userEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(screen.getByRole('radio', { name: 'Thesis broken' })).toBeChecked()
    expect(screen.getByLabelText('Note')).toHaveValue('Lost the contract')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    const confirm = screen.getByRole('button', { name: 'Thesis broken: raise the sell signal' })
    expect(confirm).toHaveAttribute('data-variant', 'danger')
    expect(confirm).toHaveAttribute('data-testid', 'thesis-check-save')
    await userEvent.click(confirm)
    await waitFor(() => expect(requests[0]).toMatchObject({ body: { outcome: 'broken', note: 'Lost the contract' } }))
    await waitFor(() => expect(toast()).toHaveTextContent('Thesis broken: sell signal raised'))
  })

  it('something changed continues to Change an input', async () => {
    const onChangeInput = vi.fn()
    renderWith(<ThesisCheckDialog open onOpenChange={vi.fn()} flag={hlds().flags[0]!} symbol="HLDS" onChangeInput={onChangeInput} />)
    await userEvent.click(screen.getByRole('radio', { name: 'Something changed' }))
    await userEvent.type(screen.getByLabelText('Note'), 'Guidance lower')
    await userEvent.click(screen.getByRole('button', { name: 'Save and change an input' }))
    await waitFor(() => expect(onChangeInput).toHaveBeenCalled())
  })
})

describe('Edit thesis', () => {
  it('saves a new version with the version shown', async () => {
    const d = hlds()
    const onOpenChange = vi.fn()
    const { requests } = renderWith(<EditThesisDialog open onOpenChange={onOpenChange} companyId={3} symbol="HLDS" thesis={d.thesis} />)
    expect(screen.getByRole('dialog', { name: 'Edit the thesis for HLDS' })).toBeInTheDocument()
    const fear = screen.getByLabelText('The fear, and why it is overblown')
    expect(fear).toHaveValue('One weak quarter and a sector sell-off.')
    await userEvent.clear(fear)
    await userEvent.type(fear, 'Sector sell-off')
    await userEvent.click(screen.getByRole('button', { name: 'Save the thesis' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
    expect(requests[0]).toMatchObject({ method: 'PUT', path: `${P}/companies/3/thesis`, body: { fear_narrative: 'Sector sell-off', version_no: 1 } })
    await waitFor(() => expect(toast()).toHaveTextContent('Thesis saved as a new version'))
  })

  it('the thesis is required', async () => {
    const { requests } = renderWith(<EditThesisDialog open onOpenChange={vi.fn()} companyId={7} symbol="MRDN" thesis={null} />)
    expect(screen.getByRole('dialog', { name: 'Write the thesis for MRDN' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Save the thesis' }))
    expect(screen.getByText('Write the thesis: why the company is worth more than its price.')).toBeInTheDocument()
    expect(requests).toHaveLength(0)
  })

  it('a thesis changed meanwhile (409) keeps the text and says so', async () => {
    renderWith(<EditThesisDialog open onOpenChange={vi.fn()} companyId={3} symbol="HLDS" thesis={hlds().thesis} />, {
      handler: (r) => (r.method === 'PUT' ? { status: 409, body: { detail: 'A newer thesis version exists.' } } : undefined),
    })
    await userEvent.type(screen.getByLabelText('The fear, and why it is overblown'), ' Again.')
    await userEvent.click(screen.getByRole('button', { name: 'Save the thesis' }))
    expect(await screen.findByText('This changed meanwhile. Close the dialog and open it again.')).toBeInTheDocument()
    expect(screen.getByLabelText('The fear, and why it is overblown')).toHaveValue('One weak quarter and a sector sell-off. Again.')
  })

  it('an unchanged thesis adds no version: no request, the dialog closes and says so', async () => {
    const onOpenChange = vi.fn()
    const { requests } = renderWith(<EditThesisDialog open onOpenChange={onOpenChange} companyId={3} symbol="HLDS" thesis={hlds().thesis} />)
    await userEvent.click(screen.getByRole('button', { name: 'Save the thesis' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
    expect(requests).toHaveLength(0)
    await waitFor(() => expect(toast()).toHaveTextContent('Nothing changed, so no new version'))
  })
})

describe('Change an input', () => {
  it('requires a value and a reason', async () => {
    const { requests } = renderWith(<ChangeInputDialog open onOpenChange={vi.fn()} company={hlds()} />)
    await userEvent.click(screen.getByRole('button', { name: 'Save the input' }))
    expect(screen.getByText('Type a number.')).toBeInTheDocument()
    expect(screen.getByText('Say why: the owner of the number is you.')).toBeInTheDocument()
    expect(requests).toHaveLength(0)
  })

  it('posts a percent as a share, then shows before and after', async () => {
    const after = { ...hlds().valuation.current!, version_no: 2, fair_cons: 40, buy_price: 34, sell_point: 80 }
    const { requests } = renderWith(<ChangeInputDialog open onOpenChange={vi.fn()} company={hlds()} />, {
      handler: (r) => (r.method === 'POST' ? { status: 201, body: { override: {}, version: after, alerts: [] } } : undefined),
    })
    // the kit Select is the Radix one: open it, then pick the option by its role
    const input = screen.getByRole('combobox', { name: 'Input' })
    input.focus()
    await userEvent.keyboard('{Enter}')
    await userEvent.click(await screen.findByRole('option', { name: 'Growth a year, base' }))
    expect(input).toHaveTextContent('Growth a year, base')
    await userEvent.type(screen.getByLabelText('Value (%)'), '3.5')
    await userEvent.type(screen.getByLabelText('Reason'), 'Guidance cut')
    await userEvent.type(screen.getByLabelText('Source link'), 'https://example.test/pr')
    await userEvent.click(screen.getByRole('radio', { name: 'Until I clear it' }))
    await userEvent.click(screen.getByRole('button', { name: 'Save the input' }))
    const box = await screen.findByText('After')
    expect(requests[0]).toMatchObject({
      method: 'POST',
      path: `${P}/companies/3/overrides`,
      body: { field: 'growth_base', value: 0.035, reason: 'Guidance cut', source_url: 'https://example.test/pr', applies_until: 'cleared', version_no: 1 },
    })
    const preview = within(box.closest('[data-testid="input-before-after"]') as HTMLElement)
    expect(preview.getByText('$91.59')).toBeInTheDocument()
    expect(preview.getByText('$80.00')).toBeInTheDocument()
    expect(preview.getByRole('row', { name: /Sell point/ })).toHaveTextContent('$91.59$80.00')
  })

  it('caution is an On or Off answer', async () => {
    const { requests } = renderWith(<ChangeInputDialog open onOpenChange={vi.fn()} company={hlds()} />, {
      handler: (r) => (r.method === 'POST' ? { status: 201, body: { override: {}, version: hlds().valuation.current, alerts: [] } } : undefined),
    })
    const input = screen.getByRole('combobox', { name: 'Input' })
    input.focus()
    await userEvent.keyboard('{Enter}')
    await userEvent.click(await screen.findByRole('option', { name: 'Caution (half size)' }))
    await userEvent.click(screen.getByRole('radio', { name: 'Off' }))
    await userEvent.type(screen.getByLabelText('Reason'), 'Debt paid down')
    await userEvent.click(screen.getByRole('button', { name: 'Save the input' }))
    await waitFor(() => expect(requests[0]).toMatchObject({ body: { field: 'caution', value: false } }))
  })
})

describe('Type a price', () => {
  const ref = () => hlds().company
  it('warns before saving when the price is under the stop', async () => {
    renderWith(<TypePriceDialog open onOpenChange={vi.fn()} company={ref()} stop={21.23} />)
    expect(screen.getByRole('dialog', { name: 'Type a price for HLDS' })).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Price (USD)'), '20')
    expect(screen.getByTestId('price-warning')).toHaveTextContent('This price is under the stop: it raises the stop signal.')
    expect(screen.getByTestId('price-warning')).toHaveAttribute('data-tone', 'warn')
  })

  it('needs a reason when it replaces the provider price of that day', async () => {
    const quote = { value: 34.1, as_of: '2026-11-20', source: 'csv', stale: false }
    const { requests } = renderWith(<TypePriceDialog open onOpenChange={vi.fn()} company={ref()} stop={21.23} providerPrice={quote} />)
    expect(screen.getByLabelText('Reason')).toHaveAccessibleDescription('Optional')
    await userEvent.type(screen.getByLabelText('Price (USD)'), '33.5')
    const dayField = screen.getByLabelText('Day')
    await userEvent.clear(dayField)
    await userEvent.type(dayField, '2026-11-20')
    await userEvent.click(screen.getByRole('button', { name: 'Save the price' }))
    expect(screen.getByText("Say why it replaces the provider's price.")).toBeInTheDocument()
    expect(requests).toHaveLength(0)
    const reason = screen.getByLabelText('Reason')
    expect(reason).toHaveAccessibleDescription(/replaces the provider's price of that day/)
    await userEvent.type(reason, 'Close from the exchange')
    await userEvent.click(screen.getByRole('button', { name: 'Save the price' }))
    await waitFor(() => expect(requests[0]).toMatchObject({ method: 'PUT', path: `${P}/companies/3/price`, body: { price: 33.5, day: '2026-11-20', reason: 'Close from the exchange' } }))
    await waitFor(() => expect(toast()).toHaveTextContent('Price saved'))
  })

  it('renders nothing without a company', () => {
    renderWith(<TypePriceDialog open onOpenChange={vi.fn()} company={null} stop={null} />)
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('words the stage change', () => {
    expect(stageWarning(30, 21, 90)).toBeNull()
    expect(stageWarning(21, 21, 90)).toMatch(/under the stop/)
    expect(stageWarning(95, 21, 90)).toMatch(/sell point/)
  })
})

describe('Record a split', () => {
  it('reads the ratio', () => {
    expect(parseRatio('2 for 1')).toBe(2)
    expect(parseRatio('1 for 10')).toBe(0.1)
    expect(parseRatio('3:2')).toBe(1.5)
    expect(parseRatio('2')).toBe(2)
    expect(parseRatio('two')).toBeNull()
  })

  it('shows before and after, and posts the split', async () => {
    const onOpenChange = vi.fn()
    const { requests } = renderWith(<SplitDialog open onOpenChange={onOpenChange} company={hlds()} />)
    expect(screen.getByRole('dialog', { name: 'Record a split: HLDS' })).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Ratio'), '2 for 1')
    const table = within(screen.getByTestId('split-preview'))
    expect(table.getByRole('row', { name: /Stop/ })).toHaveTextContent('$21.23$10.62')
    expect(table.getByRole('row', { name: /Step 1/ })).toHaveTextContent('$38.60$19.30')
    expect(table.getByRole('row', { name: /Shares/ })).toHaveTextContent('2.5388 shares5.0776 shares')
    await userEvent.click(screen.getByRole('button', { name: 'Record the split' }))
    expect(screen.getByText('Say where the split is announced.')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Reason'), '8-K of 20 Nov')
    const date = screen.getByLabelText('Ex-date')
    await userEvent.clear(date)
    await userEvent.type(date, '2026-12-01')
    await userEvent.click(screen.getByRole('button', { name: 'Record the split' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
    expect(requests[0]).toMatchObject({ method: 'POST', path: `${P}/companies/3/splits`, body: { ex_date: '2026-12-01', ratio: 2, reason: '8-K of 20 Nov' } })
    await waitFor(() => expect(toast()).toHaveTextContent('Split recorded'))
  })

  it('hides the share count in Present mode', async () => {
    renderWith(<SplitDialog open onOpenChange={vi.fn()} company={hlds()} />, { present: true })
    await userEvent.type(screen.getByLabelText('Ratio'), '2 for 1')
    expect(leakedAmounts(document.body)).toEqual([])
    expect(within(screen.getByTestId('split-preview')).getByRole('row', { name: /Shares/ }).querySelectorAll('[data-masked]')).toHaveLength(2)
  })
})

describe('Names and keywords', () => {
  it('adds and removes names, then saves both lists', async () => {
    const onOpenChange = vi.fn()
    const { requests } = renderWith(<NamesDialog open onOpenChange={onOpenChange} companyId={3} symbol="HLDS" aliases={['Harbor Lane']} negativeKeywords={[]} />)
    expect(screen.getByRole('dialog', { name: 'Edit names and keywords: HLDS' })).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Add a name'), 'Harbor Foods{Enter}')
    await userEvent.type(screen.getByLabelText('Add a negative keyword'), 'harbor cruise')
    await userEvent.click(screen.getByRole('button', { name: 'Add keyword' }))
    await userEvent.click(screen.getByRole('button', { name: 'Remove Harbor Lane' }))
    await userEvent.type(screen.getByLabelText('Add a name'), 'harbor foods{Enter}')
    expect(screen.getByText('It is in the list already.')).toBeInTheDocument()
    expect(within(screen.getByRole('list', { name: 'Names' })).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['Harbor Foods'])
    await userEvent.click(screen.getByRole('button', { name: 'Save names' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
    expect(requests[0]).toMatchObject({ method: 'PATCH', path: `${P}/companies/3`, body: { aliases: ['Harbor Foods'], negative_keywords: ['harbor cruise'] } })
    await waitFor(() => expect(toast()).toHaveTextContent('Names and keywords saved'))
  })
})
