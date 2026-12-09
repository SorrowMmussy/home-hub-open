// The chart pieces of the kit: names, marks and their hooks, legends, the
// keyboard walk, formatters, Present mode, and the frame around a chart. Made-up numbers only.
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setPresentMode } from '../present'
import {
  ChartFrame,
  ColumnChart,
  Legend,
  LineChart,
  RankBars,
  Sparkline,
  StackedBar,
  vizColor,
  type ChartTable,
  type ColumnDatum,
  type LabelForm,
  type LinePoint,
  type MarkProps,
  type RankRow,
  type StackedPart,
} from './charts'

beforeEach(() => localStorage.clear())
afterEach(() => {
  act(() => setPresentMode(false))
  localStorage.clear()
})

const NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
const MONTHS = NAMES.map((_, i) => `2026-${String(i + 1).padStart(2, '0')}`)
const monthName = (key: string) => NAMES[Number(key.slice(5)) - 1] ?? key
const formatMonth = (key: string, form: LabelForm) => (form === 'long' ? `${monthName(key)} 2026` : monthName(key).slice(0, 3))
const euros = (v: number) => `${v < 0 ? '−' : ''}€${Math.abs(v).toLocaleString('en-GB')}`

/** Spent per month: €1,000 in January, €100 more each month, December not started. */
const spending: ColumnDatum[] = MONTHS.map((key, i) => ({ key, values: { out: i < 11 ? 1000 + i * 100 : null } }))
const spendingTable: ChartTable = {
  caption: 'Spending by month, 2026',
  columns: ['Month', 'Spent'],
  rows: spending.map((d) => [formatMonth(d.key, 'long'), d.values.out === null ? 'Not yet' : euros(d.values.out ?? 0)]),
}

const monthHooks: MarkProps<ColumnDatum> = (m) => {
  if (m.kind === 'column') return { 'data-testid': 'chart-month', 'data-month': m.datum?.key }
  if (m.kind === 'bar' || m.kind === 'segment') return { 'data-testid': `mark-${m.series}`, 'data-month': m.datum?.key }
  if (m.kind === 'tick') return { 'data-testid': `tick-${m.axis}` }
  if (m.kind === 'tooltip') return { 'data-testid': 'chart-tooltip' }
  if (m.kind === 'readout') return { 'data-testid': 'chart-readout' }
  if (m.kind === 'legend') return { 'data-testid': `legend-${m.series}` }
  return undefined
}

const texts = (els: HTMLElement[]) => els.map((el) => el.textContent)

describe('vizColor', () => {
  it('is the token alone at full strength and the token over the sheet when dimmed', () => {
    expect(vizColor('viz-2')).toBe('var(--viz-2)')
    expect(vizColor('viz-2', { strength: 1 })).toBe('var(--viz-2)')
    expect(vizColor('viz-2', { strength: 0.45 })).toBe('color-mix(in oklab, var(--viz-2) 45%, var(--surface))')
    expect(vizColor('other')).toBe('var(--viz-other)')
    expect(vizColor('viz-seq-3', { strength: 0.6 })).toBe('color-mix(in oklab, var(--viz-seq-3) 60%, var(--surface))')
  })
})

describe('ColumnChart', () => {
  function spendingChart(props: Partial<React.ComponentProps<typeof ColumnChart>> = {}) {
    return render(
      <ChartFrame title="Spending by month" aside="2026" caption="November €2,000. An average month is €1,500." table={spendingTable} private>
        <ColumnChart
          data={spending}
          series={[{ key: 'out', label: 'Spent', color: 'viz-2' }]}
          formatValue={euros}
          formatLabel={formatMonth}
          markProps={monthHooks}
          data-testid="spending-columns"
          {...props}
        />
      </ChartFrame>,
    )
  }

  it('is one picture named by its frame and described by its caption, with one column per datum', () => {
    spendingChart()
    const plot = screen.getByRole('img', { name: 'Spending by month' })
    expect(plot).toHaveAccessibleDescription('November €2,000. An average month is €1,500.')
    expect(screen.getByTestId('spending-columns')).toContainElement(plot)
    // Every month has its hit area, the full height of the plot; a month without a value draws no bar.
    expect(screen.getAllByTestId('chart-month').map((el) => el.dataset.month)).toEqual(MONTHS)
    expect(screen.getAllByTestId('mark-out')).toHaveLength(11)
    expect(screen.getByRole('img', { name: 'March 2026: €1,200' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: 'December 2026' })).toBeInTheDocument()
  })

  it('has no legend for one series and a legend above the plot for two', () => {
    const { unmount } = spendingChart()
    expect(screen.queryByRole('list', { name: 'Legend' })).not.toBeInTheDocument()
    unmount()
    render(
      <ColumnChart
        data={spending.map((d) => ({ key: d.key, values: { in: 2500, out: d.values.out } }))}
        layout="grouped"
        series={[
          { key: 'in', label: 'Money in', color: 'viz-1' },
          { key: 'out', label: 'Money out', color: 'viz-2' },
        ]}
        markProps={monthHooks}
      />,
    )
    const legend = screen.getByRole('list', { name: 'Legend' })
    expect(texts(within(legend).getAllByRole('listitem'))).toEqual(['Money in', 'Money out'])
    expect(screen.getByTestId('legend-in')).toBeInTheDocument()
    // The legend comes before the plot.
    expect(legend.compareDocumentPosition(screen.getByRole('img', { name: 'Money in, Money out' })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    // Grouped: a bar per value, in the series' own colours.
    expect(screen.getAllByTestId('mark-in')).toHaveLength(12)
    expect(screen.getAllByTestId('mark-out')).toHaveLength(11)
    expect(screen.getAllByTestId('mark-in')[0]).toHaveAttribute('fill', 'var(--viz-1)')
  })

  it('writes the value axis and the tooltip with formatValue, the other axis and the names with formatLabel', async () => {
    spendingChart()
    expect(texts(screen.getAllByTestId('tick-y'))).toEqual(['€0', '€1,000', '€2,000'])
    expect(texts(screen.getAllByTestId('tick-x'))).toEqual(NAMES.map((n) => n.slice(0, 3)))
    expect(screen.queryByTestId('chart-tooltip')).not.toBeInTheDocument()
    await userEvent.setup().hover(screen.getByRole('img', { name: 'March 2026: €1,200' }))
    expect(screen.getByTestId('chart-tooltip')).toHaveTextContent('March 2026€1,200')
  })

  it('is one tab stop: arrows skip disabled columns, Home and End go to the ends, Enter picks', async () => {
    const onSelect = vi.fn()
    spendingChart({ selected: '2026-03', onSelect, disabled: (d) => d.values.out === null || d.key === '2026-05' })
    const user = userEvent.setup()
    const columns = screen.getAllByTestId('chart-month')
    expect(columns.filter((c) => c.tabIndex === 0).map((c) => c.dataset.month)).toEqual(['2026-03'])
    expect(screen.getByRole('button', { name: 'March 2026: €1,200' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'May 2026: €1,400' })).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByRole('button', { name: 'December 2026' })).toHaveAttribute('aria-disabled', 'true')

    act(() => screen.getByRole('button', { name: 'March 2026: €1,200' }).focus())
    expect(screen.getByTestId('chart-tooltip')).toHaveTextContent('March 2026€1,200')
    await user.keyboard('{ArrowRight}')
    expect(screen.getByRole('button', { name: 'April 2026: €1,300' })).toHaveFocus()
    await user.keyboard('{ArrowRight}')
    expect(screen.getByRole('button', { name: 'June 2026: €1,500' })).toHaveFocus()
    expect(screen.getByTestId('chart-tooltip')).toHaveTextContent('June 2026€1,500')
    await user.keyboard('{End}')
    expect(screen.getByRole('button', { name: 'November 2026: €2,000' })).toHaveFocus()
    await user.keyboard('{ArrowRight}')
    expect(screen.getByRole('button', { name: 'November 2026: €2,000' })).toHaveFocus()
    await user.keyboard('{Home}')
    expect(screen.getByRole('button', { name: 'January 2026: €1,000' })).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(onSelect).toHaveBeenCalledWith('2026-01', spending[0])
    // Only the focused column is in the tab order now.
    expect(screen.getAllByTestId('chart-month').filter((c) => c.tabIndex === 0).map((c) => c.dataset.month)).toEqual(['2026-01'])

    await user.click(screen.getByRole('button', { name: 'December 2026' }))
    expect(onSelect).toHaveBeenCalledTimes(1)
  })

  it('draws the chosen column at full strength and the others dimmed, by vizColor', () => {
    const { unmount } = spendingChart({ selected: '2026-03', onSelect: () => {} })
    const bars = screen.getAllByTestId('mark-out')
    expect(bars.filter((b) => b.getAttribute('fill') === 'var(--viz-2)').map((b) => b.dataset.month)).toEqual(['2026-03'])
    expect(bars.filter((b) => b.getAttribute('fill') === vizColor('viz-2', { strength: 0.45 }))).toHaveLength(10)
    // The chosen month's axis label is set in fg and semibold, so the choice is not colour alone.
    expect(screen.getAllByTestId('tick-x')[2]).toHaveClass('fill-fg', 'font-semibold')
    unmount()
    // No choice (a year view): all at full strength.
    spendingChart({ selected: null, onSelect: () => {} })
    expect(screen.getAllByTestId('mark-out').every((b) => b.getAttribute('fill') === 'var(--viz-2)')).toBe(true)
  })

  it('stacks parts with a segment each, and draws negative values below the baseline', () => {
    render(
      <ColumnChart
        data={[
          { key: '2026-01', values: { salary: 3000, other: 200 } },
          { key: '2026-02', values: { salary: 3000, other: 0 } },
        ]}
        layout="stacked"
        series={[
          { key: 'salary', label: 'Salary', color: 'viz-in-1' },
          { key: 'other', label: 'Other', color: vizColor('other') },
        ]}
        markProps={monthHooks}
      />,
    )
    expect(screen.getAllByTestId('mark-salary')).toHaveLength(2)
    expect(screen.getAllByTestId('mark-other')).toHaveLength(1)
    expect(screen.getByTestId('mark-other')).toHaveAttribute('fill', 'var(--viz-other)')
  })

  it('draws a negative value down from the zero baseline', () => {
    render(
      <ColumnChart
        data={[
          { key: '2026-01', values: { moved: 500 } },
          { key: '2026-02', values: { moved: -300 } },
        ]}
        series={[{ key: 'moved', label: 'Money moved', color: 'viz-3' }]}
        markProps={monthHooks}
      />,
    )
    const [up, down] = screen.getAllByTestId('mark-moved')
    const start = (d: string | null | undefined) => (d?.match(/^M[\d.]+,([\d.]+)V([\d.]+)/) ?? []).slice(1).map(Number)
    const [upBase = 0, upEnd = 0] = start(up?.getAttribute('d'))
    const [downBase = 0, downEnd = 0] = start(down?.getAttribute('d'))
    expect(upEnd).toBeLessThan(upBase)
    expect(downEnd).toBeGreaterThan(downBase)
    expect(downBase).toBe(upBase)
  })

  it('with a readout, says the values of the latest column at rest and of the column in focus', async () => {
    render(<ColumnChart data={spending} series={[{ key: 'out', label: 'Spent', color: 'viz-2' }]} formatValue={euros} formatLabel={formatMonth} readout markProps={monthHooks} />)
    expect(screen.getByTestId('chart-readout')).toHaveTextContent('November 2026: €2,000')
    act(() => screen.getByRole('img', { name: 'November 2026: €2,000' }).focus())
    await userEvent.setup().keyboard('{ArrowLeft}')
    expect(screen.getByTestId('chart-readout')).toHaveTextContent('October 2026: €1,900')
  })

  it('in Present mode a private chart keeps its shape and loses its numbers', async () => {
    setPresentMode(true)
    spendingChart()
    expect(screen.queryAllByTestId('tick-y')).toHaveLength(0)
    expect(texts(screen.getAllByTestId('tick-x'))).toHaveLength(12)
    expect(screen.getAllByTestId('mark-out')).toHaveLength(11)
    expect(screen.getByRole('img', { name: 'March 2026: ••••' })).toBeInTheDocument()
    // The table twin's cells are the module's `Money`; the chart itself prints no amount.
    expect(within(screen.getByTestId('spending-columns')).queryByText(/€/)).not.toBeInTheDocument()
    await userEvent.setup().hover(screen.getByRole('img', { name: 'March 2026: ••••' }))
    expect(screen.getByTestId('chart-tooltip')).toHaveTextContent('March 2026••••')
  })

  it('keeps its numbers in Present mode when it is not private', () => {
    setPresentMode(true)
    render(<ColumnChart data={spending} series={[{ key: 'out', label: 'Spent', color: 'viz-2' }]} formatValue={euros} formatLabel={formatMonth} markProps={monthHooks} />)
    expect(screen.getAllByTestId('tick-y')).toHaveLength(3)
    expect(screen.getByRole('img', { name: 'March 2026: €1,200' })).toBeInTheDocument()
  })
})

describe('LineChart', () => {
  type Week = LinePoint & { version?: number }
  const days = (values: (number | null)[]): Week[] => values.map((y, i) => ({ x: i + 1, y }))
  const formatDay = (x: number, form: LabelForm) => (form === 'long' ? `Day ${x}` : `D${x}`)
  const dollars = (v: number) => `$${v.toFixed(2)}`
  const lineHooks: MarkProps<Week | { value: number }> = (m) => {
    if (m.kind === 'point') return { 'data-testid': `point-${m.series}` }
    if (m.kind === 'line') return { 'data-testid': `line-${m.series}` }
    if (m.kind === 'label') return { 'data-testid': m.series ? `direct-${m.series}` : 'direct-reference' }
    if (m.kind === 'reference') return { 'data-testid': 'reference' }
    if (m.kind === 'tick') return { 'data-testid': `tick-${m.axis}` }
    if (m.kind === 'readout') return { 'data-testid': 'chart-readout' }
    if (m.kind === 'tooltip') return { 'data-testid': 'chart-tooltip' }
    return undefined
  }

  it('is one picture with a point element for every datum, a stepped series included', () => {
    render(
      <LineChart
        aria-label="Price against the sell point"
        series={[
          { key: 'price', label: 'Price', color: 'viz-1', data: days([20, 22, 21, 25, 24, 26]) },
          { key: 'sell', label: 'Sell point', color: 'viz-2', curve: 'step', icon: 'flag', data: [{ x: 1, y: 40, version: 1 }, { x: 4, y: 44, version: 2 }] },
        ]}
        formatValue={dollars}
        formatLabel={formatDay}
        markProps={lineHooks}
      />,
    )
    expect(screen.getByRole('img', { name: 'Price against the sell point' })).toBeInTheDocument()
    expect(screen.getAllByTestId('point-price')).toHaveLength(6)
    expect(screen.getAllByTestId('point-sell')).toHaveLength(2)
    // The step holds its value to the end of the chart: its path ends with a horizontal run.
    expect(screen.getByTestId('line-sell').getAttribute('d')).toMatch(/V[\d.]+H[\d.]+$/)
    // Direct labels for two to four series, the icon before the sell point's label.
    expect(screen.getByTestId('direct-price')).toHaveTextContent('Price $26.00')
    expect(screen.getByTestId('direct-sell')).toHaveTextContent('Sell point $44.00')
    expect(screen.getByTestId('direct-sell').querySelector('svg')).not.toBeNull()
    expect(screen.getByTestId('direct-price').querySelector('svg')).toBeNull()
  })

  it('has no legend for one series and a legend for two; a dashed series stays out of it unless asked', () => {
    const one = render(<LineChart series={[{ key: 'net', label: 'Net so far', color: 'viz-1', data: days([1, 2, 3]) }]} markProps={lineHooks} />)
    expect(screen.queryByRole('list', { name: 'Legend' })).not.toBeInTheDocument()
    // One series: the title names it, so no direct label either.
    expect(screen.queryByTestId('direct-net')).not.toBeInTheDocument()
    one.unmount()

    const series = [
      { key: 'weigh', label: 'Weigh-ins', color: vizColor('viz-1', { strength: 0.45 }), marks: 'points' as const, data: days([76.4, 76.1, null, 75.9]) },
      { key: 'trend', label: 'Trend', color: 'viz-1' as const, data: days([76.3, 76.2, 76.0, 75.9]) },
      { key: 'goal', label: 'Goal pace', dash: true, data: [{ x: 1, y: 76.3 }, { x: 4, y: 75.5 }] },
    ]
    const three = render(<LineChart level series={series} markProps={lineHooks} />)
    expect(texts(within(screen.getByRole('list', { name: 'Legend' })).getAllByRole('listitem'))).toEqual(['Weigh-ins', 'Trend'])
    // A dashed series is a reference: 1px fg-3, labelled directly.
    expect(screen.getByTestId('line-goal')).toHaveAttribute('stroke', 'var(--fg-3)')
    expect(screen.getByTestId('line-goal')).toHaveAttribute('stroke-dasharray', '4 4')
    expect(screen.getByTestId('direct-goal')).toHaveTextContent('Goal pace 75.5')
    // A points series draws its readings and no line; a missing reading still has its point element.
    expect(screen.queryByTestId('line-weigh')).not.toBeInTheDocument()
    expect(screen.getAllByTestId('point-weigh')).toHaveLength(4)
    three.unmount()

    render(<LineChart level series={series.map((s) => (s.key === 'goal' ? { ...s, legend: true } : s))} />)
    expect(texts(within(screen.getByRole('list', { name: 'Legend' })).getAllByRole('listitem'))).toEqual(['Weigh-ins', 'Trend', 'Goal pace'])
  })

  it('starts the axis at zero, or near the data for a level', () => {
    const { unmount } = render(<LineChart series={[{ key: 'w', label: 'Weight', color: 'viz-1', data: days([76, 75, 74]) }]} markProps={lineHooks} />)
    expect(texts(screen.getAllByTestId('tick-y'))[0]).toBe('0')
    unmount()
    render(<LineChart level series={[{ key: 'w', label: 'Weight', color: 'viz-1', data: days([76, 75, 74]) }]} markProps={lineHooks} />)
    expect(texts(screen.getAllByTestId('tick-y'))).not.toContain('0')
  })

  it('draws a reference as a dashed line labelled with its icon, its words and its value', () => {
    render(
      <LineChart
        series={[{ key: 'spent', label: 'Spent', color: 'viz-2', data: days([100, 300, 200]) }]}
        references={[{ value: 400, label: 'Limit', icon: 'flag' }]}
        formatValue={euros}
        markProps={lineHooks}
      />,
    )
    expect(screen.getByTestId('reference')).toHaveAttribute('stroke-dasharray', '4 4')
    expect(screen.getByTestId('direct-reference')).toHaveTextContent('Limit €400')
    expect(screen.getByTestId('direct-reference').querySelector('svg')).not.toBeNull()
  })

  it('moves a readout under the chart with the arrow keys, Home and End, written by formatValue and formatLabel', async () => {
    render(
      <LineChart
        series={[
          { key: 'price', label: 'Price', color: 'viz-1', data: days([20, 22, 21, 25]) },
          { key: 'sell', label: 'Sell point', color: 'viz-2', curve: 'step', data: [{ x: 1, y: 40 }, { x: 3, y: 44 }] },
        ]}
        formatValue={dollars}
        formatLabel={formatDay}
        markProps={lineHooks}
      />,
    )
    const user = userEvent.setup()
    expect(screen.getByTestId('chart-readout')).toHaveTextContent('Day 4: Price $25.00, Sell point $44.00')
    expect(texts(screen.getAllByTestId('tick-x'))).toEqual(['D1', 'D2', 'D3', 'D4'])
    expect(texts(screen.getAllByTestId('tick-y'))).toContain('$20.00')
    const stops = screen.getAllByRole('img').filter((el) => el.tabIndex === 0)
    expect(stops).toHaveLength(1)
    act(() => stops[0]?.focus())
    await user.keyboard('{ArrowLeft}')
    // The step holds 44 from day 3 on.
    expect(screen.getByTestId('chart-readout')).toHaveTextContent('Day 3: Price $21.00, Sell point $44.00')
    expect(screen.getByTestId('chart-tooltip')).toHaveTextContent('Day 3$21.00Price$44.00Sell point')
    await user.keyboard('{Home}')
    expect(screen.getByTestId('chart-readout')).toHaveTextContent('Day 1: Price $20.00, Sell point $40.00')
    expect(screen.getByRole('img', { name: 'Day 1: Price $20.00, Sell point $40.00' })).toHaveFocus()
    await user.keyboard('{End}')
    expect(screen.getByRole('img', { name: 'Day 4: Price $25.00, Sell point $44.00' })).toHaveFocus()
  })

  it('picks an x with onSelect and marks it', async () => {
    const onSelect = vi.fn()
    render(<LineChart series={[{ key: 'net', label: 'Net', color: 'viz-1', data: days([1, 2, 3]) }]} selected={2} onSelect={onSelect} formatLabel={formatDay} />)
    expect(screen.getByRole('button', { name: 'Day 2: 2' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Day 2: 2' })).toHaveAttribute('tabindex', '0')
    await userEvent.setup().click(screen.getByRole('button', { name: 'Day 3: 3' }))
    expect(onSelect).toHaveBeenCalledWith(3)
  })

  it('in Present mode hides the values of a private chart in the readout, the labels and the axis', () => {
    setPresentMode(true)
    render(
      <LineChart
        private
        series={[
          { key: 'price', label: 'Price', color: 'viz-1', data: days([20, 22]) },
          { key: 'sell', label: 'Sell point', color: 'viz-2', data: days([40, 40]) },
        ]}
        formatValue={dollars}
        formatLabel={formatDay}
        markProps={lineHooks}
      />,
    )
    expect(screen.getByTestId('chart-readout')).toHaveTextContent('Day 2: Price ••••, Sell point ••••')
    expect(screen.getByTestId('direct-price')).toHaveTextContent('Price ••••')
    expect(screen.queryAllByTestId('tick-y')).toHaveLength(0)
    expect(screen.queryByText(/\$22/)).not.toBeInTheDocument()
  })
})

describe('RankBars', () => {
  const rows: RankRow[] = [
    { id: 'chest', label: 'Chest', value: 9.5, valueText: '9.5 a week, below your range of 10 to 20', range: [10, 20], state: 'warning' },
    { id: 'back', label: 'Back', value: 12, planned: 4, valueText: '12 a week, in range', range: [10, 20] },
    { id: 'other', label: 'Other', value: 3, color: vizColor('other') },
  ]
  const rankHooks: MarkProps<RankRow> = (m) => {
    if (m.kind === 'row') return { 'data-testid': `row-${m.series}` }
    if (m.kind === 'bar') return { 'data-testid': `weeks-${m.series}`, 'data-chart-point': '' }
    if (m.kind === 'tooltip') return { 'data-testid': 'chart-tooltip' }
    return undefined
  }

  it('is a list named by its frame with a row and a bar per datum, each bar named by its label and value', () => {
    render(
      <ChartFrame title="Sets per muscle" table={{ caption: 'Sets per muscle', columns: ['Muscle', 'Sets'], rows: rows.map((r) => [r.label, r.value]) }}>
        <RankBars rows={rows} color="viz-3" markProps={rankHooks} />
      </ChartFrame>,
    )
    const list = screen.getByRole('list', { name: 'Sets per muscle' })
    expect(within(list).getAllByRole('listitem')).toHaveLength(3)
    expect(screen.getByTestId('row-chest')).toBeInTheDocument()
    expect(screen.getByTestId('weeks-chest')).toHaveAccessibleName('Chest: 9.5 a week, below your range of 10 to 20')
    expect(screen.getByTestId('weeks-chest')).toHaveAttribute('data-chart-point', '')
    expect(screen.getByTestId('weeks-other')).toHaveAccessibleName('Other: 3')
    // The value is written at the end of the row; a state brings its icon.
    expect(screen.getByTestId('row-chest')).toHaveTextContent('Chest9.5 a week, below your range of 10 to 20')
    expect(screen.getByTestId('row-chest').querySelector('svg')).not.toBeNull()
    // Planned is an outline after the solid part; the range is two ticks.
    expect(screen.getByTestId('weeks-back').querySelector('[data-planned]')).toHaveClass('border-fg-3')
    expect(screen.getByTestId('weeks-back').querySelectorAll('[data-range]')).toHaveLength(2)
    // One series: no legend.
    expect(screen.queryByRole('list', { name: 'Legend' })).not.toBeInTheDocument()
  })

  it('is one tab stop: the arrow keys move along the rows with a tooltip, Home and End go to the ends', async () => {
    render(<RankBars aria-label="Sets per muscle" rows={rows} markProps={rankHooks} />)
    const user = userEvent.setup()
    expect([screen.getByTestId('weeks-chest'), screen.getByTestId('weeks-back'), screen.getByTestId('weeks-other')].map((b) => b.tabIndex)).toEqual([0, -1, -1])
    act(() => screen.getByTestId('weeks-chest').focus())
    expect(screen.getByTestId('chart-tooltip')).toHaveTextContent('Chest9.5 a week, below your range of 10 to 20Range 10 to 20')
    await user.keyboard('{ArrowDown}')
    expect(screen.getByTestId('weeks-back')).toHaveFocus()
    expect(screen.getByTestId('chart-tooltip')).toHaveTextContent('4 planned')
    await user.keyboard('{End}')
    expect(screen.getByTestId('weeks-other')).toHaveFocus()
    await user.keyboard('{ArrowUp}')
    expect(screen.getByTestId('weeks-back')).toHaveFocus()
    await user.keyboard('{Home}')
    expect(screen.getByTestId('weeks-chest')).toHaveFocus()
  })

  it('picks a row with onSelect and dims the others', async () => {
    const onSelect = vi.fn()
    render(<RankBars aria-label="Mix" rows={rows} selected="back" onSelect={onSelect} markProps={rankHooks} />)
    expect(screen.getByRole('button', { name: 'Back: 12 a week, in range' })).toHaveAttribute('aria-pressed', 'true')
    const user = userEvent.setup()
    act(() => screen.getByRole('button', { name: 'Back: 12 a week, in range' }).focus())
    await user.keyboard('{ArrowDown}{Enter}')
    expect(onSelect).toHaveBeenCalledWith('other', rows[2])
    expect(onSelect).toHaveBeenCalledTimes(1)
    await user.click(screen.getByTestId('row-chest'))
    expect(onSelect).toHaveBeenLastCalledWith('chest', rows[0])
  })

  it('rows that can be picked are 44px touch targets that never overlap: each bar grows to the row and the gap', () => {
    const { container, rerender } = render(<RankBars aria-label="Mix" rows={rows} onSelect={() => {}} markProps={rankHooks} />)
    const bar = screen.getByTestId('weeks-chest')
    expect(bar).toHaveAttribute('data-hit-area')
    // 24px bar + 10px over and under = 44px; the rows are 20px apart on touch, so the areas meet.
    expect(bar).toHaveClass('touch:after:absolute', 'touch:after:-inset-y-2.5')
    expect(bar).not.toHaveClass('relative')
    expect(bar.closest('li')).toHaveClass('relative')
    expect(container.querySelector('ul')).toHaveClass('touch:gap-y-5')
    // The first and last areas reach 10px past their rows: the list keeps that room inside itself, so they
    // never cover "Show as table" above the chart.
    expect(container.querySelector('ul')).toHaveClass('touch:py-2.5')
    // Without onSelect the bars are only for reading: no touch area, no wider gaps.
    rerender(<RankBars aria-label="Mix" rows={rows} markProps={rankHooks} />)
    expect(screen.getByTestId('weeks-chest')).not.toHaveAttribute('data-hit-area')
    expect(container.querySelector('ul')).not.toHaveClass('touch:gap-y-5')
    expect(container.querySelector('ul')).not.toHaveClass('touch:py-2.5')
  })

  it('in Present mode hides the values of a private chart', () => {
    setPresentMode(true)
    render(<RankBars aria-label="Where it went" private rows={[{ id: 'food', label: 'Groceries', value: 412, valueText: '€412' }]} markProps={rankHooks} />)
    expect(screen.getByTestId('weeks-food')).toHaveAccessibleName('Groceries: ••••')
    expect(screen.queryByText('€412')).not.toBeInTheDocument()
  })
})

describe('StackedBar', () => {
  const parts: StackedPart[] = [
    { id: 'done', label: 'Done', value: 3, valueText: '50%', state: 'ok' },
    { id: 'blocked', label: 'Blocked', value: 2, valueText: '33%', state: 'warning' },
    { id: 'held_back', label: 'Held back', value: 1, valueText: '17%', tone: 'neutral', outline: true },
    { id: 'free', label: 'Ready to work on', value: 0, valueText: '0%', tone: 'accent' },
  ]
  const stackHooks: MarkProps<StackedPart> = (m) => (m.kind === 'legend' ? { 'data-testid': `legend-${m.series}` } : undefined)

  it('is one picture named from its label and parts, with a segment per part', () => {
    const { container } = render(<StackedBar label="Items" parts={parts} markProps={stackHooks} data-testid="breakdown" />)
    expect(screen.getByRole('img')).toHaveAccessibleName('Items: 50% Done, 33% Blocked, 17% Held back, 0% Ready to work on')
    const segments = [...container.querySelectorAll<HTMLElement>('[data-segment]')]
    expect(segments.map((s) => s.dataset.segment)).toEqual(['done', 'blocked', 'held_back', 'free'])
    expect(segments.filter((s) => s.style.width !== '0px' && s.style.width !== '0')).toHaveLength(3)
    expect(segments[2]).toHaveClass('border-fg-3')
    expect(screen.getByTestId('breakdown')).toContainElement(screen.getByRole('img'))
  })

  it('has its legend under the bar, with each part\'s value and label', () => {
    render(<StackedBar label="Items" parts={parts} markProps={stackHooks} />)
    expect(screen.getByTestId('legend-done')).toHaveTextContent('50%Done')
    expect(screen.getByTestId('legend-free')).toHaveTextContent('0%Ready to work on')
    // A state part keys its legend entry with the state's icon.
    expect(screen.getByTestId('legend-blocked').querySelector('svg')).not.toBeNull()
    const legend = screen.getByTestId('legend-done').closest('ul')
    expect(screen.getByRole('img').compareDocumentPosition(legend as Node) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('writes a value without valueText with formatValue, and hides private values in Present mode', () => {
    setPresentMode(true)
    render(
      <StackedBar
        label="Time in heart-rate zones"
        private
        parts={[
          { id: 'z1', label: 'Zone 1 warm-up', value: 240, color: 'viz-seq-1' },
          { id: 'z2', label: 'Zone 2 easy', value: 300, color: 'viz-seq-2' },
        ]}
        formatValue={(s) => `${s / 60}:00`}
      />,
    )
    expect(screen.getByRole('img')).toHaveAccessibleName('Time in heart-rate zones: •••• Zone 1 warm-up, •••• Zone 2 easy')
    expect(screen.queryByText('4:00')).not.toBeInTheDocument()
    act(() => setPresentMode(false))
    expect(screen.getByRole('img')).toHaveAccessibleName('Time in heart-rate zones: 4:00 Zone 1 warm-up, 5:00 Zone 2 easy')
  })
})

describe('Sparkline', () => {
  it('is one picture named by its words, a line with a point at its end, and no legend', () => {
    render(
      <Sparkline
        values={[3, 5, 4, 8]}
        color="viz-1"
        label="Net worth rose over the year"
        markProps={(m) => ({ 'data-testid': `spark-${m.kind}` })}
      />,
    )
    expect(screen.getByRole('img', { name: 'Net worth rose over the year' })).toBeInTheDocument()
    expect(screen.getByTestId('spark-line')).toHaveAttribute('stroke-width', '2')
    expect(screen.getByTestId('spark-point')).toHaveAttribute('r', '4')
    expect(screen.queryByRole('list', { name: 'Legend' })).not.toBeInTheDocument()
  })
})

describe('Legend', () => {
  it('keys each item to its mark and puts the hooks on each entry', () => {
    render(
      <Legend
        items={[
          { id: 'in', label: 'Money in', color: 'viz-1' },
          { id: 'trend', label: 'Trend', color: 'viz-1', shape: 'line' },
          { id: 'goal', label: 'Goal pace', dash: true },
          { id: 'blocked', label: 'Blocked', state: 'warning' },
        ]}
        markProps={(m) => ({ 'data-testid': `legend-${m.series}` })}
      />,
    )
    expect(texts(within(screen.getByRole('list', { name: 'Legend' })).getAllByRole('listitem'))).toEqual(['Money in', 'Trend', 'Goal pace', 'Blocked'])
    expect(screen.getByTestId('legend-goal').querySelector('line')).toHaveAttribute('stroke-dasharray', '4 3')
    expect(screen.getByTestId('legend-blocked').querySelector('svg')).not.toBeNull()
  })
})

describe('ChartFrame', () => {
  const twoTables: ChartTable[] = [
    { caption: 'Fair-value versions', columns: ['Version', 'Sell point'], rows: [['1', '$40.00']] },
    { caption: 'Price, last weekly close of each month', columns: ['Week', 'Price'], rows: [['1 Dec', '$27.96']] },
  ]

  it('has a title, an aside, a caption and a table twin that "Show as table" shows to everyone', async () => {
    render(
      <ChartFrame title="Spending by month" aside="2026" caption="November €2,000." table={spendingTable} data-testid="spending-chart">
        <ColumnChart data={spending} series={[{ key: 'out', label: 'Spent', color: 'viz-2' }]} />
      </ChartFrame>,
    )
    expect(screen.getByRole('heading', { level: 2, name: 'Spending by month' })).toBeInTheDocument()
    expect(screen.getByText('2026')).toBeInTheDocument()
    expect(screen.getByText('November €2,000.')).toBeInTheDocument()
    // The twin is in the page for screen readers from the start.
    const table = screen.getByRole('table', { name: 'Spending by month, 2026' })
    expect(within(table).getAllByRole('row')).toHaveLength(13)
    expect(within(table).getByRole('rowheader', { name: 'December 2026' })).toBeInTheDocument()
    expect(table.closest('.sr-only')).not.toBeNull()

    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Show as table' }))
    expect(screen.getByRole('table', { name: 'Spending by month, 2026' }).closest('.sr-only')).toBeNull()
    expect(screen.queryByRole('img', { name: 'Spending by month' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Show as chart' }))
    expect(screen.getByRole('img', { name: 'Spending by month' })).toBeInTheDocument()
  })

  it('keeps the hidden table twin out of the tab order: no scroll box until "Show as table"', async () => {
    const { container } = render(
      <ChartFrame title="Spending by month" table={spendingTable}>
        <ColumnChart data={spending} series={[{ key: 'out', label: 'Spent', color: 'viz-2' }]} />
      </ChartFrame>,
    )
    // Chromium makes a box that scrolls a tab stop; an invisible one is a trap.
    const twin = screen.getByRole('table', { name: 'Spending by month, 2026' })
    expect(twin.closest('.sr-only')).not.toBeNull()
    expect(container.querySelector('.sr-only [data-table-box], .sr-only .overflow-x-auto')).toBeNull()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Show as table' }))
    // Shown, it is the kit's Table again and scrolls sideways in its own box.
    expect(screen.getByRole('table', { name: 'Spending by month, 2026' }).parentElement).toHaveAttribute('data-table-box')
  })

  it('private: in Present mode a caption in words and the plain cells of number columns are hidden, also with the table shown', async () => {
    setPresentMode(true)
    const table: ChartTable = { caption: 'Spent by month', columns: ['Month', 'Spent', 'Share'], rows: [['November 2026', '€2,000.00', 41]] }
    render(
      <ChartFrame title="Spending" caption="November €2,000." table={table} private>
        <ColumnChart data={spending} series={[{ key: 'out', label: 'Spent', color: 'viz-2' }]} />
      </ChartFrame>,
    )
    const amounts = /2,000|41/
    expect(document.body.textContent).not.toMatch(amounts)
    // The row names stay: they say what is hidden.
    expect(screen.getByRole('rowheader', { name: 'November 2026' })).toBeInTheDocument()
    // In the hidden twin a mask is plain text: a reveal button there would be a tab stop nobody sees.
    expect(screen.getAllByRole('button').map((b) => b.textContent)).toEqual(['Show as table'])
    await userEvent.setup().click(screen.getByRole('button', { name: 'Show as table' }))
    expect(document.body.textContent).not.toMatch(amounts)
    expect(screen.getByRole('table', { name: 'Spent by month' })).toHaveTextContent('Hidden')
  })

  it('without private the caption and the table keep their numbers in Present mode', () => {
    setPresentMode(true)
    render(
      <ChartFrame title="Spending by month" caption="November €2,000." table={spendingTable}>
        <ColumnChart data={spending} series={[{ key: 'out', label: 'Spent', color: 'viz-2' }]} />
      </ChartFrame>,
    )
    expect(screen.getByText('November €2,000.')).toBeInTheDocument()
    expect(within(screen.getByRole('table', { name: 'Spending by month, 2026' })).getByText('€1,000')).toBeInTheDocument()
  })

  it('takes a list of tables when the chart holds two kinds of rows', () => {
    render(
      <ChartFrame title="History" table={twoTables}>
        <LineChart series={[{ key: 'p', label: 'Price', color: 'viz-1', data: [{ x: 1, y: 27.96 }] }]} />
      </ChartFrame>,
    )
    expect(screen.getByRole('table', { name: 'Fair-value versions' })).toBeInTheDocument()
    expect(screen.getByRole('table', { name: 'Price, last weekly close of each month' })).toBeInTheDocument()
  })

  it('draws a skeleton on the first load, and keeps the old chart dimmed while it loads again', () => {
    const chart = (loading: boolean) => (
      <ChartFrame title="Spending by month" table={spendingTable} loading={loading}>
        <ColumnChart data={spending} series={[{ key: 'out', label: 'Spent', color: 'viz-2' }]} />
      </ChartFrame>
    )
    const { container, rerender } = render(chart(true))
    expect(container.querySelector('[data-skeleton]')).not.toBeNull()
    expect(screen.queryByRole('img', { name: 'Spending by month' })).not.toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
    rerender(chart(false))
    expect(screen.getByRole('img', { name: 'Spending by month' })).toBeInTheDocument()
    rerender(chart(true))
    const plot = screen.getByRole('img', { name: 'Spending by month' })
    expect(plot.closest('.opacity-60')).not.toBeNull()
    expect(container.querySelector('[data-skeleton]')).toBeNull()
    expect(container.querySelector('[data-chart-frame]')).toHaveAttribute('aria-busy', 'true')
  })

  it('draws the error in the frame with "Try again"', async () => {
    const onRetry = vi.fn()
    render(
      <ChartFrame title="Spending by month" table={spendingTable} error={{ title: "Couldn't load spending", onRetry }}>
        <ColumnChart data={spending} series={[{ key: 'out', label: 'Spent', color: 'viz-2' }]} />
      </ChartFrame>,
    )
    expect(screen.getByRole('alert')).toHaveTextContent("Couldn't load spending")
    expect(screen.queryByRole('img', { name: 'Spending by month' })).not.toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('button', { name: 'Try again' }))
    expect(onRetry).toHaveBeenCalled()
  })

  it('draws empty axes and a sentence when there is no data', () => {
    const { container } = render(
      <ChartFrame title="Spending by month" table={spendingTable} empty="No spending recorded in 2025">
        <ColumnChart data={[]} series={[{ key: 'out', label: 'Spent', color: 'viz-2' }]} />
      </ChartFrame>,
    )
    expect(screen.getByText('No spending recorded in 2025')).toBeInTheDocument()
    expect(container.querySelector('[data-chart-empty] .border-line-strong')).not.toBeNull()
    expect(screen.queryByRole('img', { name: 'Spending by month' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Show as table' })).not.toBeInTheDocument()
  })
})
