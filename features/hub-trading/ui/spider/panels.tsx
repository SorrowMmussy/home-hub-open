// The text parts of the spider page: status bar, headline, stage tabs, step title, news wire and the
// bottom panels. Third-party text (titles, hosts, errors) is only ever rendered as plain text.
import { Fragment, useEffect, useRef, type ReactNode, type RefObject } from 'react'
import { PHASES, itemsOf, type CrawlState, type LogLine, type Phase, type SourceState } from './engine/crawl'
import { groupByFamily, rgba } from './engine/families'
import { statusWord } from './engine/render'
import type { Mode, ViewMode } from './engine/scene'
import { shortReason, type ShowPhase } from './engine/show'
import { ago, dayLabel, duration, ET_TZ, hhmm, hhmmss, safeUrl, type StatusLine } from './format'
import type { CalendarEvent, NewsItem, SourceHealth } from './types'

/**
 * `crawling`: the hub says a crawl is running. The spider may be showing something else meanwhile
 * (the sweep, while the crawl has fetched nothing new yet); the line still says so.
 */
export function StatusBar({ line, mode, view, speed, now, crawling = false }: { line: StatusLine; mode: Mode; view: ViewMode; speed: number; now: number; crawling?: boolean }) {
  const what = view === 'sweep' ? 'fetch' : 'crawl'
  const shown = mode === 'replay' ? `replaying · last ${what}` : mode === 'live' ? 'crawl running · last fetch' : `last ${what}`
  const label = crawling && mode !== 'live' ? `crawl running · ${shown}` : shown
  const running = mode !== 'idle'
  const badge = mode === 'live' ? 'live crawl' : mode === 'replay' ? `replay · ${speed}×` : view === 'sweep' ? 'last sweep' : 'last run'
  return (
    <div className="sp-statusbar">
      <p className="sp-statusbar-text" data-testid="status-line">
        <span className="sp-teal">spider</span>
        <span className="sp-sep"> · </span>
        <span>{dayLabel(new Date(now).toISOString())}</span>
        <span className="sp-sep"> · </span>
        <span className="sp-dim">{label}</span> <b>{line.lastCrawl}</b>
        {line.ok !== '-' && (
          <>
            <span className="sp-sep"> · </span>
            <b>{line.ok}</b> <span className="sp-dim">ok</span>
            <span className="sp-sep"> · </span>
            <b>{line.newItems}</b> <span className="sp-dim">{running ? 'new so far' : 'new'}</span>
          </>
        )}
        {!running && (
          <>
            <span className="sp-sep"> · </span>
            <span className="sp-dim">next</span> <b>{line.next}</b>
          </>
        )}
      </p>
      <span className={`sp-badge${mode === 'live' ? ' sp-badge-live' : ''}`}>{badge}</span>
    </div>
  )
}

export type HeadlineProps = {
  word: string
  tone: 'amber' | 'teal' | 'red'
  sentence: string
  detail: string
  top: NewsItem | null
  live: boolean
  now: number
}

export function Headline({ word, tone, sentence, detail, top, live, now }: HeadlineProps) {
  const url = top ? safeUrl(top.url) : null
  return (
    <div className="sp-headline">
      <div className={`sp-word sp-word-${tone}`} data-testid="headline-word">
        {word}
      </div>
      <div className="sp-headline-text">
        <p className="sp-sentence">{sentence}</p>
        <p className="sp-detail">{detail}</p>
        {top && (
          <p className="sp-topline">
            <span aria-hidden="true" className="sp-glyph">
              ▤
            </span>{' '}
            {url ? (
              <a href={url} target="_blank" rel="noopener noreferrer">
                {top.title}
              </a>
            ) : (
              top.title
            )}{' '}
            <span className="sp-dim">({top.source})</span> <span className="sp-arrow">→ {top.category}</span>
          </p>
        )}
      </div>
      <div className="sp-clock">
        <span className={live ? 'sp-live' : 'sp-dim'}>{live ? '● live' : '○ recorded'}</span>
        <span className="sp-dim">
          {dayLabel(new Date(now).toISOString()).toUpperCase()} · {hhmm(new Date(now).toISOString())} LOCAL
        </span>
      </div>
    </div>
  )
}

export function Telemetry({ state, tickRef }: { state: CrawlState; tickRef: RefObject<HTMLSpanElement> }) {
  const flags = Object.values(state.sources).filter((s) => s.status === 'failed').length
  const done = Object.values(state.sources).filter((s) => s.status !== 'queued' && s.status !== 'reading').length
  return (
    <p className="sp-telemetry" aria-hidden="true">
      <span>
        swarm <b>spider</b>
      </span>
      <span>
        legs <b>8</b>
      </span>
      <span>
        sources <b>{done}/{state.order.length}</b>
      </span>
      <span>
        requests <b>{state.requests}</b>
      </span>
      <span>
        items <b>{state.seenItems}</b>
      </span>
      <span>
        new <b>{state.newItems}</b>
      </span>
      <span>
        flags <b className={flags ? 'sp-red' : undefined}>{flags}</b>
      </span>
      <span ref={tickRef} className="sp-tick" />
    </p>
  )
}

const PHASE_TEXT: Record<Phase, string> = {
  plan: 'plan',
  robots: 'robots',
  fetch: 'fetch',
  read: 'read',
  rest: 'rest',
}

export function PhaseTabs({ phase }: { phase: Phase }) {
  return (
    <ol className="sp-tabs" aria-label="Crawl stages">
      {PHASES.map((p, i) => (
        <li key={p} className={p === phase ? 'sp-tab sp-tab-on' : 'sp-tab'} aria-current={p === phase ? 'step' : undefined}>
          <span className="sp-tab-n">{String(i + 1).padStart(2, '0')}</span> {PHASE_TEXT[p]}
        </li>
      ))}
    </ol>
  )
}

/** "03 FETCH" and its question. `family`: the cluster the spider reads or walks to. */
export function stepText(
  state: CrawlState,
  hasRun: boolean,
  nextText: string,
  family: string | null = null,
  show: ShowPhase = 'rest',
): { n: string; title: string; question: string } {
  const n = String(PHASES.indexOf(state.phase) + 1).padStart(2, '0')
  const title = state.phase.toUpperCase()
  const src: SourceState | undefined = state.phaseSource ? state.sources[state.phaseSource] : undefined
  if (show === 'travel' && family) return { n, title, question: `jumping to ${family}` }
  if (show === 'home') return { n, title, question: 'all read: the spider rests where it is' }
  switch (state.phase) {
    case 'plan':
      return { n, title, question: 'which sources have something to show?' }
    case 'robots':
      return { n, title, question: `may we read ${state.phaseHost ?? state.phaseSource ?? 'this host'}?` }
    case 'fetch':
      return { n, title, question: `what is new at ${state.phaseSource ?? family ?? 'the source'}?` }
    case 'read': {
      const name = state.phaseSource ?? 'source'
      if (!src) return { n, title, question: `reading ${name}` }
      if (src.status === 'failed') return { n, title, question: `${name} failed · ${src.reason ?? 'see the log'}` }
      if (src.status === 'skipped') return { n, title, question: `${name} blocked · ${src.reason ?? ''}` }
      if (src.status === 'not-modified') return { n, title, question: `${name} · nothing changed (304)` }
      return { n, title, question: `${src.itemsNew} new · ${src.itemsSeen} seen at ${name}` }
    }
    default:
      return { n, title, question: hasRun ? `the spider rests · next crawl ${nextText}` : 'no crawl recorded yet · the spider waits' }
  }
}

export function NewsWire({ news, now }: { news: NewsItem[]; now: number }) {
  const items = news.filter((n) => n.importance !== 'low').slice(0, 6)
  return (
    <section className="sp-wire" aria-labelledby="sp-wire-title">
      <h2 id="sp-wire-title" className="sp-label sp-teal">
        news wire
      </h2>
      {items.length === 0 ? (
        <p className="sp-dim sp-small">No high or medium stories in the last 24 h.</p>
      ) : (
        <ul className="sp-wire-list">
          {items.map((n) => {
            const url = safeUrl(n.url)
            const title = url ? (
              <a href={url} target="_blank" rel="noopener noreferrer" className="sp-wire-title">
                {n.title}
              </a>
            ) : (
              <span className="sp-wire-title">{n.title}</span>
            )
            return (
              <li key={n.id} className="sp-wire-item">
                {title}
                <span className="sp-wire-meta">
                  {n.importance === 'high' && <span className="sp-chip sp-chip-amber">high</span>}
                  <span className="sp-chip">{n.category}</span>
                  {n.tickers.slice(0, 2).map((t) => (
                    <span key={t} className="sp-chip">
                      {t}
                    </span>
                  ))}
                  <span className="sp-dim">
                    {n.source} · {ago(n.published_at, now)}
                  </span>
                </span>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}

function Panel({ title, aside, children, className, testId }: { title: string; aside?: ReactNode; children: ReactNode; className?: string; testId?: string }) {
  const id = `sp-panel-${title.replace(/\W+/g, '-')}`
  return (
    <section className={`sp-panel ${className ?? ''}`} aria-labelledby={id} data-testid={testId}>
      <header className="sp-panel-head">
        <h2 id={id} className="sp-label">
          {title}
        </h2>
        {aside && <span className="sp-panel-aside">{aside}</span>}
      </header>
      {children}
    </section>
  )
}

const TONE_CLASS: Record<LogLine['tone'], string> = { ok: 'sp-ok', warn: 'sp-warn', bad: 'sp-bad', dim: 'sp-dim' }

export function CrawlLog({ log, requests }: { log: LogLine[]; requests: number }) {
  const listRef = useRef<HTMLOListElement>(null)
  const stick = useRef(true)
  useEffect(() => {
    const el = listRef.current
    if (el && stick.current) el.scrollTop = el.scrollHeight
  }, [log])
  return (
    <Panel title="crawl log" aside={<span className="sp-teal">{requests} requests</span>} className="sp-panel-log" testId="crawl-log">
      {log.length === 0 ? (
        <p className="sp-dim sp-small">No requests yet. Lines appear here as the spider asks each host.</p>
      ) : (
        <ol
          ref={listRef}
          className="sp-log"
          tabIndex={0}
          aria-label="Crawl log: time, source, host or result, status, duration"
          onScroll={(e) => {
            const el = e.currentTarget
            stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24
          }}
        >
          {log.map((l) => (
            <li key={l.id} className="sp-log-line">
              <span className="sp-dim">{hhmmss(l.ts)}</span>
              <span className="sp-log-src">{l.source}</span>
              <span className="sp-log-what" title={l.what}>
                {l.what}
              </span>
              <span className={`sp-log-status ${TONE_CLASS[l.tone]}`}>{l.status}</span>
              <span className="sp-log-extra">{l.extra}</span>
            </li>
          ))}
        </ol>
      )}
    </Panel>
  )
}

const RUN_CLASS: Record<string, string> = {
  reading: 'sp-teal',
  done: 'sp-ok',
  unchanged: 'sp-dim',
  failed: 'sp-bad',
  blocked: 'sp-warn',
  'not due': 'sp-dim',
  queued: 'sp-dim',
}

type HealthProps = {
  sources: SourceHealth[]
  state: CrawlState
  now: number
  /** Point a source out on the map (hover or keyboard focus), or stop pointing (null). */
  onPoint?: (name: string | null) => void
  /** Look at a source's cluster on the map. */
  onPick?: (name: string) => void
}

/** Every source, grouped by family like the clusters on the map: what it last fetched and when. */
export function SourceHealthPanel({ sources, state, now, onPoint, onPick }: HealthProps) {
  const byName = new Map(sources.map((s) => [s.name, s]))
  const names = [...state.order, ...sources.filter((s) => !state.order.includes(s.name)).map((s) => s.name)]
  const groups = groupByFamily(names, Object.fromEntries(sources.map((s) => [s.name, s.kind])))
  const failing = sources.filter((s) => s.enabled && s.ok === false).length
  const ranOnce = sources.some((s) => s.ok !== null)
  return (
    <Panel
      title="sources"
      aside={
        failing ? <span className="sp-bad">{failing} failing</span> : ranOnce ? <span className="sp-ok">all ok</span> : <span className="sp-dim">no runs yet</span>
      }
      className="sp-panel-health"
      testId="source-health"
    >
      <div className="sp-table-wrap" tabIndex={0} role="group" aria-label="Sources by family: last fetch, items and when">
        <table className="sp-table">
          <thead>
            <tr>
              <th scope="col">source</th>
              <th scope="col">last fetch</th>
              <th scope="col" className="sp-num">
                items
              </th>
              <th scope="col" className="sp-col-wide">
                when
              </th>
            </tr>
          </thead>
          <tbody>
            {groups.map((g) => {
              const read = g.sources.map((n) => state.sources[n]).filter((x): x is SourceState => !!x && x.status !== 'queued' && x.status !== 'reading')
              const items = read.reduce((sum, x) => sum + itemsOf(x), 0)
              return (
                <Fragment key={g.family.id}>
                  <tr className="sp-family-row">
                    <th scope="rowgroup" colSpan={2}>
                      <span className="sp-family-dot" style={{ background: rgba(g.family.hue, 1) }} aria-hidden="true" />
                      {g.family.label}
                    </th>
                    <td className="sp-num">{items}</td>
                    <td className="sp-col-wide sp-dim">
                      {read.length}/{g.sources.length}
                    </td>
                  </tr>
                  {g.sources.map((name) => {
                    const h = byName.get(name)
                    const run = state.sources[name]
                    const off = h && !h.enabled && (!run || run.status === 'queued')
                    const word = off ? 'off' : run ? statusWord(run) : '-'
                    const reason = run?.status === 'skipped' || run?.status === 'failed' ? run.reason : null
                    // The full reason (or the last error) is one hover away; the cell keeps a few words.
                    const note = reason ?? h?.error ?? undefined
                    const fetched = run && run.status !== 'queued' && run.status !== 'reading' && run.status !== 'not-due'
                    return (
                      <tr
                        key={name}
                        className={state.active === name ? 'sp-row-on' : undefined}
                        title={note}
                        onMouseEnter={() => onPoint?.(name)}
                        onMouseLeave={() => onPoint?.(null)}
                      >
                        <th scope="row">
                          <button type="button" className="sp-source" onFocus={() => onPoint?.(name)} onBlur={() => onPoint?.(null)} onClick={() => onPick?.(name)}>
                            {name}
                          </button>
                        </th>
                        <td className={RUN_CLASS[word] ?? 'sp-dim'}>
                          {word}
                          {reason && <span className="sp-why"> · {shortReason(reason)}</span>}
                          {reason && <span className="sr-only">: {reason}</span>}
                        </td>
                        <td className="sp-num">{fetched ? `${itemsOf(run)}${run.itemsNew > 0 ? ` +${run.itemsNew}` : ''}` : '-'}</td>
                        <td className={`sp-col-wide ${h?.enabled && h.ok === false ? 'sp-bad' : 'sp-dim'}`}>
                          {fetched && run.fetchedAt ? ago(run.fetchedAt, now) : h?.last_ok_at ? ago(h.last_ok_at, now) : '-'}
                        </td>
                      </tr>
                    )
                  })}
                </Fragment>
              )
            })}
          </tbody>
        </table>
      </div>
    </Panel>
  )
}

export function NextEvents({ events, now }: { events: CalendarEvent[]; now: number }) {
  return (
    <Panel title="next events" aside={<span className="sp-amber">high impact</span>} className="sp-panel-events" testId="next-events">
      {events.length === 0 ? (
        <p className="sp-dim sp-small">No high-impact events in the next three weeks.</p>
      ) : (
        <ol className="sp-events">
          {events.map((e) => {
            const ms = Date.parse(e.scheduled_at) - now
            return (
              <li key={e.id} className="sp-event">
                <span className={ms < 3_600_000 ? 'sp-count sp-amber' : 'sp-count sp-teal'}>in {duration(ms)}</span>
                <span className="sp-event-name" title={e.name}>
                  {e.name}
                </span>
                <span className="sp-event-when">
                  {dayLabel(e.scheduled_at, ET_TZ)} {hhmm(e.scheduled_at, ET_TZ)} ET
                  <span className="sp-sep"> · </span>
                  {hhmm(e.scheduled_at)} local
                </span>
              </li>
            )
          })}
        </ol>
      )}
    </Panel>
  )
}
