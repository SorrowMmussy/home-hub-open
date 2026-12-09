// Used by both the page (index.tsx) and the lazy-loaded Home widget (summary.tsx).
import { Badge, Icon, cn, formatAgo, stateLook, useApi, type StateName, type Tone } from '@homehub/sdk'
import { useEffect, useState } from 'react'

export type State = 'operational' | 'degraded' | 'outage' | 'unknown'

export type Metric = { label: string; value: string }

export type StatusComponent = {
  id: string
  group: string
  name: string
  state: State
  summary: string
  metrics: Metric[]
  checked_at: string
}

export type StatusResponse = {
  overall: State
  message: string | null
  reported_at: string | null
  source: string | null
  components: StatusComponent[]
}

const STATUS_PATH = '/api/status'
const MINUTE = 60_000

/**
 * The word for each state, and the kit state that draws it: the kit picks the icon
 * and the colour, so a state looks the same here as in every module. The word is always shown.
 */
export const STATES: Record<State, { label: string; state: StateName }> = {
  operational: { label: 'Working', state: 'ok' },
  degraded: { label: 'Warning', state: 'warning' },
  outage: { label: 'Down', state: 'error' },
  unknown: { label: 'No report', state: 'unknown' },
}

const RANK: Record<State, number> = { outage: 3, degraded: 2, unknown: 1, operational: 0 }

/**
 * Shared by the page and the Home panel (same query key, so one cache entry).
 * Refetches once a minute (the collector reports every few minutes) and on Refresh.
 */
export function useStatus() {
  return useApi<StatusResponse>(STATUS_PATH, {
    staleTime: MINUTE,
    refetchInterval: MINUTE,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    retry: false,
  })
}

/** The current time, updated each minute so relative times stay right between fetches. */
export function useNow(): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), MINUTE)
    return () => clearInterval(id)
  }, [])
  return now
}

/**
 * "3 min ago", "2 hours ago", "yesterday" (the kit's `formatAgo`), counted from `now` so every
 * row ticks together. A time in the future counts as now; a time it cannot read says so.
 */
export function ago(iso: string, now: number): string {
  const t = new Date(iso).getTime()
  if (Number.isNaN(t)) return 'at an unknown time'
  return formatAgo(Math.min(t, now), { now })
}

/** "14 of 18 working", or "All 18 systems are working" ("Home Hub is working" when there is one). */
export function counts(components: StatusComponent[]): string {
  const working = components.filter((c) => c.state === 'operational').length
  const total = components.length
  if (total > 0 && working === total) {
    return total === 1 ? `${components[0]!.name} is working` : `All ${total} systems are working`
  }
  return `${working} of ${total} working`
}

export function notOperational(components: StatusComponent[]): StatusComponent[] {
  return components.filter((c) => c.state !== 'operational')
}

/** Worst first (Down, Warning, No report), report order kept within a state. */
export function byWorst(list: StatusComponent[]): StatusComponent[] {
  return [...list].sort((a, b) => RANK[b.state] - RANK[a.state])
}

const MARK: Record<Tone, string> = {
  neutral: 'text-fg-3',
  accent: 'text-accent',
  in: 'text-in',
  warn: 'text-warn',
  out: 'text-out',
}

/** The kit's icon for a state, in its colour. Only beside words that say the state (the state line, the widget). */
export function StateIcon({ state }: { state: State }) {
  const look = stateLook(STATES[state].state)
  return (
    <span aria-hidden="true" data-testid="state-icon" className={cn('inline-flex shrink-0', MARK[look.tone])}>
      <Icon name={look.icon} />
    </span>
  )
}

/** A system's state as a kit badge: its icon and its word. */
export function StateBadge({ state }: { state: State }) {
  return (
    <Badge state={STATES[state].state} data-testid="state-pill">
      {STATES[state].label}
    </Badge>
  )
}
