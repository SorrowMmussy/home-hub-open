// Progress: is my weight moving the
// way I planned? One sheet: the weight hero beside its chart; training volume beside the last 7
// days; strength of the main lifts; sets per muscle over 8 weeks; recent records.
import {
  Badge,
  Button,
  Cell,
  ChartFrame,
  DataTable,
  Delta,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  Disclosure,
  EmptyState,
  ErrorState,
  Facts,
  IconButton,
  LineChart,
  Notice,
  NumberField,
  RankBars,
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
  TextLink,
  formatNumber,
  formatPercent,
  usePageTitle,
  vizColor,
  type DataTableColumn,
  type LineSeries,
  type RankRow,
} from '@homehub/sdk'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'
import { focusDialogStart, focusQuietly, useStale, useUndoWindow } from './blocks'
import { GROUP_NAMES } from './charts'
import { TabPage } from './frame'
import { Held } from './held'
import { useApplySuggestion, useDeleteWeight, useDismissSuggestion, useInsights, useProfile, useProgress, useSaveWeight, useSuggestions, useToday, useWeights } from './hooks'
import type { Insights, KcalPayload, ProgressOut, StrengthRow, Suggestion, WeighIn } from './types'
import { TREND_WORDS, bodyKg, int, kcal, kcalNum, load, num, plural, rate } from './units'
import { addDays, dateLabel, dayMonth, mondayOf, todayIso } from './weeks'

export const RANGES = [
  { value: '4w', label: '4 weeks', days: 28 },
  { value: '12w', label: '12 weeks', days: 84 },
  { value: '6m', label: '6 months', days: 183 },
  { value: '1y', label: '1 year', days: 365 },
] as const

type RangeId = (typeof RANGES)[number]['value']

/** "On pace" / "Losing slower than planned" / "Too early to call" … in words. */
export function paceWords(status: string | null, goalRate: number | null): string {
  if (status === 'on_pace') return 'On pace'
  if (status === 'unsure') return 'Too early to call'
  if (status === 'gaining') return 'Gaining weight' // maintain
  if (status === 'losing') return 'Losing weight'
  const verb = goalRate !== null && goalRate > 0 ? 'Gaining' : goalRate !== null && goalRate < 0 ? 'Losing' : null
  if (!verb) return ''
  if (status === 'slower') return `${verb} slower than planned`
  if (status === 'faster') return `${verb} faster than planned`
  return ''
}

/** The off-pace verdicts; only these lead to a kcal suggestion. */
const VERDICTS = new Set(['slower', 'faster', 'gaining', 'losing'])

/** What the rule still needs before it gives a pace: weigh-ins first, then days of span. */
export function thinDataWords(w: Pick<ProgressOut['weight'], 'weighins_in_window' | 'weighins_missing' | 'days_missing'>): string {
  if (w.weighins_missing > 0) return `${plural(w.weighins_missing, 'more weigh-in')} for a pace (${int(w.weighins_in_window + w.weighins_missing)} in 4 weeks)`
  return `${plural(Math.max(1, w.days_missing), 'more day')} for a pace (3 weeks of weigh-ins)`
}

/** The dialog's first sentence quotes the window the rate was fitted on. Suggestions stored
 * before the raw-fit rule have no `span_days` and trend values: "3 weeks" and "trend". */
export function kcalWindowWords(p: Pick<KcalPayload, 'from_kg' | 'to_kg' | 'rate_kg_week' | 'span_days'>): string {
  const old = p.span_days == null
  const weeks = old ? 3 : Math.max(1, Math.round((p.span_days ?? 21) / 7))
  return `Over the last ${plural(weeks, 'week')} your ${old ? 'trend' : 'weight'} went from ${bodyNum(p.from_kg)} to ${bodyKg(p.to_kg)} (${rate(p.rate_kg_week)}).`
}

/** A weekly change of body weight in words: "0.2 kg a week down", "Steady". */
export function rateWords(r: number): string {
  if (Math.abs(r) < 0.05) return 'Steady'
  return `${formatNumber(Math.abs(r), { digits: 1 })} kg a week ${r < 0 ? 'down' : 'up'}`
}

/** The goal pace in words: "Goal: 0.4 kg a week down", or keeping the weight. */
export function goalWords(g: number): string {
  return Math.abs(g) < 0.05 ? 'Goal: keep your weight' : `Goal: ${rateWords(g)}`
}

function bodyNum(n: number) {
  return bodyKg(n).replace(' kg', '')
}

export function ProgressPage() {
  usePageTitle('Progress', 'Fitness')
  const [params, setParams] = useSearchParams()
  const raw = params.get('range')
  const range: RangeId = RANGES.some((r) => r.value === raw) ? (raw as RangeId) : '12w'
  const query = useProgress(range)
  const insights = useInsights()
  const stale = useStale(query)
  const suggestions = useSuggestions()
  const kcalSuggestion = suggestions.data?.items.find((s) => s.kind === 'kcal')

  useEffect(() => {
    if (raw !== null && raw !== range) {
      const next = new URLSearchParams(params)
      next.delete('range')
      setParams(next, { replace: true })
    }
  }, [raw, range, params, setParams])

  const setRange = (r: RangeId) => {
    const next = new URLSearchParams(params)
    if (r === '12w') next.delete('range')
    else next.set('range', r)
    setParams(next, { replace: true })
  }

  return (
    <TabPage>
      <Sheet>
        <SheetGrid columns="5-7">
          <WeightHero query={query} suggestion={kcalSuggestion} />
          <ChartCell query={query} range={range} onRange={setRange} stale={stale} />
        </SheetGrid>
        <SheetGrid columns="7-5">
          <VolumeCell query={query} />
          <AdherenceCell query={query} insights={insights} />
        </SheetGrid>
        <StrengthSection query={insights} />
        <SetsWeeksSection query={insights} />
        <RecordsSection query={query} />
      </Sheet>
    </TabPage>
  )
}

type PQ = ReturnType<typeof useProgress>

/* ---------------------------------------------------------------- weight hero */

function WeightHero({ query, suggestion }: { query: PQ; suggestion: Suggestion | undefined }) {
  const [logOpen, setLogOpen] = useState(false)
  const [allOpen, setAllOpen] = useState(false)
  const [review, setReview] = useState(false)
  const profile = useProfile().data?.profile
  const today = useToday()
  const w = query.data?.weight
  if (!w)
    return (
      <Cell data-testid="weight-hero" data-block="">
        <Held name="weight-hero" content={false} fill>
          {query.isError ? (
            <ErrorState title="Couldn't load your weight." onRetry={() => void query.refetch()} />
          ) : (
            <div className="flex flex-1 flex-col gap-4" aria-busy="true" aria-label="Loading your weight">
              <SkeletonStat size="hero" />
              <Skeleton className="h-4 w-2/3" />
              <div className="mt-auto flex gap-2">
                <Skeleton className="h-9 w-28" />
                <Skeleton className="h-9 w-32" />
              </div>
            </div>
          )}
        </Held>
      </Cell>
    )
  const kg = w.enough_data ? w.trend : w.last_kg
  const goal = w.goal_rate_kg_week
  const r = w.rate_kg_week
  const body = profile?.current_weight_kg ?? kg ?? 80
  // Losing more than 1% of body weight a week, or gaining more than twice the goal.
  const warn = r !== null && goal !== null && ((goal < 0 && Math.abs(r) > body * 0.01 && r < 0) || (goal > 0 && r > 2 * goal))
  const words = w.enough_data ? paceWords(w.status, goal) : ''
  const kcalS = suggestion?.kind === 'kcal' ? suggestion : null
  // No weigh-in yet: one sentence and "Log weight". The actions stay at the same place in
  // the tree in both states, so focus stays on "Log weight" after the first save.
  const none = w.last_kg === null && !kcalS
  const lastDate = w.items[w.items.length - 1]?.date
  return (
    <Cell data-testid="weight-hero" data-block="">
      <Held name="weight-hero" content fill>
        <div className="flex flex-1 flex-col gap-4">
          {none ? (
            <EmptyState title="No weigh-ins yet." />
          ) : (
            <div className="flex flex-col gap-3">
              <Stat
                size="hero"
                label={w.enough_data ? 'Weight trend' : 'Weight'}
                value={<span data-testid="trend-kg">{kg !== null ? bodyKg(kg) : 'Not enough data'}</span>}
                note={
                  <div className="flex flex-col gap-0.5" data-testid="trend-rate">
                    {w.enough_data && r !== null ? (
                      <>
                        <Delta direction={Math.abs(r) < 0.05 ? 'flat' : r < 0 ? 'down' : 'up'} tone={warn ? 'warn' : 'neutral'}>
                          {rateWords(r)}
                        </Delta>
                        {goal !== null && <span>{goalWords(goal)}</span>}
                      </>
                    ) : w.last_kg !== null ? (
                      <span>{lastDate ? `Your last weigh-in, ${dateLabel(lastDate)}` : 'Your last weigh-in'}</span>
                    ) : (
                      <span>No weigh-ins yet</span>
                    )}
                  </div>
                }
              />
              {words &&
                (warn && w.status !== 'unsure' ? (
                  <span>
                    <Badge state="warning" data-testid="pace-words">
                      {words}
                    </Badge>
                  </span>
                ) : (
                  <p className="text-meta text-fg-2" data-testid="pace-words">
                    {words}
                  </p>
                ))}
              {kcalS ? (
                <Notice
                  tone="warn"
                  data-testid="kcal-suggestion"
                  action={
                    <Button size="sm" variant="secondary" onClick={() => setReview(true)}>
                      Review
                    </Button>
                  }
                >
                  {/* The pace words stand right above; the notice says them only when they do not. */}
                  {!words && VERDICTS.has(w.status) && `${paceWords(w.status, goal)}. `}
                  {kcalS.payload.delta < 0 ? 'Lower' : 'Raise'} to {kcal(kcalS.payload.new_kcal)}?
                </Notice>
              ) : !w.enough_data ? (
                <p className="text-meta text-fg-2" data-testid="thin-data">
                  {thinDataWords(w)}
                </p>
              ) : null}
            </div>
          )}
          <div className="mt-auto flex flex-wrap gap-2">
            <Button variant="secondary" icon="scale" onClick={() => setLogOpen(true)}>
              Log weight
            </Button>
            {!none && (
              <Button variant="ghost" onClick={() => setAllOpen(true)}>
                All weigh-ins
              </Button>
            )}
          </div>
        </div>
      </Held>
      <LogWeightDialog open={logOpen} onClose={() => setLogOpen(false)} start={(today.data?.profile ? (today.data.weight.today_kg ?? today.data.weight.last_kg) : null) ?? w.last_kg ?? 80} />
      <WeighInsDialog open={allOpen} onClose={() => setAllOpen(false)} />
      {kcalS && <KcalDialog open={review} onClose={() => setReview(false)} s={kcalS} />}
    </Cell>
  )
}

/** Always today: a past date would overwrite that day's weigh-in; past ones change in "All weigh-ins". */
function LogWeightDialog({ open, onClose, start }: { open: boolean; onClose: () => void; start: number }) {
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      {open && (
        <DialogContent size="sm" title="Log weight" description={`For today, ${dateLabel(todayIso())}. A second save today replaces the first.`}>
          <LogWeightForm start={start} onClose={onClose} />
        </DialogContent>
      )}
    </Dialog>
  )
}

function LogWeightForm({ start, onClose }: { start: number; onClose: () => void }) {
  const save = useSaveWeight()
  const [value, setValue] = useState<number | null>(Math.round(start * 10) / 10)
  const [invalid, setInvalid] = useState(false)
  const commit = () => {
    if (value === null || value < 35 || value > 300) {
      setInvalid(true)
      return
    }
    save.mutate({ date: todayIso(), kg: Math.round(value * 10) / 10 })
    onClose()
  }
  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault()
        commit()
      }}
    >
      <NumberField
        label="Weight"
        value={value}
        onValueChange={(v) => {
          setValue(v)
          setInvalid(false)
        }}
        step={0.1}
        min={35}
        max={300}
        unit="kg"
        decreaseLabel="0.1 kg less"
        increaseLabel="0.1 kg more"
        error={invalid ? 'Enter a weight from 35 to 300 kg.' : undefined}
      />
      <DialogActions>
        <DialogClose asChild>
          <Button variant="ghost">Cancel</Button>
        </DialogClose>
        <Button type="submit">Save</Button>
      </DialogActions>
    </form>
  )
}

/**
 * Every weigh-in, newest first: change one in place, or delete it at once with "Undo" in the
 * dialog (a toast outside a modal dialog cannot be reached: the dialog hides the rest of the page).
 */
function WeighInsDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const weights = useWeights(open)
  const save = useSaveWeight()
  const remove = useDeleteWeight()
  const [editing, setEditing] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  const [undo, setUndo] = useUndoWindow<WeighIn>()
  const buttons = useRef(new Map<string, HTMLButtonElement | null>())
  const undoButton = useRef<HTMLButtonElement>(null)
  const items = [...(weights.data?.items ?? [])].reverse()

  const focusRow = (date: string | undefined, kind: 'change' | 'delete') => requestAnimationFrame(() => focusQuietly(date ? buttons.current.get(`${kind}-${date}`) : null))
  const del = (i: WeighIn) => {
    const at = items.findIndex((x) => x.date === i.date)
    setFailed(false)
    remove.mutate(i.date, { onError: () => setFailed(true) })
    setUndo(i)
    // Focus goes to "Undo", next to what just happened; from there Tab reaches the rows again.
    requestAnimationFrame(() => focusQuietly(undoButton.current ?? buttons.current.get(`delete-${(items[at + 1] ?? items[at - 1])?.date}`)))
  }
  const restore = (i: WeighIn) => {
    setUndo(null)
    save.mutate({ date: i.date, kg: i.kg }, { onError: () => setFailed(true) })
    focusRow(i.date, 'delete')
  }
  const commit = (i: WeighIn, kg: number | null) => {
    setEditing(null)
    if (kg !== null && kg >= 35 && kg <= 300 && kg !== i.kg) {
      setFailed(false)
      save.mutate({ date: i.date, kg: Math.round(kg * 10) / 10 }, { onError: () => setFailed(true) })
    }
    focusRow(i.date, 'change')
  }

  const columns: DataTableColumn<WeighIn>[] = [
    { key: 'date', header: 'Date', cell: (i) => dateLabel(i.date) },
    {
      key: 'kg',
      header: 'Weight',
      numeric: true,
      cell: (i) =>
        editing === i.date ? (
          <WeighInEditor
            item={i}
            onCommit={(kg) => commit(i, kg)}
            onCancel={() => {
              setEditing(null)
              focusRow(i.date, 'change')
            }}
          />
        ) : (
          bodyKg(i.kg)
        ),
    },
    {
      key: 'change',
      header: 'Change',
      numeric: true,
      cell: (i) => {
        const before = items[items.findIndex((x) => x.date === i.date) + 1]
        if (!before) return 'First'
        const d = Math.round((i.kg - before.kg) * 10) / 10
        return d === 0 ? 'Same' : `${formatNumber(d, { digits: 1, sign: 'always' })} kg`
      },
    },
    {
      key: 'actions',
      header: 'Actions',
      headerHidden: true,
      cell: (i) => (
        <span className="flex justify-end gap-1">
          <IconButton
            ref={(el) => {
              buttons.current.set(`change-${i.date}`, el)
            }}
            icon="pencil"
            label={`Change ${dateLabel(i.date)}`}
            onClick={() => setEditing(i.date)}
          />
          <IconButton
            ref={(el) => {
              buttons.current.set(`delete-${i.date}`, el)
            }}
            icon="trash"
            label={`Delete ${dateLabel(i.date)}`}
            onClick={() => del(i)}
          />
        </span>
      ),
    },
  ]

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent title="All weigh-ins" onOpenAutoFocus={(e) => focusDialogStart(e)}>
        <div className="flex flex-col gap-3">
          {failed && (
            <Notice tone="out" role="alert">
              Couldn&apos;t save. Changed back.
            </Notice>
          )}
          {undo && (
            <Notice
              action={
                <Button ref={undoButton} size="sm" variant="secondary" onClick={() => restore(undo)}>
                  Undo
                </Button>
              }
            >
              Weigh-in of {dayMonth(undo.date)} deleted.
            </Notice>
          )}
          <DataTable
            caption="All weigh-ins"
            columns={columns}
            rows={items}
            rowKey="date"
            loading={!weights.data && !weights.isError}
            error={weights.isError ? { title: "Couldn't load weigh-ins.", onRetry: () => void weights.refetch() } : undefined}
            empty={{ title: 'No weigh-ins yet.' }}
            rowProps={(i) => ({ 'data-testid': `weighin-${i.date}` })}
          />
        </div>
        <DialogActions>
          <DialogClose asChild>
            <Button variant="secondary">Close</Button>
          </DialogClose>
        </DialogActions>
      </DialogContent>
    </Dialog>
  )
}

/** One weigh-in changed in place: Enter (or leaving the box) saves, Esc cancels. */
function WeighInEditor({ item, onCommit, onCancel }: { item: WeighIn; onCommit: (kg: number | null) => void; onCancel: () => void }) {
  const [value, setValue] = useState<number | null>(item.kg)
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    focusQuietly(input.current)
    input.current?.select()
  }, [])
  return (
    <NumberField
      ref={input}
      label={`Weight on ${dateLabel(item.date)}`}
      labelHidden
      value={value}
      onValueChange={setValue}
      step={0.1}
      min={35}
      max={300}
      unit="kg"
      decreaseLabel="0.1 kg less"
      increaseLabel="0.1 kg more"
      onCommit={onCommit}
      onCancel={onCancel}
    />
  )
}

function KcalDialog({ open, onClose, s }: { open: boolean; onClose: () => void; s: Extract<Suggestion, { kind: 'kcal' }> }) {
  const apply = useApplySuggestion()
  const dismiss = useDismissSuggestion()
  const p: KcalPayload = s.payload
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent title="Change your daily target?">
        <div className="flex flex-col gap-3 text-body text-fg">
          <p>
            {kcalWindowWords(p)} Your goal is {rate(p.goal_rate_kg_week)}. You logged {formatPercent(p.logged_share)} of your planned meals in the last 2 weeks.
          </p>
          <p className="font-semibold">
            New target: {kcal(p.new_kcal)} (was {kcalNum(p.current_kcal)}). Protein stays {int(p.protein_g)} g.
          </p>
          <Disclosure title="How is this worked out?">
            <div className="flex flex-col gap-1 text-body text-fg-2">
              <p>
                The gap to the goal pace is {num(p.rate_kg_week - p.goal_rate_kg_week, 2)} kg a week. About 7,700 kcal is 1 kg, so the daily change is the gap × 7,700 / 7, rounded to 10 and capped at 150 kcal: {kcalNum(p.delta)} kcal. The target never goes below the safe minimum or more than {formatPercent(0.25)} under your energy use (about {kcalNum(p.tdee)} kcal).
              </p>
              <p>General guidance, not medical advice.</p>
            </div>
          </Disclosure>
          {apply.isError && (
            <Notice tone="out" role="alert">
              Couldn&apos;t apply. Try again.
            </Notice>
          )}
        </div>
        <DialogActions>
          <Button
            variant="secondary"
            onClick={() => {
              dismiss.mutate(s.id)
              onClose()
            }}
          >
            Not now
          </Button>
          <Button loading={apply.isPending} onClick={() => apply.mutate(s.id, { onSuccess: onClose })}>
            {`Apply ${kcal(p.new_kcal)}`}
          </Button>
        </DialogActions>
      </DialogContent>
    </Dialog>
  )
}

/* ---------------------------------------------------------------------- chart */

const DAY_MS = 86_400_000
const dayNumber = (iso: string) => Math.round(Date.parse(`${iso}T00:00:00Z`) / DAY_MS)
const isoOf = (n: number) => new Date(n * DAY_MS).toISOString().slice(0, 10)

type WeightPoint = { x: number; y: number | null }

function ChartCell({ query, range, onRange, stale }: { query: PQ; range: RangeId; onRange: (r: RangeId) => void; stale: boolean }) {
  const r = RANGES.find((x) => x.value === range) ?? RANGES[1]
  const to = todayIso()
  const from = addDays(to, -r.days)
  const w = query.data?.weight
  const items = w ? w.items.filter((i) => i.date >= from) : []
  const dotsOnly = !w?.enough_data
  const first = items[0]
  const goalRate = w?.goal_rate_kg_week ?? null
  // The goal pace slopes from the first trend value of the range to today.
  const goal = !dotsOnly && goalRate !== null && first ? { start: first.trend_kg, end: first.trend_kg + (goalRate / 7) * (dayNumber(to) - dayNumber(first.date)) } : null
  const series: LineSeries<WeightPoint>[] = [
    { key: 'weighins', label: 'Weigh-ins', color: vizColor('viz-1', { strength: 0.45 }), marks: 'points', data: items.map((i) => ({ x: dayNumber(i.date), y: i.kg })) },
    ...(dotsOnly ? [] : [{ key: 'trend', label: 'Trend', color: 'viz-1' as const, data: items.map((i) => ({ x: dayNumber(i.date), y: i.trend_kg })) }]),
    ...(goal && first
      ? [
          {
            key: 'goal',
            label: 'Goal pace',
            dash: true,
            legend: true,
            data: [
              { x: dayNumber(first.date), y: goal.start },
              { x: dayNumber(to), y: goal.end },
            ],
          },
        ]
      : []),
  ]
  const caption = w
    ? w.enough_data && w.trend !== null
      ? `Trend ${bodyKg(w.trend)}${w.rate_kg_week !== null ? `, ${Math.abs(w.rate_kg_week) < 0.05 ? 'steady' : `${w.rate_kg_week < 0 ? 'down' : 'up'} ${formatNumber(Math.abs(w.rate_kg_week), { digits: 1 })} kg a week`}` : ''}.`
      : `${plural(w.items.length, 'weigh-in')} so far.`
    : undefined
  return (
    <Cell data-testid="weight-chart-block" data-block="">
      <Held name="weight-chart" content={!!w && !stale} fill>
        <ChartFrame
          title="Weight"
          aside={<Segmented label="Range" options={RANGES.map((x) => ({ value: x.value, label: x.label }))} value={range} onValueChange={onRange} />}
          caption={caption}
          loading={(!w && !query.isError) || stale}
          error={query.isError && !w ? { title: "Couldn't load the chart.", onRetry: () => void query.refetch() } : undefined}
          empty={w && !items.length ? 'No weigh-ins in this range.' : undefined}
          table={{
            caption: 'Weigh-ins',
            columns: dotsOnly ? ['Date', 'Weigh-in'] : ['Date', 'Weigh-in', 'Trend'],
            rows: items.map((i) => (dotsOnly ? [dateLabel(i.date), bodyKg(i.kg)] : [dateLabel(i.date), bodyKg(i.kg), bodyKg(i.trend_kg)])),
          }}
        >
          <LineChart
            data-testid="weight-chart"
            series={series}
            level
            formatValue={(v) => `${formatNumber(v, { digits: 1 })} kg`}
            formatLabel={(x, form) => (form === 'short' ? dayMonth(isoOf(x)) : dateLabel(isoOf(x)))}
            markProps={(m) => {
              if (m.kind === 'point' && m.series === 'weighins') return { 'data-testid': 'weigh-in-dot' }
              if (m.kind === 'line' && m.series === 'trend') return { 'data-testid': 'trend-line' }
              if (m.kind === 'line' && m.series === 'goal') return { 'data-testid': 'goal-line' }
              if (m.kind === 'tooltip') return { 'data-testid': 'weight-tooltip' }
              return null
            }}
          />
        </ChartFrame>
      </Held>
    </Cell>
  )
}

/* ----------------------------------------------------------------- volume */

/** "in your range" / "below your range" / "above your range". */
function rangeWord(v: number, band: [number, number]): string {
  return v < band[0] ? 'below your range' : v > band[1] ? 'above your range' : 'in your range'
}

function VolumeCell({ query }: { query: PQ }) {
  const v = query.data?.volume
  const anyDone = v?.groups.some((g) => g.done > 0) ?? false
  const anyPlanned = v?.groups.some((g) => g.planned_rest > 0) ?? false
  const groups = [...(v?.groups ?? [])].sort((a, b) => b.done - a.done)
  const rows: RankRow[] = groups.map((g) => ({
    id: g.id,
    label: GROUP_NAMES[g.id] ?? g.id,
    value: g.done,
    planned: g.planned_rest > 0 ? g.planned_rest : undefined,
    range: g.band,
    valueText: `${num(g.done, 1)} of ${int(g.band[0])} to ${int(g.band[1])}, ${rangeWord(g.done, g.band)}`,
    // Below the range is a warning, never red.
    state: g.done < g.band[0] ? 'warning' : undefined,
  }))
  const below = groups.filter((g) => g.done < g.band[0]).length
  return (
    <Cell data-testid="volume-block" data-block="">
      <Held name="volume" content={!!v} fill>
        <ChartFrame
          title="Training volume this week"
          caption={
            anyDone ? (
              `Sets done Mon to Sun; an outline is a set still planned this week. ${int(below)} of ${plural(groups.length, 'muscle group')} ${below === 1 ? 'is' : 'are'} below your range.`
            ) : (
              <>
                <span>No sets logged this week.</span> An outline is a set still planned this week.
              </>
            )
          }
          loading={!v && !query.isError}
          error={query.isError && !v ? { title: "Couldn't load training volume.", onRetry: () => void query.refetch() } : undefined}
          empty={v && !anyDone && !anyPlanned ? 'No sets logged this week.' : undefined}
          table={{
            caption: 'Sets per muscle group this week',
            columns: ['Muscle', 'Done', 'Planned', 'Range'],
            rows: groups.map((g) => [GROUP_NAMES[g.id] ?? g.id, num(g.done, 1), num(g.planned_rest, 1), `${int(g.band[0])} to ${int(g.band[1])}`]),
          }}
        >
          <RankBars rows={rows} formatValue={(n) => num(n, 1)} markProps={(m) => (m.kind === 'bar' && m.series ? { 'data-testid': `volume-${m.series}`, 'data-chart-point': '' } : null)} />
        </ChartFrame>
      </Held>
    </Cell>
  )
}

/* --------------------------------------------------------------- adherence */

function AdherenceCell({ query, insights }: { query: PQ; insights: IQ }) {
  const a = query.data?.adherence
  const empty = !!a && a.meals_planned === 0 && a.workouts_planned === 0
  // Nothing to say yet (no week with a program, no answer): the block stays one sentence.
  const quiet = empty && !!insights.data && insights.data.as_planned.weeks === 0 && !insights.data.effort.last_week
  return (
    <Cell title="Last 7 days" data-testid="adherence-block" data-block="">
      <Held name="adherence" content={!!a && !!insights.data} fill>
        <div className="flex flex-1 flex-col gap-5">
          {query.isError && !a ? (
            <ErrorState title="Couldn't load the last 7 days." onRetry={() => void query.refetch()} />
          ) : !a ? (
            <div className="grid grid-cols-2 gap-x-4 gap-y-4" aria-busy="true" aria-label="Loading the last 7 days">
              {[0, 1, 2, 3].map((i) => (
                <SkeletonStat key={i} size="sm" />
              ))}
            </div>
          ) : empty ? (
            <EmptyState title="No meal plan in the last 7 days." />
          ) : (
            <div className="flex flex-col gap-3">
              <div className="grid grid-cols-2 gap-x-4 gap-y-4">
                <Stat size="sm" label="Meals as planned" value={`${int(a.meals_eaten)} of ${int(a.meals_planned)}`} />
                <Stat size="sm" label="Protein target hit" value={`${int(a.protein_days)} of ${plural(a.days, 'day')}`} />
                <Stat size="sm" label="Workouts" value={`${int(a.workouts_done)} of ${int(a.workouts_planned)}`} />
                <Stat size="sm" label="Kcal a day" value={a.avg_kcal !== null ? kcalNum(a.avg_kcal) : 'Not enough data'} />
              </div>
              {a.vs_last_week !== null && <p className="text-meta text-fg-2">{mealsVsLastWeek(a.vs_last_week)}.</p>}
            </div>
          )}
          {!quiet && <PlannedAndEffort query={insights} />}
        </div>
      </Held>
    </Cell>
  )
}

/* ------------------------------------------------- insights */

type IQ = ReturnType<typeof useInsights>

/** "23–29 Nov" of an ISO week. */
export function weekSpan(week: string): string {
  const mon = mondayOf(week)
  if (!mon) return week
  const sun = addDays(mon, 6)
  const [a, b] = [dayMonth(mon), dayMonth(sun)]
  return a.split(' ')[1] === b.split(' ')[1] ? `${a.split(' ')[0]}–${b}` : `${a} – ${b}`
}

/** Effort in words, never a score. */
export function effortWords(e: Insights['effort']): string {
  const w = e.last_week
  if (!w) return 'Effort: answer “How hard was it?” after a session to see it here.'
  return `Effort last week (${weekSpan(w.week)}): ${w.text}`
}

/** Weeks as planned (12 weeks with a program at most) and the effort line, under the 7-day stats. */
function PlannedAndEffort({ query }: { query: IQ }) {
  const d = query.data
  const weeks = d?.as_planned.weeks ?? 0
  return (
    <div className="mt-auto flex flex-col gap-2 border-t border-line pt-4" data-testid="as-planned">
      <h3 className="text-body font-semibold text-fg">{weeks >= 12 ? 'The last 12 weeks with a program' : 'Since your program started'}</h3>
      {query.isError && !d ? (
        <ErrorState title="Couldn't load weeks as planned." onRetry={() => void query.refetch()} />
      ) : !d ? (
        <div className="flex flex-col gap-2" aria-busy="true" aria-label="Loading weeks as planned">
          <Skeleton className="h-5 w-1/2" />
          <Skeleton className="h-4 w-3/4" />
        </div>
      ) : (
        <>
          <Facts items={[{ label: 'Weeks as planned', value: weeks ? `${int(d.as_planned.as_planned)} of ${int(weeks)}` : 'Not enough data' }]} />
          <p className="text-meta text-fg-2" data-testid="effort-line">
            {effortWords(d.effort)}
          </p>
        </>
      )}
    </div>
  )
}

/** "84 kg", "12 reps", "45 s": the estimated max for loaded lifts, best reps or seconds otherwise. */
export function strengthValue(v: number | null, unit: StrengthRow['unit']): string {
  if (v === null) return 'Not enough data'
  if (unit === 'kg') return `${int(Math.floor(v + 0.5))} kg`
  if (unit === 's') return `${int(v)} s`
  return plural(Math.round(v), 'rep')
}

/** "+10 kg", "−2.5 kg", "same" (changes in words, 5.4; never red). */
export function strengthChange(v: number | null, unit: StrengthRow['unit']): string {
  if (v === null) return 'no session then'
  if (Math.abs(v) < 0.05) return 'same'
  const sign = v > 0 ? '+' : ''
  const unitText = unit === 'kg' ? ' kg' : unit === 's' ? ' s' : Math.abs(v) === 1 ? ' rep' : ' reps'
  return `${sign}${num(v, 1)}${unitText}`
}

/** "+10 kg (+37.5%)": the change and, when there is one, its share in percent. */
function changeText(v: number | null, pct: number | null, unit: StrengthRow['unit']): string {
  const text = strengthChange(v, unit)
  if (v === null || pct === null || Math.abs(pct) < 0.05 || Math.abs(v) < 0.05) return text
  const tenths = Math.round(pct * 10) / 10
  return `${text} (${formatPercent(tenths / 100, { digits: Number.isInteger(tenths) ? 0 : 1, sign: 'always' })})`
}

function TrendBadge({ trend }: { trend: string }) {
  const t = TREND_WORDS[trend] ?? TREND_WORDS.new
  if (!t) return null
  return t.state ? <Badge state={t.state}>{t.text}</Badge> : <Badge icon={t.icon}>{t.text}</Badge>
}

const STRENGTH_COLUMNS: DataTableColumn<StrengthRow>[] = [
  {
    key: 'lift',
    header: 'Lift',
    cell: (r) => (
      <span className="flex flex-col items-start gap-1 py-1">
        <TextLink to={`/fitness/workouts/exercises/${r.exercise_id}`} standalone>
          {r.name_en}
        </TextLink>
        <TrendBadge trend={r.trend} />
      </span>
    ),
  },
  { key: 'now', header: 'Now', numeric: true, cell: (r) => strengthValue(r.now, r.unit) },
  { key: 'w4', header: '4 weeks', numeric: true, cell: (r) => changeText(r.change_4w, r.change_4w_pct, r.unit) },
  { key: 'w12', header: '12 weeks', numeric: true, cell: (r) => changeText(r.change_12w, r.change_12w_pct, r.unit) },
]

function StrengthSection({ query }: { query: IQ }) {
  const rows = query.data?.strength
  return (
    <SheetSection title="Strength, main lifts" data-testid="strength-block" data-block="">
      <Held name="strength" content={!!rows}>
        {rows && !rows.length ? (
          <EmptyState title="Your main lifts show here once you have a program." />
        ) : (
          <div className="flex flex-col gap-3">
            <DataTable
              data-testid="strength-table"
              caption="Strength of the main lifts: now, and the change over 4 and 12 weeks"
              columns={STRENGTH_COLUMNS}
              rows={rows ?? []}
              rowKey="exercise_id"
              loading={!rows && !query.isError}
              error={query.isError && !rows ? { title: "Couldn't load your main lifts.", onRetry: () => void query.refetch() } : undefined}
              rowProps={(r) => ({ 'data-testid': `strength-${r.exercise_id}` })}
              phone={(r) => (
                <Row
                  data-testid={`strength-${r.exercise_id}`}
                  href={`/fitness/workouts/exercises/${r.exercise_id}`}
                  title={r.name_en}
                  description={`4 weeks: ${changeText(r.change_4w, r.change_4w_pct, r.unit)}. 12 weeks: ${changeText(r.change_12w, r.change_12w_pct, r.unit)}.`}
                  below={<TrendBadge trend={r.trend} />}
                  value={strengthValue(r.now, r.unit)}
                />
              )}
            />
            {rows && (
              <p className="text-meta text-fg-2">
                Now is the best estimated max of your last 3 sessions; reps or seconds for body-weight and timed moves. Lighter weeks never count.
              </p>
            )}
          </div>
        )}
      </Held>
    </SheetSection>
  )
}

/** The Monday of a week, "23 Nov"; the current week is "So far". */
function weekHead(week: string, last: boolean): string {
  if (last) return 'So far'
  const mon = mondayOf(week)
  return mon ? dayMonth(mon) : week
}

const WORD_TEXT: Record<string, string> = { below: 'Below', in_range: 'In range', above: 'Above' }

type WeekRow = Insights['volume']['groups'][number]

function SetsWeeksSection({ query }: { query: IQ }) {
  const v = query.data?.volume
  const weeks = v?.weeks ?? []
  const band = v?.band ?? [10, 20]
  const nothing = !!v && !v.groups.some((g) => g.sets.some((x) => x > 0))
  const rows: RankRow[] = (v?.groups ?? []).map((g) => ({
    id: g.id,
    label: GROUP_NAMES[g.id] ?? g.id,
    value: g.avg_4w ?? 0,
    range: band,
    valueText: g.avg_4w === null ? 'Not enough data' : `${num(g.avg_4w, 1)} a week, ${rangeWord(g.avg_4w, band)} of ${int(band[0])} to ${int(band[1])}`,
    // Below the range is a warning, never red.
    state: g.word === 'below' ? 'warning' : undefined,
  }))
  const below = (v?.groups ?? []).filter((g) => g.word === 'below').length
  const columns: DataTableColumn<WeekRow>[] = [
    { key: 'muscle', header: 'Muscle', cell: (g) => GROUP_NAMES[g.id] ?? g.id },
    ...weeks.map((w, i) => ({ key: w, header: weekHead(w, i === weeks.length - 1), numeric: true, cell: (g: WeekRow) => num(g.sets[i] ?? 0, 1) })),
    { key: 'avg', header: '4-week average', numeric: true, cell: (g) => (g.avg_4w !== null ? num(g.avg_4w, 1) : 'Not enough data') },
    { key: 'word', header: 'Against your range', cell: (g) => (g.word ? (WORD_TEXT[g.word] ?? g.word) : 'Not enough data') },
  ]
  return (
    <SheetSection
      title={`Sets per muscle, last ${weeks.length || 8} weeks`}
      description={`Sets a week for each muscle; a set counts fully for its main muscle and half for a helping one. Your range is ${int(band[0])} to ${int(band[1])}.`}
      data-testid="weeks-block"
      data-block=""
    >
      <Held name="weeks" content={!!v}>
        {nothing ? (
          <EmptyState title="No sets in the last 8 weeks." />
        ) : (
          <div className="flex flex-col gap-6">
            <ChartFrame
              title="Average of the last 4 full weeks"
              caption={v ? `This week so far is not in the average. ${int(below)} of ${plural(v.groups.length, 'muscle group')} ${below === 1 ? 'is' : 'are'} below your range.` : undefined}
              loading={!v && !query.isError}
              error={query.isError && !v ? { title: "Couldn't load sets per muscle.", onRetry: () => void query.refetch() } : undefined}
              table={{
                caption: 'Sets a week per muscle, average of the last 4 full weeks',
                columns: ['Muscle', '4-week average', 'Your range', 'Against your range'],
                rows: (v?.groups ?? []).map((g) => [GROUP_NAMES[g.id] ?? g.id, g.avg_4w !== null ? num(g.avg_4w, 1) : 'Not enough data', `${int(band[0])} to ${int(band[1])}`, g.word ? (WORD_TEXT[g.word] ?? g.word) : 'Not enough data']),
              }}
            >
              <RankBars
                rows={rows}
                formatValue={(n) => num(n, 1)}
                markProps={(m) => {
                  if (m.kind === 'bar' && m.series) return { 'data-testid': `weeks-${m.series}`, 'data-chart-point': '' }
                  if (m.kind === 'tooltip') return { 'data-testid': 'weeks-tooltip' }
                  return null
                }}
              />
            </ChartFrame>
            {!query.isError && (
              <div className="flex flex-col gap-2">
                <h3 className="text-body font-semibold text-fg">Week by week</h3>
                <DataTable
                  data-testid="sets-weeks-table"
                  caption="Sets per muscle, week by week (each week from its Monday); the last one is this week so far"
                  columns={columns}
                  rows={v?.groups ?? []}
                  rowKey="id"
                  loading={!v}
                />
              </div>
            )}
          </div>
        )}
      </Held>
    </SheetSection>
  )
}

/* ------------------------------------------------------------------ records */

/** "2 more meals than last week" (changes in words). */
export function mealsVsLastWeek(n: number): string {
  if (n === 0) return 'Same number of meals as last week'
  const m = Math.abs(n)
  return `${int(m)} ${n > 0 ? 'more' : 'fewer'} ${m === 1 ? 'meal' : 'meals'} than last week`
}

const KIND_WORDS: Record<string, string> = { e1rm: 'best estimated max', weight: 'heaviest', reps: 'most reps' }

function RecordsSection({ query }: { query: PQ }) {
  const records: ProgressOut['records'] | undefined = query.data?.records
  let body: ReactNode
  if (query.isError && !records) body = <ErrorState title="Couldn't load records." onRetry={() => void query.refetch()} />
  else if (!records) body = <SkeletonRows count={5} />
  else if (!records.length) body = <EmptyState title="Records appear after your first sessions." />
  else
    body = (
      <Rows>
        {records.slice(0, 5).map((r) => (
          <Row
            key={`${r.date}-${r.exercise_id}-${r.kind}`}
            href={`/fitness/workouts/exercises/${r.exercise_id}`}
            title={r.name_en}
            description={dateLabel(r.date)}
            value={`${r.set.weight_kg !== null ? `${load(r.set.weight_kg)} kg × ${int(r.set.reps ?? 0)}` : plural(r.set.reps ?? 0, 'rep')}, ${KIND_WORDS[r.kind] ?? r.kind}`}
          />
        ))}
      </Rows>
    )
  return (
    <SheetSection
      title="Recent records"
      action={
        <TextLink to="/fitness/workouts" standalone>
          All exercises
        </TextLink>
      }
      data-testid="records-block"
      data-block=""
    >
      <Held name="records" content={!!records}>
        {body}
      </Held>
    </SheetSection>
  )
}
