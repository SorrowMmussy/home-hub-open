import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import * as React from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Row } from './data'
import { DataTable, type DataTableColumn } from './data-table'
import { Dialog, DialogContent } from './feedback'
import { formatCents } from './format'

type Payment = { id: number; payee: string; category: string; account: string; cents: number; day: string }

// Synthetic payments. Bus comes after the Tuesday one, so a group gathers rows that are not next to each other.
const payments: Payment[] = [
  { id: 1, payee: 'Market', category: 'Groceries', account: 'Everyday', cents: -8600, day: 'Mon 23 Nov' },
  { id: 2, payee: 'Kiosk', category: 'Cafes', account: 'Everyday', cents: -450, day: 'Mon 23 Nov' },
  { id: 3, payee: 'Employer', category: 'Salary', account: 'Main', cents: 120000, day: 'Tue 24 Nov' },
  { id: 4, payee: 'Bus', category: 'Transport', account: 'Everyday', cents: -1290, day: 'Mon 23 Nov' },
]

const money = (cents: number) => formatCents(cents, { sign: 'always' })

const columns: DataTableColumn<Payment>[] = [
  { key: 'payee', header: 'Payee', cell: (p) => p.payee },
  { key: 'category', header: 'Category', cell: (p) => p.category },
  { key: 'account', header: 'Account', cell: (p) => p.account, from: 'lg' },
  { key: 'amount', header: 'Amount', cell: (p) => money(p.cents), numeric: true },
]

const sortable: DataTableColumn<Payment>[] = [
  { key: 'payee', header: 'Payee', cell: (p) => p.payee, sort: (a, b) => a.payee.localeCompare(b.payee) },
  { key: 'category', header: 'Category', cell: (p) => p.category },
  { key: 'amount', header: 'Amount', cell: (p) => money(p.cents), numeric: true, sort: (a, b) => a.cents - b.cents },
]

const hooks = (p: Payment) => ({ 'data-testid': 'payment', 'data-id': p.id })

/** The payee of each body row, in the order shown. */
const order = () => screen.getAllByTestId('payment').map((row) => row.querySelector('td')?.textContent)

const classesOf = (el: Element | null | undefined) => [...(el?.classList ?? [])]

/** A `matchMedia` for a phone (under 768px, so also touch). */
function phoneWindow() {
  vi.stubGlobal(
    'matchMedia',
    vi.fn(
      (query: string) =>
        ({
          media: query,
          matches: query === '(width < 48rem)' || query === '(pointer: coarse), (width < 48rem)',
          addEventListener: () => {},
          removeEventListener: () => {},
        }) as unknown as MediaQueryList,
    ),
  )
}

/** A `ResizeObserver` the test fires by hand, after it has set the sizes jsdom does not compute. */
function manualResizeObserver() {
  const callbacks: (() => void)[] = []
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(callback: () => void) {
        callbacks.push(callback)
      }
      observe() {}
      disconnect() {}
    },
  )
  return () => act(() => callbacks.forEach((callback) => callback()))
}

function size(el: Element, sizes: Record<string, number>) {
  for (const [name, value] of Object.entries(sizes)) Object.defineProperty(el, name, { configurable: true, value })
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('DataTable', () => {
  it('is a real table named by its caption, with column headers in the header look', () => {
    render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" rowProps={hooks} data-testid="payments-table" id="list" />)
    const table = screen.getByRole('table', { name: 'Payments' })
    expect(table.querySelector('caption')).toHaveClass('sr-only')
    const headers = screen.getAllByRole('columnheader')
    expect(headers.map((th) => th.textContent)).toEqual(['Payee', 'Category', 'Account', 'Amount'])
    for (const th of headers) {
      expect(th).toHaveAttribute('scope', 'col')
      expect(th).toHaveClass('text-meta', 'font-medium', 'text-fg-2')
      expect(th).not.toHaveAttribute('aria-sort')
      expect(within(th).queryByRole('button')).toBeNull()
    }
    // Hairline rows; none under the last one.
    const rows = screen.getAllByTestId('payment')
    expect(rows).toHaveLength(4)
    expect(rows[0]!.querySelector('td')).toHaveClass('border-b', 'border-line')
    expect(rows[3]!.querySelector('td')).toHaveClass('border-b-0')
    // The module's hooks land on the root, which a phone draws too.
    const root = screen.getByTestId('payments-table')
    expect(root).toHaveAttribute('id', 'list')
    expect(root).toContainElement(table)
  })

  it('right-aligns a numeric column and its header, in tabular figures', () => {
    render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" rowProps={hooks} />)
    const amount = screen.getByRole('columnheader', { name: 'Amount' })
    expect(amount).toHaveClass('text-right', 'tabular-nums')
    expect(screen.getByRole('columnheader', { name: 'Payee' })).toHaveClass('text-left')
    expect(screen.getByRole('columnheader', { name: 'Payee' })).not.toHaveClass('text-right')
    const cells = screen.getAllByTestId('payment').map((row) => row.querySelectorAll('td'))
    for (const row of cells) {
      expect(row[3]).toHaveClass('text-right', 'tabular-nums', 'whitespace-nowrap')
      expect(row[0]).not.toHaveClass('text-right')
    }
    expect(cells[2]![3]).toHaveTextContent('+€1,200.00')
    expect(cells[0]![3]).toHaveTextContent('−€86.00')
  })

  it('puts the rowProps attributes on each row', () => {
    render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey={(p) => `p-${p.id}`} rowProps={hooks} />)
    const rows = screen.getAllByTestId('payment')
    expect(rows.every((row) => row.tagName === 'TR')).toBe(true)
    expect(rows.map((row) => row.getAttribute('data-id'))).toEqual(['1', '2', '3', '4'])
  })

  it('draws 48px rows by default, and 36px compact rows that grow back to 48 on touch', () => {
    const { rerender } = render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" rowProps={hooks} />)
    expect(screen.getByRole('table')).toHaveAttribute('data-density', 'default')
    for (const td of screen.getAllByTestId('payment')[0]!.querySelectorAll('td')) expect(td).toHaveClass('h-(--row-h)')

    rerender(<DataTable caption="Rules" columns={columns} rows={payments} rowKey="id" rowProps={hooks} density="compact" />)
    expect(screen.getByRole('table')).toHaveAttribute('data-density', 'compact')
    for (const td of screen.getAllByTestId('payment')[0]!.querySelectorAll('td')) {
      expect(td).toHaveClass('h-9', 'touch:h-(--row-h)')
      expect(td).not.toHaveClass('h-(--row-h)')
    }
  })

  it('shows a column with `from` only from that width, header and cells alike', () => {
    render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" rowProps={hooks} />)
    expect(screen.getByRole('columnheader', { name: 'Account' })).toHaveClass('hidden', 'lg:table-cell')
    for (const row of screen.getAllByTestId('payment')) {
      expect(row.querySelectorAll('td')[2]).toHaveClass('hidden', 'lg:table-cell')
      expect(row.querySelectorAll('td')[1]).not.toHaveClass('hidden')
    }
  })

  it('pads the first and last shown cells to the edge, following the columns that `from` hides', () => {
    const cols: DataTableColumn<Payment>[] = [
      { key: 'payee', header: 'Payee', cell: (p) => p.payee },
      { key: 'amount', header: 'Amount', cell: (p) => money(p.cents), numeric: true },
      { key: 'account', header: 'Account', cell: (p) => p.account, from: 'md' },
    ]
    render(<DataTable caption="Payments" columns={cols} rows={payments} rowKey="id" rowProps={hooks} />)
    const [payee, amount, account] = screen.getAllByTestId('payment')[0]!.querySelectorAll('td')
    expect(payee).toHaveClass('pl-(--card-pad)')
    // Under 768 Amount is the last cell; from 768 Account is.
    expect(amount).toHaveClass('pr-(--card-pad)', 'md:pr-3')
    expect(account).toHaveClass('md:pr-(--card-pad)')
    expect(screen.getByRole('columnheader', { name: 'Account' })).toHaveClass('md:pr-(--card-pad)')
  })

  it('keeps a hidden header for screen readers', () => {
    const cols: DataTableColumn<Payment>[] = [...columns, { key: 'action', header: 'Action', headerHidden: true, cell: () => 'Not set' }]
    render(<DataTable caption="Payments" columns={cols} rows={payments} rowKey="id" />)
    const header = screen.getByRole('columnheader', { name: 'Action' })
    expect(header.firstElementChild).toHaveClass('sr-only')
  })

  it('draws a sticky heading row above each group, in the order the groups first appear', () => {
    const { container } = render(
      <DataTable
        caption="Payments"
        columns={columns}
        rows={payments}
        rowKey="id"
        rowProps={hooks}
        groupBy={(p) => p.day}
        groupLabel={(day, rows) => `${day}, ${rows.length} payments`}
        groupAside={(_, rows) => `net ${money(rows.reduce((sum, p) => sum + p.cents, 0))}`}
      />,
    )
    const bodies = container.querySelectorAll('tbody')
    expect(bodies).toHaveLength(2)
    const headings = [...container.querySelectorAll('[data-group-heading] th')]
    expect(headings.map((th) => th.textContent)).toEqual(['Mon 23 Nov, 3 payments net −€103.40', 'Tue 24 Nov, 1 payments net +€1,200.00'])
    expect(headings[0]!.querySelector('.ml-auto')).toHaveTextContent('net −€103.40')
    for (const th of headings) {
      expect(th).toHaveAttribute('scope', 'rowgroup')
      expect(th).toHaveAttribute('colspan', '4')
      expect(th).toHaveClass('sticky', 'top-(--sticky-top,var(--shell-top))', 'text-meta', 'font-medium', 'text-fg-2')
    }
    // The heading is read by its text, not as a heading element.
    expect(screen.queryByRole('heading')).toBeNull()
    // One header, one set of column widths for every group.
    expect(container.querySelectorAll('thead')).toHaveLength(1)
    expect([...bodies[0]!.querySelectorAll('[data-testid="payment"]')].map((row) => row.getAttribute('data-id'))).toEqual(['1', '2', '4'])
    expect([...bodies[1]!.querySelectorAll('[data-testid="payment"]')].map((row) => row.getAttribute('data-id'))).toEqual(['3'])
  })

  it('labels a group with its key when there is no groupLabel', () => {
    const { container } = render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" groupBy={(p) => p.day} />)
    expect([...container.querySelectorAll('[data-group-heading]')].map((row) => row.textContent)).toEqual(['Mon 23 Nov', 'Tue 24 Nov'])
  })
})

describe('DataTable rows that open something', () => {
  const label = (p: Payment) => `${p.payee}, ${money(p.cents)}. Open`

  it('draws no hover layer and no button on rows that are not clickable', () => {
    render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" rowProps={hooks} />)
    for (const row of screen.getAllByTestId('payment')) {
      expect(row).not.toHaveClass('hover:bg-hover')
      expect(row).not.toHaveAttribute('data-clickable')
    }
    expect(screen.queryAllByRole('button')).toHaveLength(0)
  })

  it('puts one button, named by the row, in the first cell and makes the whole row its hit area', async () => {
    const open = vi.fn()
    render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" rowProps={hooks} onRowClick={open} rowLabel={label} />)
    const user = userEvent.setup()
    const rows = screen.getAllByTestId('payment')
    for (const row of rows) {
      expect(row).toHaveClass('cursor-pointer', 'hover:bg-hover', 'active:bg-press')
      // No other control sits in the row.
      expect(within(row).getAllByRole('button')).toHaveLength(1)
    }
    const button = screen.getByRole('button', { name: 'Market, −€86.00. Open' })
    expect(button.closest('td')).toBe(rows[0]!.querySelector('td'))
    // 24px or more with a mouse; on touch its hit area is the whole first cell, the full height of the row.
    expect(button).toHaveAttribute('data-hit-area')
    expect(button).toHaveClass('min-h-6', 'touch:after:absolute', 'touch:after:inset-0')
    expect(button.closest('td')).toHaveClass('relative')

    // A press anywhere on the row opens it and moves focus to its button, so focus can come back there.
    await user.click(within(rows[0]!).getByText('−€86.00'))
    expect(open).toHaveBeenCalledTimes(1)
    expect(open).toHaveBeenLastCalledWith(payments[0])
    expect(button).toHaveFocus()

    await user.click(screen.getByRole('button', { name: 'Kiosk, −€4.50. Open' }))
    expect(open).toHaveBeenCalledTimes(2)
    expect(open).toHaveBeenLastCalledWith(payments[1])
  })

  it('names the button by the first cell when there is no rowLabel', () => {
    render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" onRowClick={() => {}} />)
    expect(screen.getAllByRole('button').map((b) => b.textContent)).toEqual(['Market', 'Kiosk', 'Employer', 'Bus'])
  })

  it('opens a row from the keyboard with Enter and Space', async () => {
    const open = vi.fn()
    render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" onRowClick={open} rowLabel={label} />)
    const user = userEvent.setup()
    await user.tab()
    expect(screen.getByRole('button', { name: 'Market, −€86.00. Open' })).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(open).toHaveBeenCalledTimes(1)
    expect(open).toHaveBeenLastCalledWith(payments[0])
    await user.tab()
    expect(screen.getByRole('button', { name: 'Kiosk, −€4.50. Open' })).toHaveFocus()
    await user.keyboard(' ')
    expect(open).toHaveBeenCalledTimes(2)
    expect(open).toHaveBeenLastCalledWith(payments[1])
  })

  it('gets focus back on the row when the dialog it opened closes', async () => {
    // A dialog gives focus back on close. The kit Dialog opened from code (no
    // DialogTrigger) does not do that yet, so this one hands focus back to whatever had it on open,
    // which is the row's button, because a press on the row moved focus there first.
    function Page() {
      const [shown, setShown] = React.useState<Payment | null>(null)
      const opener = React.useRef<HTMLElement | null>(null)
      return (
        <>
          <DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" rowProps={hooks} onRowClick={setShown} rowLabel={label} />
          <Dialog open={shown !== null} onOpenChange={(open) => (open ? null : setShown(null))}>
            {shown ? (
              <DialogContent
                title={shown.payee}
                onOpenAutoFocus={() => {
                  opener.current = document.activeElement as HTMLElement | null
                }}
                onCloseAutoFocus={(event) => {
                  event.preventDefault()
                  opener.current?.focus()
                }}
              >
                <p>{shown.category}</p>
              </DialogContent>
            ) : null}
          </Dialog>
        </>
      )
    }
    render(<Page />)
    const user = userEvent.setup()
    await user.click(within(screen.getAllByTestId('payment')[2]!).getByText('Salary'))
    expect(screen.getByRole('dialog', { name: 'Employer' })).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByRole('button', { name: 'Employer, +€1,200.00. Open' })).toHaveFocus()
  })
})

describe('DataTable sorting', () => {
  it('only a column with `sort` has a sort button; aria-sort and the icon follow each press', async () => {
    const onSortChange = vi.fn()
    render(<DataTable caption="Payments" columns={sortable} rows={payments} rowKey="id" rowProps={hooks} onSortChange={onSortChange} />)
    const user = userEvent.setup()
    const category = screen.getByRole('columnheader', { name: 'Category' })
    expect(within(category).queryByRole('button')).toBeNull()
    const payee = screen.getByRole('columnheader', { name: 'Payee' })
    expect(payee).not.toHaveAttribute('aria-sort')
    expect(order()).toEqual(['Market', 'Kiosk', 'Employer', 'Bus'])

    await user.click(within(payee).getByRole('button', { name: 'Payee' }))
    expect(payee).toHaveAttribute('aria-sort', 'ascending')
    expect(order()).toEqual(['Bus', 'Employer', 'Kiosk', 'Market'])
    expect(onSortChange).toHaveBeenLastCalledWith({ column: 'payee', direction: 'ascending' })

    await user.click(within(payee).getByRole('button', { name: 'Payee' }))
    expect(payee).toHaveAttribute('aria-sort', 'descending')
    expect(order()).toEqual(['Market', 'Kiosk', 'Employer', 'Bus'])
    expect(category).not.toHaveAttribute('aria-sort')
  })

  it('sorts from the keyboard, and only the sorted column carries aria-sort', async () => {
    render(<DataTable caption="Payments" columns={sortable} rows={payments} rowKey="id" rowProps={hooks} defaultSort={{ column: 'payee', direction: 'ascending' }} />)
    const user = userEvent.setup()
    expect(order()).toEqual(['Bus', 'Employer', 'Kiosk', 'Market'])
    await user.tab()
    await user.tab()
    const amountButton = screen.getByRole('button', { name: 'Amount' })
    expect(amountButton).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(screen.getByRole('columnheader', { name: 'Amount' })).toHaveAttribute('aria-sort', 'ascending')
    expect(screen.getByRole('columnheader', { name: 'Payee' })).not.toHaveAttribute('aria-sort')
    expect(order()).toEqual(['Market', 'Bus', 'Kiosk', 'Employer'])
    await user.keyboard(' ')
    expect(screen.getByRole('columnheader', { name: 'Amount' })).toHaveAttribute('aria-sort', 'descending')
    expect(order()).toEqual(['Employer', 'Kiosk', 'Bus', 'Market'])
  })

  it('puts the icon before the words on a numeric column, so the words line up with the numbers', () => {
    render(<DataTable caption="Payments" columns={sortable} rows={payments} rowKey="id" />)
    expect(screen.getByRole('button', { name: 'Amount' }).firstElementChild?.tagName).toBe('svg')
    expect(screen.getByRole('button', { name: 'Payee' }).lastElementChild?.tagName).toBe('svg')
  })

  it('follows a sort passed from code', async () => {
    const onSortChange = vi.fn()
    const { rerender } = render(
      <DataTable caption="Payments" columns={sortable} rows={payments} rowKey="id" rowProps={hooks} sort={{ column: 'amount', direction: 'descending' }} onSortChange={onSortChange} />,
    )
    expect(order()).toEqual(['Employer', 'Kiosk', 'Bus', 'Market'])
    await userEvent.setup().click(screen.getByRole('button', { name: 'Payee' }))
    expect(onSortChange).toHaveBeenLastCalledWith({ column: 'payee', direction: 'ascending' })
    // The order stays with the prop until the page passes the new one.
    expect(order()).toEqual(['Employer', 'Kiosk', 'Bus', 'Market'])
    rerender(<DataTable caption="Payments" columns={sortable} rows={payments} rowKey="id" rowProps={hooks} sort={{ column: 'payee', direction: 'ascending' }} onSortChange={onSortChange} />)
    expect(order()).toEqual(['Bus', 'Employer', 'Kiosk', 'Market'])
  })

  it('sorts within each group and keeps the groups where they are', async () => {
    const { container } = render(<DataTable caption="Payments" columns={sortable} rows={payments} rowKey="id" rowProps={hooks} groupBy={(p) => p.day} />)
    await userEvent.setup().click(screen.getByRole('button', { name: 'Payee' }))
    const bodies = container.querySelectorAll('tbody')
    expect(bodies[0]!.querySelector('[data-group-heading]')).toHaveTextContent('Mon 23 Nov')
    expect([...bodies[0]!.querySelectorAll('[data-testid="payment"] td:first-child')].map((td) => td.textContent)).toEqual(['Bus', 'Kiosk', 'Market'])
  })

  it('a sort button is 44 high on touch', () => {
    render(<DataTable caption="Payments" columns={sortable} rows={payments} rowKey="id" />)
    expect(screen.getByRole('button', { name: 'Payee' })).toHaveClass('min-h-6', 'touch:min-h-11', 'touch:min-w-11')
  })
})

describe('DataTable states', () => {
  it('loading with no rows: skeleton rows under the real header', () => {
    render(<DataTable caption="Payments" columns={columns} rows={[]} rowKey="id" loading />)
    const table = screen.getByRole('table', { name: 'Payments' })
    expect(table).toHaveAttribute('aria-busy', 'true')
    expect(screen.getAllByRole('columnheader')).toHaveLength(4)
    expect(table.querySelectorAll('tbody tr[aria-hidden="true"]')).toHaveLength(5)
    expect(table.querySelectorAll('tbody [data-skeleton]')).toHaveLength(20)
  })

  it('loading with rows: the old rows stay, at 60%, with no skeleton', () => {
    render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" rowProps={hooks} loading />)
    const table = screen.getByRole('table', { name: 'Payments' })
    expect(table).toHaveAttribute('aria-busy', 'true')
    expect(table).toHaveClass('opacity-60')
    expect(screen.getAllByTestId('payment')).toHaveLength(4)
    expect(table.querySelector('[data-skeleton]')).toBeNull()
  })

  it('empty: the empty state in place of the table', () => {
    render(
      <DataTable
        caption="Payments"
        columns={columns}
        rows={[]}
        rowKey="id"
        data-testid="payments-table"
        empty={{ title: 'No payments in December', body: 'Import a statement to see them here.', action: <button type="button">Import statement</button> }}
      />,
    )
    expect(screen.queryByRole('table')).toBeNull()
    const root = screen.getByTestId('payments-table')
    expect(root).toHaveTextContent('No payments in December')
    expect(root).toHaveTextContent('Import a statement to see them here.')
    expect(within(root).getByRole('button', { name: 'Import statement' })).toBeInTheDocument()
  })

  it('error: the error state in place of the table, with Try again', async () => {
    const retry = vi.fn()
    render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" error={{ title: "Couldn't load payments", onRetry: retry }} />)
    expect(screen.queryByRole('table')).toBeNull()
    expect(screen.getByRole('alert')).toHaveTextContent("Couldn't load payments")
    await userEvent.setup().click(screen.getByRole('button', { name: 'Try again' }))
    expect(retry).toHaveBeenCalledTimes(1)
  })
})

describe('DataTable on a phone', () => {
  const phoneRow = (p: Payment) => <Row title={p.payee} description={p.category} value={money(p.cents)} onClick={() => {}} data-testid="payment" data-id={String(p.id)} />

  it('renders each record as a Row, in a list named by the caption', () => {
    phoneWindow()
    render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" phone={phoneRow} data-testid="payments-table" />)
    expect(screen.queryByRole('table')).toBeNull()
    const list = screen.getByRole('list', { name: 'Payments' })
    expect(within(list).getAllByRole('listitem')).toHaveLength(4)
    expect(screen.getAllByTestId('payment').map((b) => b.tagName)).toEqual(['BUTTON', 'BUTTON', 'BUTTON', 'BUTTON'])
    expect(screen.getByTestId('payments-table')).toContainElement(list)
  })

  it('draws a heading above each group and names each group list by it', () => {
    phoneWindow()
    render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" phone={phoneRow} groupBy={(p) => p.day} groupAside={() => 'net'} />)
    const monday = screen.getByRole('list', { name: 'Mon 23 Nov net' })
    expect(within(monday).getAllByRole('listitem')).toHaveLength(3)
    expect(within(screen.getByRole('list', { name: 'Tue 24 Nov net' })).getAllByRole('listitem')).toHaveLength(1)
  })

  it('loading on a phone draws skeleton rows', () => {
    phoneWindow()
    const { container } = render(<DataTable caption="Payments" columns={columns} rows={[]} rowKey="id" phone={phoneRow} loading />)
    expect(screen.queryByRole('table')).toBeNull()
    expect(container.querySelector('[data-skeleton]')).not.toBeNull()
  })

  it('without `phone` keeps the table, which scrolls sideways in its box', () => {
    phoneWindow()
    render(<DataTable caption="Sets per muscle" columns={columns} rows={payments} rowKey="id" />)
    expect(screen.getByRole('table', { name: 'Sets per muscle' }).parentElement).toHaveClass('overflow-x-auto')
  })
})

describe('DataTable sideways scrolling', () => {
  it('scrolls in its own box until it is measured, so the page never scrolls sideways', () => {
    render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" />)
    expect(screen.getByRole('table').parentElement).toHaveClass('overflow-x-auto')
  })

  it('a wide table scrolls in a box the keyboard can reach, with a fade on the side that has more', () => {
    const fire = manualResizeObserver()
    render(<DataTable caption="Sets per muscle" columns={columns} rows={payments} rowKey="id" />)
    const table = screen.getByRole('table', { name: 'Sets per muscle' })
    const box = table.parentElement!
    size(table, { offsetWidth: 900 })
    size(box, { clientWidth: 360, scrollWidth: 900, scrollLeft: 0 })
    fire()
    const region = screen.getByRole('region', { name: 'Sets per muscle' })
    expect(region).toBe(box)
    expect(region).toHaveAttribute('tabindex', '0')
    expect(region).toHaveClass('overflow-x-auto', 'mask-r-from-[calc(100%-1.5rem)]')

    size(box, { scrollLeft: 200 })
    fireEvent.scroll(box)
    expect(classesOf(box)).toContain('mask-x-from-[calc(100%-1.5rem)]')

    size(box, { scrollLeft: 540 })
    fireEvent.scroll(box)
    expect(classesOf(box)).toContain('mask-l-from-[calc(100%-1.5rem)]')
    expect(classesOf(box)).not.toContain('mask-r-from-[calc(100%-1.5rem)]')
  })

  it('a table that fits does not scroll, so its group headings stick under the page toolbar', () => {
    const fire = manualResizeObserver()
    render(<DataTable caption="Payments" columns={columns} rows={payments} rowKey="id" groupBy={(p) => p.day} />)
    const table = screen.getByRole('table', { name: 'Payments' })
    const box = table.parentElement!
    size(table, { offsetWidth: 800 })
    size(box, { clientWidth: 800, scrollWidth: 800, scrollLeft: 0 })
    fire()
    expect(box).not.toHaveClass('overflow-x-auto')
    expect(box).not.toHaveAttribute('tabindex')
    expect(screen.queryByRole('region')).toBeNull()
    expect(classesOf(box).some((c) => c.startsWith('mask-'))).toBe(false)
  })
})

describe('DataTable type scale', () => {
  it('uses the roles only: no typed sizes, line heights or tracking', () => {
    const { container } = render(<DataTable caption="Payments" columns={sortable} rows={payments} rowKey="id" groupBy={(p) => p.day} onRowClick={() => {}} />)
    const typed = [...container.querySelectorAll<HTMLElement>('*')].flatMap((el) => [...el.classList].filter((c) => /^(touch:)?text-\[|^leading-|^tracking-|^text-(xs|sm|base|lg|xl)$/.test(c)))
    expect(typed).toEqual([])
  })
})
