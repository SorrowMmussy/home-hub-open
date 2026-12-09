import * as React from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { Button, IconButton, focusRing } from './actions'
import { cn } from './cn'
import { Dialog, DialogActions, DialogContent, DialogTrigger } from './feedback'
import { Field } from './field'
import { Input } from './forms'
import { useIsPhone, useIsXl } from './hooks'
import { Icon } from './icons'
import { Segmented, type SegmentedOption } from './nav'
import {
  isAllowedMonth,
  isValidRange,
  latestMonth,
  monthModeOf,
  monthName,
  monthShort,
  periodLabel,
  periodMonth,
  periodRange,
  periodShortLabel,
  periodYear,
  readPeriod,
  shiftMonth,
  stepPeriod,
  stepYear,
  withPeriod,
  yearMonths,
  type Period,
  type PeriodMode,
  type PeriodRules,
} from './period-lib'

/*
 * The period bar. The
 * period lives in the URL: a change replaces the history entry, a period the page cannot show is
 * corrected with a replace, and `usePeriod()` gives the page the same period the bar shows.
 */

/* ---------- The period and the URL ---------- */

/** What `usePeriod()` gives a page. */
export type PeriodState = {
  period: Period
  rules: PeriodRules
  today: Date
  /** Show another period (replaces the history entry). */
  setPeriod: (period: Period) => void
}

/**
 * The period of a frame that owns it for several pages (a money module's tabs, each with its own rules). Below
 * a provider, `PeriodBar`, `usePeriod()` and `usePeriodSwipe()` use it instead of reading the URL.
 */
export const PeriodContext = React.createContext<PeriodState | null>(null)

/** A page's period rules: `modes` (up to four; Month only by default) and `ahead` (months after this one; 0 by default). */
export type PeriodOptions = { modes?: readonly PeriodMode[]; ahead?: number }

const MONTH_ONLY: readonly PeriodMode[] = ['month']

function useUrlPeriod({ modes = MONTH_ONLY, ahead = 0 }: PeriodOptions, owner: boolean): PeriodState {
  const location = useLocation()
  const navigate = useNavigate()
  const [today] = React.useState(() => new Date())
  const rules: PeriodRules = { modes, ahead }
  const params = React.useMemo(() => new URLSearchParams(location.search), [location.search])
  const { period, fixed } = readPeriod(params, rules, today)

  // The page already shows the corrected period; this only fixes the address, with a replace. A passive
  // effect: the router subscribes to history in its own layout effect, which runs after a child's.
  const fix = fixed?.toString() ?? null
  React.useEffect(() => {
    if (owner && fix !== null) navigate({ pathname: location.pathname, search: fix ? `?${fix}` : '' }, { replace: true })
  }, [owner, fix, navigate, location.pathname])

  // The latest query, read when the period changes, so quick successive changes build on each other.
  const search = React.useRef(location.search)
  React.useLayoutEffect(() => {
    search.current = location.search
  }, [location.search])
  const setPeriod = React.useCallback(
    (next: Period) => {
      const query = withPeriod(new URLSearchParams(search.current), next, today).toString()
      navigate({ pathname: location.pathname, search: query ? `?${query}` : '' }, { replace: true })
    },
    [navigate, location.pathname, today],
  )
  return { period, rules, today, setPeriod }
}

/**
 * The page's period and a setter, read from the URL. Pass the same `modes` and `ahead` as the page's
 * `PeriodBar`, so both read it the same way; below a `PeriodContext` it is that context. A period the
 * page cannot show is corrected in place with a history replace.
 *
 * @example const { period, setPeriod } = usePeriod({ modes: ['month', 'year'] })
 */
export function usePeriod(options: PeriodOptions = {}): PeriodState {
  const shared = React.useContext(PeriodContext)
  const own = useUrlPeriod(options, shared === null)
  return shared ?? own
}

/* ---------- Swipe ---------- */

const SWIPE_MIN = 48
const SWIPE_MS = 500

/** Touch handlers to spread on the element that takes the swipe. */
export type SwipeHandlers = {
  onTouchStart: (e: React.TouchEvent) => void
  onTouchEnd: (e: React.TouchEvent) => void
  onTouchCancel: () => void
}

/**
 * A horizontal swipe: left is next, right is previous. It needs 48px sideways, more than twice the
 * vertical travel, within 500 ms; anything else is a scroll or a selection and is left alone. It never
 * prevents the default, so the page still scrolls.
 */
export function useSwipe(onNext: () => void, onPrevious: () => void): SwipeHandlers {
  const start = React.useRef<{ x: number; y: number; t: number } | null>(null)
  return {
    onTouchStart: (e) => {
      const t = e.touches[0]
      // A finger on a selection handle is adjusting the selection, not swiping.
      const selecting = document.getSelection()?.isCollapsed === false
      start.current = e.touches.length === 1 && t && !selecting ? { x: t.clientX, y: t.clientY, t: e.timeStamp } : null
    },
    onTouchEnd: (e) => {
      const s = start.current
      start.current = null
      const t = e.changedTouches[0]
      if (!s || !t) return
      const dx = t.clientX - s.x
      const dy = t.clientY - s.y
      if (Math.abs(dx) < SWIPE_MIN || Math.abs(dx) <= 2 * Math.abs(dy) || e.timeStamp - s.t > SWIPE_MS) return
      if (dx < 0) onNext()
      else onPrevious()
    },
    onTouchCancel: () => {
      start.current = null
    },
  }
}

function useStepSwipe({ period, rules, today, setPeriod }: PeriodState): SwipeHandlers {
  const step = (delta: -1 | 1) => {
    const next = stepPeriod(period, delta, rules, today)
    if (next) setPeriod(next)
  }
  return useSwipe(
    () => step(1),
    () => step(-1),
  )
}

/**
 * The bar's swipe for another part of the page (a month chart on a phone): it steps the same period,
 * never past the latest allowed month. Takes the bar's `modes` and `ahead`, like `usePeriod()`.
 *
 * @example <ColumnChart {...usePeriodSwipe({ modes: ['month', 'year'] })} … />
 */
export function usePeriodSwipe(options?: PeriodOptions): SwipeHandlers {
  return useStepSwipe(usePeriod(options))
}

/* ---------- Busy and announced ---------- */

const BUSY_DELAY = 200

/** True once `value` has been true for `ms`. */
function useDelayed(value: boolean, ms: number): boolean {
  const [late, setLate] = React.useState(false)
  const [was, setWas] = React.useState(value)
  // Each wait starts over: reset while rendering, not in the effect.
  if (was !== value) {
    setWas(value)
    setLate(false)
  }
  React.useEffect(() => {
    if (!value) return
    const timer = setTimeout(() => setLate(true), ms)
    return () => clearTimeout(timer)
  }, [value, ms])
  return value && late
}

/** "Showing October 2026" once the new period's data is on screen (never on first load). */
function useAnnouncement(label: string, busy: boolean): string {
  const [text, setText] = React.useState('')
  const announced = React.useRef(label)
  React.useEffect(() => {
    if (busy || label === announced.current) return
    // A tick, so a request that starts with the new period counts as busy first.
    const timer = setTimeout(() => {
      announced.current = label
      setText(`Showing ${label}`)
    }, 50)
    return () => clearTimeout(timer)
  }, [label, busy])
  return text
}

/* ---------- The bar ---------- */

const MODE_LABEL: Record<PeriodMode, string> = { month: 'Month', year: 'Year', all: 'All', range: 'Range' }

export type PeriodBarProps = PeriodOptions & {
  /** A request for the shown period is running: the progress mark shows once it has run 200 ms, and the announcement waits. */
  busy?: boolean
} & { [key: `data-${string}`]: string | undefined } & React.AriaAttributes

/**
 * The period control of a time-based page, in its sheet's `Toolbar`: a year stepper, the twelve months
 * and the mode switch ("Period"); on a phone one row, ‹ the period ›, whose button opens a sheet with
 * the picker (and the mode switch when there are three or four modes). The period lives in the URL;
 * the page reads it with `usePeriod()` given the same `modes` and `ahead`. A view switch that is not
 * about time is a `Segmented`.
 */
export const PeriodBar = React.forwardRef<HTMLDivElement, PeriodBarProps>(function PeriodBar({ modes, ahead, busy = false, ...hooks }, ref) {
  const phone = useIsPhone()
  const xl = useIsXl()
  const state = usePeriod({ modes, ahead })
  const swipe = useStepSwipe(state)
  const late = useDelayed(busy, BUSY_DELAY)
  const label = periodLabel(state.period)
  const announcement = useAnnouncement(label, busy)
  const count = state.rules.modes.length
  // With three or four modes the phone's switch moves into the period sheet.
  const switchInRow = count >= 2 && (!phone || count === 2)
  const switcher = switchInRow ? <Modes state={state} className="ml-auto" /> : null

  return (
    <div
      ref={ref}
      data-testid="period-bar"
      className={cn(
        'relative flex min-w-0 pb-1',
        phone ? 'flex-wrap items-center gap-x-3 gap-y-2' : xl ? 'items-center gap-3' : 'flex-col gap-2',
      )}
      {...hooks}
      // The swipe is the phone's; it leaves vertical scroll and text selection alone.
      {...(phone ? swipe : null)}
    >
      {phone ? (
        <>
          <PhoneStepper state={state} withModes={count > 2} />
          {switcher}
        </>
      ) : xl ? (
        // From 1280 one row. The months come right after the stepper, so they sit at the same x on every page.
        <>
          <YearStepper state={state} />
          <MonthRow state={state} inline />
          {switcher}
        </>
      ) : (
        // From 768 to 1279 the months take their own row across the full width.
        <>
          <div className="flex min-w-0 items-center gap-3">
            <YearStepper state={state} />
            {switcher}
          </div>
          <MonthRow state={state} inline={false} />
        </>
      )}
      <span
        data-testid="period-progress"
        data-visible={late ? '' : undefined}
        // A 2px line under the controls (the hairline is 1px), named for screen readers while it shows.
        role={late ? 'progressbar' : undefined}
        aria-label={late ? `Loading ${label}` : undefined}
        aria-hidden={late ? undefined : true}
        className={cn(
          'pointer-events-none absolute inset-x-0 bottom-0 h-0.5 rounded-full bg-accent transition-opacity duration-(--dur-2)',
          late ? 'opacity-100' : 'opacity-0',
        )}
      />
      <p aria-live="polite" data-testid="period-live" className="sr-only">
        {announcement}
      </p>
    </div>
  )
})

/** An icon-only previous or next button. A step that cannot be taken stays focusable, `aria-disabled`. */
function StepButton({ icon, label, target, onStep }: { icon: string; label: string; target: Period | null; onStep: (period: Period) => void }) {
  return (
    <IconButton
      icon={icon}
      label={label}
      aria-disabled={target === null || undefined}
      onClick={() => {
        if (target) onStep(target)
      }}
    />
  )
}

function YearStepper({ state }: { state: PeriodState }) {
  const { period, rules, today, setPeriod } = state
  const year = periodYear(period, today)
  const prev = stepYear(period, -1, rules, today)
  const next = stepYear(period, 1, rules, today)
  const isYear = period.kind === 'year'
  return (
    <div role="group" aria-label="Year" className="flex shrink-0 items-center gap-0.5">
      <StepButton icon="chevron-left" label={`Previous year, ${year - 1}`} target={prev} onStep={setPeriod} />
      <span
        data-testid="year-label"
        aria-current={isYear ? 'true' : undefined}
        className={cn(
          'inline-flex h-8 min-w-14 items-center justify-center rounded-md px-2 text-body font-semibold tabular-nums',
          isYear ? 'bg-accent-soft text-accent-ink' : 'text-fg',
        )}
      >
        {year}
      </span>
      <StepButton icon="chevron-right" label={`Next year, ${year + 1}`} target={next} onStep={setPeriod} />
    </div>
  )
}

function modeOptions(rules: PeriodRules): SegmentedOption<PeriodMode>[] {
  return rules.modes.map((mode) => ({ value: mode, label: MODE_LABEL[mode] }))
}

/** The mode switch. Month, Year and All apply at once; Range opens "Choose dates" and applies on "Show". */
function Modes({ state, className }: { state: PeriodState; className?: string }) {
  const { period, rules, today, setPeriod } = state
  const [rangeOpen, setRangeOpen] = React.useState(false)
  const choose = (mode: PeriodMode) => {
    if (mode === 'month') setPeriod(monthModeOf(period, rules, today))
    else if (mode === 'year') setPeriod({ kind: 'year', year: periodYear(period, today) })
    else if (mode === 'all') setPeriod({ kind: 'all' })
    else setRangeOpen(true)
  }
  return (
    <>
      <Segmented<PeriodMode> label="Period" value={period.kind} onValueChange={choose} options={modeOptions(rules)} className={className} data-testid="period-modes" />
      {rules.modes.includes('range') ? (
        <Dialog open={rangeOpen} onOpenChange={setRangeOpen}>
          <DialogContent title="Choose dates" size="sm">
            <RangeForm state={state} onDone={() => setRangeOpen(false)} />
          </DialogContent>
        </Dialog>
      ) : null}
    </>
  )
}

const RANGE_ERROR = 'Pick two dates, the first not after the second.'

/** From and To; the range applies on "Show". It opens on the dates the page shows now. */
function RangeForm({ state, onDone }: { state: PeriodState; onDone: () => void }) {
  const { period, today, setPeriod } = state
  const [draft, setDraft] = React.useState(() => periodRange(period, today))
  const [wrong, setWrong] = React.useState<'from' | 'to' | null>(null)
  return (
    <form
      noValidate
      onSubmit={(e) => {
        e.preventDefault()
        if (!isValidRange(draft.from, draft.to)) {
          // The message sits under the date to fix: the start when it is not a date, else the end.
          setWrong(isValidRange(draft.from, draft.from) ? 'to' : 'from')
          return
        }
        setPeriod({ kind: 'range', from: draft.from, to: draft.to })
        onDone()
      }}
    >
      <div className="grid grid-cols-2 gap-3">
        <Field label="From" error={wrong === 'from' ? RANGE_ERROR : undefined}>
          <Input type="date" value={draft.from} onChange={(e) => setDraft({ ...draft, from: e.target.value })} />
        </Field>
        <Field label="To" error={wrong === 'to' ? RANGE_ERROR : undefined}>
          <Input type="date" value={draft.to} onChange={(e) => setDraft({ ...draft, to: e.target.value })} />
        </Field>
      </div>
      <DialogActions>
        <Button type="submit">Show</Button>
      </DialogActions>
    </form>
  )
}

/**
 * The twelve months of the shown year in one row: a listbox with one tab stop, selection follows focus.
 * Left and Right move across years, Home and End go to January and the latest allowed month, PageUp and
 * PageDown change the year. Up and Down are left to the page.
 *
 * Fast presses (key auto-repeat is about 33 ms) can arrive before the screen has re-rendered, so each
 * press builds on the last month asked for, not on the button that has focus. The 12 buttons are keyed
 * by position, not by month: a year change re-labels them instead of replacing them, so the focused
 * button never leaves the page and focus never falls to the body.
 */
function MonthRow({ state, inline }: { state: PeriodState; inline: boolean }) {
  const { period, rules, today, setPeriod } = state
  const year = periodYear(period, today)
  const keys = yearMonths(year)
  const selected = periodMonth(period)
  const latest = latestMonth(rules, today)
  const allowed = keys.filter((k) => k <= latest)
  const stop = selected && keys.includes(selected) ? selected : (allowed[allowed.length - 1] ?? keys[0])
  const listRef = React.useRef<HTMLDivElement | null>(null)
  // The month the last key press asked for, until the screen shows it.
  const pending = React.useRef<{ key: string; at: number } | null>(null)

  // After a key press focus follows the asked-for month once its button shows it.
  React.useEffect(() => {
    const p = pending.current
    if (!p) return
    const button = listRef.current?.querySelector<HTMLElement>(`[data-month="${p.key}"]`)
    if (button && document.activeElement !== button && listRef.current?.contains(document.activeElement)) button.focus()
    if (selected === p.key) pending.current = null
  })

  // `at` is the key press's own time stamp (null for a click), so nothing reads the clock while rendering.
  function go(key: string | undefined, at: number | null) {
    if (!key || !isAllowedMonth(key, rules, today)) return
    pending.current = at === null ? null : { key, at }
    setPeriod({ kind: 'month', month: key })
  }

  function onKey(e: React.KeyboardEvent<HTMLButtonElement>, shown: string) {
    const p = pending.current
    // A request older than a second never rendered (the URL was changed elsewhere): ignore it.
    const base = p && e.timeStamp - p.at < 1000 ? p.key : shown
    const baseYear = Number(base.slice(0, 4))
    const baseLatest = yearMonths(baseYear).filter((k) => k <= latest)
    const targets: Record<string, (() => string | undefined) | undefined> = {
      ArrowRight: () => shiftMonth(base, 1),
      ArrowLeft: () => shiftMonth(base, -1),
      Home: () => `${baseYear}-01`,
      End: () => baseLatest[baseLatest.length - 1],
      PageUp: () => shiftMonth(base, -12),
      PageDown: () => {
        const k = shiftMonth(base, 12)
        return k > latest ? (Number(latest.slice(0, 4)) > baseYear ? latest : undefined) : k
      },
    }
    const target = targets[e.key]
    if (!target) return
    e.preventDefault()
    go(target(), e.timeStamp)
  }

  return (
    <div
      ref={listRef}
      role="listbox"
      aria-orientation="horizontal"
      aria-label={`Months of ${year}`}
      data-testid="month-row"
      className={inline ? 'flex min-w-0 gap-0.5' : 'grid w-full grid-cols-12 gap-0.5'}
    >
      {keys.map((key, i) => {
        const isSelected = key === selected
        const enabled = key <= latest
        return (
          <button
            // By position: the same 12 elements for every year (see above).
            key={i}
            type="button"
            role="option"
            aria-selected={isSelected}
            aria-disabled={!enabled || undefined}
            aria-label={monthName(key)}
            tabIndex={key === stop ? 0 : -1}
            data-month={key}
            onClick={() => {
              if (enabled) go(key, null)
            }}
            onKeyDown={(e) => onKey(e, key)}
            className={cn(
              'inline-flex h-8 min-w-0 items-center justify-center rounded-md text-meta tabular-nums transition-colors touch:h-11',
              inline ? 'px-2' : 'px-0.5',
              focusRing,
              isSelected
                ? 'cursor-pointer bg-accent-soft font-semibold text-accent-ink'
                : enabled
                  ? 'cursor-pointer font-medium text-fg-2 hover:bg-hover hover:text-fg active:bg-press'
                  : 'cursor-default font-medium text-fg-2 opacity-50',
            )}
          >
            {monthShort(key)}
          </button>
        )
      })}
    </div>
  )
}

/* ---------- Phone ---------- */

/** Phone: ‹ "Nov 2026" ›. The period button opens the sheet; with All or Range both steps are disabled. */
function PhoneStepper({ state, withModes }: { state: PeriodState; withModes: boolean }) {
  const { period, rules, today, setPeriod } = state
  const prev = stepPeriod(period, -1, rules, today)
  const next = stepPeriod(period, 1, rules, today)
  const unit = period.kind === 'year' ? 'year' : 'month'
  return (
    <div className="flex min-w-0 items-center gap-0.5">
      <StepButton icon="chevron-left" label={prev ? `Previous ${unit}, ${periodLabel(prev)}` : `Previous ${unit}`} target={prev} onStep={setPeriod} />
      <PeriodSheet state={state} withModes={withModes} />
      <StepButton icon="chevron-right" label={next ? `Next ${unit}, ${periodLabel(next)}` : `Next ${unit}`} target={next} onStep={setPeriod} />
    </div>
  )
}

/** What the sheet offers in each mode. All shows the months, as the desktop row does: a month switches to Month. */
const CHOOSE: Record<PeriodMode, string> = { month: 'Choose a month', year: 'Choose a year', all: 'Choose a month', range: 'Choose dates' }

/**
 * The period button and its sheet (the kit `Dialog` is a bottom sheet on a phone): the mode switch when
 * there are three or four modes, then that mode's picker. Focus starts on the chosen month or year and
 * returns to the button on close.
 */
function PeriodSheet({ state, withModes }: { state: PeriodState; withModes: boolean }) {
  const { period, rules, today, setPeriod } = state
  const [open, setOpen] = React.useState(false)
  const [mode, setMode] = React.useState<PeriodMode>(period.kind)
  const sheetRef = React.useRef<HTMLDivElement | null>(null)
  const close = () => setOpen(false)
  const pick = (next: PeriodMode) => {
    setMode(next)
    if (next === 'month') setPeriod(monthModeOf(period, rules, today))
    else if (next === 'year') setPeriod({ kind: 'year', year: periodYear(period, today) })
    else if (next === 'all') {
      // Nothing more to pick.
      setPeriod({ kind: 'all' })
      close()
    }
  }
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (next) setMode(period.kind)
        setOpen(next)
      }}
    >
      <DialogTrigger asChild>
        <Button
          variant="ghost"
          data-testid="period-label"
          // The name starts with the words on the button ("Dec 2026, choose a month"), WCAG 2.5.3.
          aria-label={`${periodShortLabel(period, today)}, ${CHOOSE[period.kind].toLowerCase()}`}
          className="min-w-0 gap-1 px-2 font-semibold text-fg"
        >
          <span className="truncate">{periodShortLabel(period, today)}</span>
          <Icon name="chevron-down" size={16} />
        </Button>
      </DialogTrigger>
      <DialogContent
        ref={sheetRef}
        title={CHOOSE[mode]}
        size="sm"
        onOpenAutoFocus={(e) => {
          const stop = sheetRef.current?.querySelector<HTMLElement>('[data-stop]')
          if (!stop) return
          e.preventDefault()
          stop.focus()
        }}
      >
        <div className="flex flex-col gap-4">
          {withModes ? <Segmented<PeriodMode> label="Period" value={mode} onValueChange={pick} options={modeOptions(rules)} data-testid="period-modes" /> : null}
          {mode === 'year' ? <YearGrid state={state} onDone={close} /> : mode === 'range' ? <RangeForm state={state} onDone={close} /> : <MonthGrid state={state} onDone={close} />}
        </div>
      </DialogContent>
    </Dialog>
  )
}

function MonthGrid({ state, onDone }: { state: PeriodState; onDone: () => void }) {
  const { period, rules, today, setPeriod } = state
  const [year, setYear] = React.useState(() => periodYear(period, today))
  const latest = latestMonth(rules, today)
  const latestYear = Number(latest.slice(0, 4))
  const selected = periodMonth(period)
  const keys = yearMonths(year)
  const stop = selected && keys.includes(selected) ? selected : (keys.filter((k) => k <= latest).pop() ?? keys[0])
  return (
    <PickGrid
      label={`Months of ${year}`}
      heading={String(year)}
      previous={{ label: `Previous year, ${year - 1}`, onClick: () => setYear(year - 1) }}
      next={{ label: `Next year, ${year + 1}`, disabled: year + 1 > latestYear, onClick: () => setYear(year + 1) }}
      items={keys.map((key) => ({
        key,
        text: monthShort(key),
        name: monthName(key),
        enabled: key <= latest,
        selected: key === selected,
        hooks: { 'data-month': key },
      }))}
      stop={stop}
      onPick={(key) => {
        setPeriod({ kind: 'month', month: key })
        onDone()
      }}
    />
  )
}

function YearGrid({ state, onDone }: { state: PeriodState; onDone: () => void }) {
  const { period, rules, today, setPeriod } = state
  const latestYear = Number(latestMonth(rules, today).slice(0, 4))
  const shown = periodYear(period, today)
  // Twelve years a page, the last page ending at the latest year; it opens on the page with the shown year.
  const [end, setEnd] = React.useState(() => latestYear - 12 * Math.max(0, Math.floor((latestYear - shown) / 12)))
  const years = Array.from({ length: 12 }, (_, i) => end - 11 + i)
  const selected = period.kind === 'year' ? period.year : null
  return (
    <PickGrid
      label={`Years ${end - 11} to ${end}`}
      heading={`${end - 11} to ${end}`}
      previous={{ label: 'Earlier years', onClick: () => setEnd(end - 12) }}
      next={{ label: 'Later years', disabled: end >= latestYear, onClick: () => setEnd(end + 12) }}
      items={years.map((y) => ({ key: String(y), text: String(y), enabled: true, selected: y === selected, hooks: { 'data-year': String(y) } }))}
      stop={String(years.includes(shown) ? shown : end)}
      onPick={(key) => {
        setPeriod({ kind: 'year', year: Number(key) })
        onDone()
      }}
    />
  )
}

type PickItem = {
  key: string
  text: string
  /** The accessible name when it says more than the text ("October 2026" for "Oct"). */
  name?: string
  enabled: boolean
  selected: boolean
  hooks: { [key: `data-${string}`]: string }
}

type PickStep = { label: string; disabled?: boolean; onClick: () => void }

/**
 * A 3 x 4 grid of buttons under a stepper, focus on the chosen one. The arrows move in the grid (Up and
 * Down by a row) and skip what cannot be picked; Enter picks.
 */
function PickGrid({
  label,
  heading,
  previous,
  next,
  items,
  stop,
  onPick,
}: {
  label: string
  heading: string
  previous: PickStep
  next: PickStep
  items: PickItem[]
  stop: string | undefined
  onPick: (key: string) => void
}) {
  const gridRef = React.useRef<HTMLDivElement | null>(null)
  const onKey = (e: React.KeyboardEvent, i: number) => {
    const delta = ({ ArrowRight: 1, ArrowLeft: -1, ArrowDown: 3, ArrowUp: -3 } as Record<string, number | undefined>)[e.key]
    if (delta === undefined) return
    e.preventDefault()
    if (items[i + delta]?.enabled) gridRef.current?.querySelectorAll<HTMLElement>('[data-pick]')[i + delta]?.focus()
  }
  const step = (s: PickStep, icon: string) => (
    <IconButton
      icon={icon}
      label={s.label}
      aria-disabled={s.disabled || undefined}
      onClick={() => {
        if (!s.disabled) s.onClick()
      }}
    />
  )
  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between">
        {step(previous, 'chevron-left')}
        <span className="text-body font-semibold tabular-nums text-fg">{heading}</span>
        {step(next, 'chevron-right')}
      </div>
      <div ref={gridRef} role="group" aria-label={label} className="grid grid-cols-3 gap-2">
        {items.map((item, i) => (
          <button
            key={item.key}
            type="button"
            data-pick=""
            data-stop={item.key === stop ? '' : undefined}
            aria-label={item.name}
            aria-pressed={item.selected}
            aria-disabled={!item.enabled || undefined}
            tabIndex={item.key === stop ? 0 : -1}
            onKeyDown={(e) => onKey(e, i)}
            onClick={() => {
              if (item.enabled) onPick(item.key)
            }}
            className={cn(
              'inline-flex h-11 items-center justify-center rounded-lg border text-body tabular-nums transition-colors',
              focusRing,
              item.selected
                ? 'cursor-pointer border-transparent bg-accent-soft font-semibold text-accent-ink'
                : item.enabled
                  ? 'cursor-pointer border-line font-medium text-fg hover:bg-hover active:bg-press'
                  : 'cursor-default border-line font-medium text-fg opacity-50',
            )}
            {...item.hooks}
          >
            {item.text}
          </button>
        ))}
      </div>
    </div>
  )
}
