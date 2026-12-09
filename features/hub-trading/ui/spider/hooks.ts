// Data for the spider page. Everything loads once on mount; only the crawl feed polls: every 1.5 s while
// a crawl runs, every 15 s otherwise (to notice the next run), never while the tab is hidden.
import { api, isApiError, useApi } from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { REDUCED_QUERY } from './engine/motion'
import type { SpiderScene } from './engine/scene'
import type { CalendarEvent, CrawlLive, CrawlRun, CrawlSweep, NewsItem, SourceHealth } from './types'

export const BASE = '/api/trading'
export const LIVE_FAST_MS = 1500
export const LIVE_IDLE_MS = 15_000
const LIVE_MAX_BACKOFF_MS = 60_000

const quiet = { refetchOnWindowFocus: false, refetchOnReconnect: false, retry: false } as const

export function useSources() {
  return useApi<SourceHealth[]>(`${BASE}/sources`, { staleTime: 30_000, ...quiet })
}

/** The newest stories of every importance: the wire shows the high and medium ones, the tag chips use them all. */
export function useNews() {
  return useApi<NewsItem[]>(`${BASE}/news`, { query: { limit: 300 }, ...quiet })
}

/** Events of the next three weeks (New York days): the panel lists the high-impact ones, the chips use them all. */
export function useCalendar(from: string, to: string) {
  return useApi<CalendarEvent[]>(`${BASE}/calendar`, { query: { from, to }, ...quiet })
}

export function useLatestCrawl() {
  return useApi<CrawlRun | null>(`${BASE}/crawl/latest`, quiet)
}

/** The last full sweep: per source, its most recent real fetch. */
export function useSweep() {
  return useApi<CrawlSweep>(`${BASE}/crawl/sweep`, quiet)
}

/** Refresh the panels after a crawl finished (new stories, new health). */
function useRefreshPanels() {
  const client = useQueryClient()
  return () =>
    client.invalidateQueries({
      predicate: (q) =>
        typeof q.queryKey[0] === 'string' &&
        [`${BASE}/sources`, `${BASE}/news`, `${BASE}/calendar`].includes(q.queryKey[0]),
    })
}

export type LiveStatus = { running: boolean; error: string | null }

/**
 * Follow /crawl/live from `startAfter` (the newest event the scene has taken in, see liveCursor) and
 * feed new events to the scene. Starts once `enabled` (the latest run has loaded). `running` is what
 * the hub says: a crawl is going on, whether or not it has fetched anything to show yet.
 */
export function useLiveFeed(scene: SpiderScene, enabled: boolean, startAfter: number, startRunning: boolean): LiveStatus {
  const refresh = useRefreshPanels()
  const refreshRef = useRef(refresh)
  // Until the first answer, what the loaded run said.
  const [polled, setStatus] = useState<LiveStatus | null>(null)
  const status = polled ?? { running: startRunning, error: null }
  useEffect(() => {
    refreshRef.current = refresh
  })

  useEffect(() => {
    if (!enabled) return
    let after = startAfter
    let running = startRunning
    let failures = 0
    let stopped = false
    let timer: ReturnType<typeof setTimeout> | undefined
    let controller: AbortController | undefined

    const schedule = (ms: number) => {
      if (!stopped) timer = setTimeout(poll, ms)
    }
    const poll = async () => {
      if (typeof document !== 'undefined' && document.hidden) return // resumes on visibilitychange
      controller = new AbortController()
      try {
        const live = await api.get<CrawlLive>(`${BASE}/crawl/live`, { query: { after }, signal: controller.signal })
        failures = 0
        if (live.events.length > 0) {
          after = Math.max(after, live.last_event_id)
          scene.ingestLive(live)
          if (live.events.some((e) => e.kind === 'run-end')) refreshRef.current()
        }
        running = live.running
        setStatus((s) => (s && s.running === running && s.error === null ? s : { running, error: null }))
      } catch (error) {
        if (error instanceof DOMException && error.name === 'AbortError') return
        failures++
        const message = isApiError(error) ? error.message : 'Could not reach the hub.'
        setStatus((s) => (s && s.error === message ? s : { running, error: message }))
      }
      const base = running ? LIVE_FAST_MS : LIVE_IDLE_MS
      schedule(failures ? Math.min(LIVE_MAX_BACKOFF_MS, base * 2 ** failures) : base)
    }
    const onVisible = () => {
      if (document.hidden || stopped) return
      clearTimeout(timer)
      schedule(150)
    }
    document.addEventListener('visibilitychange', onVisible)
    schedule(running ? LIVE_FAST_MS : LIVE_IDLE_MS)
    return () => {
      stopped = true
      clearTimeout(timer)
      controller?.abort()
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [scene, enabled, startAfter, startRunning])

  return status
}

/** The current time, refreshed every `ms` (countdowns, "4m ago"). */
export function useNow(ms = 30_000): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), ms)
    return () => clearInterval(id)
  }, [ms])
  return now
}

/** prefers-reduced-motion, kept up to date. */
export function useReducedMotion(): boolean {
  const get = () => typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia(REDUCED_QUERY).matches
  const [reduced, setReduced] = useState(get)
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return
    const mq = window.matchMedia(REDUCED_QUERY)
    const onChange = () => setReduced(mq.matches)
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [])
  return reduced
}
