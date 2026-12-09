import {
  Badge,
  Button,
  Cell,
  Disclosure,
  EmptyState,
  ErrorState,
  Facts,
  IconButton,
  Meter,
  Notice,
  Page,
  Row,
  Rows,
  Sheet,
  SheetGrid,
  SheetSection,
  Skeleton,
  SkeletonRows,
  SkeletonStat,
  Stat,
  StatusDot,
  cn,
  useIsDesktop,
  useIsPhone,
  usePageTitle,
  type FeatureModule,
  type FeatureNavCount,
} from '@homehub/sdk'
import { lazy, useCallback, useState, type ReactNode } from 'react'
import { gauges, humanize, keyMetrics, level, type Gauge, type Meter as Reading, type Shown } from './present'
import {
  StateBadge,
  StateIcon,
  ago,
  byWorst,
  counts,
  notOperational,
  useNow,
  useStatus,
  type State,
  type StatusComponent,
  type StatusResponse,
} from './shared'

export { STATES, StateBadge, ago, byWorst, counts } from './shared'
export type { State, Metric, StatusComponent, StatusResponse } from './shared'

export function groups(components: StatusComponent[]): [string, StatusComponent[]][] {
  const map = new Map<string, StatusComponent[]>()
  for (const c of components) {
    const list = map.get(c.group)
    if (list) list.push(c)
    else map.set(c.group, [c])
  }
  return [...map]
}

/** How many problem rows the attention notice shows before "Show all", so the gauges stay in view. */
const ATTENTION_ROWS = 5

const tileId = (id: string) => `status-tile-${id}`
const reducedMotion = () =>
  typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

const systems = (n: number) => (n === 1 ? '1 system' : `${n} systems`)

/** The page's first line when nothing is wrong: calm words, no box. */
function AllWorking({ components }: { components: StatusComponent[] }) {
  return (
    <p data-testid="status-ok" className="flex items-center gap-2.5 text-body text-fg">
      <StateIcon state="operational" />
      {counts(components)}
    </p>
  )
}

/** One list of problems, worst first. A row opens that system's row further down. */
function Attention({ list, phone, onOpen }: { list: StatusComponent[]; phone: boolean; onOpen: (id: string) => void }) {
  const [all, setAll] = useState(false)
  const shown = all ? list : list.slice(0, ATTENTION_ROWS)
  const anyDown = list.some((c) => c.state === 'outage')
  return (
    <Notice
      tone={anyDown ? 'out' : 'warn'}
      // A status region, not an alert: `[role=alert]` on this page means only that a load failed.
      role="status"
      data-testid="status-attention"
      title={`${systems(list.length)} need${list.length === 1 ? 's' : ''} attention`}
    >
      <Rows className="mt-1">
        {shown.map((c) => (
          <Row
            key={c.id}
            onClick={() => onOpen(c.id)}
            // A column of the same width for every badge, so the names line up; on a phone the badge
            // follows the name instead and leaves the width to the words.
            leading={
              phone ? undefined : (
                <span className="flex w-26">
                  <StateBadge state={c.state} />
                </span>
              )
            }
            title={
              phone ? (
                <span className="inline-flex flex-wrap items-center gap-x-2.5 gap-y-1">
                  {c.name}
                  <StateBadge state={c.state} />
                </span>
              ) : (
                c.name
              )
            }
            description={c.summary || undefined}
          />
        ))}
      </Rows>
      {list.length > ATTENTION_ROWS ? (
        <div className="mt-1">
          <Button variant="ghost" size="sm" onClick={() => setAll((v) => !v)} aria-expanded={all}>
            {all ? 'Show fewer' : `Show all ${list.length}`}
          </Button>
        </div>
      ) : null}
    </Notice>
  )
}

// ---- Key gauges ------------------------------------------------------------------------------

/** The gauge whose quota resets each week and is meant to be used up: it never turns red. */
const QUOTA = 'quota'

type MeterLook = { tone: 'accent' | 'neutral' | 'warn' | 'out'; word: ReactNode }

/**
 * A meter's tone and its word, which always agree: High from 80 %, Critical from 95 % (a limit the
 * system itself sets, so it reads as an error). The quota reads "Almost used up" there and stays amber.
 * An old number (no report) draws a grey bar with no word: the gauge's "No report" says why.
 */
function meterLook(gauge: Gauge, pct: number, stale: boolean): MeterLook {
  if (stale) return { tone: 'neutral', word: null }
  const lv = level(pct)
  if (lv === 'ok') return { tone: 'accent', word: null }
  if (lv === 'high') return { tone: 'warn', word: <Badge state="warning">High</Badge> }
  if (gauge.id === QUOTA) return { tone: 'warn', word: <Badge state="warning">Almost used up</Badge> }
  return { tone: 'out', word: <Badge state="error">Critical</Badge> }
}

/** The figure, then the caption with its level word, then the bar. A value it cannot read shows as text. */
function GaugeReading({ gauge, m, look }: { gauge: Gauge; m: Reading; look: MeterLook | null }) {
  const solo = gauge.meters.length === 1
  // In a one-meter cell the cell's title names the number, so the label is for screen readers only.
  const label = solo ? gauge.title : m.label
  if (m.pct === null || !look) return <Stat size="sm" label={label} labelHidden={solo} value={m.value} />
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <Stat size="md" label={label} labelHidden={solo} value={m.value} />
      <Meter
        data-testid={`meter-${gauge.id}`}
        label={solo ? gauge.title : `${gauge.title}, ${m.label}`}
        labelHidden
        max={100}
        value={m.pct}
        valueText={m.caption ?? m.value}
        valueHidden={!m.caption}
        tone={look.tone}
        aside={look.word ?? undefined}
      />
    </div>
  )
}

/**
 * One key gauge in one cell. At most one badge per meter and one for the gauge: "No report" when the
 * numbers are old; else each meter's level word; else the system's own state when it is not working.
 * The gauge's badge sits beside its title (on a phone, on its own line under it: two cells abreast leave
 * no room for "Virtual machine" and "No report" on one line); a level word beside its meter's caption.
 */
function GaugeCell({ gauge, state, phone }: { gauge: Gauge; state: State; phone: boolean }) {
  const stale = state === 'unknown'
  const looks = gauge.meters.map((m) => (m.pct === null ? null : meterLook(gauge, m.pct, stale)))
  const anyWord = looks.some((look) => look?.word)
  const badge = state !== 'operational' && (stale || !anyWord) ? <StateBadge state={state} /> : undefined
  return (
    <Cell data-testid={`gauge-${gauge.id}`} title={gauge.title} aside={phone ? undefined : badge}>
      {phone && badge ? <div className="-mt-2 mb-3 flex">{badge}</div> : null}
      {gauge.meters.length === 1 ? (
        <GaugeReading gauge={gauge} m={gauge.meters[0]!} look={looks[0] ?? null} />
      ) : (
        // Side by side when each meter gets about 11 rem, room for a caption and a level word on one
        // line ("resets Mon 09:00", "High"); stacked in a narrower cell (a phone, a 900 px window).
        <div className="@container">
          <div className="grid grid-cols-1 gap-5 @min-[24rem]:grid-cols-2 @min-[24rem]:gap-8">
            {gauge.meters.map((m, i) => (
              <GaugeReading key={m.label} gauge={gauge} m={m} look={looks[i] ?? null} />
            ))}
          </div>
        </div>
      )}
    </Cell>
  )
}

// ---- Systems ---------------------------------------------------------------------------------

/** Up to two key metrics: label over value in fixed columns on a wide screen, one line under the summary below 1024. */
function KeyMetrics({ list, desktop }: { list: Shown[]; desktop: boolean }) {
  if (list.length === 0) return null
  if (desktop) {
    return (
      <span data-testid="tile-metrics" className="grid grid-cols-[11rem_11rem] text-left">
        {list.map((k) => (
          <span key={k.label} className="flex min-w-0 flex-col pr-4">
            <span className="truncate text-meta font-normal text-fg-3">{k.label}</span>
            <span className={cn('truncate text-body tabular-nums', k.bad ? 'text-warn-ink' : 'text-fg')}>{k.value}</span>
          </span>
        ))}
      </span>
    )
  }
  return (
    <span data-testid="tile-metrics" className="flex min-w-0 gap-x-4 overflow-hidden whitespace-nowrap">
      {list.map((k) => (
        <span key={k.label} className="flex min-w-0 shrink-0 gap-1.5 last:shrink">
          <span>{k.label}</span>
          <span className={cn('truncate font-medium tabular-nums', k.bad ? 'text-warn-ink' : 'text-fg')}>{k.value}</span>
        </span>
      ))}
    </span>
  )
}

/** A system's state: a quiet dot for Working, the kit badge (icon and word) for everything else. */
function SystemState({ state }: { state: State }) {
  return state === 'operational' ? (
    <StatusDot tone="in" data-testid="state-dot" className="font-normal text-fg-2">
      Working
    </StatusDot>
  ) : (
    <StateBadge state={state} />
  )
}

/**
 * One system as a full-width row that opens in place (a kit Disclosure), so an opened row never leaves
 * a hole beside it. Closed: name, state, summary on one line, key metrics. Open: every metric and when
 * it was checked.
 */
function ComponentRow({
  c,
  now,
  desktop,
  phone,
  open,
  onOpenChange,
}: {
  c: StatusComponent
  now: number
  desktop: boolean
  phone: boolean
  open: boolean
  onOpenChange: (id: string, open: boolean) => void
}) {
  const shown = humanize(c.metrics)
  const key = keyMetrics(c, shown)
  return (
    <li data-testid={`component-${c.id}`} data-state={c.state}>
      <Disclosure
        buttonProps={{ id: tileId(c.id) }}
        open={open}
        onOpenChange={(next) => onOpenChange(c.id, next)}
        title={
          desktop ? (
            c.name
          ) : (
            <span className="inline-flex flex-wrap items-center gap-x-2.5 gap-y-1">
              {c.name}
              <SystemState state={c.state} />
            </span>
          )
        }
        description={c.summary ? <span data-testid="tile-summary">{c.summary}</span> : undefined}
        // Open, the facts below list every metric, so the line of key metrics would only repeat them.
        below={desktop || open || key.length === 0 ? undefined : <KeyMetrics list={key} desktop={false} />}
        value={
          desktop ? (
            <span className="flex items-center">
              <span className="w-[22rem]">
                <KeyMetrics list={key} desktop />
              </span>
              <span className="flex w-32 justify-start">
                <SystemState state={c.state} />
              </span>
            </span>
          ) : undefined
        }
      >
        <div data-testid="tile-details" className="flex flex-col gap-3">
          {shown.length > 0 ? (
            <Facts
              columns={phone ? 1 : 2}
              items={shown.map((s) => ({
                label: s.label,
                value: (
                  <>
                    <span className={cn(s.bad && 'text-warn-ink')}>{s.value}</span>
                    {s.detail ? <span className="block text-meta whitespace-pre-line text-fg-3">{s.detail}</span> : null}
                  </>
                ),
              }))}
            />
          ) : null}
          <p className="text-meta text-fg-3">
            Checked <time dateTime={c.checked_at}>{ago(c.checked_at, now)}</time>
          </p>
        </div>
      </Disclosure>
    </li>
  )
}

// ---- The page --------------------------------------------------------------------------------

/** The first load: the shape of the page, so nothing jumps when the report arrives. */
function Loading() {
  return (
    <div role="status" aria-label="Loading status">
      <Sheet>
        <SheetSection>
          <Skeleton className="h-6 w-72 max-w-full" />
        </SheetSection>
        <SheetGrid columns={2} phoneColumns={2}>
          {[0, 1, 2, 3].map((i) => (
            <Cell key={i}>
              <SkeletonStat />
            </Cell>
          ))}
        </SheetGrid>
        <SheetSection>
          <SkeletonRows count={6} />
        </SheetSection>
      </Sheet>
    </div>
  )
}

/** "14 of 18 working. Checked 2 min ago." A live region, so a change is read out. */
function Subtitle({ data, now }: { data: StatusResponse; now: number }) {
  const working = data.components.filter((c) => c.state === 'operational').length
  return (
    <span role="status" aria-live="polite" aria-atomic="true" data-testid="status-banner">
      {data.reported_at ? (
        <>
          <span data-testid="status-healthy">
            {working} of {data.components.length} working
          </span>
          . Checked <time dateTime={data.reported_at}>{ago(data.reported_at, now)}</time>.
        </>
      ) : (
        'No report yet.'
      )}
    </span>
  )
}

function StatusPage() {
  usePageTitle('Status')
  const { data, error, isPending, refetch } = useStatus()
  const now = useNow()
  const phone = useIsPhone()
  const desktop = useIsDesktop()
  // Only a click on Refresh shows the spinner; the refetch every minute shows nothing.
  const [refreshing, setRefreshing] = useState(false)
  const [open, setOpen] = useState<ReadonlySet<string>>(() => new Set())

  const refresh = () => {
    setRefreshing(true)
    void refetch().finally(() => setRefreshing(false))
  }

  // Several rows may be open at once; the page keeps which, so the attention list can open one.
  const setRowOpen = useCallback((id: string, isOpen: boolean) => {
    setOpen((prev) => {
      const next = new Set(prev)
      if (isOpen) next.add(id)
      else next.delete(id)
      return next
    })
  }, [])

  // From the attention list: open the system's row, bring it into view and move focus there.
  const reveal = useCallback((id: string) => {
    setOpen((prev) => new Set(prev).add(id))
    requestAnimationFrame(() => {
      const el = document.getElementById(tileId(id))
      el?.scrollIntoView?.({ block: 'center', behavior: reducedMotion() ? 'auto' : 'smooth' })
      el?.focus({ preventScroll: true })
    })
  }, [])

  const action = phone ? (
    <IconButton variant="secondary" icon="refresh-cw" label="Refresh" loading={refreshing} onClick={refresh} />
  ) : (
    <Button variant="secondary" icon="refresh-cw" loading={refreshing} onClick={refresh}>
      Refresh
    </Button>
  )

  const problems = data?.reported_at ? byWorst(notOperational(data.components)) : []
  const gaugeList = data ? gauges(data.components) : []

  return (
    <Page
      title="Status"
      // A blank line keeps the header's height while there is nothing to say yet, so nothing jumps.
      subtitle={data ? <Subtitle data={data} now={now} /> : ' '}
      actions={action}
    >
      {isPending && !error ? <Loading /> : null}

      {error && !data ? (
        <Sheet>
          <SheetSection>
            <ErrorState title="Couldn't load the status" onRetry={refresh} />
          </SheetSection>
        </Sheet>
      ) : null}

      {data ? (
        <Sheet>
          <SheetSection>
            <div className="flex flex-col gap-3">
              {error ? (
                <Notice tone="out">
                  Couldn't refresh. This is the last report
                  {data.reported_at ? (
                    <>
                      , checked <time dateTime={data.reported_at}>{ago(data.reported_at, now)}</time>
                    </>
                  ) : null}
                  .
                </Notice>
              ) : null}
              {data.message ? (
                <p className="flex items-center gap-2.5 text-body text-fg">
                  <StateIcon state="unknown" />
                  {data.message}
                </p>
              ) : null}
              {data.reported_at && data.components.length > 0 ? (
                problems.length > 0 ? (
                  <Attention list={problems} phone={phone} onOpen={reveal} />
                ) : (
                  <AllWorking components={data.components} />
                )
              ) : null}
            </div>
          </SheetSection>

          {gaugeList.length > 0 ? (
            <section aria-label="Key resources">
              <SheetGrid columns={2} phoneColumns={2}>
                {gaugeList.map((g) => (
                  <GaugeCell
                    key={g.id}
                    gauge={g}
                    state={data.components.find((c) => c.id === g.componentId)!.state}
                    phone={phone}
                  />
                ))}
              </SheetGrid>
            </section>
          ) : null}

          {data.components.length === 0 ? (
            <SheetSection>
              <EmptyState title="No systems yet" body="Systems show here after the first report." />
            </SheetSection>
          ) : (
            groups(data.components).map(([group, list]) => (
              <SheetSection key={group} title={group} aside={systems(list.length)}>
                <Rows>
                  {list.map((c) => (
                    <ComponentRow
                      key={c.id}
                      c={c}
                      now={now}
                      desktop={desktop}
                      phone={phone}
                      open={open.has(c.id)}
                      onOpenChange={setRowOpen}
                    />
                  ))}
                </Rows>
              </SheetSection>
            ))
          )}

          {data.source ? (
            <SheetSection>
              <p className="text-meta text-fg-3">Reported by {data.source}.</p>
            </SheetSection>
          ) : null}
        </Sheet>
      ) : null}
    </Page>
  )
}

/**
 * The menu's count: how many systems are down, the one thing here that waits for the person.
 * It reads the page's query (one request a minute for all three) and shows nothing when none is down.
 */
export function useDownCount(): FeatureNavCount | null {
  const { data } = useStatus()
  if (!data?.reported_at) return null
  const down = data.components.filter((c) => c.state === 'outage').length
  return down > 0 ? { value: down, label: `${systems(down)} down`, tone: 'out' } : null
}

const status: FeatureModule = {
  id: 'status',
  name: 'Status',
  nav: [{ label: 'Status', path: '/status', icon: 'heart-pulse', useCount: useDownCount }],
  routes: [{ path: '/status', component: StatusPage }],
  panels: [
    {
      id: 'status-summary',
      title: 'System status',
      description: 'Whether every system is working, and which ones need attention.',
      component: lazy(() => import('./summary')),
      order: 2,
      icon: 'heart-pulse',
      href: '/status',
      size: 'wide',
    },
  ],
}

export default status
