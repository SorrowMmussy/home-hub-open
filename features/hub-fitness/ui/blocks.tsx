// Logic helpers shared by the Fitness screens: busy and stale states, the undo window, clocks,
// vibration and quiet focus moves. Everything drawn comes from the kit (@homehub/sdk); design v2
// removed the module's own copies of kit parts.
import { cn } from '@homehub/sdk'
import { createContext, useContext, useEffect, useId, useState } from 'react'

/** Vibrate when allowed: the profile switch is on and reduced motion is off. */
export function vibrate(ms: number, allowed: boolean) {
  if (!allowed) return
  if (typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  if (typeof navigator !== 'undefined' && typeof navigator.vibrate === 'function') navigator.vibrate(ms)
}

/** `value` after it has been true for `ms` (false again at once). */
export function useDelayed(value: boolean, ms: number): boolean {
  const [late, setLate] = useState(false)
  useEffect(() => {
    if (!value) return
    const timer = setTimeout(() => setLate(true), ms)
    return () => {
      clearTimeout(timer)
      setLate(false)
    }
  }, [value, ms])
  return value && late
}

/** A clock that ticks every `ms` while `active` (for "not synced" timers and the like). */
export function useNow(active: boolean, ms = 1000): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    const id = window.setInterval(() => setNow(Date.now()), ms)
    return () => window.clearInterval(id)
  }, [active, ms])
  return now
}

/** The current time, for event handlers (kept out of render on purpose). */
export function stamp(): number {
  return Date.now()
}

/** An "Undo" offered for `ms` after an action (10 s for plan changes). */
export function useUndoWindow<T>(ms = 10_000) {
  const [value, setValue] = useState<T | null>(null)
  useEffect(() => {
    if (value === null) return
    const timer = setTimeout(() => setValue(null), ms)
    return () => clearTimeout(timer)
  }, [value, ms])
  return [value, setValue] as const
}

/* ------------------------------------------------------------------- busy state */

type BusyReport = (id: string, busy: boolean) => void

export const BusyContext = createContext<BusyReport>(() => {})

/** How long a load may run before the progress line shows and values fade. */
export const BUSY_DELAY = 200

/** Reports a block's "loading the next week" state to the frame and returns true after 200 ms. */
export function useBusy(busy: boolean): boolean {
  const id = useId()
  const report = useContext(BusyContext)
  useEffect(() => {
    report(id, busy)
  }, [id, busy, report])
  useEffect(() => () => report(id, false), [id, report])
  return useDelayed(busy, BUSY_DELAY)
}

/** The busy state of a keep-previous-data query: old data on screen, new data on its way. */
export function useStale(query: { isPlaceholderData: boolean; isFetching: boolean }): boolean {
  return useBusy(query.isPlaceholderData && query.isFetching)
}

/** Fades values while a week loads: opacity only, the kit's short duration (design v2: 60%). */
export function fade(stale: boolean): string {
  return cn('transition-opacity duration-(--dur-2) motion-reduce:transition-none', stale && 'opacity-60')
}

/* ------------------------------------------------------------------------ focus */

/** Moves focus without scrolling: a save never changes the scroll position. */
export function focusQuietly(el: HTMLElement | null | undefined) {
  el?.focus({ preventScroll: true })
}

/**
 * `onOpenAutoFocus` for dialogs whose first control is an icon button: focus the dialog's heading
 * (or the dialog itself) instead, so no tooltip opens and the first Esc closes the dialog.
 */
export function focusDialogStart(event: Event, selector = '[data-dialog-start]') {
  const root = event.currentTarget as HTMLElement | null
  if (!root) return
  event.preventDefault()
  const start = root.querySelector<HTMLElement>(selector)
  if (start) start.focus({ preventScroll: true })
  else root.focus({ preventScroll: true })
}
