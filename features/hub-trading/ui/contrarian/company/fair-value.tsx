// Fair value section: how it is worked out (conservative and base, then the buy
// price and the sell point; flags in words; the formulas behind "How is this worked out?") beside your
// inputs, then the history: the price against the sell point and the conservative value over 5 years,
// and the version list (7, then all). Clearing an input asks first: the API cannot put it back.
import {
  Button,
  Cell,
  ChartFrame,
  DataTable,
  Disclosure,
  EmptyState,
  LineChart,
  Row,
  Rows,
  Sheet,
  SheetGrid,
  SheetSection,
  SkeletonRows,
  TextLink,
  formatPercent,
  type ChartTable,
  type DataTableColumn,
  type LinePoint,
  type LineSeries,
  type MarkProps,
} from '@homehub/sdk'
import { useState } from 'react'
import { useValuations, usePrices, useWrite } from '../api'
import { ChangedBack, MetaLine, Refetch, useAnnounce, useStale } from '../blocks'
import { fieldLabel } from '../dialogs/change-input'
import { day, multiple, pct, price, times } from '../format'
import type { CompanyDetail, OverrideRow, ValuationVersion } from '../types'
import { notValuedSentence, plain } from '../words'
import { ConfirmDialog, lowerFirst } from './parts'

const TRIGGER_WORDS: Record<string, string> = {
  initial: 'First valuation',
  filing: 'New filing',
  override: 'Your input',
  proposal: 'Proposal accepted',
  manual: 'Set by hand',
  split: 'Split',
  params: 'New parameters',
  data: 'Figures corrected',
}

const FLAG_WORDS: Record<string, string> = {
  caution: 'Caution: half size at the first buy',
  one_off: 'A one-off was taken out of the earnings',
  guidance: 'Growth follows the guidance',
  capped: 'Growth was capped',
}

export const triggerWords = (t: string) => TRIGGER_WORDS[t] ?? plain(t.replace(/_/g, ' '))

/* ------------------------------------------------------------ worked out */

type WorkedRow = { label: string; cons: string; base: string; strong?: boolean }

const WORKED_COLUMNS: DataTableColumn<WorkedRow>[] = [
  { key: 'label', header: 'Figure', headerHidden: true, cell: (r) => <span className="text-fg-2">{r.label}</span> },
  { key: 'cons', header: 'Conservative', numeric: true, cell: (r) => r.cons },
  { key: 'base', header: 'Base', numeric: true, cell: (r) => <span className={r.strong ? 'font-semibold' : undefined}>{r.base}</span> },
]

function Worked({ d, onSetByHand }: { d: CompanyDetail; onSetByHand: () => void }) {
  const v = d.valuation.current
  const cur = d.company.currency
  if (!v) {
    return (
      <Cell title="How it is worked out" data-block="" data-testid="worked-block">
        <EmptyState
          title="No fair value yet"
          body={notValuedSentence(d.valuation.missing, d.valuation.status)}
          action={
            <Button variant="secondary" onClick={onSetByHand}>
              Set fair values by hand
            </Button>
          }
        />
      </Cell>
    )
  }
  const rows: WorkedRow[] = [
    { label: 'Earnings per share', cons: price(v.eps_cons, cur), base: price(v.eps_base, cur) },
    { label: 'Growth a year', cons: pct(v.growth_cons), base: pct(v.growth_base) },
    { label: 'Exit multiple', cons: multiple(v.pe_cons), base: multiple(v.pe_base) },
    { label: 'Fair value', cons: price(v.fair_cons, cur), base: price(v.fair_base, cur) },
    { label: 'Buy price', cons: price(v.buy_price, cur), base: '' },
    { label: 'Sell point', cons: '', base: price(v.sell_point, cur), strong: true },
  ]
  return (
    <Cell title="How it is worked out" data-block="" data-testid="worked-block">
      <DataTable caption="Conservative and base valuation" columns={WORKED_COLUMNS} rows={rows} rowKey="label" density="compact" />
      {v.flags.length > 0 ? (
        <ul className="mt-3 flex flex-col gap-1 text-meta text-fg-2" aria-label="Flags">
          {v.flags.map((f) => (
            <li key={f}>{FLAG_WORDS[f] ?? plain(f.replace(/_/g, ' '))}</li>
          ))}
        </ul>
      ) : null}
      <Disclosure title="How is this worked out?" className="mt-3">
        <Rows data-testid="explain">
          {d.valuation.explain.map((r, i) => (
            <Row key={`${r.label}${i}`} title={plain(r.label)} description={plain(r.formula)} value={plain(r.result)} />
          ))}
        </Rows>
      </Disclosure>
    </Cell>
  )
}

/* ----------------------------------------------------------------- inputs */

/** An input's value as written in its row: "10%", "$48.00", "2 times", "On". No plus sign: it is not a gain. */
function valueText(o: OverrideRow, currency: string): string {
  const v = o.value
  if (typeof v === 'boolean') return v ? 'On' : 'Off'
  if (typeof v !== 'number') return plain(String(v))
  if (/growth|guidance|margin|discount/.test(o.field)) {
    const tenths = Math.round(v * 1000) / 10
    return formatPercent(v, { digits: Number.isInteger(tenths) ? 0 : 1 })
  }
  if (/fair_value|eps/.test(o.field)) return price(v, currency)
  if (/pe_exit/.test(o.field)) return times(v)
  return String(v)
}

function Inputs({ d, onChangeInput }: { d: CompanyDetail; onChangeInput: () => void }) {
  const cur = d.company.currency
  const active = d.overrides.filter((o) => !o.cleared_at)
  const [hidden, setHidden] = useState<number[]>([])
  const [asking, setAsking] = useState<OverrideRow | null>(null)
  const [failed, setFailed] = useState(false)
  const announce = useAnnounce()
  const clear = useWrite<OverrideRow>('DELETE', (o) => `/companies/${d.company.id}/overrides/${o.id}?version_no=${d.valuation.current?.version_no ?? 0}`, ['/companies', '/holdings', '/summary', '/candidates'])
  const shown = active.filter((o) => !hidden.includes(o.id))

  const onClear = (o: OverrideRow) => {
    setFailed(false)
    setHidden((h) => [...h, o.id])
    clear.mutate(o, {
      onSuccess: () => announce('Input cleared'),
      onError: () => {
        setHidden((h) => h.filter((x) => x !== o.id))
        setFailed(true)
      },
    })
  }

  const label = asking ? lowerFirst(fieldLabel(asking.field)) : ''
  return (
    <Cell
      title="Your inputs"
      data-block=""
      data-testid="inputs-block"
      action={
        <Button variant="secondary" size="sm" onClick={onChangeInput}>
          Change an input
        </Button>
      }
    >
      {failed ? <ChangedBack /> : null}
      {shown.length === 0 ? (
        <p className="text-body text-fg-2">No inputs: every number comes from the filings.</p>
      ) : (
        <Rows aria-label="Your inputs">
          {shown.map((o) => (
            <Row
              key={o.id}
              title={`${fieldLabel(o.field)} ${valueText(o, cur)}`}
              description={o.reason ? plain(o.reason, { currency: cur }) : undefined}
              below={
                <MetaLine
                  items={[
                    o.applies_until === 'next_annual' ? 'until the next annual report' : 'until you clear it',
                    /^https?:\/\//.test(o.source_url) ? (
                      <TextLink href={o.source_url} external>
                        Source
                      </TextLink>
                    ) : null,
                  ]}
                />
              }
              action={
                <Button variant="secondary" size="sm" aria-label={`Clear ${lowerFirst(fieldLabel(o.field))}`} onClick={() => setAsking(o)}>
                  Clear
                </Button>
              }
            />
          ))}
        </Rows>
      )}
      <ConfirmDialog
        open={asking !== null}
        onOpenChange={(open) => !open && setAsking(null)}
        title={`Clear the ${label}?`}
        description="The fair values are worked out again without it. It stays in the history; to use it again, add it as a new input."
        confirm="Clear input"
        onConfirm={() => asking && onClear(asking)}
        testId="clear-input-dialog"
      />
    </Cell>
  )
}

/* ---------------------------------------------------------------- history */

type HistoryPoint = LinePoint & { version?: number }

/** A calendar day ("2026-11-23") as the chart's x: milliseconds at midnight UTC. */
function dayX(iso: string): number {
  return Date.UTC(Number(iso.slice(0, 4)), Number(iso.slice(5, 7)) - 1, Number(iso.slice(8, 10)))
}

const xDay = (x: number) => new Date(x).toISOString().slice(0, 10)

type Version = Pick<ValuationVersion, 'version_no' | 'created_at' | 'sell_point' | 'fair_cons'>

/**
 * The three lines of the history: the weekly price, the sell point as a step per version (it holds
 * until the next one) and the conservative value as a dashed step, a reference. A version from before
 * the first week starts the steps at the first week, one after the last week at the last.
 */
export function historySeries(weekly: [string, number][], versions: Version[]): LineSeries<HistoryPoint>[] {
  const first = weekly[0]?.[0]
  const last = weekly.at(-1)?.[0]
  const clamp = (iso: string) => (first && iso < first ? first : last && iso > last ? last : iso)
  const sorted = [...versions].filter((v) => v.created_at).sort((a, b) => (a.created_at ?? '').localeCompare(b.created_at ?? '') || a.version_no - b.version_no)
  const steps = (key: 'sell_point' | 'fair_cons'): HistoryPoint[] => sorted.map((v) => ({ x: dayX(clamp((v.created_at ?? '').slice(0, 10))), y: v[key], version: v.version_no }))
  return [
    { key: 'price', label: 'Price', color: 'viz-1', data: weekly.map(([d, v]) => ({ x: dayX(d), y: v })) },
    { key: 'sell', label: 'Sell point', color: 'viz-2', curve: 'step', icon: 'flag', data: steps('sell_point') },
    { key: 'cons', label: 'Conservative value', curve: 'step', dash: true, data: steps('fair_cons') },
  ]
}

/** "The price is $27.96, 36% under the sell point of $43.96." */
export function historyCaption(last: number | null, sell: number | null, currency: string): string {
  if (last === null) return 'No prices yet.'
  const now = `The price is ${price(last, currency)}`
  if (sell === null || sell <= 0) return `${now}; there is no sell point yet.`
  const gap = (sell - last) / sell
  if (Math.abs(gap) < 0.005) return `${now}, at the sell point.`
  return gap > 0 ? `${now}, ${formatPercent(gap)} under the sell point of ${price(sell, currency)}.` : `${now}, ${formatPercent(-gap)} over the sell point of ${price(sell, currency)}.`
}

/** The test hooks the chart drew itself before, now through the kit's `markProps`. */
const historyMarks: MarkProps<HistoryPoint | { value: number; label: string }> = (m) => {
  if (m.kind === 'point' && m.series === 'sell') return { 'data-testid': 'fair-step', 'data-version': (m.datum as HistoryPoint | undefined)?.version }
  if (m.kind === 'label' && m.series) return { 'data-testid': `direct-${m.series}` }
  if (m.kind === 'tick' && m.axis === 'x') return { 'data-testid': 'year-label' }
  if (m.kind === 'readout') return { 'data-testid': 'chart-readout' }
  return null
}

function History({ d }: { d: CompanyDetail }) {
  const versions = useValuations(d.company.id)
  const prices = usePrices(d.company.id)
  const [all, setAll] = useState(false)
  const staleVersions = useStale(versions)
  const stalePrices = useStale(prices)
  const cur = prices.data?.currency || d.company.currency
  const rows = [...(versions.data?.rows ?? [])].sort((a, b) => b.version_no - a.version_no)
  const shown = all ? rows : rows.slice(0, 7)
  const weekly = prices.data?.weekly ?? []
  const firstLoad = (!prices.data && !prices.isError) || (!versions.data && !versions.isError)
  const series = historySeries(weekly, rows)
  const oldestFirst = [...rows].reverse()
  const monthly = weekly.filter((w, i) => i === weekly.length - 1 || weekly[i + 1]?.[0].slice(0, 7) !== w[0].slice(0, 7))
  const tables: ChartTable[] = [
    {
      caption: 'Fair-value versions',
      columns: ['Version', { label: 'From', numeric: false }, 'Sell point', 'Conservative value'],
      rows: oldestFirst.map((v) => [`Version ${v.version_no}`, day(v.created_at), price(v.sell_point, cur), price(v.fair_cons, cur)]),
    },
    { caption: 'Price, last weekly close of each month', columns: ['Week', 'Price'], rows: monthly.map(([w, p]) => [day(w), price(p, cur)]) },
  ]
  const error = prices.isError
    ? { title: "Couldn't load the price history", onRetry: () => void prices.refetch() }
    : versions.isError
      ? { title: "Couldn't load the fair-value history", onRetry: () => void versions.refetch() }
      : undefined

  return (
    <SheetSection title="History" data-block="" data-testid="history-block">
      <ChartFrame
        title="Price and fair values"
        aside="5 years"
        caption={historyCaption(weekly.at(-1)?.[1] ?? null, rows[0]?.sell_point ?? null, cur)}
        table={tables}
        loading={firstLoad || staleVersions || stalePrices}
        error={error}
        empty={!firstLoad && !error && weekly.length === 0 && rows.length === 0 ? 'No prices and no fair values yet' : undefined}
        data-testid="fair-value-chart"
        data-first-load={firstLoad && !error ? '' : undefined}
      >
        <LineChart series={series} formatValue={(v) => price(v, cur)} formatLabel={(x, form) => (form === 'short' ? String(new Date(x).getUTCFullYear()) : day(xDay(x)))} markProps={historyMarks} />
      </ChartFrame>
      {versions.data ? (
        <div className="mt-4">
          <Refetch busy={staleVersions}>
            <Rows aria-label="Versions" data-testid="versions">
              {shown.map((v) => (
                <Row
                  key={v.id}
                  title={triggerWords(v.trigger)}
                  description={<MetaLine items={[day(v.created_at), `Version ${v.version_no}`]} />}
                  below={
                    v.reason || /^https?:\/\//.test(v.source) ? (
                      <>
                        {plain(v.reason, { currency: cur })}
                        {/^https?:\/\//.test(v.source) ? (
                          <>
                            {' '}
                            <TextLink href={v.source} external>
                              Source
                            </TextLink>
                          </>
                        ) : null}
                      </>
                    ) : undefined
                  }
                />
              ))}
            </Rows>
          </Refetch>
          {rows.length > 7 && !all ? (
            <Button variant="ghost" size="sm" className="mt-2" onClick={() => setAll(true)}>
              Show all {rows.length} versions
            </Button>
          ) : null}
        </div>
      ) : !versions.isError ? (
        <SkeletonRows count={1} className="mt-4" data-first-load="" />
      ) : null}
    </SheetSection>
  )
}

export function FairValueSection({ d, onChangeInput }: { d: CompanyDetail; onChangeInput: () => void }) {
  return (
    <Sheet>
      <SheetGrid columns={2}>
        <Worked d={d} onSetByHand={onChangeInput} />
        <Inputs d={d} onChangeInput={onChangeInput} />
      </SheetGrid>
      <History d={d} />
    </Sheet>
  )
}
