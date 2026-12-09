// The rest timer: it runs from a stored end time, not by counting, so a reload,
// a sleeping phone or a background tab never makes it drift. At 0 it shows "Rest done" for 5 s,
// vibrates once (200 ms) when allowed, then hides. It is the signed-in person's own
// (`userStorage`): someone else on this browser never sees it.
import { subscribeHubSession, userStorage } from '@homehub/sdk'
import { useEffect, useState, useSyncExternalStore } from 'react'

export type Rest = {
  workoutId: number
  /** When the rest ends (ms since epoch). */
  endsAt: number
  /** The rest length in seconds, for the progress and the announcement. */
  total: number
  /** Set once the end was signalled (so a reload never vibrates again). */
  signalled?: boolean
}

/** Its name in the person's storage (`userStorage('fitness')`). */
export const REST_KEY = 'rest'
/** How long "Rest done" stays before the bar hides. */
export const DONE_SHOW_MS = 5000

const store = userStorage('fitness')
const listeners = new Set<() => void>()
let cached: Rest | null | undefined

function read(): Rest | null {
  if (cached !== undefined) return cached
  try {
    const raw = store.get(REST_KEY)
    cached = raw ? (JSON.parse(raw) as Rest) : null
  } catch {
    cached = null
  }
  return cached
}

function write(rest: Rest | null) {
  cached = rest
  if (rest) store.set(REST_KEY, JSON.stringify(rest))
  else store.remove(REST_KEY)
  for (const l of listeners) l()
}

// Another person signed in: read their timer (or none), never keep the previous one on screen.
subscribeHubSession(() => {
  cached = undefined
  for (const l of listeners) l()
})

/** For tests: drop the in-memory copy so the next read comes from storage. */
export function resetRestCache() {
  cached = undefined
}

export function getRest(): Rest | null {
  return read()
}

export function startRest(workoutId: number, seconds: number, now = Date.now()): Rest {
  const rest = { workoutId, endsAt: now + seconds * 1000, total: seconds }
  write(rest)
  return rest
}

/** −15 s / +15 s: moves the end time. */
export function adjustRest(deltaSeconds: number) {
  const rest = read()
  if (rest) write({ ...rest, endsAt: rest.endsAt + deltaSeconds * 1000, total: Math.max(1, rest.total + deltaSeconds), signalled: false })
}

export function skipRest() {
  write(null)
}

export function markSignalled() {
  const rest = read()
  if (rest && !rest.signalled) write({ ...rest, signalled: true })
}

/** Seconds left (negative after the end). */
export function remaining(rest: Rest, now = Date.now()): number {
  return (rest.endsAt - now) / 1000
}

export type RestPhase = 'running' | 'done' | 'hidden'

export function phase(rest: Rest | null, now = Date.now()): RestPhase {
  if (!rest) return 'hidden'
  const ms = rest.endsAt - now
  if (ms > 0) return 'running'
  return -ms < DONE_SHOW_MS ? 'done' : 'hidden'
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  const onStorage = (e: StorageEvent) => {
    if (e.key === REST_KEY) {
      cached = undefined
      listener()
    }
  }
  window.addEventListener('storage', onStorage)
  return () => {
    listeners.delete(listener)
    window.removeEventListener('storage', onStorage)
  }
}

/**
 * The rest of one workout, re-rendered 4 times a second while it shows. Calls `onEnd` once when it
 * reaches 0 (the vibration), and clears itself 5 s later.
 */
export function useRest(workoutId: number, onEnd?: () => void) {
  const stored = useSyncExternalStore(subscribe, read, read)
  const rest = stored && stored.workoutId === workoutId ? stored : null
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    if (!rest) return
    const id = window.setInterval(() => setNow(Date.now()), 250)
    return () => window.clearInterval(id)
  }, [rest])

  const current = phase(rest, now)
  useEffect(() => {
    if (!rest) return
    if (current !== 'running' && !rest.signalled) {
      // Only a rest that ended just now signals (not one found finished long ago after a reload).
      if (now - rest.endsAt < DONE_SHOW_MS) onEnd?.()
      markSignalled()
    }
    if (current === 'hidden') write(null)
  }, [current, rest, now, onEnd])

  // Until the first tick after a start, `now` may be older than the start: never show more than the rest.
  return { rest, phase: current, seconds: rest ? Math.min(rest.total, remaining(rest, now)) : 0 }
}

/** Minutes since a start time, re-rendered once a minute (the session clock). */
export function useElapsedMinutes(startedAt: string | null, endedAt: string | null = null): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!startedAt || endedAt) return
    const id = window.setInterval(() => setNow(Date.now()), 15_000)
    return () => window.clearInterval(id)
  }, [startedAt, endedAt])
  if (!startedAt) return 0
  const start = parseUtc(startedAt)
  const end = endedAt ? parseUtc(endedAt) : now
  return Math.max(0, Math.floor((end - start) / 60_000))
}

/** The API sends naive UTC timestamps ("2026-11-23T18:00:00"). */
export function parseUtc(ts: string): number {
  return Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(ts) ? ts : `${ts}Z`)
}
