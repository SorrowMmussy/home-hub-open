// Shared pieces of Today, the Home widget and the evening: the round tick of the one thing, the small
// tick of an extra, the gentle two-minute start and drafts per person. Colours, sizes and motion are
// the kit's tokens.
import { Button, Checkbox, Icon, cn, focusRing, useHubSession, userStorage } from '@homehub/sdk'
import { useCallback, useEffect, useState, useSyncExternalStore } from 'react'
import { TWO_MINUTES_MS, clockText } from './lib'

type TickProps = {
  checked: boolean
  onChange: (checked: boolean) => Promise<unknown> | void
  /** The accessible name: "Done: <title>". */
  label: string
  /** Lets the title beside the tick label it too. */
  id?: string
}

/** A tick that flips at once (optimistic) and follows the server again when the save has finished. */
function useTick({ checked: saved, onChange }: Pick<TickProps, 'checked' | 'onChange'>) {
  const [pending, setPending] = useState<boolean | null>(null)
  const change = (next: boolean) => {
    setPending(next)
    void Promise.resolve(onChange(next)).finally(() => setPending(null))
  }
  return [pending ?? saved, change] as const
}

/**
 * The round tick of the one thing: Morning's own part, because the kit's checkbox is a small square
 * without motion. A real checkbox; ticked is the accent fill with a check mark that grows in over
 * `--dur-3` (with reduced motion it only fades). `lg` on Today, `md` in the Home widget; on touch
 * the hit area is 44px either way.
 */
export function HighlightCheck({ size = 'lg', label, id, ...tick }: TickProps & { size?: 'md' | 'lg' }) {
  const [checked, change] = useTick(tick)
  return (
    <label data-hit-area="" className={cn('relative inline-grid shrink-0 cursor-pointer place-items-center touch:size-11', size === 'lg' ? 'size-9' : 'size-7')}>
      <input
        id={id}
        type="checkbox"
        checked={checked}
        aria-label={label}
        onChange={(e) => change(e.target.checked)}
        className={cn(
          'peer cursor-pointer appearance-none rounded-full border-2 border-line-strong bg-surface transition-colors duration-(--dur-2)',
          'hover:border-fg-3 checked:border-accent checked:bg-accent checked:hover:border-accent-hover checked:hover:bg-accent-hover',
          size === 'lg' ? 'size-9' : 'size-7',
          focusRing,
        )}
      />
      <span className="pointer-events-none absolute scale-50 text-accent-fg opacity-0 transition-[opacity,transform] duration-(--dur-3) peer-checked:scale-100 peer-checked:opacity-100 motion-reduce:scale-100">
        <Icon name="tick" size={size === 'lg' ? 24 : 20} />
      </span>
    </label>
  )
}

/** The small tick of an extra: the kit's checkbox. The box keeps its 20px; on touch its label is a 44px target. */
export function DoneCheck({ label, id, ...tick }: TickProps) {
  const [checked, change] = useTick(tick)
  return (
    <label data-hit-area="" className="inline-grid size-6 shrink-0 cursor-pointer place-items-center touch:size-11">
      <Checkbox id={id} checked={checked} aria-label={label} onChange={(e) => change(e.target.checked)} />
    </label>
  )
}

/* ---------------------------------------------------------------------------- two minutes */

type TwoMinutes = { mitId: number | null; endAt: number | null; finished: boolean }
const IDLE: TwoMinutes = { mitId: null, endAt: null, finished: false }

// One clock for the page and the Home widget, kept in memory only: nothing is saved or tracked.
let clock: TwoMinutes = IDLE
const watchers = new Set<() => void>()

function setClock(next: TwoMinutes) {
  clock = next
  for (const watcher of watchers) watcher()
}

function watch(watcher: () => void) {
  watchers.add(watcher)
  return () => {
    watchers.delete(watcher)
  }
}

/** Tests only: forget a clock left running by the test before. */
export function resetTwoMinutes(): void {
  setClock(IDLE)
}

/**
 * A gentle way in: two minutes on the clock for one thing, then a quiet line. It ticks only while it
 * runs and never fetches anything.
 */
export function useTwoMinutes(mitId: number) {
  const state = useSyncExternalStore(watch, () => clock)
  const mine = state.mitId === mitId
  const endAt = mine ? state.endAt : null
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (endAt === null) return
    const tick = () => {
      if (Date.now() >= endAt) setClock({ mitId, endAt: null, finished: true })
      else setNow(Date.now())
    }
    const first = window.setTimeout(tick, 0)
    const id = window.setInterval(tick, 500)
    return () => {
      window.clearTimeout(first)
      window.clearInterval(id)
    }
  }, [endAt, mitId])
  return {
    running: endAt !== null,
    finished: mine && state.finished,
    leftMs: endAt === null ? 0 : Math.max(0, endAt - now),
    start: () => {
      setNow(Date.now())
      setClock({ mitId, endAt: Date.now() + TWO_MINUTES_MS, finished: false })
    },
    stop: () => setClock(IDLE),
  }
}

/** "Start 2 minutes", then the time left with Stop, then one quiet line. `compact` in the Home widget. */
export function TwoMinuteStart({ mitId, compact = false }: { mitId: number; compact?: boolean }) {
  const timer = useTwoMinutes(mitId)
  if (timer.running) {
    return (
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2" data-testid="two-minutes">
        <span role="timer" aria-label="Time left" className={cn('tabular-nums text-fg', compact ? 'text-heading' : 'text-figure')}>
          {clockText(timer.leftMs)}
        </span>
        <span className="text-meta text-fg-2">Just begin. Stop whenever you like.</span>
        <Button variant="secondary" size="sm" onClick={timer.stop}>
          Stop
        </Button>
      </div>
    )
  }
  return (
    <div className="flex flex-col items-start gap-2">
      {timer.finished && (
        <p role="status" className="text-meta text-fg-2">
          Two minutes in. Keep going if you like.
        </p>
      )}
      <Button variant="secondary" size={compact ? 'sm' : 'md'} icon="play" onClick={timer.start}>
        Start 2 minutes
      </Button>
    </div>
  )
}

/* --------------------------------------------------------------------------------- drafts */

const drafts = userStorage('morning')
const LEGACY_PREFIX = 'hub-morning:'
let legacySwept = false

/**
 * Drafts saved before they were per person sit under `hub-morning:<name>` with no owner: anyone on
 * the device could read them, and they are stale by now. Delete them unread, once per page load.
 * This is the module's only raw storage use; every draft itself goes through `userStorage`.
 */
function sweepLegacyDrafts(): void {
  if (legacySwept) return
  legacySwept = true
  try {
    const store = window.localStorage
    const old: string[] = []
    for (let i = 0; i < store.length; i += 1) {
      const key = store.key(i)
      if (key?.startsWith(LEGACY_PREFIX)) old.push(key)
    }
    for (const key of old) store.removeItem(key)
  } catch {
    /* storage blocked: there is nothing to sweep */
  }
}

/** Tests only: let the next mount sweep again. */
export function resetLegacySweep(): void {
  legacySwept = false
}

/**
 * A text draft kept for the signed-in person until it is saved, so a closed tab loses nothing.
 * Kept through `userStorage('morning')`, so another person on the same device never sees it.
 */
export function useDraft(name: string, initial: string): [string, (v: string) => void, () => void] {
  useHubSession() // re-render when the person changes
  const owner = drafts.key(name) // null without a session: nothing is kept
  const [state, setState] = useState(() => ({ owner, value: drafts.get(name) ?? initial }))
  let current = state
  if (state.owner !== owner) {
    // Another person (or none): their own draft, never the previous person's text.
    current = { owner, value: drafts.get(name) ?? initial }
    setState(current)
  }
  const { value } = current
  useEffect(sweepLegacyDrafts, [])
  useEffect(() => {
    if (owner === null) return
    if (value && value !== initial) drafts.set(name, value)
    else drafts.remove(name)
  }, [owner, name, value, initial])
  const setValue = useCallback((next: string) => setState((s) => ({ ...s, value: next })), [])
  const clear = () => drafts.remove(name)
  return [value, setValue, clear]
}
