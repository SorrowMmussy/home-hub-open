import {
  Cell,
  ChartFrame,
  ColumnChart,
  Legend,
  LineChart,
  Money,
  RankBars,
  Sheet,
  SheetGrid,
  Sparkline,
  StackedBar,
  Stat,
  formatDate,
  formatMoney,
  formatNumber,
  toast,
  usePrivateText,
  vizColor,
  type ChartTable,
  type LabelForm,
  type LinePoint,
  type RankRow,
} from '@homehub/sdk'
import * as React from 'react'
import { Family, Sample, Specimen, Specimens } from './gallery'

/*
 * Charts: every chart sits in a ChartFrame with a caption that says the finding
 * and a table twin. The numbers are made up and fixed, so the pictures stay the same.
 */

const MONTHS = ['01', '02', '03', '04', '05', '06', '07', '08', '09', '10', '11', '12'].map((m) => `2026-${m}`)
const SPENT = [2810, 2650, 3020, 2930, 3310, 2700, 2890, 2600, 3240, 2810, 3120, 1284]
const INCOME = [2500, 2800, 3100, 2500, 2800, 3100, 2500, 2800, 3100, 2500, 2800, 3400]

const euros = (value: number) => formatMoney(value, { whole: true })
const month = (key: string, form: LabelForm) => formatDate(`${key}-01`, form === 'long' ? 'month' : 'month-axis')
const monthLabel = (key: string) => formatDate(`${key}-01`, 'month-short')

function SpendingChart() {
  const hide = usePrivateText()
  const [selected, setSelected] = React.useState('2026-12')
  const table: ChartTable = {
    caption: 'Spending by month, 2026',
    columns: ['Month', 'Spent'],
    rows: MONTHS.map((key, i) => [monthLabel(key), <Money key={key} amount={SPENT[i] ?? 0} whole />]),
  }
  const at = MONTHS.indexOf(selected)
  return (
    <ChartFrame
      title="Spending by month"
      aside="2026"
      caption={hide(`${formatDate(`${selected}-01`, 'month-name')}: ${euros(SPENT[at] ?? 0)}. An average month in 2026 is €2,930.`)}
      table={table}
      private
    >
      <ColumnChart
        data={MONTHS.map((key, i) => ({ key, values: { out: SPENT[i] ?? null } }))}
        series={[{ key: 'out', label: 'Spent', color: 'viz-2' }]}
        selected={selected}
        onSelect={setSelected}
        formatValue={euros}
        formatLabel={month}
      />
    </ChartFrame>
  )
}

function InOutChart() {
  const table: ChartTable = {
    caption: 'Money in and out, 2026',
    columns: ['Month', 'Money in', 'Money out'],
    rows: MONTHS.map((key, i) => [monthLabel(key), <Money key="in" amount={INCOME[i] ?? 0} whole />, <Money key="out" amount={SPENT[i] ?? 0} whole />]),
  }
  return (
    <ChartFrame title="Money in and out" aside="2026" caption="More came in than went out in 9 of 12 months." table={table} private>
      <ColumnChart
        layout="grouped"
        data={MONTHS.map((key, i) => ({ key, values: { in: INCOME[i] ?? null, out: SPENT[i] ?? null } }))}
        series={[
          { key: 'in', label: 'Money in', color: 'viz-1' },
          { key: 'out', label: 'Money out', color: 'viz-2' },
        ]}
        formatValue={euros}
        formatLabel={month}
      />
    </ChartFrame>
  )
}

const SOURCES = [
  { key: 'salary', label: 'Salary', color: 'viz-in-1' as const },
  { key: 'side', label: 'Side job', color: 'viz-in-2' as const },
  { key: 'pension', label: 'Pension', color: 'viz-in-3' as const },
  { key: 'other', label: 'Other', color: vizColor('other') },
]

function sourcesOf(i: number) {
  return { salary: 2000, side: i % 4 === 0 ? 500 : 0, pension: 250, other: 100 }
}

function IncomeChart() {
  const table: ChartTable = {
    caption: 'Income by source, 2026',
    columns: ['Month', ...SOURCES.map((source) => source.label)],
    rows: MONTHS.map((key, i) => {
      const values = sourcesOf(i)
      return [monthLabel(key), ...SOURCES.map((source) => <Money key={source.key} amount={values[source.key as keyof typeof values]} whole />)]
    }),
  }
  return (
    <ChartFrame title="Income by source" aside="2026" caption="Salary was 80% of the income in 2026." table={table} private>
      <ColumnChart layout="stacked" data={MONTHS.map((key, i) => ({ key, values: sourcesOf(i) }))} series={SOURCES} formatValue={euros} formatLabel={month} />
    </ChartFrame>
  )
}

const MOVED = MONTHS.map((_, i) => (i % 5 === 2 ? -600 : 400 + i * 30))

function MovedChart() {
  const hide = usePrivateText()
  const table: ChartTable = {
    caption: 'Money moved to savings, 2026',
    columns: ['Month', 'Moved'],
    rows: MONTHS.map((key, i) => [monthLabel(key), <Money key={key} amount={MOVED[i] ?? 0} whole sign="always" />]),
  }
  return (
    <ChartFrame title="Money moved to savings" aside="2026" caption={hide('€5,620 put in and €1,200 taken out.')} table={table} private>
      <ColumnChart
        data={MONTHS.map((key, i) => ({ key, values: { moved: MOVED[i] ?? null } }))}
        series={[{ key: 'moved', label: 'Moved', color: 'viz-3' }]}
        formatValue={(value) => formatMoney(value, { whole: true, sign: 'always' })}
        formatLabel={month}
        readout
      />
    </ChartFrame>
  )
}

// 60 weekly prices from Monday 6 January 2025: a fixed curve, not a random walk, so the picture never changes.
const WEEK = 7 * 24 * 60 * 60 * 1000
const START = Date.UTC(2025, 0, 6)
const PRICE: LinePoint[] = Array.from({ length: 60 }, (_, i) => ({ x: START + i * WEEK, y: Math.round((30 + 6 * Math.sin(i / 6) + i * 0.1) * 100) / 100 }))
const SELL: LinePoint[] = [
  { x: START, y: 40 },
  { x: START + 30 * WEEK, y: 43.96 },
]
const CONSERVATIVE: LinePoint[] = [
  { x: START, y: 28 },
  { x: START + 30 * WEEK, y: 31.63 },
]
const dollars = (value: number) => formatMoney(value, { currency: 'USD', symbol: 'short' })
const weekLabel = (x: number, form: LabelForm) => formatDate(x, form === 'long' ? 'medium' : 'month-short')

function PriceChart() {
  const last = PRICE[PRICE.length - 1]?.y ?? 0
  const table: ChartTable = {
    caption: 'Price by week',
    columns: ['Week of', 'Price'],
    rows: PRICE.map((point) => [formatDate(point.x, 'medium'), dollars(point.y ?? 0)]),
  }
  return (
    <ChartFrame title="Price history" aside="60 weeks" caption={`The price is ${dollars(last)}, under the sell point of $43.96.`} table={table}>
      <LineChart
        level
        series={[
          { key: 'price', label: 'Price', color: 'viz-1', data: PRICE },
          { key: 'sell', label: 'Sell point', color: 'viz-2', curve: 'step', icon: 'flag', data: SELL },
          { key: 'conservative', label: 'Conservative value', dash: true, curve: 'step', data: CONSERVATIVE },
        ]}
        formatValue={dollars}
        formatLabel={weekLabel}
      />
    </ChartFrame>
  )
}

const WEIGH_INS: LinePoint[] = Array.from({ length: 12 }, (_, i) => ({ x: i, y: Math.round((78 - i * 0.2 + (i % 3) * 0.4) * 10) / 10 }))
const TREND: LinePoint[] = Array.from({ length: 12 }, (_, i) => ({ x: i, y: Math.round((78.2 - i * 0.2) * 10) / 10 }))
const kilos = (value: number) => `${formatNumber(value, { digits: 1 })} kg`

function WeightChart() {
  const table: ChartTable = {
    caption: 'Weigh-ins and trend by week',
    columns: ['Week', 'Weigh-in', 'Trend'],
    rows: WEIGH_INS.map((point, i) => [`Week ${i + 1}`, kilos(point.y ?? 0), kilos(TREND[i]?.y ?? 0)]),
  }
  return (
    <ChartFrame title="Weight" aside="Last 12 weeks" caption="Trend 76.0 kg, down 0.2 kg a week, on the goal pace." table={table}>
      <LineChart
        level
        series={[
          { key: 'weigh-ins', label: 'Weigh-ins', color: 'viz-1', marks: 'points', data: WEIGH_INS },
          { key: 'trend', label: 'Trend', color: 'viz-1', data: TREND },
        ]}
        references={[{ value: 75.5, label: 'Goal', icon: 'flag' }]}
        formatValue={kilos}
        formatLabel={(x, form) => (form === 'long' ? `Week ${x + 1}` : `W${x + 1}`)}
      />
    </ChartFrame>
  )
}

const MUSCLES: RankRow[] = [
  { id: 'legs', label: 'Legs', value: 16, valueText: '16 a week, in your range of 10 to 20', range: [10, 20] },
  { id: 'back', label: 'Back', value: 12, planned: 4, valueText: '12 done and 4 to go, in range', range: [10, 20] },
  { id: 'chest', label: 'Chest', value: 9.5, valueText: '9.5 a week, below your range of 10 to 20', range: [10, 20], state: 'warning' },
  { id: 'shoulders', label: 'Shoulders', value: 4, valueText: '4 a week, far below your range', range: [8, 16], state: 'error' },
  { id: 'other', label: 'Other', value: 3, valueText: '3 a week', color: vizColor('other') },
]

function SetsChart() {
  const table: ChartTable = {
    caption: 'Sets per muscle this week',
    columns: ['Muscle', 'Sets', { label: 'Your range', numeric: false }],
    rows: MUSCLES.map((row) => [row.label, formatNumber(row.value, { digits: 1 }), row.range ? `${row.range[0]} to ${row.range[1]}` : 'Not set']),
  }
  return (
    <ChartFrame title="Sets per muscle" aside="This week" caption="2 of 4 muscle groups are below their range." table={table}>
      <RankBars rows={MUSCLES} color="viz-3" formatValue={(value) => formatNumber(value, { digits: 1 })} />
    </ChartFrame>
  )
}

const CATEGORIES: RankRow[] = [
  { id: 'groceries', label: 'Groceries', value: 412 },
  { id: 'home', label: 'Home', value: 380 },
  { id: 'transport', label: 'Transport', value: 146 },
  { id: 'kids', label: 'Kids', value: 121 },
  { id: 'other', label: 'Other', value: 225, color: vizColor('other') },
]

function WhereChart() {
  const hide = usePrivateText()
  const [selected, setSelected] = React.useState<string | null>('groceries')
  const table: ChartTable = {
    caption: 'Spending by category, December',
    columns: ['Category', 'Spent'],
    rows: CATEGORIES.map((row) => [row.label, <Money key={row.id} amount={row.value} whole />]),
  }
  const pick = CATEGORIES.find((row) => row.id === selected)
  return (
    <ChartFrame title="Where it went" aside="December" caption={pick ? hide(`${pick.label}: ${euros(pick.value)}, the most of any category.`) : 'Pick a category.'} table={table} private>
      <RankBars rows={CATEGORIES} color="viz-2" selected={selected} onSelect={(id) => setSelected(id === selected ? null : id)} formatValue={euros} />
    </ChartFrame>
  )
}

const EMPTY_TABLE: ChartTable = { caption: 'Spending by month, 2025', columns: ['Month', 'Spent'], rows: [] }

export function ChartsFamily() {
  return (
    <Family id="charts" aside="Pick the form first, colour last; a chart never stands alone">
      <Sheet>
        <Sample
          id="chart-frame"
          title="ChartFrame"
          about="Everything around a chart: the title, the caption that says the finding in words, and the table twin that screen readers get and Show as table shows to everyone. It draws loading, empty and error in the chart's space. With private, Present mode hides the values and keeps the shape."
        >
          <p className="text-meta text-fg-3">Point at a mark or Tab into a chart and use the arrow keys for its tooltip. Click a column or a bar where the chart lets you pick.</p>
        </Sample>
        <SheetGrid columns={2}>
          <Cell id="column-chart">
            <SpendingChart />
          </Cell>
          <Cell id="column-chart-grouped">
            <InOutChart />
          </Cell>
          <Cell id="column-chart-stacked">
            <IncomeChart />
          </Cell>
          <Cell id="column-chart-negative">
            <MovedChart />
          </Cell>
          <Cell id="line-chart">
            <PriceChart />
          </Cell>
          <Cell id="line-chart-points">
            <WeightChart />
          </Cell>
          <Cell id="rank-bars">
            <WhereChart />
          </Cell>
          <Cell id="rank-bars-range">
            <SetsChart />
          </Cell>
        </SheetGrid>
        <SheetGrid columns={3}>
          <Cell id="chart-loading">
            <ChartFrame title="Spending by month" aside="Loading" table={EMPTY_TABLE} loading>
              <ColumnChart data={[]} series={[{ key: 'out', label: 'Spent', color: 'viz-2' }]} />
            </ChartFrame>
          </Cell>
          <Cell id="chart-empty">
            <ChartFrame title="Spending by month" aside="2025" table={EMPTY_TABLE} empty="No spending recorded in 2025">
              <ColumnChart data={[]} series={[{ key: 'out', label: 'Spent', color: 'viz-2' }]} />
            </ChartFrame>
          </Cell>
          <Cell id="chart-error">
            <ChartFrame
              title="Spending by month"
              aside="2026"
              table={EMPTY_TABLE}
              error={{ title: "Couldn't load the spending", body: 'Check the connection and try again.', onRetry: () => toast({ title: 'Trying again' }) }}
            >
              <ColumnChart data={[]} series={[{ key: 'out', label: 'Spent', color: 'viz-2' }]} />
            </ChartFrame>
          </Cell>
        </SheetGrid>

        <Sample
          id="stacked-bar"
          title="StackedBar"
          about="One whole split into two to five parts, with its legend under it giving each part's value and label, so the shares read without the table. A part may take a state; a part that is planned or held back is an outline."
        >
          <Specimens columns={2}>
            <Specimen label="Parts that are states" stack>
              <StackedBar
                label="Items"
                parts={[
                  { id: 'done', label: 'Done', value: 16, valueText: '48%', state: 'ok' },
                  { id: 'ready', label: 'Ready to work on', value: 4, valueText: '12%', tone: 'accent' },
                  { id: 'blocked', label: 'Blocked', value: 6, valueText: '18%', state: 'warning' },
                  { id: 'held', label: 'Held back', value: 7, valueText: '21%', tone: 'neutral', outline: true },
                ]}
              />
            </Specimen>
            <Specimen label="Ordered steps in the ramp colours" note="A part at zero draws nothing and keeps its legend entry." stack>
              <StackedBar
                label="Time in heart-rate zones"
                parts={[
                  { id: 'z1', label: 'Zone 1', value: 240, valueText: '4 min', color: 'viz-seq-1' },
                  { id: 'z2', label: 'Zone 2', value: 300, valueText: '5 min', color: 'viz-seq-2' },
                  { id: 'z3', label: 'Zone 3', value: 1200, valueText: '20 min', color: 'viz-seq-3' },
                  { id: 'z4', label: 'Zone 4', value: 400, valueText: '6 min', color: 'viz-seq-4' },
                  { id: 'z5', label: 'Zone 5', value: 0, valueText: '0 min', color: 'viz-seq-5' },
                ]}
              />
            </Specimen>
          </Specimens>
        </Sample>

        <Sample id="sparkline" title="Sparkline" about="A hint of direction beside a figure: a 2px line with a point at its end, no axes, no hover. The words beside it carry the numbers.">
          <Specimens columns={3}>
            <Specimen label="Beside a figure">
              <div className="flex items-end gap-4">
                <Stat label="Net worth" value={<Money cents={6940200} whole />} />
                <Sparkline className="w-32" values={[48, 50, 49, 53, 57, 56, 60, 64, 63, 69]} label="Net worth rose over ten months" />
              </div>
            </Specimen>
            <Specimen label="Another series colour">
              <div className="flex items-end gap-4">
                <Stat label="Resting heart rate" value="54 bpm" />
                <Sparkline className="w-32" color="viz-2" values={[61, 60, 60, 58, 57, 57, 55, 54]} label="Resting heart rate fell over eight weeks" />
              </div>
            </Specimen>
          </Specimens>
        </Sample>

        <Sample id="legend" title="Legend" about="Names the series with a key that mirrors each mark, so identity is never colour alone. Charts draw their own; use it alone only beside a chart that names the same series.">
          <Specimens columns={2}>
            <Specimen label="Boxes, a line, a point and a dashed reference">
              <Legend
                items={[
                  { label: 'Money in', color: 'viz-1' },
                  { label: 'Money out', color: 'viz-2' },
                  { label: 'Trend', color: 'viz-3', shape: 'line' },
                  { label: 'Weigh-ins', color: 'viz-1', shape: 'dot' },
                  { label: 'Goal pace', dash: true },
                ]}
              />
            </Specimen>
            <Specimen label="States, an outline and values">
              <Legend
                items={[
                  { label: 'Done', state: 'ok', value: '48%' },
                  { label: 'Blocked', state: 'warning', value: '18%' },
                  { label: 'Failed', state: 'error', value: '3%' },
                  { label: 'Held back', outline: true, value: '21%' },
                ]}
              />
            </Specimen>
          </Specimens>
        </Sample>
      </Sheet>
    </Family>
  )
}
