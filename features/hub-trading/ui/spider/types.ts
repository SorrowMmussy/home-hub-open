// API shapes of /api/trading (see src/homehub_trading/schemas.py). Every text field is third-party
// text: it is rendered as plain text only, never as HTML, and links are only followed when http(s).

export type Importance = 'low' | 'medium' | 'high'

export type NewsItem = {
  id: number
  title: string
  summary: string
  url: string
  source: string
  sources: string[]
  published_at: string
  category: string
  tags: string[]
  tickers: string[]
  importance: Importance
}

export type CalendarEvent = {
  id: number
  name: string
  country: string
  category: string
  scheduled_at: string
  scheduled_at_et: string
  importance: Importance
  previous: string | null
  forecast: string | null
  actual: string | null
  source: string
  url: string
}

export type SourceHealth = {
  name: string
  kind: string
  enabled: boolean
  min_interval_seconds: number
  last_started_at: string | null
  last_finished_at: string | null
  ok: boolean | null
  items_new: number | null
  items_updated: number | null
  error: string | null
  last_ok_at: string | null
}

export type CrawlEventKind = 'run-start' | 'source-start' | 'request' | 'source-end' | 'run-end'

export type CrawlEvent = {
  id: number
  run_id: string
  ts: string
  kind: CrawlEventKind
  source: string
  host: string | null
  path: string | null
  status: number | null
  outcome: string | null
  reason: string | null
  items_new: number
  items_updated: number
  items_seen: number
  duration_ms: number | null
}

export type CrawlRun = {
  run_id: string
  started_at: string
  finished_at: string | null
  running: boolean
  force: boolean
  sources: string[]
  events: CrawlEvent[]
}

export type CrawlLive = {
  run_id: string | null
  running: boolean
  last_event_id: number
  events: CrawlEvent[]
}

/** One source's most recent real fetch (anything but "skipped, not due yet"). */
export type SweepSource = {
  source: string
  run_id: string
  /** When that fetch ended (UTC). */
  fetched_at: string
  outcome: string
  reason: string | null
  items_new: number
  items_updated: number
  items_seen: number
  last_ok_at: string | null
  last_ok_items: number | null
  /** source-start, its requests, source-end. */
  events: CrawlEvent[]
}

/** GET /api/trading/crawl/sweep: the last full sweep, oldest fetch first. */
export type CrawlSweep = { sources: SweepSource[] }
