import { Toaster, TooltipProvider, dismissToast } from '@homehub/sdk'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { FAMILIES } from '../kit/gallery'
import KitPage from './Kit'

// The gallery draws made-up data only: any request is a bug, so fetch throws.
const fetchSpy = vi.fn(() => {
  throw new Error('The kit gallery makes no requests')
})

beforeEach(() => {
  vi.stubGlobal('fetch', fetchSpy)
})

afterEach(() => {
  dismissToast()
  vi.unstubAllGlobals()
  fetchSpy.mockClear()
  localStorage.clear()
})

function renderKit() {
  return render(
    <TooltipProvider>
      <MemoryRouter initialEntries={['/kit']}>
        <KitPage />
        <Toaster />
      </MemoryRouter>
    </TooltipProvider>,
  )
}

const section = (id: string) => {
  const node = document.getElementById(id)
  if (!node) throw new Error(`No sample with the anchor #${id}`)
  return node
}

/** The anchors of the samples (`/kit#data-table`). Renaming one breaks links to it. */
const ANCHORS = [
  ...['colours', 'type', 'radius', 'elevation', 'sizes', 'states', 'chart-colours', 'icons'],
  ...['page-header', 'tabs', 'sheet', 'section', 'segmented', 'split', 'step-flow', 'action-bar', 'card'],
  ...['stat', 'delta', 'money', 'private', 'meta-list', 'facts', 'rows', 'data-table', 'table', 'badge', 'count', 'status-dot', 'meter', 'disclosure', 'code-and-kbd', 'copy-field'],
  ...['button', 'icon-button', 'file-button', 'menu', 'present-toggle', 'text-link'],
  ...['field', 'textarea', 'select', 'checkbox', 'switch', 'radio-group', 'option-group', 'search-field', 'chip', 'number-field', 'scale', 'date-field', 'time-field', 'file-field', 'password-field', 'period-bar'],
  ...['notice', 'toast', 'dialog', 'tooltip', 'spinner', 'skeleton', 'empty-state', 'error-state'],
  ...['widget', 'widget-content', 'widget-count', 'widget-chart', 'widget-loading', 'widget-error', 'widget-empty', 'widget-alone'],
  ...['chart-frame', 'column-chart', 'column-chart-grouped', 'column-chart-stacked', 'column-chart-negative', 'line-chart', 'line-chart-points', 'rank-bars', 'rank-bars-range'],
  ...['chart-loading', 'chart-empty', 'chart-error', 'stacked-bar', 'sparkline', 'legend'],
]

describe('Kit gallery', () => {
  it('renders with fetch throwing and asks for nothing', () => {
    renderKit()
    expect(screen.getByRole('heading', { level: 1, name: 'Kit' })).toBeInTheDocument()
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('has one h1; the page headers drawn as pictures are hidden from everyone', () => {
    renderKit()
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    // PageHeader always draws an h1: the samples of it sit in an inert, aria-hidden picture.
    const pictures = [...document.querySelectorAll('h1')].filter((h1) => h1.textContent !== 'Kit')
    for (const h1 of pictures) expect(h1.closest('[aria-hidden="true"]')).not.toBeNull()
  })

  it('shows every family as an h2, in order, each linked from the contents', () => {
    renderKit()
    const titles = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
    const families: string[] = FAMILIES.map((family) => family.title)
    expect(titles.filter((title) => families.includes(title ?? ''))).toEqual(families)
    for (const family of FAMILIES) {
      expect(section(family.id)).toContainElement(screen.getByRole('heading', { level: 2, name: family.title }))
      // Below 1024 and beside the gallery from 1024: both lists link every family.
      expect(document.querySelectorAll(`a[href="#${family.id}"]`)).toHaveLength(2)
    }
  })

  it('gives every sample a stable anchor with a heading, and no id twice', () => {
    renderKit()
    for (const id of ANCHORS) expect(section(id).querySelector('h2, h3, h4'), `#${id} has a heading`).not.toBeNull()
    const ids = [...document.querySelectorAll('[id]')].map((node) => node.id)
    const twice = ids.filter((id, i) => ids.indexOf(id) !== i)
    expect(twice).toEqual([])
  })

  it('stays small and quick to draw', () => {
    const start = performance.now()
    renderKit()
    const took = performance.now() - start
    // Node count is the steady measure (about 6,200 now); the time is a loose guard against a much
    // slower render (about 1.6 s for a first render in jsdom on a small machine).
    expect(document.querySelectorAll('*').length).toBeLessThan(8_000)
    expect(took).toBeLessThan(6_000)
  })

  it('sorts the table and switches it to its error state', async () => {
    const user = userEvent.setup()
    renderKit()
    const table = section('data-table')
    const order = () => [...table.querySelectorAll('tr[data-payment]')].map((row) => row.getAttribute('data-payment'))
    await user.click(within(table).getByRole('radio', { name: 'No groups' }))
    expect(order()).toEqual(['p1', 'p2', 'p3', 'p4', 'p5', 'p6', 'p7'])
    await user.click(within(table).getByRole('button', { name: 'Payee' }))
    expect(order()).toEqual(['p3', 'p7', 'p1', 'p2', 'p4', 'p6', 'p5'])
    await user.click(within(table).getByRole('button', { name: 'Payee' }))
    expect(order()).toEqual(['p5', 'p6', 'p4', 'p2', 'p1', 'p7', 'p3'])

    await user.click(within(table).getByRole('radio', { name: 'Error' }))
    expect(within(table).getByText("Couldn't load payments")).toBeInTheDocument()
    await user.click(within(table).getByRole('button', { name: 'Try again' }))
    expect(order()).toHaveLength(7)
  })

  it('opens a dialog, keeps what is typed and answers with a toast', async () => {
    const user = userEvent.setup()
    renderKit()
    await user.click(within(section('dialog')).getByRole('button', { name: 'Edit the trip' }))
    const dialog = screen.getByRole('dialog', { name: 'Edit the trip' })
    const name = within(dialog).getByLabelText('Name')
    await user.clear(name)
    await user.type(name, 'Lisbon weekend')
    expect(name).toHaveValue('Lisbon weekend')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(await screen.findByText('Trip saved')).toBeInTheDocument()
  })

  it('toggles a filter chip and clears the search box', async () => {
    const user = userEvent.setup()
    renderKit()
    const mine = within(section('chip')).getByRole('button', { name: 'Mine' })
    expect(mine).toHaveAttribute('aria-pressed', 'false')
    await user.click(mine)
    expect(mine).toHaveAttribute('aria-pressed', 'true')

    const search = section('search-field')
    expect(within(search).getAllByRole('searchbox')[0]).toHaveValue('Ana')
    await user.click(within(search).getByRole('button', { name: 'Clear search' }))
    expect(within(search).getAllByRole('searchbox')[0]).toHaveValue('')
  })

  it('hides every amount while Present mode is on, from the header toggle', async () => {
    const user = userEvent.setup()
    renderKit()
    const money = section('money')
    expect(money).toHaveTextContent('€1,284.50')
    await user.click(screen.getByTestId('present-toggle'))
    expect(money).not.toHaveTextContent('€1,284.50')
    expect(within(section('private')).getByText('Present mode is on')).toBeInTheDocument()
    expect(screen.getByTestId('kit-present-pill')).toBeInTheDocument()
    // No amount is left in the text or the names of the samples. Not amounts: code, and the public
    // share price in #line-chart.
    for (const { id } of FAMILIES) {
      const copy = section(id).cloneNode(true) as HTMLElement
      for (const node of copy.querySelectorAll('code, #line-chart')) node.remove()
      const names = [...copy.querySelectorAll('[aria-label]')].map((node) => node.getAttribute('aria-label')).join(' ')
      expect(`${copy.textContent} ${names}`, `#${id}`).not.toMatch(/[€$]\s?\d/)
    }
    // The badge is also the way out.
    await user.click(screen.getByTestId('kit-present-pill'))
    expect(money).toHaveTextContent('€1,284.50')
  })

  it('shows every control that grows a 44px touch area at least once', async () => {
    const user = userEvent.setup()
    renderKit()
    await user.click(screen.getByTestId('present-toggle'))
    const grown = [...document.querySelectorAll<HTMLElement>('[data-hit-area]')]
    const named = (name: string) => grown.some((node) => (node.getAttribute('aria-label') ?? node.textContent ?? '').trim().startsWith(name))
    for (const answer of within(section('button')).getAllByRole('button', { name: 'Answer' })) expect(answer).toHaveAttribute('data-hit-area') // Button sm
    expect(within(section('icon-button')).getByRole('button', { name: 'More for Corner Shop' })).toHaveAttribute('data-hit-area') // IconButton sm
    for (const name of ['Clear search', 'Show password', 'Mine', 'Remove filter: Groceries']) expect(named(name), name).toBe(true)
    expect(screen.getByTestId('kit-present-pill')).toHaveAttribute('data-hit-area')
    await user.click(screen.getByTestId('kit-present-pill'))
  })

  it('runs the sample flow: Next with no answer says what is missing', async () => {
    const user = userEvent.setup()
    renderKit()
    await user.click(within(section('step-flow')).getByRole('button', { name: 'Open the sample flow' }))
    const dialog = screen.getByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Next' }))
    expect(within(dialog).getByRole('alert')).toHaveTextContent('Pick one to go on')
    await user.click(within(dialog).getAllByRole('radio')[0]!)
    await user.click(within(dialog).getByRole('button', { name: 'Next' }))
    expect(within(dialog).getByText('Step 2 of 3')).toBeInTheDocument()
  })
})
