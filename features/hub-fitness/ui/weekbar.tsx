// The WeekBar: one control for Meals and
// Shopping, placed first in each sheet's Toolbar. The week lives in the URL (`week=2026-W49`), a
// change replaces the history entry, and quick repeats build on the last week asked for. ←/→
// change the week while the bar has focus; the label opens a picker with the 8 weeks around this
// one. Weeks outside the plannable range cannot be chosen.
import { Badge, Button, Dialog, DialogActions, DialogClose, DialogContent, IconButton, RadioGroup, cn, useIsPhone } from '@homehub/sdk'
import { createContext, useContext, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { BUSY_DELAY, useDelayed } from './blocks'
import { shiftWeek, weekLabel, weekOf, weeksBetween, type WeekBounds } from './weeks'

export type WeekState = {
  week: string
  today: string
  bounds: WeekBounds
  /** Show another week (replaces the history entry). */
  setWeek: (week: string) => void
  /** Something on the screen is loading the next week (the progress line shows after 200 ms). */
  busy: boolean
}

export const WeekContext = createContext<WeekState | null>(null)

export function useWeek(): WeekState {
  const state = useContext(WeekContext)
  if (!state) throw new Error('useWeek() outside Meals or Shopping')
  return state
}

export function useOptionalWeek(): WeekState | null {
  return useContext(WeekContext)
}

export function inBounds(week: string, bounds: WeekBounds): boolean {
  return weeksBetween(bounds.first, week) >= 0 && weeksBetween(week, bounds.last) >= 0
}

/** The 8 weeks around this one (3 back, this, 4 ahead), as the picker lists them. */
export function pickerWeeks(today: string): string[] {
  const now = weekOf(today)
  return Array.from({ length: 8 }, (_, i) => shiftWeek(now, i - 3))
}

/**
 * The week composite: Previous week, the week's label (it opens "Choose a week"), Next week, and
 * "This week" when another week shows (not on a phone, so the bar fits 358 px). The 2 px progress
 * line runs along the bottom edge of the Toolbar it sits in, after 200 ms of loading.
 */
export function WeekBar() {
  const { week, today, bounds, setWeek, busy } = useWeek()
  const phone = useIsPhone()
  // Quick repeats build on the last week asked for, not on what the URL shows yet (Budget S3).
  const [asked, setAsked] = useState(week)
  const [shown, setShown] = useState(week)
  if (shown !== week) {
    setShown(week)
    setAsked(week)
  }
  const late = useDelayed(busy, BUSY_DELAY)
  const thisWeek = weekOf(today)
  const canPrev = inBounds(shiftWeek(week, -1), bounds)
  const canNext = inBounds(shiftWeek(week, 1), bounds)
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)

  // The progress line is drawn against the Toolbar's bottom edge: the bar's own box is one row of it.
  useLayoutEffect(() => {
    const toolbar = root.current?.closest<HTMLElement>('[data-toolbar]')
    if (toolbar && getComputedStyle(toolbar).position === 'static') toolbar.style.position = 'relative'
  }, [])

  const step = (delta: number) => {
    const target = shiftWeek(asked, delta)
    if (!inBounds(target, bounds)) return
    setAsked(target)
    setWeek(target)
  }

  const onKey = (e: KeyboardEvent) => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
    // Keys from the picker (a portal, so its events bubble here) move its radios, not the week.
    if ((e.target as HTMLElement).closest('[role="dialog"]')) return
    e.preventDefault()
    step(e.key === 'ArrowLeft' ? -1 : 1)
  }

  return (
    <div ref={root} className="-ml-2 flex min-w-0 items-center gap-1" data-testid="week-bar" role="group" aria-label="Week" onKeyDown={onKey}>
      <IconButton icon="chevron-left" label="Previous week" aria-disabled={!canPrev || undefined} onClick={() => step(-1)} />
      <Button
        variant="ghost"
        className="min-w-0 px-2 font-semibold text-fg tabular-nums"
        onClick={() => setOpen(true)}
        aria-haspopup="dialog"
        aria-label={`${weekLabel(week)}. Choose a week`}
        data-testid="week-label"
      >
        <span className="truncate">{weekLabel(week)}</span>
      </Button>
      <IconButton icon="chevron-right" label="Next week" aria-disabled={!canNext || undefined} onClick={() => step(1)} />
      {!phone && week !== thisWeek && inBounds(thisWeek, bounds) && (
        <Button variant="ghost" className="ml-1" onClick={() => setWeek(thisWeek)}>
          This week
        </Button>
      )}
      <span
        aria-hidden="true"
        data-testid="progress-line"
        data-visible={late || undefined}
        className={cn('pointer-events-none absolute inset-x-0 bottom-0 h-0.5 bg-accent transition-opacity duration-(--dur-2) motion-reduce:transition-none', late ? 'opacity-100' : 'opacity-0')}
      />
      <Dialog open={open} onOpenChange={setOpen}>
        {open && <WeekPicker week={week} today={today} bounds={bounds} onPick={(w) => {
              setOpen(false)
              setWeek(w)
            }} />}
      </Dialog>
    </div>
  )
}

/**
 * "Choose a week": the 8 weeks as radios, then "Show this week". Behaviour change (design v2): a
 * radio moves with the arrow keys, so the choice applies on the button, not on the radio.
 */
function WeekPicker({ week, today, bounds, onPick }: { week: string; today: string; bounds: WeekBounds; onPick: (week: string) => void }) {
  const [chosen, setChosen] = useState(week)
  const thisWeek = weekOf(today)
  return (
    <DialogContent title="Choose a week" size="sm">
      <RadioGroup
        label="Weeks"
        value={chosen}
        onValueChange={setChosen}
        options={pickerWeeks(today).map((w) => ({
          value: w,
          disabled: !inBounds(w, bounds),
          label: (
            <span className="inline-flex flex-wrap items-center gap-2 tabular-nums">
              {weekLabel(w)}
              {w === thisWeek && <Badge>This week</Badge>}
            </span>
          ),
        }))}
      />
      <p className="mt-3 text-meta text-fg-2">Plans run from your first plan week to 4 weeks ahead.</p>
      <DialogActions>
        <DialogClose asChild>
          <Button variant="ghost">Cancel</Button>
        </DialogClose>
        <Button onClick={() => onPick(chosen)}>Show this week</Button>
      </DialogActions>
    </DialogContent>
  )
}
