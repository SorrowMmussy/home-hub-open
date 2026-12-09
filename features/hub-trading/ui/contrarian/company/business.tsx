// Business section: three column charts in a row (revenue, earnings smoothed,
// free cash flow: up to ten fiscal years and the last 12 months, losses under a zero baseline), then
// the balance sheet beside the screen with every test in plain words.
import {
  Badge,
  Cell,
  ChartFrame,
  ColumnChart,
  DataTable,
  EmptyState,
  Facts,
  Row,
  Sheet,
  SheetGrid,
  formatDate,
  formatNumber,
  formatPercent,
  type ColumnDatum,
  type DataTableColumn,
  type MarkProps,
} from '@homehub/sdk'
import { big, count, ratio } from '../format'
import type { CompanyDetail, Criterion, YearRow } from '../types'
import { criterionWords, plain } from '../words'
import { sentence } from './parts'

type Key = 'revenue' | 'earnings' | 'fcf'

/** One column: its key (the fiscal year's end, or "ttm"), its value, and how it reads. */
export type YearColumn = ColumnDatum & { short: string; long: string; ttm: boolean }

/** "2016", or "Year to 30 Jun 2016" for a fiscal year that does not end in December. */
function yearWords(end: string): string {
  return end.slice(5) === '12-31' ? end.slice(0, 4) : `Year to ${formatDate(end, 'medium')}`
}

/** The fiscal years (up to ten) and the last 12 months of one measure, oldest first. */
export function columnsOf(d: CompanyDetail, key: Key): YearColumn[] {
  const years: YearRow[] = (d.financials.years ?? []).slice(-10)
  const cols: YearColumn[] = years.map((y) => ({ key: y.end, values: { v: y[key] }, short: `’${y.end.slice(2, 4)}`, long: yearWords(y.end), ttm: false }))
  const ttm = d.financials.ttm
  if (ttm && !ttm.annual_only) {
    cols.push({ key: 'ttm', values: { v: ttm[key] }, short: '12 mo', long: `Last 12 months${ttm.end ? ` to ${formatDate(ttm.end, 'medium')}` : ''}`, ttm: true })
  }
  return cols
}

/** A company figure in millions or billions ("$4.8B", "$467M"), on the axis, in the readout and the table. */
function figure(value: number, currency: string): string {
  return big(value, currency).replace(/\.0B$/, 'B')
}

/** "Revenue went from $2.6B in 2016 to $4.8B in the 12 months to 30 Sep 2026." */
export function columnCaption(what: string, cols: YearColumn[], currency: string, tail = ''): string {
  const known = cols.filter((c) => typeof c.values.v === 'number')
  const first = known[0]
  const last = known.at(-1)
  if (!first || !last) return `No ${what.toLowerCase()} in the filings yet.`
  const when = (c: YearColumn) => (c.ttm ? `the 12 months${c.long.replace(/^Last 12 months/, '')}` : c.long.replace(/^Year/, 'the year'))
  const at = (c: YearColumn) => figure(c.values.v as number, currency)
  const body = first === last ? `${what} was ${at(last)} in ${when(last)}` : `${what} went from ${at(first)} in ${when(first)} to ${at(last)} in ${when(last)}`
  return `${body}${tail}.`
}

const columnMarks: MarkProps<ColumnDatum> = (m) => {
  if (m.kind === 'column') return { 'data-testid': 'column' }
  if (m.kind === 'readout') return { 'data-testid': 'chart-readout' }
  return null
}

function YearChart({ title, subject, cols, currency, tail }: { title: string; subject: string; cols: YearColumn[]; currency: string; tail?: string }) {
  const words = new Map(cols.map((c) => [c.key, c]))
  return (
    <Cell>
      <ChartFrame
        title={title}
        caption={columnCaption(subject, cols, currency, tail)}
        table={{ caption: title, columns: ['Year', 'Value'], rows: cols.map((c) => [c.long, typeof c.values.v === 'number' ? figure(c.values.v, currency) : 'Not known']) }}
        empty={cols.every((c) => typeof c.values.v !== 'number') ? `No ${subject.toLowerCase()} in the filings yet` : undefined}
        data-testid={`column-chart-${title}`}
      >
        <ColumnChart
          data={cols}
          series={[{ key: 'v', label: title, color: 'viz-1' }]}
          formatValue={(v) => figure(v, currency)}
          formatLabel={(key, form) => (form === 'short' ? (words.get(key)?.short ?? key) : (words.get(key)?.long ?? key))}
          readout
          markProps={columnMarks}
        />
      </ChartFrame>
    </Cell>
  )
}

/* ---------------------------------------------------------- balance sheet */

/** "120 million" shares; under ten million with one decimal. */
function sharesWords(n: number): string {
  const m = n / 1e6
  return m >= 10 ? `${count(Math.round(m))} million` : `${formatNumber(m, { digits: 1 })} million`
}

/** The share count's trend: "Down 1% a year: buybacks", "Up 2% a year: new shares issued", "Flat". */
function trendWords(dilution: number | null | undefined): string | null {
  if (dilution === null || dilution === undefined) return null
  if (Math.abs(dilution) < 0.005) return 'Flat'
  return dilution < 0 ? `Down ${formatPercent(-dilution)} a year: buybacks` : `Up ${formatPercent(dilution)} a year: new shares issued`
}

function Balance({ d }: { d: CompanyDetail }) {
  const b = d.financials.balance
  const cur = d.company.currency
  const netDebt =
    b && b.net_debt !== null && b.net_debt <= 0 ? 'Net cash' : b?.net_debt_to_ebitda === null || b?.net_debt_to_ebitda === undefined ? null : `${ratio(b.net_debt_to_ebitda)} years`
  return (
    <Cell title="Balance sheet" data-block="" data-testid="balance-block">
      {b ? (
        <Facts
          items={[
            { label: 'Cash and investments', value: b.cash_and_investments === null ? null : big(b.cash_and_investments, cur) },
            { label: 'Debt', value: b.total_debt === null ? null : big(b.total_debt, cur) },
            { label: 'Net debt, in years of operating profit', value: netDebt },
            { label: 'Shares', value: b.shares === null ? null : sharesWords(b.shares) },
            { label: 'Share count', value: trendWords(b.dilution) === null ? null : <span data-testid="share-trend">{trendWords(b.dilution)}</span> },
          ]}
        />
      ) : (
        <p className="text-body text-fg-2">No balance sheet in the filings yet.</p>
      )}
    </Cell>
  )
}

/* ---------------------------------------------------------------- the screen */

type Test = Criterion & { words: ReturnType<typeof criterionWords> }

const passed = (t: Test) => (t.passed ? <Badge state="ok">Pass</Badge> : <Badge state="warning">Fail</Badge>)

const TEST_COLUMNS: DataTableColumn<Test>[] = [
  {
    key: 'test',
    header: 'Test',
    cell: (t) => (
      <>
        {t.words.name}
        {t.note && t.value !== null ? <span className="block text-meta text-fg-2">{sentence(plain(t.note))}</span> : null}
      </>
    ),
  },
  { key: 'result', header: 'Result', cell: (t) => t.words.result },
  { key: 'needs', header: 'Needs', cell: (t) => t.words.needs },
  { key: 'passed', header: 'Passed', cell: passed },
]

function Screen({ d }: { d: CompanyDetail }) {
  const s = d.screen
  const tests: Test[] = s.criteria.map((c) => ({ ...c, words: criterionWords(c) }))
  return (
    <Cell title="The screen" data-block="" data-testid="screen-block">
      {s.the_fall ? <p className="mb-3 text-body text-fg">{sentence(plain(s.the_fall))}</p> : null}
      {tests.length === 0 ? (
        <p className="text-body text-fg-2">Not screened yet.</p>
      ) : (
        <DataTable
          caption="The screen"
          columns={TEST_COLUMNS}
          rows={tests}
          rowKey="id"
          density="compact"
          phone={(t) => <Row key={t.id} title={t.words.name} description={`${t.words.result}; needs ${t.words.needs}`} value={passed(t)} />}
        />
      )}
    </Cell>
  )
}

export function BusinessSection({ d }: { d: CompanyDetail }) {
  const cur = d.company.currency
  const hasYears = (d.financials.years ?? []).length > 0
  return (
    <Sheet>
      {/* The three charts are one row of small multiples: one block for the page's density count. */}
      <SheetGrid columns={3} data-block="">
        {hasYears ? (
          <>
            <YearChart title="Revenue" subject="Revenue" cols={columnsOf(d, 'revenue')} currency={cur} />
            <YearChart title="Earnings, smoothed" subject="Smoothed earnings" cols={columnsOf(d, 'earnings')} currency={cur} tail=", one-off items left out" />
            <YearChart title="Free cash flow" subject="Free cash flow" cols={columnsOf(d, 'fcf')} currency={cur} />
          </>
        ) : (
          <Cell span={3}>
            <EmptyState title="No yearly results in the filings yet" />
          </Cell>
        )}
      </SheetGrid>
      <SheetGrid columns={2}>
        <Balance d={d} />
        <Screen d={d} />
      </SheetGrid>
    </Sheet>
  )
}
