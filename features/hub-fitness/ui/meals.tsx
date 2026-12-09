// Meals › Week plan: what do I eat this week,
// and is it on target? One sheet: the WeekBar toolbar, the week summary, then the ruled week grid
// (from 1024) or the day tabs and the day's rows. Generating keeps the old plan on screen until the
// new one lands; "Undo" restores the previous version for 10 s.
import {
  Badge,
  Button,
  EmptyState,
  ErrorState,
  Icon,
  IconButton,
  MetaList,
  Notice,
  Row,
  Rows,
  Sheet,
  SheetSection,
  Skeleton,
  SkeletonStat,
  Stat,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  TextLink,
  Toolbar,
  Tooltip,
  cn,
  focusRing,
  focusRingInset,
  useIsDesktop,
  useIsPhone,
  useIsXl,
  usePageTitle,
} from '@homehub/sdk'
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from 'react'
import { useLocation, useSearchParams } from 'react-router-dom'
import { fade, focusQuietly, useBusy, useStale, useUndoWindow } from './blocks'
import { TabPage } from './frame'
import { Held } from './held'
import { useGenerate, useMeta, usePatchEntry, usePlan, usePrices, useProfile, useUndoPlan, type EntryPatch } from './hooks'
import { MealDialog } from './mealdialog'
import { hasPlan, type Plan, type PlanDay, type PlanEntry, type Slot } from './types'
import { approx, grams, int, kcal, kcalNum, money, plural } from './units'
import { WeekBar, useWeek } from './weekbar'
import { checkedAt, dateLabel, dayLong, dayMonth, dayOfMonth, dayShort, fullDate, longDate, weekDates, weekOf, weekShort, weekday } from './weeks'

/** Slots in eating order for a number of meals a day. */
export const SLOTS: Record<number, Slot[]> = {
  2: ['lunch', 'dinner'],
  3: ['breakfast', 'lunch', 'dinner'],
  4: ['breakfast', 'lunch', 'snack', 'dinner'],
  5: ['breakfast', 'snack1', 'lunch', 'snack', 'dinner'],
}

export const SLOT_LABEL: Record<Slot, string> = {
  breakfast: 'Breakfast',
  snack1: 'Morning snack',
  lunch: 'Lunch',
  snack: 'Snack',
  dinner: 'Dinner',
}

export function slotLabel(slot: Slot, meals: number): string {
  if (slot === 'snack' && meals === 5) return 'Afternoon snack'
  return SLOT_LABEL[slot]
}

/** Entries a regenerate would change: unlocked, unlogged, from today on. */
export function regenerable(plan: Plan, today: string): number {
  return plan.days.filter((d) => d.date >= today).reduce((n, d) => n + d.entries.filter((e) => !e.locked && !e.log).length, 0)
}

/** "260 under" / "310 over" / "30 g protein short" (kcal first), and the full text for the tooltip. */
export function dayFlags(day: PlanDay): { short: string; full: string } | null {
  if (!day.flags.length) return null
  const parts: string[] = []
  if (day.flags.includes('under')) parts.push(`${kcalNum(-day.gap.kcal)} under`)
  if (day.flags.includes('over')) parts.push(`${kcalNum(day.gap.kcal)} over`)
  if (day.flags.includes('protein_short')) parts.push(`${int(-day.gap.protein_g)} g protein short`)
  return { short: parts[0] ?? '', full: parts.join(', ') }
}

/** The off-target day as a sentence: "390 kcal over the target, 20 g protein short." */
export function dayFlagSentence(day: PlanDay): string | null {
  if (!day.flags.length) return null
  const parts: string[] = []
  if (day.flags.includes('under')) parts.push(`${kcalNum(-day.gap.kcal)} kcal under the target`)
  if (day.flags.includes('over')) parts.push(`${kcalNum(day.gap.kcal)} kcal over the target`)
  if (day.flags.includes('protein_short')) parts.push(`${int(-day.gap.protein_g)} g protein short`)
  return `${parts.join(', ')}.`
}

/**
 * Where the week's prices come from (design v2: a caption under the stats, never only a tooltip;
 * AC-35): the estimate's shop and date, the shop's checked prices when the week has
 * some, and how many prices are the member's own.
 */
export function weekPriceLine(s: Plan['summary'], shop: string, asOf: string, own: number): string {
  const yours = own > 0 ? `, ${int(own)} of your own` : ''
  if (!s.observed_prices || !s.observed_on) return `Prices: ${shop} estimates of ${asOf}${yours}.`
  const checked = `${checkedAt(shop, s.observed_on, true)} for ${plural(s.observed_prices, 'item')}`
  return s.estimate ? `${checked}, estimates of ${asOf} for the rest${yours}.` : `${checked}${yours}.`
}

/** "1 meal kept, 4 meals make leftovers." */
function notesLine(s: Plan['summary']): string | null {
  const parts = [s.locked ? `${plural(s.locked, 'meal')} kept` : null, s.leftovers ? `${plural(s.leftovers, 'meal')} ${s.leftovers === 1 ? 'makes' : 'make'} leftovers` : null].filter(Boolean)
  return parts.length ? `${parts.join(', ')}.` : null
}

/** "Wednesday 2 December". */
function dayTitle(iso: string): string {
  return `${dayLong(iso)} ${fullDate(iso).replace(/ \d{4}$/, '')}`
}

/* --------------------------------------------------------------------- screen */

export function MealsPage() {
  const { week, today } = useWeek()
  usePageTitle(weekShort(week), 'Meals', 'Fitness')
  const phone = useIsPhone()
  const desktop = useIsDesktop()
  const query = usePlan(week)
  const profile = useProfile()
  const meals = profile.data?.profile?.meals_per_day ?? 4
  const slots = SLOTS[meals] ?? SLOTS[4] ?? []
  const stale = useStale(query)
  const generate = useGenerate(week)
  const undo = useUndoPlan(week)
  const [undoVersion, setUndoVersion] = useUndoWindow<number>()
  const [announce, setAnnounce] = useState('')
  const regen = useRef<HTMLButtonElement>(null)
  const busy = useBusy(generate.isPending || undo.isPending)
  const plan = hasPlan(query.data) ? query.data : null

  // Back from the recipe picker ("Use", 3.5): focus the cell and offer "Undo swap" for 10 s.
  const location = useLocation()
  const picked = location.state as { focusCell?: string; undoSwap?: EntryPatch } | null
  const [pickedKey, setPickedKey] = useState<string | null>(null)
  const [undoSwap, setUndoSwap] = useUndoWindow<EntryPatch>()
  if (picked?.undoSwap && pickedKey !== location.key) {
    setPickedKey(location.key)
    setUndoSwap(picked.undoSwap)
  }
  const focusCell = picked?.focusCell
  useEffect(() => {
    if (!focusCell || !plan) return
    const id = requestAnimationFrame(() => focusQuietly(document.querySelector<HTMLElement>(`[data-cell="${focusCell}"]`)))
    return () => cancelAnimationFrame(id)
  }, [focusCell, plan])
  const patch = usePatchEntry(week)

  const run = (allowRepeats = false) =>
    generate.mutate(allowRepeats ? { allow_repeats: true } : undefined, {
      onSuccess: (p) => {
        setUndoVersion(p.version)
        setAnnounce(`${weekShort(week)} planned. ${kcal(p.summary.avg_kcal)} and ${grams(p.summary.avg_protein_g)} protein a day on average.`)
      },
    })

  const doUndo = () => {
    if (undoVersion === null) return
    undo.mutate(undoVersion, {
      onSuccess: () => {
        setUndoVersion(null)
        focusQuietly(regen.current)
        setAnnounce('Previous plan restored.')
      },
    })
  }

  const dim = stale || busy
  const browse = `/fitness/meals/recipes?week=${week}`
  return (
    <TabPage>
      <Sheet>
        <Toolbar>
          <WeekBar />
          {/* ml-auto, not a spacer: its two gaps would push the icon to a second row at 390. */}
          {phone ? (
            <IconButton icon="book-open" label="Browse recipes" to={browse} className="ml-auto" />
          ) : (
            <Button variant="ghost" icon="book-open" to={browse} className="ml-auto">
              Browse recipes
            </Button>
          )}
        </Toolbar>
        <Summary
          query={query}
          stale={dim}
          busy={busy}
          today={today}
          week={week}
          onGenerate={run}
          generating={generate.isPending}
          generateFailed={generate.isError}
          canUndo={undoVersion !== null}
          onUndo={doUndo}
          regenRef={regen}
          undoSwap={
            undoSwap
              ? () => {
                  patch.mutate(undoSwap)
                  setUndoSwap(null)
                  setAnnounce('Swap undone.')
                }
              : null
          }
        />
        {query.isError && !query.data ? null : !plan && query.data ? null : desktop ? (
          <WeekGrid plan={plan} slots={slots} meals={meals} today={today} week={week} stale={dim} />
        ) : (
          <DayView plan={plan} slots={slots} meals={meals} today={today} week={week} stale={dim} />
        )}
      </Sheet>
      <p aria-live="polite" className="sr-only" data-testid="plan-live">
        {announce}
      </p>
    </TabPage>
  )
}

/* ------------------------------------------------------------------- summary */

function Summary({
  query,
  stale,
  busy,
  today,
  week,
  onGenerate,
  generating,
  generateFailed,
  canUndo,
  onUndo,
  regenRef,
  undoSwap,
}: {
  query: ReturnType<typeof usePlan>
  stale: boolean
  busy: boolean
  today: string
  week: string
  onGenerate: (allowRepeats?: boolean) => void
  generating: boolean
  generateFailed: boolean
  canUndo: boolean
  onUndo: () => void
  regenRef: RefObject<HTMLButtonElement>
  undoSwap: (() => void) | null
}) {
  const meta = useMeta()
  const prices = usePrices()
  const data = query.data
  if (!data)
    return (
      <SheetSection data-testid="meals-summary" data-block="" aria-label="Week summary">
        <Held name="meals-summary" content={false}>
          {query.isError ? (
            <ErrorState title="Couldn't load the week plan." onRetry={() => void query.refetch()} />
          ) : (
            <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between" aria-busy="true" aria-label="Loading the week plan">
              <div className="grid flex-1 grid-cols-2 gap-x-6 gap-y-4 lg:grid-cols-4">
                {[0, 1, 2, 3].map((i) => (
                  <SkeletonStat key={i} size="sm" />
                ))}
              </div>
              <Skeleton className="h-9 w-44" />
            </div>
          )}
        </Held>
      </SheetSection>
    )
  if (!hasPlan(data)) {
    const past = (weekDates(week)[6] ?? '') < today
    return (
      <SheetSection data-testid="meals-summary" data-block="" aria-label="Week summary">
        <Held name="meals-summary" content={false}>
          {past ? (
            <EmptyState data-testid="meals-empty" title={`${weekShort(week)} had no meal plan.`} />
          ) : (
            <EmptyState
              data-testid="meals-empty"
              title={`No plan for ${weekShort(week)} yet.`}
              action={
                <div className="flex flex-col items-start gap-3">
                  <Button ref={regenRef} loading={generating} onClick={() => onGenerate()}>
                    Plan this week
                  </Button>
                  {generateFailed && (
                    <Notice tone="out" role="alert">
                      Couldn&apos;t plan the week. Try again.
                    </Notice>
                  )}
                </div>
              }
            />
          )}
        </Held>
      </SheetSection>
    )
  }
  const s = data.summary
  // Over budget only when it shows as at least €1 (whole euros): "€0 over" never shows.
  const over = Math.round(s.over_budget_eur) >= 1
  const own = prices.data?.items.length ?? 0
  const asOf = meta.data ? longDate(meta.data.prices_as_of) : ''
  const shop = meta.data?.shops.find((x) => x.id === data.shop_id)?.name ?? data.shop_id
  const count = regenerable(data, today)
  const notes = notesLine(s)
  const miss = data.warnings.find((w) => w.code === 'miss_days')
  const few = data.warnings.filter((w) => w.code === 'few_recipes' || w.code === 'no_recipes')
  const costNote = [over ? `${money(s.over_budget_eur, false)} over` : null, s.estimate ? (over ? 'estimate' : 'Estimate') : null].filter(Boolean).join(', ')
  return (
    <SheetSection data-testid="meals-summary" data-block="" aria-label="Week summary">
      <Held name="meals-summary" content>
        <div className="flex flex-col gap-4" aria-busy={busy || undefined}>
          <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
            <div className={cn('grid min-w-0 flex-1 grid-cols-2 gap-x-6 gap-y-4 lg:grid-cols-4', fade(stale))}>
              <Stat
                size="sm"
                label="Food this week"
                value={`${approx(s.cost_eur, s.estimate, false)} of ${money(s.budget_eur, false)}`}
                note={costNote || undefined}
                tone={over ? 'warn' : 'neutral'}
                data-testid="week-cost"
              />
              <Stat size="sm" label="Kcal a day" value={kcalNum(s.avg_kcal)} note={`Target ${kcalNum(data.targets.kcal)}`} data-testid="avg-kcal" />
              <Stat size="sm" label="Protein a day" value={grams(s.avg_protein_g)} note={`Target ${grams(data.targets.protein_g)}`} />
              <Stat
                size="sm"
                label="To buy"
                value={
                  <TextLink to={`/fitness/shopping?week=${week}`} standalone>
                    {plural(s.items_to_buy, 'item')}
                  </TextLink>
                }
                note="For the whole week"
              />
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-2">
              {undoSwap && (
                <Button variant="ghost" onClick={undoSwap}>
                  Undo swap
                </Button>
              )}
              {canUndo && (
                <Button variant="ghost" onClick={onUndo}>
                  Undo
                </Button>
              )}
              {count > 0 && (
                <Button ref={regenRef} variant="secondary" loading={generating} onClick={() => onGenerate()} data-testid="regenerate">
                  {count === data.days.reduce((n, d) => n + d.entries.length, 0) ? 'Regenerate the week' : `Regenerate ${plural(count, 'meal')}`}
                </Button>
              )}
            </div>
          </div>
          <div className="flex flex-col gap-1 text-meta text-fg-2">
            {asOf && <p data-testid="price-source">{weekPriceLine(s, shop, asOf, own)}</p>}
            {notes && <p>{notes}</p>}
            {few.length > 0 && <p>Few recipes fit some meals, so a few repeat.</p>}
          </div>
          {(data.targets_changed_since || miss || generateFailed) && (
            <div className="flex flex-col gap-2">
              {data.targets_changed_since && (
                <Notice tone="warn" data-testid="targets-changed">
                  Your targets changed on {dayMonth(data.targets_changed_since)}. Regenerate the rest to use them.
                </Notice>
              )}
              {miss && (
                <Notice
                  tone="warn"
                  action={
                    <Button size="sm" variant="secondary" onClick={() => onGenerate(true)}>
                      Allow repeats
                    </Button>
                  }
                >
                  {plural(miss.value, 'day')} {miss.value === 1 ? 'misses' : 'miss'} the kcal or protein target: not enough fitting recipes.
                </Notice>
              )}
              {generateFailed && (
                <Notice tone="out" role="alert">
                  Couldn&apos;t plan the week. The old plan is kept.
                </Notice>
              )}
            </div>
          )}
        </div>
      </Held>
    </SheetSection>
  )
}

/* --------------------------------------------------------------------- marks */

type Mark = { text: string; state?: 'ok'; icon?: string }

/** A cell's marks, as words: the log first, then "Makes leftovers" and "Kept" (design v2 glossary). */
function entryMarks(e: PlanEntry): Mark[] {
  const marks: Mark[] = []
  if (e.log) {
    if (e.log.status === 'eaten') marks.push({ text: 'Eaten', state: 'ok' })
    else if (e.log.status === 'skipped') marks.push({ text: 'Skipped', icon: 'x' })
    else marks.push({ text: 'Other', icon: 'pencil' })
  }
  // Once a meal is logged its log is what counts; "Makes leftovers" is planning help for meals ahead.
  if (e.kind === 'cook' && e.feeds && !e.log) marks.push({ text: 'Makes leftovers', icon: 'repeat' })
  if (e.locked) marks.push({ text: 'Kept', icon: 'lock' })
  return marks
}

function MarkBadge({ mark }: { mark: Mark }) {
  return mark.state ? <Badge state={mark.state}>{mark.text}</Badge> : <Badge icon={mark.icon}>{mark.text}</Badge>
}

/** "Kept" beside another badge: a 16 px lock named "Kept" (a badge is always a word). */
function KeptIcon() {
  return (
    <Tooltip content="Kept">
      <span role="img" aria-label="Kept" className="inline-flex shrink-0 text-fg-2">
        <Icon name="lock" size={16} />
      </span>
    </Tooltip>
  )
}

/** The leftover mark of a meal on its eating day: the repeat icon named "Leftover from Mon". */
export function LeftoverMark({ from }: { from: string | null }) {
  const text = from ? `Leftover from ${from}` : 'Leftover'
  return (
    <span role="img" aria-label={text} title={text} className="inline-flex shrink-0 text-fg-2">
      <Icon name="repeat" size={16} />
    </span>
  )
}

function leftoverFrom(e: PlanEntry): string | null {
  return e.kind === 'leftover' ? (e.leftover_of ? dayShort(e.leftover_of.date) : '') : null
}

/** The eating day's leftover line: the mark and its words. */
/** The mark and its words; the mark is named, so the words are not read a second time. */
function LeftoverLine({ from }: { from: string }) {
  return (
    <span className="inline-flex items-center gap-1 text-meta text-fg-2">
      <LeftoverMark from={from || null} />
      <span aria-hidden="true">{from ? `Leftover from ${from}` : 'Leftover'}</span>
    </span>
  )
}

/**
 * A cell is named by what it shows (WCAG 2.5.3, label in name), after its day and meal, which the
 * grid's headings show and a screen reader hears first: "Mon 23 Nov, Breakfast: Oats 420 kcal, 30 g protein".
 */
function CellContext({ date, label }: { date: string; label?: string }) {
  return <span className="sr-only">{label ? `${dateLabel(date)}, ${label}: ` : `${dateLabel(date)}: `}</span>
}

/* ---------------------------------------------------------------------- grid */

/**
 * The WeekGrid: a ruled table, hairlines between rows and columns, no cell
 * fills. Each cell is a button; the arrow keys move between cells and skip empty ones.
 */
function WeekGrid({ plan, slots, meals, today, week, stale }: { plan: Plan | null; slots: Slot[]; meals: number; today: string; week: string; stale: boolean }) {
  const xl = useIsXl()
  const dates = weekDates(week)
  const [open, setOpen] = useState<{ date: string; slot: Slot } | null>(null)
  const grid = useRef<HTMLTableElement>(null)
  const byKey = useMemo(() => {
    const m = new Map<string, PlanEntry>()
    for (const d of plan?.days ?? []) for (const e of d.entries) m.set(`${d.date}.${e.slot}`, e)
    return m
  }, [plan])

  const onKey = (e: KeyboardEvent<HTMLTableElement>) => {
    const delta = { ArrowRight: [0, 1], ArrowLeft: [0, -1], ArrowDown: [1, 0], ArrowUp: [-1, 0] }[e.key]
    const target = e.target as HTMLElement
    const r = Number(target.dataset.row)
    const c = Number(target.dataset.col)
    if (!delta || Number.isNaN(r) || Number.isNaN(c)) return
    e.preventDefault()
    let [nr, nc] = [r + (delta[0] ?? 0), c + (delta[1] ?? 0)]
    // Skip empty cells in the direction of travel.
    for (let i = 0; i < 8; i++) {
      const el = grid.current?.querySelector<HTMLElement>(`[data-row="${nr}"][data-col="${nc}"]`)
      if (el) {
        el.focus()
        return
      }
      nr += delta[0] ?? 0
      nc += delta[1] ?? 0
      if (nr < 0 || nc < 0 || nr >= slots.length || nc > 6) return
    }
  }

  const days = new Map((plan?.days ?? []).map((d) => [d.date, d]))
  const rule = 'border-l border-line'
  return (
    <SheetSection data-testid="week-grid" data-block="" aria-label="Week grid" aria-busy={!plan || stale || undefined}>
      <Held name="week-grid" content={!!plan}>
        <table ref={grid} role="grid" aria-label={`Meals, ${weekShort(week)}`} className={cn('w-full table-fixed border-collapse', fade(stale))} onKeyDown={onKey}>
          <thead>
            <tr className="border-b border-line">
              <th scope="col" className="w-24 xl:w-28">
                <span className="sr-only">Meal</span>
              </th>
              {dates.map((d) => {
                const isToday = d === today
                return (
                  <th key={d} scope="col" className={cn(rule, 'px-2 pb-2 text-left align-bottom text-meta', isToday ? 'font-semibold text-fg' : 'font-normal text-fg-2')}>
                    {dayShort(d)} {dayOfMonth(d)}
                    {isToday && (
                      <>
                        <span className="sr-only">, today</span>
                        <span aria-hidden="true" className="mt-1 block h-0.5 w-6 bg-accent" />
                      </>
                    )}
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody>
            {slots.map((slot, r) => (
              <tr key={slot} className="border-b border-line">
                <th scope="row" className="py-2 pr-2 text-left align-top text-meta font-medium text-fg-2">
                  {slotLabel(slot, meals)}
                </th>
                {dates.map((d, c) => {
                  const e = byKey.get(`${d}.${slot}`)
                  return (
                    <td key={d} className={cn(rule, 'h-px p-0 align-top')}>
                      {!plan ? (
                        <CellSkeleton />
                      ) : e ? (
                        <Cell entry={e} date={d} label={slotLabel(slot, meals)} xl={xl} row={r} col={c} onOpen={() => setOpen({ date: d, slot })} />
                      ) : (
                        <div className="px-2 py-2 text-meta text-fg-3" aria-label={`${dateLabel(d)}, ${slotLabel(slot, meals)}: not planned`}>
                          Not planned
                        </div>
                      )}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <th scope="row" className="pt-2 pr-2 text-left align-top text-meta font-medium text-fg-2">
                Day
              </th>
              {dates.map((d) => {
                const day = days.get(d)
                return (
                  <td key={d} className={cn(rule, 'px-2 pt-2 align-top')} data-testid={`day-total-${d}`}>
                    {!plan ? (
                      <div className="flex flex-col gap-1.5">
                        <Skeleton className="h-4 w-4/5" />
                        <Skeleton className="h-3 w-3/5" />
                      </div>
                    ) : day && day.entries.length > 0 ? (
                      <DayTotal day={day} xl={xl} />
                    ) : null}
                  </td>
                )
              })}
            </tr>
          </tfoot>
        </table>
      </Held>
      {open && <MealDialog week={week} date={open.date} slot={open.slot} open onOpenChange={(o) => !o && setOpen(null)} />}
    </SheetSection>
  )
}

function CellSkeleton() {
  return (
    <div className="flex min-h-24 flex-col gap-1.5 px-2 py-2">
      <Skeleton className="h-4 w-4/5" />
      <Skeleton className="h-4 w-1/2" />
      <Skeleton className="h-3 w-3/5" />
    </div>
  )
}

function DayTotal({ day, xl }: { day: PlanDay; xl: boolean }) {
  const flags = dayFlags(day)
  return (
    <div className="flex flex-col items-start gap-1">
      <span className="text-body font-medium text-fg tabular-nums">{kcal(day.kcal)}</span>
      <span className="text-meta text-fg-2 tabular-nums">{xl ? `${grams(day.protein_g)} protein` : grams(day.protein_g)}</span>
      {flags && (
        <Tooltip content={flags.full}>
          <Badge state="warning" tabIndex={0} aria-label={flags.full} className={focusRing} data-testid="day-flag">
            {flags.short}
          </Badge>
        </Tooltip>
      )}
    </div>
  )
}

function Cell({ entry: e, date, label, xl, row, col, onOpen }: { entry: PlanEntry; date: string; label: string; xl: boolean; row: number; col: number; onOpen: () => void }) {
  const marks = entryMarks(e)
  // With two marks "Kept" is the lock icon after the other badge.
  const keptIcon = marks.length > 1 && marks.some((m) => m.text === 'Kept')
  const badges = keptIcon ? marks.filter((m) => m.text !== 'Kept') : marks
  const from = leftoverFrom(e)
  return (
    <button
      type="button"
      data-row={row}
      data-col={col}
      data-cell={`${date}.${e.slot}`}
      onClick={onOpen}
      className={cn(
        'flex h-full min-h-24 w-full flex-col items-start gap-1 px-2 py-2 text-left transition-colors duration-(--dur-1) hover:bg-hover motion-reduce:transition-none',
        e.log?.status === 'skipped' ? 'text-fg-3' : 'text-fg',
        focusRingInset,
      )}
    >
      <span className={cn('line-clamp-2 w-full font-medium wrap-break-word', xl ? 'text-body' : 'text-meta')}>
        <CellContext date={date} label={label} />
        {e.short_en}
      </span>
      <span className="text-meta whitespace-nowrap text-fg-2 tabular-nums">
        {xl ? `${kcal(e.kcal)}, ${grams(e.protein_g)}` : kcal(e.kcal)}
        <span className="sr-only">{xl ? ' protein' : `, ${grams(e.protein_g)} protein`}</span>
      </span>
      {from !== null && <LeftoverLine from={from} />}
      {(badges.length > 0 || keptIcon) && (
        <span className="flex w-full min-w-0 flex-wrap items-center gap-1">
          {badges.map((m) => (
            <MarkBadge key={m.text} mark={m} />
          ))}
          {keptIcon && <KeptIcon />}
        </span>
      )}
    </button>
  )
}

/* ---------------------------------------------------------------- phone view */

function DayView({ plan, slots, meals, today, week, stale }: { plan: Plan | null; slots: Slot[]; meals: number; today: string; week: string; stale: boolean }) {
  const [params, setParams] = useSearchParams()
  const dates = weekDates(week)
  const fallback = weekOf(today) === week ? weekday(today) : 1
  const raw = Number(params.get('day'))
  const day = raw >= 1 && raw <= 7 && Number.isInteger(raw) ? raw : fallback
  const [open, setOpen] = useState<{ date: string; slot: Slot } | null>(null)

  // A bad `day` is corrected with replace.
  useEffect(() => {
    const p = params.get('day')
    if (p !== null && String(day) !== p) {
      const next = new URLSearchParams(params)
      next.set('day', String(day))
      setParams(next, { replace: true })
    }
  }, [day, params, setParams])

  const pick = (d: number) => {
    const next = new URLSearchParams(params)
    next.set('day', String(d))
    setParams(next, { replace: true })
  }
  const date = dates[day - 1] ?? dates[0] ?? today
  const pd = plan?.days.find((d) => d.date === date)
  const byDate = new Map(plan?.days.map((d) => [d.date, d]))
  const off = pd ? dayFlagSentence(pd) : null

  return (
    <Tabs value={String(day)} onValueChange={(v) => pick(Number(v))}>
      <div className="px-(--card-pad) pt-2">
        <TabsList aria-label="Days" data-testid="day-strip">
          {dates.map((d, i) => {
            const dd = byDate.get(d)
            return (
              <TabsTrigger key={d} value={String(i + 1)} className="min-w-11 justify-center" mark={dd && dd.flags.length > 0 ? { state: 'warning', label: 'Off target' } : undefined}>
                {dayShort(d)} {dayOfMonth(d)}
                {d === today && <span className="sr-only">, today</span>}
              </TabsTrigger>
            )
          })}
        </TabsList>
      </div>
      <TabsContent value={String(day)} className="mt-0">
        <SheetSection
          title={dayTitle(date)}
          aside={pd ? `${kcal(pd.kcal)}, ${grams(pd.protein_g)} protein` : undefined}
          data-testid="day-list"
          data-block=""
          aria-busy={!plan || stale || undefined}
        >
          <Held name="day-list" content={!!plan}>
            {!plan ? (
              <Rows size="lg" aria-hidden="true">
                {slots.map((s) => (
                  <li key={s} className="flex min-h-16 items-center gap-3" data-skeleton="">
                    <div className="flex min-w-0 flex-1 flex-col gap-2">
                      <Skeleton className="h-4 w-1/2" />
                      <Skeleton className="h-3 w-2/3" />
                    </div>
                    <Skeleton className="size-4" />
                  </li>
                ))}
              </Rows>
            ) : (
              <div className={cn('flex flex-col gap-3', fade(stale))}>
                <Rows size="lg" aria-label={`Meals, ${dateLabel(date)}`}>
                  {slots.map((slot) => {
                    const e = pd?.entries.find((x) => x.slot === slot)
                    if (!e) return <Row key={slot} title={<span className="text-fg-3">{slotLabel(slot, meals)}</span>} description="Not planned" />
                    return <DayRow key={slot} entry={e} date={date} label={slotLabel(slot, meals)} onOpen={() => setOpen({ date, slot })} />
                  })}
                </Rows>
                {off && <Notice tone="warn">{off}</Notice>}
              </div>
            )}
          </Held>
        </SheetSection>
      </TabsContent>
      {open && <MealDialog week={week} date={open.date} slot={open.slot} open onOpenChange={(o) => !o && setOpen(null)} />}
    </Tabs>
  )
}

/** One meal of the day on a phone: a row that opens the meal dialog. */
function DayRow({ entry: e, date, label, onOpen }: { entry: PlanEntry; date: string; label: string; onOpen: () => void }) {
  const marks = entryMarks(e)
  const from = leftoverFrom(e)
  const description: ReactNode = (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <MetaList items={[label, kcal(e.kcal), `${grams(e.protein_g)} protein`]} />
      {from !== null && <LeftoverLine from={from} />}
      {marks.map((m) => (
        <MarkBadge key={m.text} mark={m} />
      ))}
    </span>
  )
  return (
    <Row
      data-cell={`${date}.${e.slot}`}
      onClick={onOpen}
      title={
        <span className={e.log?.status === 'skipped' ? 'text-fg-3' : undefined}>
          <CellContext date={date} />
          {e.short_en}
        </span>
      }
      description={description}
    />
  )
}
