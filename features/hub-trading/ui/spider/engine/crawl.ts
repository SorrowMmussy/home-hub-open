// Crawl events -> what the stage and the panels show. A pure reducer: the same events always give the
// same state, so live runs, replays and the reduced-motion view all share it. The state is per source
// (its last real fetch), not per run: a source that a run skips as "not due" keeps what it last read.

import type { CrawlEvent } from '../types'

/** `skipped`: refused (robots.txt, a missing key). `not-due`: left alone because it ran recently. */
export type SourceStatus = 'queued' | 'reading' | 'ok' | 'not-modified' | 'failed' | 'skipped' | 'not-due'

export type SourceState = {
  name: string
  status: SourceStatus
  itemsNew: number
  itemsUpdated: number
  itemsSeen: number
  requests: number
  host: string | null
  reason: string | null
  durationMs: number | null
  /** When this fetch ended (ISO), null until it has. */
  fetchedAt: string | null
  /** Items in the source's last successful read (a 304 has none of its own). */
  lastOkItems: number | null
  /** While it is being read: what it showed before (a "not due" skip puts that back). */
  prior: { status: SourceStatus; reason: string | null; requests: number } | null
}

export type Phase = 'plan' | 'robots' | 'fetch' | 'read' | 'rest'
export const PHASES: Phase[] = ['plan', 'robots', 'fetch', 'read', 'rest']

/** One crawl log row: time · source · what (host + path, or the source's result) · status · extra. */
export type LogLine = {
  id: number
  ts: string
  source: string
  what: string
  status: string
  tone: 'ok' | 'warn' | 'bad' | 'dim'
  extra: string
}

export type CrawlState = {
  runId: string | null
  phase: Phase
  /** The event that set the phase (drives the step title). */
  phaseSource: string | null
  phaseHost: string | null
  active: string | null
  order: string[]
  sources: Record<string, SourceState>
  requests: number
  newItems: number
  updatedItems: number
  seenItems: number
  startedAt: string | null
  finishedAt: string | null
  running: boolean
  lastEventId: number
  log: LogLine[]
  /** Changes whenever a source's status changes. */
  version: number
}

export const LOG_LIMIT = 240
/** Reason prefix of a source skipped because it ran recently (see crawl_log.NOT_DUE). */
export const NOT_DUE = 'min-interval'

/** A source-end that only says "not due yet": no news about the source itself. */
export function isNotDue(e: Pick<CrawlEvent, 'kind' | 'outcome' | 'reason'>): boolean {
  return e.kind === 'source-end' && e.outcome === 'skipped' && (e.reason ?? '').startsWith(NOT_DUE)
}

function freshSource(name: string): SourceState {
  return {
    name,
    status: 'queued',
    itemsNew: 0,
    itemsUpdated: 0,
    itemsSeen: 0,
    requests: 0,
    host: null,
    reason: null,
    durationMs: null,
    fetchedAt: null,
    lastOkItems: null,
    prior: null,
  }
}

/** Ring order: the configured sources first (their run order), then any other source the run touched. */
export function mergeOrder(configured: string[], run: string[]): string[] {
  const out = [...configured]
  for (const name of run) if (!out.includes(name)) out.push(name)
  return out
}

export function initialState(order: string[]): CrawlState {
  return {
    runId: null,
    phase: 'rest',
    phaseSource: null,
    phaseHost: null,
    active: null,
    order: [...order],
    sources: Object.fromEntries(order.map((name) => [name, freshSource(name)])),
    requests: 0,
    newItems: 0,
    updatedItems: 0,
    seenItems: 0,
    startedAt: null,
    finishedAt: null,
    running: false,
    lastEventId: 0,
    log: [],
    version: 0,
  }
}

const OK_OUTCOMES = new Set<string>(['ok', 'not-modified'])
const FETCHED = new Set<SourceStatus>(['ok', 'not-modified', 'failed', 'skipped'])

/** A robots.txt that is missing (4xx) just means "no rules": that is fine, not an error. */
export function requestTone(e: Pick<CrawlEvent, 'outcome' | 'path' | 'status'>): LogLine['tone'] {
  if (e.outcome === 'ok') return 'ok'
  if (e.outcome === 'not-modified') return 'dim'
  if (e.outcome === 'robots') return 'warn'
  if (e.path === '/robots.txt' && e.status !== null && e.status >= 400 && e.status < 500) return 'dim'
  return 'bad'
}

function requestStatus(e: CrawlEvent): string {
  if (e.outcome === 'robots') return 'denied'
  if (e.outcome === 'timeout') return 'timeout'
  if (e.outcome === 'network-error') return 'network'
  if (e.status !== null) return String(e.status)
  return e.outcome ?? '?'
}

function endStatus(e: CrawlEvent): SourceStatus {
  const o = e.outcome ?? 'failed'
  if (o === 'ok' || o === 'not-modified' || o === 'skipped' || o === 'failed') return o
  return 'failed'
}

function pushLog(log: LogLine[], line: LogLine): LogLine[] {
  // An event applied a second time (a fetch the picture already held, read again live) moves to the
  // end; it is never listed twice.
  const kept = log.some((l) => l.id === line.id) ? log.filter((l) => l.id !== line.id) : log
  const next = kept.length >= LOG_LIMIT ? kept.slice(kept.length - LOG_LIMIT + 1) : kept.slice()
  next.push(line)
  return next
}

/** Totals over the sources (a source fetched again replaces its old numbers, it does not add to them). */
function sum(sources: Record<string, SourceState>, pick: (s: SourceState) => number): number {
  let n = 0
  for (const s of Object.values(sources)) n += pick(s)
  return n
}

/** What only the sweep knows about a fetch (the event itself does not carry it). */
export type FetchExtra = { lastOkItems?: number | null }

/**
 * Apply one event. A "not due" skip changes nothing about a source that has been fetched before; it
 * only marks a source nobody has read yet in this view.
 */
export function applyEvent(state: CrawlState, e: CrawlEvent, extra: FetchExtra = {}): CrawlState {
  let next: CrawlState = { ...state, lastEventId: Math.max(state.lastEventId, e.id) }
  const source = e.source
  const ensure = (): Record<string, SourceState> => {
    if (!source || next.sources[source]) return next.sources
    return { ...next.sources, [source]: freshSource(source) }
  }
  const order = source && !next.order.includes(source) ? [...next.order, source] : next.order

  switch (e.kind) {
    case 'run-start': {
      next = {
        ...next,
        runId: e.run_id,
        phase: 'plan',
        phaseSource: null,
        phaseHost: null,
        active: null,
        running: true,
        startedAt: e.ts,
        finishedAt: null,
        version: next.version + 1,
      }
      break
    }
    case 'source-start': {
      const sources = ensure()
      const prev = sources[source] ?? freshSource(source)
      const prior = prev.status === 'reading' ? prev.prior : { status: prev.status, reason: prev.reason, requests: prev.requests }
      const started = { ...sources, [source]: { ...prev, status: 'reading' as const, reason: null, requests: 0, prior } }
      next = {
        ...next,
        order,
        sources: started,
        requests: sum(started, (x) => x.requests),
        active: source,
        phase: 'fetch',
        phaseSource: source,
        phaseHost: null,
        version: next.version + 1,
      }
      break
    }
    case 'request': {
      const sources = ensure()
      const prev = sources[source] ?? freshSource(source)
      const robots = e.path === '/robots.txt' || e.outcome === 'robots'
      next = {
        ...next,
        order,
        sources: { ...sources, [source]: { ...prev, requests: prev.requests + 1, host: e.host ?? prev.host } },
        requests: next.requests + 1,
        active: source,
        phase: robots ? 'robots' : 'fetch',
        phaseSource: source,
        phaseHost: e.host,
        log: pushLog(next.log, {
          id: e.id,
          ts: e.ts,
          source,
          what: `${e.host ?? '?'}${e.path ?? ''}`,
          status: requestStatus(e),
          tone: requestTone(e),
          extra: e.duration_ms !== null ? `${e.duration_ms} ms` : '',
        }),
      }
      break
    }
    case 'source-end': {
      const sources = ensure()
      const prev = sources[source] ?? freshSource(source)
      if (isNotDue(e)) {
        // Nothing was fetched. Keep what the source last read; only a never-read source is marked.
        const was = prev.status === 'reading' && prev.prior ? { ...prev, ...prev.prior, prior: null } : prev
        const kept: SourceState = FETCHED.has(was.status) ? was : { ...was, status: 'not-due', reason: e.reason }
        const restored = { ...sources, [source]: kept }
        next = {
          ...next,
          order,
          sources: restored,
          requests: sum(restored, (x) => x.requests),
          version: next.version + 1,
          log: pushLog(next.log, { id: e.id, ts: e.ts, source, what: 'not due yet', status: 'wait', tone: 'dim', extra: '' }),
        }
        break
      }
      const status = endStatus(e)
      const what =
        status === 'skipped' || status === 'failed'
          ? (e.reason ?? status)
          : status === 'not-modified'
            ? 'unchanged since last time'
            : `+${e.items_new} new · ${e.items_seen} seen`
      const lastOk = status === 'ok' ? e.items_seen : (extra.lastOkItems ?? prev.lastOkItems)
      const ended: Record<string, SourceState> = {
        ...sources,
        [source]: {
          ...prev,
          status,
          itemsNew: e.items_new,
          itemsUpdated: e.items_updated,
          itemsSeen: e.items_seen,
          reason: e.reason,
          durationMs: e.duration_ms,
          fetchedAt: e.ts,
          lastOkItems: lastOk,
          prior: null,
        },
      }
      next = {
        ...next,
        order,
        sources: ended,
        newItems: sum(ended, (x) => x.itemsNew),
        updatedItems: sum(ended, (x) => x.itemsUpdated),
        seenItems: sum(ended, itemsOf),
        active: source,
        phase: 'read',
        phaseSource: source,
        phaseHost: prev.host,
        version: next.version + 1,
        log: pushLog(next.log, {
          id: e.id,
          ts: e.ts,
          source,
          what,
          status: status === 'not-modified' ? 'same' : status,
          tone: status === 'ok' ? 'ok' : status === 'failed' ? 'bad' : status === 'skipped' ? 'warn' : 'dim',
          extra: e.duration_ms !== null && status !== 'skipped' ? `${(e.duration_ms / 1000).toFixed(1)} s` : '',
        }),
      }
      break
    }
    case 'run-end': {
      next = {
        ...next,
        phase: 'rest',
        phaseSource: null,
        phaseHost: null,
        active: null,
        running: false,
        finishedAt: e.ts,
        version: next.version + 1,
      }
      break
    }
  }
  return next
}

/** Apply many events at once (reduced motion, "skip to the end", the static view on load). */
export function applyAll(state: CrawlState, events: CrawlEvent[], extra: (e: CrawlEvent) => FetchExtra = () => ({})): CrawlState {
  let s = state
  for (const e of events) s = applyEvent(s, e, extra(e))
  return s
}

/** The spider is nowhere in particular: between sweeps, or back home. */
export function atRest(state: CrawlState): CrawlState {
  if (state.phase === 'rest' && state.active === null) return state
  return { ...state, phase: 'rest', phaseSource: null, phaseHost: null, active: null, version: state.version + 1 }
}

/** The items a source shows: what it just read, or what its last good read held (a 304 reads nothing). */
export function itemsOf(s: SourceState | undefined): number {
  if (!s) return 0
  return s.status === 'ok' ? s.itemsSeen : Math.max(s.itemsSeen, s.lastOkItems ?? 0)
}

export type Totals = {
  total: number
  ok: number
  failed: number
  /** Refused: robots.txt, a missing key. */
  skipped: number
  notDue: number
  queued: number
  done: number
}

export function totals(state: CrawlState): Totals {
  const list = state.order.map((n) => state.sources[n]).filter((s): s is SourceState => !!s)
  const count = (pred: (s: SourceState) => boolean) => list.filter(pred).length
  const ok = count((s) => OK_OUTCOMES.has(s.status))
  const failed = count((s) => s.status === 'failed')
  const skipped = count((s) => s.status === 'skipped')
  const notDue = count((s) => s.status === 'not-due')
  const queued = count((s) => s.status === 'queued' || s.status === 'reading')
  return { total: list.length, ok, failed, skipped, notDue, queued, done: ok + failed + skipped + notDue }
}

/** One plain sentence for screen readers (aria-live). */
export function summarize(state: CrawlState, playing: boolean): string {
  const t = totals(state)
  if (t.done === 0 && !playing) return 'No crawl recorded yet. The spider is resting.'
  const items = `${state.seenItems} item${state.seenItems === 1 ? '' : 's'} read, ${state.newItems} new`
  if (playing) {
    const where = state.active ? `Reading ${state.active}.` : 'Walking to the next sources.'
    return `Crawl in progress. ${where} ${t.done} of ${t.total} sources done, ${items} so far.`
  }
  const blocked = t.skipped ? `, ${t.skipped} blocked` : ''
  return `Crawl finished. ${t.ok} of ${t.total} sources ok, ${t.failed} failed${blocked}, ${items}.`
}
