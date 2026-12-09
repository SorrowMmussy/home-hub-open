// Candidates: which companies are in the buy zone now, and which am I waiting for? One
// sheet: the scanner's funnel and the market gauge, the watchlist, and the scanner's list by tier
// (server-side tier filters, a client-side search, pages of 20). The scanner list is the primary part.
import {
  Badge,
  Button,
  Cell,
  Chip,
  ChipGroup,
  Code,
  DataTable,
  Disclosure,
  EmptyState,
  ErrorState,
  MetaList,
  Notice,
  Row,
  Rows,
  SearchField,
  SectionHeader,
  Sheet,
  SheetGrid,
  SheetSection,
  SkeletonRows,
  SkeletonStat,
  Stat,
  TextLink,
  formatPercent,
  useIsXl,
  type DataTableColumn,
} from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { refresh, useCandidates, useHealth, useWatchlist, useWrite } from './api'
import { ChangedBack, Refetch, StatusBadge, useDebounced, useStale } from './blocks'
import { WatchDialog } from './dialogs/watch'
import { NOT_KNOWN, count, plural, price, times } from './format'
import { ROOT, TabPage } from './frame'
import type { CandidateRow, Candidates, Funnel, WatchRow } from './types'
import { notValuedShort, plain, timingWaits, timingWords } from './words'

const company = (symbol: string) => `${ROOT}/company/${encodeURIComponent(symbol)}`
const FROM = { from: 'candidates' }
const PAGE = 20

/* -------------------------------------------------------------------- words */

/** The funnel's steps as stat labels, in the order the screen narrows. */
export const FUNNEL_STEPS: { key: keyof Funnel; words: string }[] = [
  { key: 'universe', words: 'Scanned' },
  { key: 'crashed', words: 'Crashed' },
  { key: 'growing', words: 'Still growing' },
  { key: 'cash_and_debt', words: 'Real cash and sound debt' },
  { key: 'below_conservative', words: 'Below conservative value' },
  { key: 'buy_zone', words: 'In the buy zone' },
]

/** "Down 62%". */
export function fallWords(drawdown: number | null | undefined): string {
  if (drawdown === null || drawdown === undefined) return NOT_KNOWN
  return `Down ${formatPercent(drawdown)}`
}

/** "7% under the buy price", "12% above the buy price", "At the buy price"; null when not known. */
export function vsBuyWords(vs: number | null | undefined): string | null {
  if (vs === null || vs === undefined) return null
  const whole = Math.round(Math.abs(vs) * 100)
  if (whole === 0) return 'At the buy price'
  return `${formatPercent(Math.abs(vs))} ${vs < 0 ? 'under' : 'above'} the buy price`
}

/**
 * How far the price has to rise to the sell point: "+129.1% to go" (or "+141.7% to the sell point"
 * with `tail`), and "1% under the price" when the sell point is already below it. Null when not known.
 */
export function upsideWords(upside: number | null | undefined, tail = 'to go'): string | null {
  if (upside === null || upside === undefined) return null
  if (upside >= 0) return `${formatPercent(upside, { digits: 1, sign: 'always' })} ${tail}`
  const whole = Math.round(Math.abs(upside) * 100)
  return whole === 0 ? 'At the price' : `${formatPercent(Math.abs(upside))} under the price`
}

/**
 * The API's "back to its 2019 price · revenue 2.0×" as a sentence: "Back to its 2019 price, with 2
 * times the revenue". Without the sentence, the revenue multiple alone ("With 2 times the revenue").
 */
export function fallSentence(row: Pick<CandidateRow, 'the_fall' | 'revenue_multiple'>): string | null {
  const text = row.the_fall ? plain(row.the_fall) : row.revenue_multiple ? `with ${times(row.revenue_multiple)} the revenue` : ''
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : null
}

/**
 * The market gauge's line from the API in the Hub's words, with no space before a percent sign
 * ("higher than 100% of the last 30 years"). Candidate for a `plain()` rule in words.ts.
 */
export function gaugeWords(line: string): string {
  return plain(line).replace(/(\d)\s%/g, '$1%')
}

type Filter = 'gem' | 'near' | 'on_sale'

const FILTERS: { value: Filter; words: string }[] = [
  { value: 'gem', words: 'In the buy zone' },
  { value: 'near', words: 'Below conservative value' },
  { value: 'on_sale', words: 'Crashed, still sound' },
]

/** The tier's name in the list, as on its filter chip. */
export function tierWords(tier: string | null | undefined): string {
  return FILTERS.find((f) => f.value === tier)?.words ?? 'Other'
}

/** A tier's heading row in the list: "In the buy zone, 6 companies". */
export function tierHeading(tier: string | null | undefined, n: number): string {
  return `${tierWords(tier)}, ${plural(n, 'company', 'companies')}`
}

/** Rows grouped by tier in the order the API sends them (the rank restarts in each tier). */
export function tierGroups<T extends { tier?: string | null }>(rows: T[]): { tier: string; rows: T[] }[] {
  const groups: { tier: string; rows: T[] }[] = []
  for (const r of rows) {
    const tier = r.tier ?? 'other'
    const last = groups.at(-1)
    if (last && last.tier === tier) last.rows.push(r)
    else groups.push({ tier, rows: [r] })
  }
  return groups
}

/* ------------------------------------------------------------------- scanner */

function FunnelGrid({ funnel }: { funnel: Funnel | null }) {
  // The cells reach the section's edges, so each stat lines up with the title above it. They are
  // stats of the Scanner block, not blocks of their own: the section carries `data-block`.
  return (
    <div className="-mx-(--card-pad) -mt-3.5">
      <SheetGrid columns={6} phoneColumns={2}>
        {FUNNEL_STEPS.map((step) => (
          <Cell key={step.key}>
            {funnel ? <Stat size="sm" label={step.words} value={count(funnel[step.key])} /> : <SkeletonStat size="sm" data-first-load="" />}
          </Cell>
        ))}
      </SheetGrid>
    </div>
  )
}

function ScannerSection() {
  const all = useCandidates()
  const health = useHealth()
  const data = all.data
  const universe = health.data?.universe
  const first = health.data && !health.data.runs.daily && Number(universe?.companies) > 0
  let body: ReactNode
  if (all.isError) body = <ErrorState title="Couldn't load the scanner" onRetry={() => void all.refetch()} />
  else if (!data) body = <FunnelGrid funnel={null} />
  else {
    const gauge = first
      ? `The first scan is running: ${count(Number(universe?.valued ?? 0))} of ${count(Number(universe?.companies ?? 0))} companies.`
      : data.gauge
        ? gaugeWords(data.gauge.line)
        : 'Market gauge: no reading yet.'
    body = (
      <div className="flex flex-col gap-3">
        {data.funnel.universe === 0 ? (
          // an empty install: what will show here, not a row of zeros
          <EmptyState title="No scan yet" body="The funnel fills in after the first daily scan." data-testid="funnel-empty" />
        ) : (
          <FunnelGrid funnel={data.funnel} />
        )}
        <p className="text-meta text-fg-2" data-testid="gauge-line">
          {gauge}
        </p>
      </div>
    )
  }
  return (
    <SheetSection title="Scanner" data-testid="scanner-card" data-block="">
      {body}
    </SheetSection>
  )
}

/* ------------------------------------------------------------------ watching */

function WatchingRow({ r }: { r: WatchRow }) {
  const zone = r.tier === 'gem' || r.stage === 'buy_zone'
  const upside = upsideWords(r.upside, 'to the sell point')
  const sell = r.sell_point ?? null
  return (
    <Row
      href={company(r.company.symbol)}
      state={FROM}
      title={r.company.name}
      description={<MetaList items={[r.company.symbol, zone ? <StatusBadge kind="buy_zone" /> : vsBuyWords(r.vs_buy_price)]} />}
      value={
        sell === null ? (
          'No sell point'
        ) : (
          <span className="flex flex-col items-end">
            <span>{price(sell, r.company.currency)}</span>
            {upside ? <span className="text-meta font-normal text-fg-2">{upside}</span> : null}
          </span>
        )
      }
      below={r.checks > 0 ? <StatusBadge kind="thesis_check" words={plural(r.checks, 'thesis check')} /> : undefined}
    />
  )
}

function WatchingSection() {
  const list = useWatchlist()
  const stale = useStale(list)
  const [open, setOpen] = useState(false)
  const [all, setAll] = useState(false)
  const rows = list.data?.rows ?? []
  const shown = all ? rows : rows.slice(0, 5)
  let body: ReactNode
  if (list.isError) body = <ErrorState title="Couldn't load the watchlist" onRetry={() => void list.refetch()} />
  else if (!list.data) body = <SkeletonRows count={5} data-first-load="" />
  // the header's "Watch a company" is the way to fill it, so the empty state has no action of its own
  else if (rows.length === 0) body = <EmptyState title="Nothing on your watchlist" body="Watch a company to follow its price." />
  else
    body = (
      <Refetch busy={stale}>
        <Rows aria-label="Watched companies">
          {shown.map((r) => (
            <WatchingRow key={r.company.id} r={r} />
          ))}
        </Rows>
        {rows.length > 5 ? (
          <div className="mt-2">
            <Button variant="ghost" onClick={() => setAll(!all)} aria-expanded={all}>
              {all ? 'Show fewer' : `Show all ${count(rows.length)}`}
            </Button>
          </div>
        ) : null}
      </Refetch>
    )
  return (
    <SheetSection
      title="Watching"
      aside={list.data && rows.length > 0 ? plural(rows.length, 'company', 'companies') : undefined}
      action={
        <Button variant="primary" icon="plus" onClick={() => setOpen(true)} data-testid="watch-company">
          Watch a company
        </Button>
      }
      data-testid="watching"
      data-block=""
    >
      {body}
      <WatchDialog open={open} onOpenChange={setOpen} />
    </SheetSection>
  )
}

/* -------------------------------------------------------------- the scanner list */

/** Watch from the list: optimistic, with rollback and "Couldn't save. Changed back." */
function useWatchToggle(row: CandidateRow) {
  const client = useQueryClient()
  const [watching, setWatching] = useState(row.tracking === 'owner')
  const [failed, setFailed] = useState(false)
  const save = useWrite<{ watch: boolean }>('PATCH', `/companies/${row.company.id}`, ['/watchlist', '/summary'])
  const toggle = () => {
    const next = !watching
    setWatching(next)
    setFailed(false)
    save.mutate(
      { watch: next },
      {
        onError: () => {
          setWatching(!next)
          setFailed(true)
        },
        onSuccess: () => void refresh(client, '/candidates'),
      },
    )
  }
  return { watching, failed, toggle }
}

/**
 * One look for both answers: the label and the icon change, and the label says the state ("Watching
 * NWTL"); no `aria-pressed` on top, which would say it twice (a toggle with aria-pressed keeps one label).
 */
function WatchToggle({ symbol, watching, onToggle }: { symbol: string; watching: boolean; onToggle: () => void }) {
  return (
    <Button size="sm" variant="secondary" icon={watching ? 'tick' : 'plus'} aria-label={`${watching ? 'Watching' : 'Watch'} ${symbol}`} onClick={onToggle}>
      {watching ? 'Watching' : 'Watch'}
    </Button>
  )
}

function WatchCell({ row }: { row: CandidateRow }) {
  const w = useWatchToggle(row)
  return (
    <div className="flex flex-col items-start gap-2">
      <WatchToggle symbol={row.company.symbol} watching={w.watching} onToggle={w.toggle} />
      {w.failed ? <ChangedBack /> : null}
    </div>
  )
}

/** "Still falling: wait" waits; every other timing is a quiet label. */
function TimingBadge({ timing }: { timing: string | null }) {
  const words = timingWords(timing)
  if (!words) return null
  return timingWaits(timing) ? <Badge state="waiting">{words}</Badge> : <Badge tone="neutral">{words}</Badge>
}

function CompanyCell({ r }: { r: CandidateRow }) {
  return (
    <div className="flex min-w-0 flex-col items-start">
      <TextLink to={company(r.company.symbol)} state={FROM} standalone>
        {r.company.name}
      </TextLink>
      <span className="flex items-center gap-2 text-meta text-fg-2">
        {r.company.symbol}
        {r.badges.caution ? <StatusBadge kind="caution" /> : r.badges.net_cash ? <StatusBadge kind="net_cash" /> : null}
      </span>
    </div>
  )
}

function FallCell({ r, timing }: { r: CandidateRow; timing: boolean }) {
  const sentence = fallSentence(r)
  return (
    <div className="flex min-w-0 flex-col">
      <span className="whitespace-nowrap">{fallWords(r.drawdown)}</span>
      {sentence ? <span className="text-meta text-fg-2">{sentence}</span> : null}
      {timing && r.timing ? (
        <span className="mt-1">
          <TimingBadge timing={r.timing} />
        </span>
      ) : null}
    </div>
  )
}

function PriceCell({ r }: { r: CandidateRow }) {
  const nv = notValuedShort(r.valuation_status)
  if (nv) return <span className="whitespace-normal text-meta text-fg-2">{nv}</span>
  const vs = vsBuyWords(r.vs_buy_price)
  return (
    <div className="flex flex-col items-end">
      <span>{price(r.price, r.company.currency)}</span>
      {vs ? <span className="text-meta text-fg-2">{vs}</span> : null}
    </div>
  )
}

function SellCell({ r }: { r: CandidateRow }) {
  const upside = upsideWords(r.upside)
  return (
    <div className="flex flex-col items-end">
      <span>{price(r.sell_point, r.company.currency)}</span>
      {upside ? <span className="text-meta text-fg-2">{upside}</span> : null}
    </div>
  )
}

/** On a phone: the name links to the company, the price on the right, the toggle as the row's action. */
function CandidatePhoneRow({ r }: { r: CandidateRow }) {
  const w = useWatchToggle(r)
  const nv = notValuedShort(r.valuation_status)
  const timing = r.timing ? <TimingBadge timing={r.timing} /> : null
  return (
    <Row
      data-testid="candidate-row"
      title={<span className="block truncate">{r.company.name}</span>}
      titleHref={company(r.company.symbol)}
      titleState={FROM}
      value={price(r.price, r.company.currency)}
      description={<MetaList items={[fallWords(r.drawdown), nv ?? `Sell point ${price(r.sell_point, r.company.currency)}`]} />}
      below={
        timing || w.failed ? (
          <span className="flex flex-col items-start gap-2">
            {timing}
            {w.failed ? <ChangedBack /> : null}
          </span>
        ) : undefined
      }
      action={<WatchToggle symbol={r.company.symbol} watching={w.watching} onToggle={w.toggle} />}
    />
  )
}

function ScannerTable({ rows }: { rows: CandidateRow[] }) {
  const xl = useIsXl()
  // A heading per run of one tier, as the API sends them, so the rank restarts under each.
  const groupOf = new Map<CandidateRow, string>()
  tierGroups(rows).forEach((g, k) => g.rows.forEach((r) => groupOf.set(r, `${k}`)))
  const columns: DataTableColumn<CandidateRow>[] = [
    { key: 'rank', header: 'Rank', numeric: true, cell: (r) => (r.rank === null ? '' : count(r.rank)) },
    { key: 'company', header: 'Company', cell: (r) => <CompanyCell r={r} /> },
    // under 1280 the timing badge sits under the fall
    { key: 'fall', header: 'The fall', cell: (r) => <FallCell r={r} timing={!xl} /> },
    { key: 'price', header: 'Price', numeric: true, cell: (r) => <PriceCell r={r} /> },
    { key: 'sell', header: 'Sell point', numeric: true, cell: (r) => <SellCell r={r} /> },
    { key: 'timing', header: 'Timing', from: 'xl', cell: (r) => <TimingBadge timing={r.timing} /> },
    { key: 'watch', header: 'Watch', cell: (r) => <WatchCell row={r} /> },
  ]
  return (
    <DataTable
      caption="Companies found by the scanner"
      columns={columns}
      rows={rows}
      rowKey={(r) => r.company.id}
      rowProps={() => ({ 'data-testid': 'candidate-row' })}
      groupBy={(r) => groupOf.get(r) ?? 'other'}
      groupLabel={(_, group) => tierHeading(group[0]?.tier, group.length)}
      phone={(r) => <CandidatePhoneRow r={r} />}
    />
  )
}

/** No price source: the good companies the screen found on their figures alone. */
function QualityList({ data }: { data: Candidates }) {
  const rows = data.rows.map((r, i) => ({ ...r, n: data.offset + i + 1 }))
  const growth = (g: number | null) => (g === null ? NOT_KNOWN : `${formatPercent(g)} a year`)
  return (
    <div className="flex flex-col gap-4">
      <Notice tone="info" title="The scanner needs a price source to find crashed prices.">
        <p>You can type prices by hand on a company.</p>
        <Disclosure title="How to set a price source">
          <p className="text-body text-fg-2">
            Set <Code>HUB_TRADING_EOD_PROVIDER</Code> to <Code>massive</Code>, <Code>eodhd</Code> or <Code>ibkr</Code>, with its key (
            <Code>HUB_TRADING_MASSIVE_API_KEY</Code> or <Code>HUB_TRADING_EODHD_API_KEY</Code>), then run the daily job.
          </p>
        </Disclosure>
      </Notice>
      {rows.length > 0 ? (
        <div className="flex flex-col gap-3">
          <SectionHeader title="Good companies, no prices yet" level={3} />
          <DataTable
            caption="Good companies, no prices yet"
            rows={rows}
            rowKey={(r) => r.company.id}
            columns={[
              { key: 'rank', header: 'Rank', numeric: true, cell: (r) => count(r.n) },
              {
                key: 'company',
                header: 'Company',
                cell: (r) => (
                  <div className="flex min-w-0 flex-col items-start">
                    <TextLink to={company(r.company.symbol)} state={FROM} standalone>
                      {r.company.name}
                    </TextLink>
                    <span className="text-meta text-fg-2">{r.company.symbol}</span>
                  </div>
                ),
              },
              { key: 'growth', header: 'Revenue growth', numeric: true, cell: (r) => growth(r.growth_3y) },
              { key: 'cash', header: 'Cash', from: 'md', cell: (r) => (r.badges.net_cash ? 'Net cash' : 'Real cash') },
              { key: 'debt', header: 'Debt', from: 'md', cell: (r) => (r.badges.caution ? 'Caution' : 'Manageable') },
            ]}
            phone={(r) => (
              <Row
                href={company(r.company.symbol)}
                state={FROM}
                title={r.company.name}
                description={
                  <MetaList
                    items={[
                      r.company.symbol,
                      r.growth_3y === null ? 'Revenue growth not known' : `Revenue ${r.growth_3y < 0 ? 'down' : 'up'} ${formatPercent(Math.abs(r.growth_3y))} a year`,
                    ]}
                  />
                }
              />
            )}
          />
        </div>
      ) : null}
    </div>
  )
}

function FoundSection() {
  const [filter, setFilter] = useState<Filter | null>(null)
  const [text, setText] = useState('')
  const q = useDebounced(text.trim(), 300)
  const [page, setPage] = useState(0)
  const all = useCandidates()
  const list = useCandidates({ tier: filter ?? undefined, q: q || undefined, offset: page * PAGE })
  const stale = useStale(list)
  const counts = all.data?.counts
  const data = list.data
  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE)) : 1
  // a second press on the pressed chip clears it: no chip pressed means every tier
  const choose = (f: Filter) => {
    setFilter(filter === f ? null : f)
    setPage(0)
  }
  const clear = () => {
    setFilter(null)
    setText('')
    setPage(0)
  }
  let body: ReactNode
  if (list.isError) body = <ErrorState title="Couldn't load the scanner list" onRetry={() => void list.refetch()} />
  else if (!data) body = <SkeletonRows count={10} data-first-load="" />
  else if (!data.priced) body = <QualityList data={data} />
  else if (data.total === 0 && !filter && !q) body = <EmptyState title="No company passes the screen today" body="That is normal when the market is expensive." />
  else if (data.total === 0)
    body = (
      <EmptyState
        title="No company matches"
        action={
          <Button variant="secondary" onClick={clear}>
            Clear filters
          </Button>
        }
      />
    )
  else
    body = (
      <>
        <ScannerTable rows={data.rows} />
        {pages > 1 ? (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
            <span className="text-meta text-fg-2">
              Page {page + 1} of {pages}
            </span>
            <div className="flex gap-2">
              <Button variant="secondary" disabled={page === 0} onClick={() => setPage(page - 1)}>
                Previous
              </Button>
              <Button variant="secondary" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>
                Next
              </Button>
            </div>
          </div>
        ) : null}
      </>
    )
  const priced = all.data?.priced !== false
  return (
    <SheetSection title="Found by the scanner" data-testid="found" data-block="">
      <div className="flex flex-col gap-4">
        {priced ? (
          <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
            <ChipGroup label="Filter by tier">
              {FILTERS.map((f) => (
                <Chip
                  key={f.value}
                  pressed={filter === f.value}
                  onPressedChange={() => choose(f.value)}
                  count={counts ? (counts[f.value] ?? 0) : undefined}
                  data-testid={`filter-${f.value}`}
                >
                  {f.words}
                </Chip>
              ))}
            </ChipGroup>
            <SearchField
              label="Search the scanner list"
              placeholder="Ticker or name"
              value={text}
              onValueChange={(v) => {
                setText(v)
                setPage(0)
              }}
              className="md:w-64"
            />
          </div>
        ) : null}
        <Refetch busy={stale}>{body}</Refetch>
      </div>
    </SheetSection>
  )
}

/* ---------------------------------------------------------------------- page */

export function CandidatesPage() {
  return (
    <TabPage screen="Candidates">
      <Sheet>
        <ScannerSection />
        <WatchingSection />
        <FoundSection />
      </Sheet>
    </TabPage>
  )
}
