// Watch a company from Candidates on the mock API: search by
// ticker or name and Watch, or add a company by hand.
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { renderApp } from '../testing'
import { byHandErrors } from './watch'

const CANDIDATES = '/trading/contrarian/candidates'

async function openDialog() {
  await userEvent.click(await screen.findByTestId('watch-company'))
  return screen.findByRole('dialog', { name: 'Watch a company' })
}

const toast = () => document.querySelector('[data-toaster]')

describe('Watch a company (8.7)', () => {
  it('search, then Watch: saves, closes and says "Watching FNTX"', async () => {
    const { requests } = renderApp(CANDIDATES)
    const dialog = await openDialog()
    const search = within(dialog).getByRole('searchbox', { name: 'Ticker or name' })
    expect(search).toHaveAttribute('data-testid', 'watch-search')
    await waitFor(() => expect(search).toHaveFocus())
    await userEvent.type(search, 'FNTX')
    await userEvent.click(await within(dialog).findByRole('button', { name: 'Watch FNTX' }, { timeout: 5000 }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(requests.find((r) => r.method === 'POST' && r.path.endsWith('/companies'))?.body).toEqual({ symbol: 'FNTX' })
    expect(toast()).toHaveTextContent('Watching FNTX')
  }, 30_000)

  it('a company already watched says so instead of a Watch button; no match says so', async () => {
    renderApp(CANDIDATES)
    const dialog = await openDialog()
    const search = within(dialog).getByRole('searchbox', { name: 'Ticker or name' })
    await userEvent.type(search, 'MRDN')
    const found = await within(dialog).findByRole('list', { name: 'Companies found' }, { timeout: 5000 })
    expect(within(found).getByText('Meridian Paper Corp.')).toBeInTheDocument()
    expect(found.querySelector('[data-chip="watching"]')).toHaveTextContent('Watching')
    expect(within(found).queryByRole('button', { name: 'Watch MRDN' })).toBeNull()
    await userEvent.clear(search)
    await userEvent.type(search, 'zzzz')
    expect(await within(dialog).findByText("No company matches “zzzz” in the SEC's list.", {}, { timeout: 5000 })).toBeInTheDocument()
  }, 30_000)

  it('by hand: errors under the fields and focus on the first; then saves; Back returns to the search', async () => {
    const { requests } = renderApp(CANDIDATES)
    const dialog = await openDialog()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Add it by hand' }))
    const name = within(dialog).getByRole('textbox', { name: 'Name' })
    // Cancel first, the submit last, Back on the left
    expect(within(dialog).getByRole('button', { name: 'Back to the search' })).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Watch' }))
    expect(await within(dialog).findByText('Enter the company name')).toBeInTheDocument()
    expect(within(dialog).getByText('Enter the ticker, for example NWTL')).toBeInTheDocument()
    expect(within(dialog).getByText('Enter the exchange, for example NYSE or XETRA')).toBeInTheDocument()
    expect(name).toHaveAttribute('aria-invalid', 'true')
    await waitFor(() => expect(name).toHaveFocus())
    expect(requests.some((r) => r.method === 'POST')).toBe(false)
    await userEvent.click(within(dialog).getByRole('button', { name: 'Back to the search' }))
    expect(within(dialog).getByRole('searchbox', { name: 'Ticker or name' })).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Add it by hand' }))
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Name' }), 'Northwest Lumber')
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Ticker' }), 'nwx')
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Exchange' }), 'xetra')
    expect(within(dialog).getByRole('combobox', { name: 'Currency' })).toHaveTextContent('USD')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Watch' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(requests.find((r) => r.method === 'POST' && r.path.endsWith('/companies'))?.body).toEqual({ symbol: 'NWX', exchange: 'XETRA', name: 'Northwest Lumber', currency: 'USD' })
    expect(toast()).toHaveTextContent('Watching NWX')
  }, 30_000)

  it('a failed save keeps what was typed and says why above the actions', async () => {
    renderApp(CANDIDATES, { handler: (r) => (r.method === 'POST' ? { status: 409, body: { detail: 'NWX is already on the watchlist.' } } : undefined) })
    const dialog = await openDialog()
    await userEvent.click(within(dialog).getByRole('button', { name: 'Add it by hand' }))
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Name' }), 'Northwest Lumber')
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Ticker' }), 'NWX')
    await userEvent.type(within(dialog).getByRole('textbox', { name: 'Exchange' }), 'XETRA')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Watch' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('NWX is already on the watchlist.')
    expect(within(dialog).getByRole('textbox', { name: 'Name' })).toHaveValue('Northwest Lumber')
  }, 30_000)

  it('Cancel closes and keeps nothing', async () => {
    renderApp(CANDIDATES)
    let dialog = await openDialog()
    await userEvent.type(within(dialog).getByRole('searchbox', { name: 'Ticker or name' }), 'FNTX')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    dialog = await openDialog()
    expect(within(dialog).getByRole('searchbox', { name: 'Ticker or name' })).toHaveValue('')
  }, 30_000)

  it('the errors of a company typed by hand', () => {
    expect(byHandErrors({ name: '', symbol: 'a b', exchange: ' ', currency: 'USD' })).toEqual({
      name: 'Enter the company name',
      symbol: 'Enter the ticker, for example NWTL',
      exchange: 'Enter the exchange, for example NYSE or XETRA',
    })
    expect(byHandErrors({ name: 'Northwest Lumber', symbol: 'NWX', exchange: 'XETRA', currency: 'EUR' })).toEqual({})
  })
})
