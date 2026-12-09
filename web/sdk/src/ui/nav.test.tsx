import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { Segmented, TabNav, Tabs, TabsContent, TabsList, TabsTrigger, type SegmentedOption, type TabNavItem } from './nav'

const budgetTabs: TabNavItem[] = [
  { to: '/budget', label: 'Overview', end: true },
  { to: '/budget/payments', label: 'Payments', count: 9 },
  { to: '/budget/suggestions', label: 'Suggestions', count: 1, countLabel: '1 suggestion to review', countTone: 'accent' },
  { to: '/budget/goals', label: 'Goals', mark: { state: 'warning', label: 'Off target' } },
]

function Where() {
  return <p data-testid="where">{useLocation().pathname}</p>
}

function renderTabNav(at: string, items: TabNavItem[] = budgetTabs) {
  return render(
    <MemoryRouter initialEntries={[at]}>
      <TabNav label="Budget" items={items} data-testid="budget-tabs" />
      <Where />
    </MemoryRouter>,
  )
}

describe('TabNav', () => {
  it('is a nav named by its label, with one router link per item', () => {
    renderTabNav('/budget')
    const nav = screen.getByRole('navigation', { name: 'Budget' })
    expect(nav).toHaveAttribute('data-testid', 'budget-tabs')
    const links = within(nav).getAllByRole('link')
    expect(links.map((link) => link.getAttribute('href'))).toEqual(['/budget', '/budget/payments', '/budget/suggestions', '/budget/goals'])
  })

  it('marks the current link with aria-current="page" and the accent bar, and only that one', () => {
    renderTabNav('/budget/payments')
    const current = screen.getByRole('link', { current: 'page' })
    expect(current).toHaveAttribute('href', '/budget/payments')
    expect(current).toHaveClass('border-accent', 'text-fg')
    expect(screen.getByRole('link', { name: 'Overview' })).not.toHaveAttribute('aria-current')
    expect(screen.getByRole('link', { name: 'Overview' })).not.toHaveClass('border-accent')
  })

  it('with `end`, the first tab is current only on its own address', () => {
    renderTabNav('/budget/goals')
    expect(screen.getByRole('link', { name: 'Overview' })).not.toHaveAttribute('aria-current')
    expect(screen.getByRole('link', { current: 'page' })).toHaveAttribute('href', '/budget/goals')
  })

  it('without `end`, a tab stays current on the pages under it', () => {
    renderTabNav('/budget/payments/42', [
      { to: '/budget', label: 'Overview', end: true },
      { to: '/budget/payments', label: 'Payments' },
    ])
    expect(screen.getByRole('link', { current: 'page' })).toHaveAttribute('href', '/budget/payments')
  })

  it('follows a click to another tab', async () => {
    renderTabNav('/budget')
    await userEvent.setup().click(screen.getByRole('link', { name: /^Payments/ }))
    expect(screen.getByTestId('where')).toHaveTextContent('/budget/payments')
    expect(screen.getByRole('link', { current: 'page' })).toHaveAttribute('href', '/budget/payments')
  })

  it("a link's text is exactly its label when it has no count or mark", () => {
    renderTabNav('/budget')
    expect(screen.getByRole('link', { name: 'Overview' }).textContent).toBe('Overview')
  })

  it('reads a count with no countLabel as a plain total after the name, in the quiet tone', () => {
    renderTabNav('/budget')
    const link = screen.getByRole('link', { name: 'Payments 9' })
    const count = link.querySelector('[data-count]')
    expect(count).toHaveTextContent('9')
    expect(count).toHaveAttribute('data-tone', 'quiet')
    expect(count).not.toHaveAttribute('role')
  })

  it('reads countLabel with the name, and draws countTone', () => {
    renderTabNav('/budget')
    const link = screen.getByRole('link', { name: 'Suggestions 1 suggestion to review' })
    const count = within(link).getByRole('img', { name: '1 suggestion to review' })
    expect(count).toHaveTextContent('1')
    expect(count).toHaveAttribute('data-tone', 'accent')
  })

  it('puts countProps on the count element, so an old test id still finds it', () => {
    renderTabNav('/budget', [{ to: '/budget/payments', label: 'Payments', count: 3, countProps: { 'data-testid': 'payments-count' } }])
    const count = screen.getByTestId('payments-count')
    expect(count).toHaveTextContent('3')
    expect(screen.getByRole('link', { name: 'Payments 3' })).toContainElement(count)
  })

  it('a mark is a state icon whose words are part of the name', () => {
    renderTabNav('/budget')
    const link = screen.getByRole('link', { name: 'Goals Off target' })
    expect(link.querySelector('svg')).not.toBeNull()
    expect(within(link).getByText('Off target')).toHaveClass('sr-only')
  })

  it('passes data-* attributes through to each link', () => {
    renderTabNav('/budget', [
      { to: '/budget', label: 'Overview', end: true, 'data-testid': 'tab-overview' },
      { to: '/budget/payments', label: 'Payments', 'data-tab': 'payments' },
    ])
    expect(screen.getByTestId('tab-overview')).toHaveAttribute('href', '/budget')
    expect(screen.getByRole('link', { name: 'Payments' })).toHaveAttribute('data-tab', 'payments')
  })
})

describe('Tabs', () => {
  function Panels({ onValueChange }: { onValueChange?: (value: string) => void }) {
    const [value, setValue] = useState('month')
    return (
      <Tabs
        value={value}
        onValueChange={(next) => {
          setValue(next)
          onValueChange?.(next)
        }}
      >
        <TabsList aria-label="Views">
          <TabsTrigger value="month">Month</TabsTrigger>
          <TabsTrigger value="review" count={4} countLabel="4 to review" countTone="accent" countProps={{ 'data-testid': 'review-count' }}>
            Review
          </TabsTrigger>
          <TabsTrigger value="goals" count={2} mark={{ state: 'warning', label: 'Off target' }}>
            Goals
          </TabsTrigger>
        </TabsList>
        <TabsContent value="month">Month panel</TabsContent>
        <TabsContent value="review">Review panel</TabsContent>
        <TabsContent value="goals">Goals panel</TabsContent>
      </Tabs>
    )
  }

  it('is a tablist of tabs, with the panel of the selected one', () => {
    render(<Panels />)
    const list = screen.getByRole('tablist', { name: 'Views' })
    const tabs = within(list).getAllByRole('tab')
    expect(tabs).toHaveLength(3)
    expect(screen.getByRole('tab', { name: 'Month' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tab', { name: 'Month' })).toHaveClass('data-[state=active]:border-accent')
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Month panel')
    expect(screen.getByRole('tabpanel')).toHaveAccessibleName('Month')
  })

  it("a trigger's text is exactly its label when it has no count or mark", () => {
    render(<Panels />)
    expect(screen.getByRole('tab', { name: 'Month' }).textContent).toBe('Month')
  })

  it('takes the same count and mark extras as TabNav', () => {
    render(<Panels />)
    const review = screen.getByRole('tab', { name: 'Review 4 to review' })
    expect(within(review).getByTestId('review-count')).toHaveAttribute('data-tone', 'accent')
    expect(within(review).getByRole('img', { name: '4 to review' })).toHaveTextContent('4')
    const goals = screen.getByRole('tab', { name: 'Goals 2 Off target' })
    expect(goals.querySelector('[data-count]')).toHaveAttribute('data-tone', 'quiet')
  })

  it('arrow keys move between tabs and show their panel; it is driven by value and onValueChange', async () => {
    const onValueChange = vi.fn()
    render(<Panels onValueChange={onValueChange} />)
    const user = userEvent.setup()
    await user.tab()
    expect(screen.getByRole('tab', { name: 'Month' })).toHaveFocus()
    await user.keyboard('{ArrowRight}')
    expect(screen.getByRole('tab', { name: /^Review/ })).toHaveFocus()
    expect(onValueChange).toHaveBeenLastCalledWith('review')
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Review panel')
    await user.keyboard('{ArrowLeft}{ArrowLeft}') // wraps to the last tab
    expect(screen.getByRole('tab', { name: /^Goals/ })).toHaveFocus()
    expect(screen.getByRole('tab', { name: /^Goals/ })).toHaveAttribute('aria-selected', 'true')
    expect(onValueChange).toHaveBeenLastCalledWith('goals')
  })

  it('does not change by itself when the value is held by the caller', async () => {
    const onValueChange = vi.fn()
    render(
      <Tabs value="a" onValueChange={onValueChange}>
        <TabsList aria-label="Held">
          <TabsTrigger value="a">A</TabsTrigger>
          <TabsTrigger value="b">B</TabsTrigger>
        </TabsList>
        <TabsContent value="a">Panel A</TabsContent>
        <TabsContent value="b">Panel B</TabsContent>
      </Tabs>,
    )
    await userEvent.setup().click(screen.getByRole('tab', { name: 'B' }))
    expect(onValueChange).toHaveBeenCalledWith('b')
    expect(screen.getByRole('tab', { name: 'A' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Panel A')
  })

  it('a disabled tab looks disabled (dimmed, no hover, no pointer) and cannot be chosen', async () => {
    const onValueChange = vi.fn()
    render(
      <Tabs value="a" onValueChange={onValueChange}>
        <TabsList aria-label="Some off">
          <TabsTrigger value="a">A</TabsTrigger>
          <TabsTrigger value="b" disabled>
            B
          </TabsTrigger>
        </TabsList>
        <TabsContent value="a">Panel A</TabsContent>
        <TabsContent value="b">Panel B</TabsContent>
      </Tabs>,
    )
    const off = screen.getByRole('tab', { name: 'B' })
    expect(off).toBeDisabled()
    expect(off).toHaveClass('disabled:opacity-50', 'disabled:cursor-default', 'disabled:hover:text-fg-2')
    await userEvent.setup().click(off)
    expect(onValueChange).not.toHaveBeenCalled()
  })
})

describe('Segmented', () => {
  const periods: SegmentedOption[] = [
    { value: 'month', label: 'Month' },
    { value: 'year', label: 'Year' },
    { value: 'range', label: 'Range', disabled: true },
    { value: 'all', label: 'All time' },
  ]

  function Period({ options = periods, start = 'month', onChange }: { options?: SegmentedOption[]; start?: string; onChange?: (v: string) => void }) {
    const [value, setValue] = useState(start)
    return (
      <Segmented
        label="Period"
        value={value}
        onValueChange={(next) => {
          setValue(next)
          onChange?.(next)
        }}
        options={options}
        data-testid="period-switch"
      />
    )
  }

  it('is a radiogroup named by its label (not drawn), with aria-checked on the chosen option', () => {
    render(<Period />)
    const group = screen.getByRole('radiogroup', { name: 'Period' })
    expect(group).toHaveAttribute('data-testid', 'period-switch')
    expect(screen.queryByText('Period')).toBeNull()
    expect(within(group).getAllByRole('radio').map((radio) => radio.getAttribute('aria-checked'))).toEqual(['true', 'false', 'false', 'false'])
    // The chosen one is a box with a border, not only a shade.
    expect(screen.getByRole('radio', { name: 'Month' })).toHaveClass('border-line-strong', 'bg-surface')
    expect(screen.getByRole('radio', { name: 'Year' })).not.toHaveClass('border-line-strong')
  })

  it('has one tab stop: the chosen option', async () => {
    render(
      <>
        <Period start="year" />
        <button type="button">After</button>
      </>,
    )
    expect(screen.getAllByRole('radio').map((radio) => radio.tabIndex)).toEqual([-1, 0, -1, -1])
    const user = userEvent.setup()
    await user.tab()
    expect(screen.getByRole('radio', { name: 'Year' })).toHaveFocus()
    await user.tab()
    expect(screen.getByRole('button', { name: 'After' })).toHaveFocus()
  })

  it('keeps a tab stop when no option is chosen', () => {
    render(<Period start="none" />)
    expect(screen.getAllByRole('radio').map((radio) => radio.tabIndex)).toEqual([0, -1, -1, -1])
  })

  it('arrow keys move and pick, skip a disabled option and wrap', async () => {
    const onChange = vi.fn()
    render(<Period onChange={onChange} />)
    const user = userEvent.setup()
    await user.tab()
    await user.keyboard('{ArrowRight}')
    expect(screen.getByRole('radio', { name: 'Year' })).toHaveFocus()
    expect(screen.getByRole('radio', { name: 'Year' })).toHaveAttribute('aria-checked', 'true')
    await user.keyboard('{ArrowRight}') // Range is disabled
    expect(screen.getByRole('radio', { name: 'All time' })).toHaveFocus()
    expect(screen.getByRole('radio', { name: 'All time' })).toHaveAttribute('aria-checked', 'true')
    await user.keyboard('{ArrowDown}') // wraps
    expect(screen.getByRole('radio', { name: 'Month' })).toHaveFocus()
    await user.keyboard('{ArrowUp}') // wraps back
    expect(screen.getByRole('radio', { name: 'All time' })).toHaveFocus()
    await user.keyboard('{ArrowLeft}')
    expect(screen.getByRole('radio', { name: 'Year' })).toHaveAttribute('aria-checked', 'true')
    expect(onChange.mock.calls.map(([value]) => value)).toEqual(['year', 'all', 'month', 'all', 'year'])
  })

  it('picks by click; a disabled option cannot be picked', async () => {
    const onChange = vi.fn()
    render(<Period onChange={onChange} />)
    const user = userEvent.setup()
    expect(screen.getByRole('radio', { name: 'Range' })).toBeDisabled()
    await user.click(screen.getByRole('radio', { name: 'Range' }))
    expect(onChange).not.toHaveBeenCalled()
    await user.click(screen.getByRole('radio', { name: 'All time' }))
    expect(onChange).toHaveBeenCalledWith('all')
    expect(screen.getByRole('radio', { name: 'All time' })).toHaveAttribute('aria-checked', 'true')
  })

  it('an option count is a plain total read after the label; countLabel replaces it', () => {
    render(
      <Period
        options={[
          { value: 'all', label: 'All' },
          { value: 'uncategorised', label: 'Needs a category', count: 9 },
          { value: 'review', label: 'To check', count: 2, countLabel: '2 to check' },
        ]}
        start="all"
      />,
    )
    expect(screen.getByRole('radio', { name: 'All' }).textContent).toBe('All')
    expect(screen.getByRole('radio', { name: 'Needs a category 9' })).toBeInTheDocument()
    const review = screen.getByRole('radio', { name: 'To check 2 to check' })
    expect(within(review).getByRole('img', { name: '2 to check' })).toHaveTextContent('2')
  })

  it('each option is drawn small but marks and grows a 44px touch area', () => {
    render(<Period />)
    for (const radio of screen.getAllByRole('radio')) {
      expect(radio).toHaveAttribute('data-hit-area')
      expect(radio).toHaveClass('relative', 'touch:after:absolute', 'touch:after:-inset-y-0.75', "touch:after:content-['']")
    }
  })
})
