// Present mode: one Hub-wide switch that hides amounts while the owner shows the Hub to someone.
// The choice is per device, in localStorage under the key Budget has always written
// ('1' = on, no key = off), so Budget's own code and this hook follow the same switch.
//
// Sync: every read goes to storage, so a page mounted after a change (a reload, or a client-side
// navigation) gets it on its first render. Open views hear it at once: in other tabs through the
// browser's `storage` event; in this tab through the store's listeners plus a `storage` event that
// the setter dispatches itself (Budget's Home widgets listen for that); after a page comes back
// from the background through `pageshow` / `visibilitychange`. Budget's Shift+P on Home writes the
// key in this tab without an event, so a Shift+P is followed by one re-read.
import { useCallback, useSyncExternalStore } from 'react'

/** The localStorage key of the switch (Budget's, kept so both read one setting). */
export const PRESENT_MODE_KEY = 'budget.present'

/** Used only when storage is blocked or full: the choice then lasts for this visit. */
let fallback = false
let blocked = false
const listeners = new Set<() => void>()

function read(): boolean {
  if (blocked) return fallback
  try {
    return window.localStorage.getItem(PRESENT_MODE_KEY) === '1'
  } catch {
    return fallback
  }
}

function notify() {
  for (const listener of [...listeners]) listener()
}

const onStorage = (e: StorageEvent) => {
  if (e.key === null || e.key === PRESENT_MODE_KEY) notify()
}
const onVisible = () => {
  if (document.visibilityState === 'visible') notify()
}
const onKey = (e: KeyboardEvent) => {
  if (e.key === 'P' && e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey) setTimeout(notify, 0)
}

function subscribe(listener: () => void): () => void {
  if (listeners.size === 0) {
    window.addEventListener('storage', onStorage)
    window.addEventListener('pageshow', notify)
    window.addEventListener('keydown', onKey)
    document.addEventListener('visibilitychange', onVisible)
  }
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
    if (listeners.size > 0) return
    window.removeEventListener('storage', onStorage)
    window.removeEventListener('pageshow', notify)
    window.removeEventListener('keydown', onKey)
    document.removeEventListener('visibilitychange', onVisible)
  }
}

/** Turns Present mode on or off for the whole Hub (also outside React). */
export function setPresentMode(on: boolean): void {
  const was = read()
  fallback = on
  try {
    if (on) window.localStorage.setItem(PRESENT_MODE_KEY, '1')
    else window.localStorage.removeItem(PRESENT_MODE_KEY)
    blocked = false
  } catch {
    blocked = true // private mode or storage full: the choice lasts for this visit only
  }
  if (was === on) return
  notify()
  try {
    window.dispatchEvent(
      new StorageEvent('storage', { key: PRESENT_MODE_KEY, oldValue: was ? '1' : null, newValue: on ? '1' : null }),
    )
  } catch {
    // no StorageEvent constructor: this tab's other readers still re-read on their next event
  }
}

export type PresentMode = {
  /** True while amounts must be hidden. Correct on the first render. */
  on: boolean
  /** Turns the mode on or off for every module, in every open tab. */
  setOn: (on: boolean) => void
  /** Flips the mode (what the eye button and Shift+P do). */
  toggle: () => void
}

/**
 * The Hub-wide Present mode switch. Any number of components may use it; they all show the same
 * value. It has no keyboard shortcut and no button of its own: each module's frame adds those.
 */
export function usePresentMode(): PresentMode {
  const on = useSyncExternalStore(subscribe, read, () => false)
  const toggle = useCallback(() => setPresentMode(!read()), [])
  return { on, setOn: setPresentMode, toggle }
}
