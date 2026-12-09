// The Spider page (/trading/spider): a live picture of the news crawl. Information only: no trading,
// no orders. Loaded lazily from ../index.tsx so the canvas code never slows the rest of the Hub.
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { summarize, totals, type CrawlState } from './engine/crawl'
import { prefersReducedMotion } from './engine/motion'
import { SPEEDS, SpiderScene, liveCursor, type Snapshot, type ViewMode } from './engine/scene'
import { ago, makeTagger, statusLine, took, upcoming, hhmm } from './format'
import { useCalendar, useLatestCrawl, useLiveFeed, useNews, useNow, useReducedMotion, useSources, useSweep } from './hooks'
import { CrawlLog, Headline, NewsWire, NextEvents, PhaseTabs, SourceHealthPanel, StatusBar, Telemetry, stepText, type HeadlineProps } from './panels'
import { SpiderStage } from './stage'
import type { CrawlRun, NewsItem } from './types'
import { STYLE_KEY, STYLE_PARAM, VARIANTS, pickVariant, styleLetter } from './variants'
import type { SpiderVariant } from './variants/types'
import { tradingStorage } from '../storage'
import './spider.css'

const LOOP_KEY = 'hub-trading:spider:loop'
const SPEED_KEY = 'hub-trading:spider:speed'
const VIEW_KEY = 'hub-trading:spider:view'

// The signed-in person's view settings. Blocked storage or no session: the choice lasts for this
// visit only.
const read = (key: string): string | null => tradingStorage.get(key)
const write = (key: string, value: string): void => tradingStorage.set(key, value)

/** The show loops unless the owner switched that off. */
const readLoop = () => read(LOOP_KEY) !== '0'
const readSpeed = () => {
  const n = Number(read(SPEED_KEY))
  return (SPEEDS as readonly number[]).includes(n) ? n : 1
}
const readView = (): ViewMode => (read(VIEW_KEY) === 'latest' ? 'latest' : 'sweep')

/** The spider style the address asks for (`?style=<id>`), if any. */
function styleInUrl(): string | null {
  try {
    return new URLSearchParams(window.location.search).get(STYLE_PARAM)
  } catch {
    return null
  }
}

/** The address names a style: keep it in step with the switcher, so a reload shows what was picked. */
function writeStyleToUrl(id: string): void {
  try {
    const url = new URL(window.location.href)
    if (!url.searchParams.has(STYLE_PARAM)) return
    url.searchParams.set(STYLE_PARAM, id)
    window.history.replaceState(window.history.state, '', url)
  } catch {
    // no history (an odd embed): the switcher still works
  }
}

/** New York calendar day as YYYY-MM-DD, plus `days`. */
function nyDay(now: number, days = 0): string {
  const d = new Date(now + days * 86_400_000)
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit' }).format(d)
}

/** The newest and the oldest fetch in the picture (ISO), or null. */
function fetchSpan(s: CrawlState): { newest: string | null; oldest: string | null } {
  let newest: string | null = null
  let oldest: string | null = null
  for (const src of Object.values(s.sources)) {
    if (!src.fetchedAt) continue
    if (!newest || src.fetchedAt > newest) newest = src.fetchedAt
    if (!oldest || src.fetchedAt < oldest) oldest = src.fetchedAt
  }
  return { newest, oldest }
}

function headline(snap: Snapshot, run: CrawlRun | null | undefined, error: string | null, loading: boolean, topNews: NewsItem | null, now: number): HeadlineProps {
  const s: CrawlState = snap.state
  const t = totals(s)
  const base = { top: topNews, live: snap.mode === 'live', now }
  if (error) return { ...base, word: 'OFFLINE', tone: 'red', sentence: `Could not load the crawl: ${error}`, detail: 'The spider keeps resting. Reload the page to try again.' }
  if (loading) return { ...base, word: 'WAIT', tone: 'teal', sentence: 'Loading the last crawl…', detail: '' }
  if (!snap.hasData && snap.mode === 'idle' && t.done === 0) {
    return { ...base, word: 'IDLE', tone: 'amber', sentence: 'No crawl recorded yet. The spider waits for its first run.', detail: 'Runs come from the systemd timer (every 5 min) or `python -m homehub_trading spider run`.' }
  }
  const sweep = snap.view === 'sweep'
  const unchanged = Object.values(s.sources).filter((x) => x.status === 'not-modified').length
  const span = fetchSpan(s)
  const elapsed = !sweep && s.startedAt && s.finishedAt ? Date.parse(s.finishedAt) - Date.parse(s.startedAt) : null
  const detail = [
    `requests ${s.requests}`,
    `unchanged ${unchanged}`,
    `blocked ${t.skipped}`,
    `failed ${t.failed}`,
    !sweep ? `not due ${t.notDue}` : null,
    sweep && span.oldest ? `oldest fetch ${ago(span.oldest, now)}` : null,
    elapsed !== null ? `took ${took(elapsed)}` : null,
    snap.waiting > 0 ? `${snap.waiting} waiting` : null,
    snap.overflow > 0 ? `+${snap.overflow} more` : null,
  ]
    .filter(Boolean)
    .join(' · ')
  const items = `${s.seenItems} item${s.seenItems === 1 ? '' : 's'}`
  const fresh = `${s.newItems} new`
  if (snap.mode === 'live') {
    return { ...base, word: 'LIVE', tone: 'teal', sentence: `Crawling now: ${t.done} of ${t.total} sources read, ${items}, ${fresh}.`, detail }
  }
  if (snap.mode === 'replay') {
    const what = sweep ? 'the last sweep' : `the crawl of ${hhmm(s.startedAt ?? run?.started_at)}`
    return { ...base, word: 'REPLAY', tone: 'amber', sentence: `Replaying ${what}: ${t.done} of ${t.total} sources so far, ${items}.`, detail }
  }
  const failedAll = t.total > 0 && t.ok === 0 && t.failed > 0
  const failed = t.failed ? ` ${t.failed} failed.` : ''
  const sentence = sweep
    ? `Last sweep: ${t.ok} of ${t.total} sources answered, ${items}, ${fresh}.${failed}${span.newest ? ` Newest fetch ${ago(span.newest, now)}.` : ''}`
    : `Last crawl finished at ${hhmm(s.finishedAt ?? run?.finished_at ?? s.startedAt)}. ${t.ok} of ${t.total} sources answered, ${fresh} items, ${t.notDue} not due.${failed}`
  return { ...base, word: failedAll ? 'FAILED' : 'DONE', tone: failedAll ? 'red' : 'amber', sentence, detail }
}

/** Screen-reader text: the start and the end of a show, and a line now and then in between (throttled). */
function useAnnouncement(snap: Snapshot): string {
  const [text, setText] = useState('')
  const last = useRef({ at: 0, key: '' })
  const pending = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  useEffect(() => {
    const playing = snap.mode !== 'idle'
    // At rest the picture only changes when a crawl was loaded or has ended: say it once.
    const key = playing ? snap.mode : `idle:${totals(snap.state).done}:${snap.view}`
    const changed = key !== last.current.key
    if (!changed && !playing) return
    const started = changed && playing
    last.current.key = key
    const message = started && snap.mode === 'replay' ? 'Replaying the last crawl.' : summarize(snap.state, playing)
    const wait = changed ? 0 : Math.max(0, 12_000 - (Date.now() - last.current.at))
    clearTimeout(pending.current)
    pending.current = setTimeout(() => {
      last.current.at = Date.now()
      setText(message)
    }, wait)
  }, [snap])
  useEffect(() => () => clearTimeout(pending.current), [])
  return text
}

export default function SpiderPage() {
  const reduced = useReducedMotion()
  const [paused, setPaused] = useState(false)
  // The spider style: the address (?style=<id>) wins, then what this viewer picked last, then the first.
  // Today there is one (globe): an unknown id in the address or a stale remembered pick falls back to it.
  const [style, setStyle] = useState<SpiderVariant>(() => pickVariant(styleInUrl(), read(STYLE_KEY)))
  const [scene] = useState(() => {
    const s = new SpiderScene([], { reduced: prefersReducedMotion(), loop: readLoop(), variant: style })
    s.setSpeed(readSpeed())
    s.view = readView()
    return s
  })
  const snap = useSyncExternalStore(scene.subscribe, scene.getSnapshot)
  const telemetryRef = useRef<HTMLSpanElement>(null)
  const now = useNow(30_000)
  const [range] = useState(() => ({ from: nyDay(Date.now()), to: nyDay(Date.now(), 21) }))

  const sources = useSources()
  const news = useNews()
  const calendar = useCalendar(range.from, range.to)
  const latest = useLatestCrawl()
  const sweep = useSweep()

  const enabled = useMemo(() => (sources.data ?? []).filter((s) => s.enabled).map((s) => ({ name: s.name, kind: s.kind })), [sources.data])
  useEffect(() => scene.setSources(enabled), [scene, enabled])
  useEffect(() => scene.setTagger(makeTagger(news.data ?? [], calendar.data ?? [])), [scene, news.data, calendar.data])

  // Start once the sources (clusters) and the stories (chips) are known, so nothing jumps mid-show.
  // A hub without the sweep endpoint yet still shows the newest run.
  const ready = !latest.isPending && !sweep.isPending && !sources.isPending && !news.isPending
  const loaded = useRef(false)
  useEffect(() => {
    if (!ready || loaded.current) return
    loaded.current = true
    scene.load(sweep.data ?? null, latest.data ?? null, true)
  }, [ready, scene, sweep.data, latest.data])

  const failed = latest.isError && sweep.isError
  const live = useLiveFeed(scene, ready && !failed, liveCursor(sweep.data, latest.data), latest.data?.running ?? false)

  const state = snap.state
  const t = totals(state)
  const span = fetchSpan(state)
  const when = snap.view === 'sweep' ? span.newest : (state.finishedAt ?? state.startedAt)
  const line = statusLine(
    { finishedAt: when, startedAt: snap.view === 'sweep' ? when : state.startedAt, running: snap.mode === 'live', ok: t.ok, total: t.total, newItems: state.newItems },
    sources.data ?? [],
    now,
  )
  const top = (news.data ?? []).find((n) => n.importance === 'high') ?? (news.data ?? []).find((n) => n.importance !== 'low') ?? null
  const head = headline(snap, latest.data, failed ? (latest.error?.message ?? 'no answer') : null, !ready && !failed, top, now)
  const step = stepText(state, snap.hasData || t.done > 0, line.next, snap.label, snap.phase)
  const announcement = useAnnouncement(snap)
  const events = upcoming(calendar.data ?? [], now, 5)
  const replayLabel = snap.view === 'sweep' ? 'sweep' : 'crawl'

  return (
    <div className="spider-page">
      <h1 className="sr-only">Spider: the news and calendar crawl</h1>
      <section className="sp-console" aria-label="Crawl">
        <StatusBar line={line} mode={snap.mode} view={snap.view} speed={snap.speed} now={now} crawling={live.running} />
        <Headline {...head} />
        <Telemetry state={state} tickRef={telemetryRef} />
        <PhaseTabs phase={state.phase} />
        <div className="sp-stage-area">
          <div className="sp-overlay">
            <div className="sp-step">
              <p className="sp-step-title" data-testid="step-title">
                <span className="sp-step-n">{step.n}</span> {step.title}
              </p>
              <p className="sp-question">{step.question}</p>
            </div>
            <div className="sp-controls">
              <button
                type="button"
                className="sp-btn"
                onClick={() => scene.replay()}
                disabled={!snap.hasData || snap.mode === 'live'}
                title={snap.mode === 'live' ? 'A crawl is running: watch it live' : undefined}
              >
                {reduced ? `show last ${replayLabel}` : snap.mode === 'replay' ? 'restart replay' : `replay ${replayLabel}`}
              </button>
              {snap.mode !== 'idle' && !reduced && (
                <button type="button" className="sp-btn sp-btn-quiet" onClick={() => scene.finishNow()}>
                  skip to end
                </button>
              )}
              <label className="sp-check">
                <input
                  type="checkbox"
                  checked={snap.loop}
                  onChange={(e) => {
                    write(LOOP_KEY, e.target.checked ? '1' : '0')
                    scene.setLoop(e.target.checked)
                  }}
                />
                loop
              </label>
              {!reduced && (
                <button type="button" className="sp-btn sp-btn-quiet" aria-pressed={paused} onClick={() => setPaused((p) => !p)}>
                  {paused ? 'resume motion' : 'pause motion'}
                </button>
              )}
              <div className="sp-seg" role="group" aria-label="What to show">
                {(['sweep', 'latest'] as const).map((v) => (
                  <button
                    key={v}
                    type="button"
                    className="sp-seg-btn"
                    aria-pressed={snap.view === v}
                    title={v === 'sweep' ? 'Every source with what it last really fetched' : 'Only the newest run (most sources are not due in it)'}
                    onClick={() => {
                      write(VIEW_KEY, v)
                      scene.setView(v)
                    }}
                  >
                    {v === 'sweep' ? 'last full sweep' : 'latest run only'}
                  </button>
                ))}
              </div>
              {!reduced && (
                <div className="sp-seg" role="group" aria-label="Speed">
                  <span className="sp-seg-label" aria-hidden="true">
                    speed
                  </span>
                  {SPEEDS.map((v) => (
                    <button
                      key={v}
                      type="button"
                      className="sp-seg-btn"
                      aria-pressed={snap.speed === v}
                      aria-label={`speed ${v}×`}
                      onClick={() => {
                        write(SPEED_KEY, String(v))
                        scene.setSpeed(v)
                      }}
                    >
                      {v}×
                    </button>
                  ))}
                </div>
              )}
              {(snap.waiting > 0 || snap.overflow > 0) && (
                <span className="sp-waiting" data-testid="waiting">
                  {snap.waiting > 0 ? `${snap.waiting} waiting` : ''}
                  {snap.overflow > 0 ? ` +${snap.overflow} more` : ''}
                </span>
              )}
            </div>
            {live.error && <p className="sp-warnline">live feed: {live.error}</p>}
          </div>
          {/* One style on offer (the globe crawler): nothing to switch, so no switcher. */}
          {VARIANTS.length > 1 && (
            <div className="sp-style" data-testid="spider-style">
              <div className="sp-seg" role="group" aria-label="Spider style">
                <span className="sp-seg-label" aria-hidden="true">
                  spider style
                </span>
                {VARIANTS.map((v, i) => (
                  <button
                    key={v.id}
                    type="button"
                    className="sp-seg-btn"
                    aria-pressed={style.id === v.id}
                    aria-label={`spider style ${styleLetter(i)}: ${v.name}`}
                    title={`${v.name}. ${v.description}`}
                    onClick={() => {
                      write(STYLE_KEY, v.id)
                      writeStyleToUrl(v.id)
                      scene.setVariant(v)
                      setStyle(v)
                    }}
                  >
                    {styleLetter(i)}
                  </button>
                ))}
              </div>
              <p className="sp-style-name" data-testid="spider-style-name">
                <strong>{style.name}</strong>
                <span className="sp-dim"> {style.description}</span>
              </p>
            </div>
          )}
          <div className="sp-stage-wrap" data-spider-style={style.id}>
            <SpiderStage scene={scene} state={state} reduced={reduced} paused={paused} telemetry={telemetryRef} />
            <NewsWire news={news.data ?? []} now={now} />
          </div>
        </div>
      </section>
      <div className="sp-panels">
        <CrawlLog log={state.log} requests={state.requests} />
        <SourceHealthPanel
          sources={sources.data ?? []}
          state={state}
          now={now}
          onPoint={(name) => scene.setHighlight(name)}
          onPick={(name) => scene.peekAt(scene.bubbleOf(name)?.cluster.id ?? null)}
        />
        <NextEvents events={events} now={now} />
      </div>
      {(sources.error || news.error || calendar.error) && (
        <p className="sp-error" role="alert">
          Some panels could not load: {[sources.error, news.error, calendar.error].filter(Boolean).map((e) => e?.message).join(' · ')}
        </p>
      )}
      <p className="sr-only" aria-live="polite" data-testid="announcer">
        {announcement}
      </p>
    </div>
  )
}
