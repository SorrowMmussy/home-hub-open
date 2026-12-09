// Holdings: which holding needs me, and how far is each one from its
// sell point? One sheet: the setup notices, the four stats, what needs you, the toolbar (sort, Record a
// buy, More), the holdings table and the news on the holdings.
import {
  Badge,
  Button,
  Cell,
  Code,
  DataTable,
  Delta,
  Disclosure,
  EmptyState,
  ErrorState,
  IconButton,
  Menu,
  MenuItem,
  MetaList,
  Meter,
  Money,
  Notice,
  Row,
  Rows,
  Segmented,
  Sheet,
  SheetGrid,
  SheetSection,
  Skeleton,
  SkeletonRows,
  SkeletonStat,
  Stat,
  StatusDot,
  TextLink,
  Toolbar,
  ToolbarSpacer,
  api,
  cn,
  type DataTableColumn,
} from '@homehub/sdk'
import { useQueries } from '@tanstack/react-query'
import { useLayoutEffect, useMemo, useState, type ReactNode } from 'react'
import { BASE, useHoldings, useOpenFlags, useOpenProposals, useSummary } from './api'
import { Eur, Refetch, StatusBadge, stageChip, useStale, type BadgeKind } from './blocks'
import { CashDialog } from './dialogs/cash'
import { RecordBuyDialog } from './dialogs/record-buy'
import { RecordSaleDialog } from './dialogs/record-sale'
import { TypePriceDialog } from './dialogs/type-price'
import { NOT_SET, day, pct, plural, price, toGo, weight } from './format'
import { ROOT, TabPage } from './frame'
import { budgetHint, pausedWords, plain, setupNote } from './words'
import type { Attention, FlagRow, HoldingRow, Holdings, NewsRow, ProposalRow, Rows as RowsOf, Sleeve } from './types'
import { tradingStorage } from '../storage'

export type SortKey = 'sell' | 'weight' | 'pnl'

const SORTS: { value: SortKey; label: string }[] = [
  { value: 'sell', label: 'To the sell point' },
  { value: 'weight', label: 'Weight' },
  { value: 'pnl', label: 'Profit or loss' },
]

/** "To the sell point": sell signals first, then the nearest; the others biggest first. */
export function sortHoldings(rows: HoldingRow[], key: SortKey): HoldingRow[] {
  const last = (v: number | null) => (v === null ? Number.POSITIVE_INFINITY : v)
  const out = [...rows]
  if (key === 'sell') {
    out.sort(
      (a, b) =>
        Number(b.stage === 'sell_signal') - Number(a.stage === 'sell_signal') ||
        last(a.to_sell_pct) - last(b.to_sell_pct) ||
        a.company.symbol.localeCompare(b.company.symbol),
    )
  } else {
    const v = (r: HoldingRow) => (key === 'weight' ? r.weight : r.pnl_pct) ?? Number.NEGATIVE_INFINITY
    out.sort((a, b) => v(b) - v(a) || a.company.symbol.localeCompare(b.company.symbol))
  }
  return out
}

/** The one status of a row, most urgent first. A sell signal's kind comes first; "held" is the rest. */
export function rowChip(r: HoldingRow): BadgeKind {
  if (r.stage === 'sell_signal') return stageChip(r.stage, r.signal) ?? 'sell_point'
  if (r.outside_plan.length > 0) return 'outside_plan'
  if (r.flags.some((f) => f.severity === 'major')) return 'thesis_check'
  if (r.large) return 'large'
  if (r.stage === 'near_target') return 'near_target'
  return 'held'
}

/** "Step 2 open at $24.00 or less" while the next step of the buy is open; null otherwise. */
export function stepLine(r: HoldingRow): string | null {
  const t = r.tranches
  if (!t.next_open || t.next === null || t.next_at === null) return null
  return `Step ${t.next} open at ${price(t.next_at, r.company.currency)} or less`
}

/** "93% to go, sell at $73.36": the meter's words. */
export function sellPointWords(r: HoldingRow): string {
  const at = price(r.sell_point, r.company.currency)
  const left = toGo(r.to_sell_pct)
  return left === 'reached' ? `Sell point reached, sell at ${at}` : `${left}, sell at ${at}`
}

const companyPath = (symbol: string) => `${ROOT}/company/${encodeURIComponent(symbol)}`
const FROM = { from: 'holdings' }

const isSignal = (r: HoldingRow) => r.stage === 'sell_signal'

/** The action a row needs now: a price to type, or a sale to record. */
function rowAction(r: HoldingRow): 'price' | 'sale' | null {
  if (!r.price) return 'price'
  if (isSignal(r)) return 'sale'
  return null
}

/** A gain is `in-ink` with a plus; a loss is plain ink with a real minus (never red). */
function gainClass(v: number | null | undefined, loss = 'text-fg'): string {
  return v !== null && v !== undefined && v > 0 ? 'text-in-ink' : loss
}

/* ----------------------------------------------------------------- attention */

const ATTENTION_KEY = 'contrarian.attention'

function lastSeen(): number {
  return Number(tradingStorage.get(ATTENTION_KEY) ?? 0) || 0
}

/** The leading count of an attention line ("2 thesis checks"): 1 when it has none. */
function leadingCount(text: string): number {
  const m = /^(\d+)\b/.exec(text.trim())
  return m ? Number(m[1]) : 1
}

/**
 * One attention item as a sentence that names the company and what happened: "Nordvik Industries
 * reached its sell point." `name` is the company the item is about (for proposals and thesis checks, the
 * first open one), when known.
 */
export function attentionWords(item: Attention, name: string | null): string {
  const n = leadingCount(item.text)
  switch (item.kind) {
    case 'sell_point':
      return `${name ?? 'A holding'} reached its sell point.`
    case 'stop':
      return `${name ?? 'A holding'} hit its stop. Sell signal.`
    case 'thesis_break':
      return `${name ?? 'A holding'}: thesis broken. Sell signal.`
    case 'proposals':
      return n === 1 && name ? sentence(`Lower sell point proposed for ${name}`) : `${plural(n, 'lower sell point')} proposed.`
    case 'thesis_checks':
      return n === 1 && name ? `${name} has a thesis check to resolve.` : `${plural(n, 'thesis check')} to resolve.`
    default:
      return sentence(plain(item.text))
  }
}

/** Ends the text with a full stop, unless it ends with one already ("Harbor Lane Foods Co."). */
function sentence(text: string): string {
  return /[.!?]$/.test(text) ? text : `${text}.`
}

type Target = { symbol: string; name: string }

function attentionTarget(item: Attention, flags: FlagRow[] | undefined, proposals: ProposalRow[] | undefined): Target | null {
  const ref =
    item.company ??
    (item.kind === 'proposals' ? proposals?.[0]?.company : null) ??
    (item.kind === 'thesis_checks' ? (flags?.find((f) => f.severity === 'major') ?? flags?.[0])?.company : null) ??
    null
  return ref ? { symbol: ref.symbol, name: ref.name } : null
}

/** Up to three things that need you, one notice each. The room of the count last seen is kept while it loads. */
function AttentionPart() {
  const summary = useSummary()
  const flags = useOpenFlags()
  const proposals = useOpenProposals()
  const items = (summary.data?.attention ?? []).slice(0, 3)
  // the part keeps the room of the count last seen, so nothing under it jumps
  const [room] = useState(lastSeen)
  useLayoutEffect(() => {
    if (!summary.data) return
    tradingStorage.set(ATTENTION_KEY, String(items.length)) // blocked storage: not remembered
  }, [summary.data, items.length])

  if (!summary.data) {
    if (summary.isError || room === 0) return null
    return (
      <SheetSection data-block="" data-testid="attention" aria-label="Needs you">
        <div className="flex flex-col gap-2" data-first-load="">
          {Array.from({ length: Math.min(room, 3) }, (_, i) => (
            <Skeleton key={i} className="h-10.5 w-full rounded-lg" />
          ))}
        </div>
      </SheetSection>
    )
  }
  if (items.length === 0) return null
  return (
    <SheetSection data-block="" data-testid="attention" aria-label="Needs you">
      <div className="flex flex-col gap-2">
        {items.map((item) => {
          const target = attentionTarget(item, flags.data?.rows, proposals.data?.rows)
          return (
            <Notice
              key={item.kind + (item.company?.id ?? '')}
              tone={item.kind === 'thesis_break' ? 'out' : 'warn'}
              role="status"
              action={
                target ? (
                  <TextLink to={companyPath(target.symbol)} state={FROM} standalone aria-label={`Review ${target.name}`}>
                    Review
                  </TextLink>
                ) : undefined
              }
            >
              {attentionWords(item, target?.name ?? null)}
            </Notice>
          )
        })}
      </div>
    </SheetSection>
  )
}

/* ------------------------------------------------------------------- notices */

/** Paused and no-budget notices, first in the sheet. */
function SetupNotices({ s }: { s: Sleeve }) {
  const setup = setupNote(s.note)
  if (!s.paused && !setup) return null
  return (
    <SheetSection data-block="" data-testid="setup">
      <div className="flex flex-col gap-2">
        {s.paused ? (
          <Notice tone="out" data-testid="paused">
            <p>{pausedWords(s.paused_reason)}</p>
            <Disclosure title="How to restart">
              <p className="text-body text-fg-2">
                Look at what went wrong first. Then run <Code>python -m homehub_trading risk reset D</Code> on the server: the pause ends and
                the peak starts again at today&apos;s value.
              </p>
            </Disclosure>
          </Notice>
        ) : null}
        {setup ? (
          <Notice tone="info" data-testid="setup-note">
            <p>{setup.text}</p>
            {setup.budget ? (
              <Disclosure title="How to set the budget">
                <p className="text-body text-fg-2">
                  Set <Code>HUB_TRADING_D_PCT</Code> on the server to Contrarian&apos;s share of the capital, for example <Code>0.1</Code> for a
                  tenth, then restart the Hub.
                </p>
              </Disclosure>
            ) : null}
          </Notice>
        ) : null}
      </div>
    </SheetSection>
  )
}

/* ------------------------------------------------------------------- summary */

/** The Value stat's note: what the value leaves out, and the budget against the recorded cash. */
function valueNote(s: Sleeve): ReactNode {
  const items: ReactNode[] = []
  if (s.unpriced > 0) items.push(`${s.unpriced} without a price`)
  if (s.budget_hint) {
    const hint = budgetHint(s.budget_hint)
    items.push(
      hint ? (
        <>
          cash recorded <Money amount={hint.recorded} whole /> of a <Money amount={hint.budget} whole /> budget
        </>
      ) : (
        'budget and recorded cash differ'
      ),
    )
  }
  return items.length > 0 ? <MetaList items={items} /> : undefined
}

function pnlNote(s: Sleeve): ReactNode {
  if (s.pnl_pct === null || s.pnl_pct === undefined) return undefined
  const v = s.pnl_pct
  // "not sold yet" sits outside the delta, so the note may wrap between the two on a phone
  return (
    <>
      <Delta direction={v > 0 ? 'up' : v < 0 ? 'down' : 'flat'} tone={v > 0 ? 'in' : 'neutral'}>
        {pct(v)}
      </Delta>{' '}
      not sold yet
    </>
  )
}

/**
 * The four stats, named as a group. One block for the summary: the density check counts the parts
 * of a page, not the four stats.
 */
function SummaryGrid({ children }: { children: ReactNode }) {
  return (
    <div role="group" aria-label="Contrarian summary">
      <SheetGrid columns={4} phoneColumns={2} data-block="" data-testid="summary">
        {children}
      </SheetGrid>
    </div>
  )
}

function SummaryPart() {
  const holdings = useHoldings()
  const stale = useStale(holdings)
  const s = holdings.data?.sleeve
  if (holdings.isError && !s) {
    return (
      <SheetSection data-block="" data-testid="summary">
        <ErrorState title="Couldn't load the summary" onRetry={() => void holdings.refetch()} />
      </SheetSection>
    )
  }
  if (!s) {
    return (
      <SummaryGrid>
        {[0, 1, 2, 3].map((i) => (
          <Cell key={i}>
            <SkeletonStat data-first-load="" />
          </Cell>
        ))}
      </SummaryGrid>
    )
  }
  const over = s.positions - s.max_positions
  return (
    <Refetch busy={stale}>
      <SummaryGrid>
        <Cell>
          <Stat size="md" label="Value" value={<Eur value={s.value_eur} whole />} note={valueNote(s)} data-testid="stat-value" />
        </Cell>
        <Cell>
          <Stat
            size="md"
            label="Cash"
            value={s.has_budget ? weight(s.cash_weight) : NOT_SET}
            note={s.has_budget ? <Eur value={s.cash_eur} whole /> : undefined}
            data-testid="stat-cash"
          />
        </Cell>
        <Cell>
          <Stat
            size="md"
            label="Profit or loss"
            tone={s.pnl_eur !== null && s.pnl_eur > 0 ? 'in' : 'neutral'}
            value={<Eur value={s.pnl_eur} whole sign={s.pnl_eur !== null && s.pnl_eur > 0 ? 'always' : 'auto'} />}
            note={pnlNote(s)}
            data-testid="stat-pnl"
          />
        </Cell>
        <Cell>
          <Stat
            size="md"
            label="Holdings"
            value={`${s.positions} of ${s.max_positions}`}
            note={over > 0 ? <Badge state="warning">{over} over the limit</Badge> : undefined}
            data-testid="stat-positions"
          />
        </Cell>
      </SummaryGrid>
    </Refetch>
  )
}

/* ------------------------------------------------------------------ the list */

type Line = { kind: 'holding'; row: HoldingRow } | { kind: 'cash'; sleeve: Sleeve }

type Actions = { onTypePrice: (r: HoldingRow) => void; onRecordSale: (r: HoldingRow) => void }

function ActionButton({ r, actions }: { r: HoldingRow; actions: Actions }) {
  const what = rowAction(r)
  if (what === 'price') {
    return (
      <Button size="sm" variant="secondary" onClick={() => actions.onTypePrice(r)}>
        Type a price
      </Button>
    )
  }
  if (what === 'sale') {
    return (
      <Button size="sm" variant="secondary" onClick={() => actions.onRecordSale(r)}>
        Record a sale
      </Button>
    )
  }
  return null
}

/** The status badge beside the ticker: the most urgent one that is not a sell signal and not "Held". */
function quietStatus(r: HoldingRow): ReactNode {
  if (isSignal(r)) return null
  const kind = rowChip(r)
  return kind === 'held' ? null : <StatusBadge kind={kind} />
}

function StaleBadge({ r }: { r: HoldingRow }) {
  if (!r.price?.stale || !r.price.as_of) return null
  return <Badge state="warning">Price of {day(r.price.as_of)}</Badge>
}

function CompanyCell({ r }: { r: HoldingRow }) {
  const step = stepLine(r)
  const status = quietStatus(r)
  return (
    <div className="flex min-w-0 flex-col items-start gap-0.5 py-1">
      <TextLink to={companyPath(r.company.symbol)} state={FROM} standalone>
        {r.company.name}
      </TextLink>
      <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-meta text-fg-2">
        <span className="font-medium">{r.company.symbol}</span>
        {status}
      </span>
      {step ? (
        <StatusDot tone="warn" className="text-meta text-fg-2">
          {step}
        </StatusDot>
      ) : null}
    </div>
  )
}

function PnlCell({ r }: { r: HoldingRow }) {
  if (r.pnl_pct === null) return <span className="text-fg-2">{NOT_SET}</span>
  return (
    <span className="flex flex-col items-end">
      <span className={cn('font-medium whitespace-nowrap', gainClass(r.pnl_pct))}>{pct(r.pnl_pct)}</span>
      {r.pnl_eur !== null ? (
        <span className={cn('text-meta whitespace-nowrap', gainClass(r.pnl_eur, 'text-fg-2'))}>
          <Money amount={r.pnl_eur} sign={r.pnl_eur > 0 ? 'always' : 'auto'} />
        </span>
      ) : null}
    </span>
  )
}

function SellPointCell({ r }: { r: HoldingRow }) {
  if (!r.price) return <span className="text-meta text-fg-2">No price yet</span>
  if (isSignal(r)) {
    return (
      <span className="flex flex-wrap items-center gap-2">
        <StatusBadge kind={rowChip(r)} />
        <StaleBadge r={r} />
      </span>
    )
  }
  if (r.sell_point === null) return <span className="text-meta text-fg-2">No sell point yet</span>
  return (
    <Meter
      thin
      value={Math.min(Math.max(r.progress ?? 0, 0), 1)}
      max={1}
      target={1}
      label={`${r.company.symbol}, to the sell point`}
      labelHidden
      valueText={sellPointWords(r)}
      aside={r.price.stale && r.price.as_of ? <StaleBadge r={r} /> : undefined}
      className="min-w-44"
    />
  )
}

/** One holding on a phone: name (it shortens) and profit or loss (it never does), the facts under them. */
function PhoneRow({ r, actions }: { r: HoldingRow; actions: Actions }) {
  const what = rowAction(r)
  const step = stepLine(r)
  const status = quietStatus(r)
  const distance = !r.price ? 'No price yet' : isSignal(r) ? <StatusBadge kind={rowChip(r)} /> : r.sell_point === null ? 'No sell point yet' : toGo(r.to_sell_pct)
  const value = r.pnl_pct === null ? undefined : <span className={gainClass(r.pnl_pct)}>{pct(r.pnl_pct)}</span>
  const stale = r.price?.stale && r.price.as_of ? <StaleBadge key="stale" r={r} /> : null
  const description = <MetaList items={[r.company.symbol, r.price ? `Weight ${weight(r.weight)}` : null, distance, stale]} />
  const below =
    status || step ? (
      <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
        {status}
        {step ? (
          <StatusDot tone="warn" className="text-meta text-fg-2">
            {step}
          </StatusDot>
        ) : null}
      </span>
    ) : undefined
  const hooks = { 'data-testid': 'holding-row', 'data-symbol': r.company.symbol }
  if (what) {
    return (
      <Row
        {...hooks}
        // A title link wraps (an inline link cannot shorten); the value and the button never shrink.
        title={r.company.name}
        titleHref={companyPath(r.company.symbol)}
        titleState={FROM}
        value={value}
        description={description}
        below={below}
        action={<ActionButton r={r} actions={actions} />}
      />
    )
  }
  return (
    <Row
      {...hooks}
      href={companyPath(r.company.symbol)}
      state={FROM}
      title={<span className="block truncate">{r.company.name}</span>}
      value={value}
      description={description}
      below={below}
    />
  )
}

function columns(actions: Actions): DataTableColumn<Line>[] {
  return [
    {
      key: 'company',
      header: 'Company',
      cell: (line) =>
        line.kind === 'cash' ? (
          <span className="flex flex-col py-1">
            <span className="font-medium">Cash</span>
            <span className="text-meta text-fg-2">
              <Eur value={line.sleeve.cash_eur} /> not invested
            </span>
          </span>
        ) : (
          <CompanyCell r={line.row} />
        ),
    },
    {
      key: 'weight',
      header: 'Weight',
      numeric: true,
      cell: (line) => (line.kind === 'cash' ? weight(line.sleeve.cash_weight) : <span className={line.row.weight === null ? 'text-fg-2' : undefined}>{weight(line.row.weight)}</span>),
    },
    {
      key: 'pnl',
      header: 'Profit or loss',
      numeric: true,
      cell: (line) => (line.kind === 'cash' ? null : <PnlCell r={line.row} />),
    },
    {
      key: 'sell',
      header: 'To the sell point',
      cell: (line) => (line.kind === 'cash' ? null : <SellPointCell r={line.row} />),
    },
    {
      key: 'action',
      header: 'Action',
      headerHidden: true,
      cell: (line) => (line.kind === 'cash' ? null : <ActionButton r={line.row} actions={actions} />),
    },
  ]
}

function HoldingsTable({ actions, sort }: { actions: Actions; sort: SortKey }) {
  const holdings = useHoldings()
  const stale = useStale(holdings)
  const data: Holdings | undefined = holdings.data
  const lines = useMemo<Line[]>(() => {
    if (!data) return []
    const rows: Line[] = sortHoldings(data.rows, sort).map((row) => ({ kind: 'holding', row }))
    if (data.sleeve.has_budget) rows.push({ kind: 'cash', sleeve: data.sleeve })
    return rows
  }, [data, sort])
  const cols = useMemo(() => columns(actions), [actions])
  return (
    <DataTable<Line>
      caption="Holdings"
      data-block=""
      data-testid="holdings"
      data-first-load={!data && !holdings.isError ? '' : undefined}
      columns={cols}
      rows={lines}
      rowKey={(line) => (line.kind === 'cash' ? 'cash' : line.row.position_id)}
      rowProps={(line) => (line.kind === 'cash' ? { 'data-testid': 'cash-row' } : { 'data-testid': 'holding-row', 'data-symbol': line.row.company.symbol })}
      loading={!data || stale}
      error={holdings.isError && !data ? { title: "Couldn't load the holdings", onRetry: () => void holdings.refetch() } : undefined}
      phone={(line) =>
        line.kind === 'cash' ? (
          <Row
            data-testid="cash-row"
            title="Cash"
            description={<MetaList items={['Not invested', `Weight ${weight(line.sleeve.cash_weight)}`]} />}
            value={<Eur value={line.sleeve.cash_eur} />}
          />
        ) : (
          <PhoneRow r={line.row} actions={actions} />
        )
      }
    />
  )
}

/* ---------------------------------------------------------------------- news */

function useHeldNews(ids: number[]) {
  return useQueries({
    queries: ids.map((id) => ({
      queryKey: [`${BASE}/companies/${id}/news`, null],
      queryFn: ({ signal }: { signal: AbortSignal }) => api.get<RowsOf<NewsRow>>(`${BASE}/companies/${id}/news`, { signal }),
    })),
  })
}

/** "guidance_cut" as words: "guidance cut". */
const tagWords = (tag: string) => tag.replace(/_/g, ' ')

function NewsPart() {
  const holdings = useHoldings()
  const rows = holdings.data?.rows ?? []
  const results = useHeldNews(rows.map((r) => r.company.id))
  const byId = new Map(rows.map((r) => [r.company.id, r]))
  const loading = !holdings.data || results.some((r) => r.isLoading)
  const failed = (holdings.isError && !holdings.data) || results.some((r) => r.isError)
  const stories = results
    .flatMap((r) => r.data?.rows ?? [])
    .filter((n) => n.kind === 'about' && !n.dismissed)
    .sort((a, b) => (b.published_at ?? '').localeCompare(a.published_at ?? ''))
    .slice(0, 7)
  let body: ReactNode
  if (failed) body = <ErrorState title="Couldn't load the news" onRetry={() => results.forEach((r) => void r.refetch())} />
  else if (loading) body = <SkeletonRows count={3} data-first-load="" />
  else if (stories.length === 0) body = <p className="text-body text-fg-2">No stories about your holdings in the last 30 days.</p>
  else
    body = (
      <Rows aria-label="Stories">
        {stories.map((n) => {
          const major = n.tags.some((t) => t.severity === 'major')
          const tags = n.tags.filter((t) => t.tag)
          return (
            <Row
              key={n.id}
              href={n.url}
              external
              title={n.title}
              description={<MetaList items={[day(n.published_at), byId.get(n.company_id)?.company.symbol]} />}
              below={
                major || tags.length > 0 ? (
                  <span className="flex flex-wrap items-center gap-1.5">
                    {major ? <StatusBadge kind="thesis_check" /> : null}
                    {tags.map((t) => (
                      <Badge key={t.tag} tone="neutral">
                        {tagWords(t.tag)}
                      </Badge>
                    ))}
                  </span>
                ) : undefined
              }
            />
          )
        })}
      </Rows>
    )
  return (
    <SheetSection title="News on your holdings" data-block="" data-testid="news">
      {body}
    </SheetSection>
  )
}

/* ---------------------------------------------------------------------- page */

type CashKind = 'cash_in' | 'dividend'

function HoldingsSheet({ onRecordBuy }: { onRecordBuy: () => void }) {
  const holdings = useHoldings()
  const [sort, setSort] = useState<SortKey>('sell')
  const [cash, setCash] = useState<CashKind | null>(null)
  const [typing, setTyping] = useState<HoldingRow | null>(null)
  const [selling, setSelling] = useState<HoldingRow | null>(null)
  const [saleOpen, setSaleOpen] = useState(false)
  const actions = useMemo<Actions>(
    () => ({
      onTypePrice: setTyping,
      onRecordSale: (r) => {
        setSelling(r)
        setSaleOpen(true)
      },
    }),
    [],
  )
  const s = holdings.data?.sleeve
  const many = (holdings.data?.rows.length ?? 0) > 1
  return (
    <>
      <Sheet>
        {s ? <SetupNotices s={s} /> : null}
        <SummaryPart />
        <AttentionPart />
        <Toolbar data-testid="holdings-toolbar">
          {many ? <Segmented label="Sort holdings" options={SORTS} value={sort} onValueChange={setSort} data-testid="sort" /> : null}
          <ToolbarSpacer />
          <Button variant="primary" icon="plus" onClick={onRecordBuy} data-testid="record-buy">
            Record a buy
          </Button>
          <Menu trigger={<IconButton icon="ellipsis" label="More actions" />}>
            <MenuItem onSelect={() => setCash('cash_in')}>Record cash in or out</MenuItem>
            <MenuItem onSelect={() => setCash('dividend')}>Record a dividend</MenuItem>
          </Menu>
        </Toolbar>
        <HoldingsTable actions={actions} sort={sort} />
        <NewsPart />
      </Sheet>
      <CashDialog open={cash !== null} onOpenChange={(open) => !open && setCash(null)} kind={cash ?? 'cash_in'} />
      <TypePriceDialog
        open={typing !== null}
        onOpenChange={(open) => !open && setTyping(null)}
        company={typing?.company ?? null}
        stop={typing?.stop ?? null}
        providerPrice={typing?.price ?? null}
        sellPoint={typing?.sell_point ?? null}
      />
      {selling ? <RecordSaleDialog key={selling.position_id} open={saleOpen} onOpenChange={setSaleOpen} company={selling.company} signal={selling.signal} /> : null}
    </>
  )
}

function EmptyHoldings({ onRecordBuy }: { onRecordBuy: () => void }) {
  return (
    <Sheet>
      <SheetSection data-block="">
        <EmptyState
          size="section"
          data-testid="holdings-empty"
          title="No holdings yet"
          body="When you buy a company, record it here."
          action={
            <div className="flex flex-wrap items-center gap-4">
              <Button variant="primary" icon="plus" onClick={onRecordBuy} data-testid="record-buy">
                Record a buy
              </Button>
              <TextLink to={`${ROOT}/candidates`} standalone>
                See candidates
              </TextLink>
            </div>
          }
        />
      </SheetSection>
    </Sheet>
  )
}

export function HoldingsPage() {
  const holdings = useHoldings()
  const [buying, setBuying] = useState(false)
  const open = () => setBuying(true)
  const empty = holdings.data && holdings.data.rows.length === 0
  return (
    <TabPage screen="Holdings">
      {empty ? <EmptyHoldings onRecordBuy={open} /> : <HoldingsSheet onRecordBuy={open} />}
      <RecordBuyDialog open={buying} onOpenChange={setBuying} company={null} />
    </TabPage>
  )
}
