// Text for the page: times (local + New York), countdowns, the status line, tag labels. Pure.

import type { TagLabel, Tagger, Tone } from './engine/show'
import type { CalendarEvent, NewsItem, SourceHealth } from './types'

/** The browser's own time zone. */
export const LOCAL_TZ = Intl.DateTimeFormat().resolvedOptions().timeZone
export const ET_TZ = 'America/New_York'

const fmtCache = new Map<string, Intl.DateTimeFormat>()
function fmt(tz: string, opts: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const key = tz + JSON.stringify(opts)
  let f = fmtCache.get(key)
  if (!f) {
    f = new Intl.DateTimeFormat('en-GB', { timeZone: tz, ...opts })
    fmtCache.set(key, f)
  }
  return f
}

function parse(iso: string | null | undefined): Date | null {
  if (!iso) return null
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? null : d
}

/** "22:14", local time. */
export function hhmm(iso: string | null | undefined, tz = LOCAL_TZ): string {
  const d = parse(iso)
  return d ? fmt(tz, { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(d) : '--:--'
}

/** "22:14:03", local time. */
export function hhmmss(iso: string | null | undefined, tz = LOCAL_TZ): string {
  const d = parse(iso)
  return d ? fmt(tz, { hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }).format(d) : '--:--:--'
}

/** "Wed 26 Nov" in a time zone. */
export function dayLabel(iso: string | null | undefined, tz = LOCAL_TZ): string {
  const d = parse(iso)
  return d ? fmt(tz, { weekday: 'short', day: 'numeric', month: 'short' }).format(d).replace(',', '') : ''
}

/** "3m", "1h 05m", "2d 4h", "now". */
export function duration(ms: number): string {
  if (!Number.isFinite(ms) || ms <= 30_000) return 'now'
  const m = Math.round(ms / 60_000)
  if (m < 60) return `${m}m`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}h ${String(m % 60).padStart(2, '0')}m`
  return `${Math.floor(h / 24)}d ${h % 24}h`
}

/** "4m ago". */
export function ago(iso: string | null | undefined, now: number): string {
  const d = parse(iso)
  if (!d) return 'never'
  const ms = now - d.getTime()
  return ms < 45_000 ? 'just now' : `${duration(ms)} ago`
}

/** Elapsed "1m 12s" / "48s" / "0.6s". */
export function took(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return '-'
  if (ms < 1000) return `${(ms / 1000).toFixed(1)}s`
  const s = Math.round(ms / 1000)
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, '0')}s`
}

/** When a source may run again: last start + its interval (15 min after a failure, at most). */
export function nextDue(s: SourceHealth): number | null {
  const last = parse(s.last_started_at)
  if (!last) return null
  const wait = s.ok === false ? Math.min(s.min_interval_seconds, 15 * 60) : s.min_interval_seconds
  return last.getTime() + wait * 1000
}

/** The earliest moment any enabled source is due (the timer may pick it up a little later). */
export function nextCrawl(sources: SourceHealth[]): number | null {
  const due = sources.filter((s) => s.enabled).map(nextDue)
  if (due.some((d) => d === null)) return null
  const times = due.filter((d): d is number => d !== null)
  return times.length ? Math.min(...times) : null
}

export type StatusLine = {
  running: boolean
  /** Finish time of the last crawl, or the start time of the running one. */
  lastCrawl: string
  ok: string
  newItems: string
  next: string
}

/** "last crawl 22:14 · 9/11 ok · 37 new · next in 3m" as parts (the page styles each value). */
export function statusLine(
  run: { finishedAt: string | null; startedAt: string | null; running: boolean; ok: number; total: number; newItems: number } | null,
  sources: SourceHealth[],
  now: number,
): StatusLine {
  const next = nextCrawl(sources)
  const nextText = next === null ? 'due now' : next - now <= 30_000 ? 'due now' : `in ${duration(next - now)}`
  if (!run || !run.startedAt) return { running: false, lastCrawl: 'none yet', ok: '-', newItems: '-', next: nextText }
  return {
    running: run.running,
    lastCrawl: run.running ? hhmm(run.startedAt) : hhmm(run.finishedAt ?? run.startedAt),
    ok: `${run.ok}/${run.total}`,
    newItems: String(run.newItems),
    next: run.running ? 'after this one' : nextText,
  }
}

export function statusText(line: StatusLine): string {
  if (line.ok === '-') return `last crawl ${line.lastCrawl} · next ${line.next}`
  if (line.running) return `crawl running since ${line.lastCrawl} · ${line.ok} ok · ${line.newItems} new so far`
  return `last crawl ${line.lastCrawl} · ${line.ok} ok · ${line.newItems} new · next ${line.next}`
}

/** Only http(s) links are followed; anything else from a feed is shown as text. */
export function safeUrl(url: string): string | null {
  try {
    const u = new URL(url)
    return u.protocol === 'https:' || u.protocol === 'http:' ? u.href : null
  } catch {
    return null
  }
}

/** The next high-impact events from now on, soonest first. */
export function upcoming(events: CalendarEvent[], now: number, limit = 5): CalendarEvent[] {
  return events
    .filter((e) => e.importance === 'high' && (parse(e.scheduled_at)?.getTime() ?? 0) > now)
    .sort((a, b) => Date.parse(a.scheduled_at) - Date.parse(b.scheduled_at))
    .slice(0, limit)
}

/** Short chip text for one news item: "NVDA · ticker", "cpi · macro", "fed". */
export function itemChip(n: Pick<NewsItem, 'tickers' | 'tags' | 'category'>): string {
  const ticker = n.tickers[0]
  if (ticker) return `${ticker} · ticker`
  const tag = n.tags.find((t) => t !== n.category && t !== 'megacap')
  return tag ? `${tag} · ${n.category}` : n.category
}

const NUMBER_CATEGORIES = new Set(['macro', 'fed', 'central-banks', 'energy'])

/** Chip colour: pink for a high-importance story, teal for a ticker, amber for macro and calendar. */
export function chipTone(n: Pick<NewsItem, 'tickers' | 'category' | 'importance'>): Tone {
  if (n.importance === 'high') return 'flag'
  if (n.tickers.length > 0) return 'ticker'
  return NUMBER_CATEGORIES.has(n.category) ? 'number' : 'plain'
}

/**
 * Chips for a source. The crawl log only has counts, so the chips come from the newest stories that
 * source carried (or, for calendar sources, its upcoming events). No stories known: no labels (the
 * show then says "30 items · source").
 */
export function makeTagger(news: NewsItem[], events: CalendarEvent[]): Tagger {
  const bySource = new Map<string, TagLabel[]>()
  const add = (source: string, label: string, tone: Tone) => {
    const list = bySource.get(source) ?? []
    if (!list.some((x) => x.label === label)) list.push({ label, tone })
    bySource.set(source, list)
  }
  const rank = { high: 0, medium: 1, low: 2 } as const
  const sorted = [...news].sort((a, b) => rank[a.importance] - rank[b.importance] || Date.parse(b.published_at) - Date.parse(a.published_at))
  for (const n of sorted) {
    for (const s of new Set([n.source, ...n.sources])) add(s, itemChip(n), chipTone(n))
  }
  const soon = [...events].sort((a, b) => Date.parse(a.scheduled_at) - Date.parse(b.scheduled_at))
  for (const e of soon) add(e.source, `${shortEvent(e.name)} · calendar`, e.importance === 'high' ? 'flag' : 'number')
  return (source, count) => (bySource.get(source) ?? []).slice(0, Math.max(0, count))
}

/** "Consumer Price Index (CPI)" -> "CPI"; long names are cut to 18 characters. */
export function shortEvent(name: string): string {
  const abbr = /\(([A-Z]{2,6})\)/.exec(name)?.[1]
  if (abbr) return abbr
  return name.length > 18 ? `${name.slice(0, 17).trimEnd()}…` : name
}
