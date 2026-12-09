// Synthetic data for tests and screenshots: the 44 sources of a full install, with invented
// numbers. Nothing here is real: headlines are made up and every story link points at example.com.
// Only `import type`, so Node can run it with type stripping.
import type { CalendarEvent, CrawlEvent, CrawlRun, CrawlSweep, NewsItem, SourceHealth, SweepSource } from './types'

export const MOCK_RUN_ID = 'demo0000000000000000000000000001'

type Row = {
  name: string
  kind: 'news' | 'calendar'
  /** Minimum interval, seconds. */
  every: number
  host: string
  path: string
  seen: number
  fresh: number
  outcome?: 'ok' | 'not-modified' | 'failed' | 'skipped'
  reason?: string
  enabled?: boolean
}

const cal = (name: string, host: string, path: string, seen: number, fresh: number, extra: Partial<Row> = {}): Row => ({ name, kind: 'calendar', every: 21600, host, path, seen, fresh, ...extra })
const feed = (name: string, every: number, host: string, path: string, seen: number, fresh: number, extra: Partial<Row> = {}): Row => ({ name, kind: 'news', every, host, path, seen, fresh, ...extra })

/** Every source in run order (see sources/__init__.py). BLS is off by default, EDGAR is switched on here. */
const ROWS: Row[] = [
  cal('bls', 'www.bls.gov', '/schedule/news_release/bls.ics', 0, 0, { enabled: false }),
  cal('bea', 'www.bea.gov', '/news/schedule/ical', 18, 1),
  cal('fred', 'api.stlouisfed.org', '/fred/releases/dates', 24, 2),
  cal('fomc', 'www.federalreserve.gov', '/monetarypolicy/fomccalendars.htm', 16, 0),
  cal('treasury', 'www.treasurydirect.gov', '/TA_WS/securities/upcoming', 0, 0, { outcome: 'skipped', reason: 'robots.txt disallows www.treasurydirect.gov/TA_WS/securities/upcoming' }),
  cal('census', 'www.census.gov', '/economic-indicators/calendar-listview.html', 31, 3),
  cal('ecb-meetings', 'www.ecb.europa.eu', '/press/calendars/mgcgc/html/index.en.html', 12, 0),
  cal('eia-petroleum', 'www.eia.gov', '/petroleum/supply/weekly/schedule.php', 9, 1),
  cal('cftc-cot', 'www.cftc.gov', '/MarketReports/CommitmentsofTraders/ReleaseSchedule/index.htm', 14, 0),
  feed('fed-press', 300, 'www.federalreserve.gov', '/feeds/press_all.xml', 20, 2),
  feed('fed-speeches', 300, 'www.federalreserve.gov', '/feeds/speeches.xml', 15, 0, { outcome: 'not-modified' }),
  feed('ecb-press', 900, 'www.ecb.europa.eu', '/rss/press.html', 15, 1),
  feed('boe-news', 900, 'www.bankofengland.co.uk', '/rss/news', 50, 2),
  feed('boe-speeches', 900, 'www.bankofengland.co.uk', '/rss/speeches', 50, 0),
  feed('boj-news', 900, 'www.boj.or.jp', '/en/rss/whatsnew.xml', 43, 3),
  feed('boc-press', 900, 'www.bankofcanada.ca', '/content_type/press-releases/feed/', 10, 0),
  feed('boc-speeches', 900, 'www.bankofcanada.ca', '/content_type/speeches/feed/', 10, 1),
  feed('snb-press', 900, 'www.snb.ch', '/public/en/rss/pressrel', 20, 0),
  feed('snb-speeches', 900, 'www.snb.ch', '/public/en/rss/speeches', 20, 0, { outcome: 'not-modified' }),
  feed('bis-speeches', 900, 'www.bis.org', '/doclist/cbspeeches.rss', 31, 4),
  feed('eia-today', 900, 'www.eia.gov', '/rss/todayinenergy.xml', 13, 1),
  feed('eia-press', 900, 'www.eia.gov', '/rss/press_rss.xml', 10, 0),
  feed('cftc-press', 900, 'www.cftc.gov', '/RSS/RSSGP/rssgp.xml', 30, 2),
  feed('sec-press', 900, 'www.sec.gov', '/news/pressreleases.rss', 25, 1),
  feed('whitehouse-news', 900, 'www.whitehouse.gov', '/news/feed/', 10, 3),
  feed('cnbc-top', 300, 'www.cnbc.com', '/id/100003114/device/rss/rss.html', 30, 6),
  feed('cnbc-economy', 300, 'www.cnbc.com', '/id/20910258/device/rss/rss.html', 30, 4),
  feed('cnbc-finance', 300, 'www.cnbc.com', '/id/10000664/device/rss/rss.html', 30, 2),
  feed('cnbc-investing', 300, 'www.cnbc.com', '/id/15839069/device/rss/rss.html', 30, 3),
  feed('cnbc-earnings', 300, 'www.cnbc.com', '/id/15839135/device/rss/rss.html', 30, 1),
  feed('cnbc-tech', 300, 'www.cnbc.com', '/id/19854910/device/rss/rss.html', 30, 5),
  feed('marketwatch-top', 300, 'feeds.content.dowjones.io', '/public/rss/mw_topstories', 10, 5),
  feed('marketwatch-bulletins', 300, 'feeds.content.dowjones.io', '/public/rss/mw_bulletins', 10, 0),
  feed('wsj-markets', 300, 'feeds.content.dowjones.io', '/public/rss/RSSMarketsMain', 61, 4),
  feed('wsj-business', 300, 'feeds.content.dowjones.io', '/public/rss/WSJcomUSBusiness', 85, 7),
  feed('bloomberg-markets', 300, 'feeds.bloomberg.com', '/markets/news.rss', 20, 3),
  feed('ft-markets', 300, 'www.ft.com', '/markets?format=rss', 25, 2),
  feed('seekingalpha-news', 300, 'seekingalpha.com', '/market_currents.xml', 7, 1),
  feed('investing-stocks', 300, 'www.investing.com', '/rss/news_25.rss', 0, 0, { outcome: 'failed', reason: 'HTTP 429 from www.investing.com' }),
  feed('nyt-business', 300, 'rss.nytimes.com', '/services/xml/rss/nyt/Business.xml', 49, 3),
  feed('nyt-economy', 300, 'rss.nytimes.com', '/services/xml/rss/nyt/Economy.xml', 20, 1),
  feed('bbc-business', 300, 'feeds.bbci.co.uk', '/news/business/rss.xml', 59, 4),
  feed('guardian-business', 300, 'www.theguardian.com', '/uk/business/rss', 44, 2),
  feed('gdelt', 900, 'api.gdeltproject.org', '/api/v2/doc/doc', 164, 12),
  feed('edgar', 1800, 'data.sec.gov', '/submissions/CIK0000320193.json', 96, 5),
]

const isOn = (r: Row) => r.enabled !== false

/** The enabled sources in run order (44 of them). */
export const MOCK_SOURCES: string[] = ROWS.filter(isOn).map((r) => r.name)

const iso = (ms: number) => new Date(ms).toISOString()
const blank = { host: null, path: null, status: null, outcome: null, reason: null, items_new: 0, items_updated: 0, items_seen: 0, duration_ms: null }

/** The events of one real fetch of `row` ending at `end` (ms), ids from `id` on. */
function fetchEvents(row: Row, runId: string, end: number, id: number): CrawlEvent[] {
  const outcome = row.outcome ?? 'ok'
  const start = end - 2400
  const out: CrawlEvent[] = [{ ...blank, id: id++, run_id: runId, ts: iso(start), kind: 'source-start', source: row.name }]
  const req = (path: string, status: number | null, result: string, at: number, ms: number) =>
    out.push({ ...blank, id: id++, run_id: runId, ts: iso(at), kind: 'request', source: row.name, host: row.host, path, status, outcome: result, duration_ms: ms })
  req('/robots.txt', 200, 'ok', start + 200, 120)
  if (outcome === 'skipped') req(row.path, null, 'robots', start + 260, 0)
  else if (outcome === 'failed') req(row.path, 429, 'http-error', start + 2300, 240)
  else if (outcome === 'not-modified') req(row.path, 304, 'not-modified', start + 2300, 90)
  else req(row.path, 200, 'ok', start + 2300, 180 + (row.seen % 7) * 40)
  out.push({
    ...blank,
    id,
    run_id: runId,
    ts: iso(end),
    kind: 'source-end',
    source: row.name,
    outcome,
    reason: row.reason ?? null,
    items_new: outcome === 'ok' ? row.fresh : 0,
    items_updated: outcome === 'ok' ? Math.floor(row.fresh / 2) : 0,
    items_seen: outcome === 'ok' ? row.seen : 0,
    duration_ms: outcome === 'skipped' ? 300 : 2400,
  })
  return out
}

/** How long ago (ms) a source that was not due in the newest run last fetched. */
function age(row: Row, index: number): number {
  // A source that failed or was refused is tried again 15 minutes later, so its last try is recent.
  if (row.outcome === 'skipped' || row.outcome === 'failed') return (4 + (index % 3)) * 60_000
  if (row.every >= 21600) return (40 + index * 37) * 60_000 // calendars: 40 min to 5 h
  if (row.every >= 1800) return 19 * 60_000
  return (6 + (index % 5) * 2) * 60_000 // 15-minute feeds: 6 to 14 min
}

/**
 * The newest run, finished `agoMs` before `now`: the 5-minute feeds are fetched, everything else is
 * "not due". Event ids start at `firstId`.
 */
export function mockRun(now: number, agoMs = 150_000, firstId = 1001): CrawlRun {
  const finish = now - agoMs
  const rows = ROWS.filter(isOn)
  const due = rows.filter((r) => r.every <= 300)
  const start = finish - due.length * 2500 - 1200
  let id = firstId
  let t = start
  const events: CrawlEvent[] = [{ ...blank, id: id++, run_id: MOCK_RUN_ID, ts: iso(t), kind: 'run-start', source: '', outcome: 'scheduled' }]
  for (const row of rows) {
    if (row.every > 300) {
      t += 20
      events.push({ ...blank, id: id++, run_id: MOCK_RUN_ID, ts: iso(t), kind: 'source-start', source: row.name })
      events.push({ ...blank, id: id++, run_id: MOCK_RUN_ID, ts: iso(t + 5), kind: 'source-end', source: row.name, outcome: 'skipped', reason: 'min-interval · next due 23:40 UTC', duration_ms: 5 })
      continue
    }
    t += 2500
    const batch = fetchEvents(row, MOCK_RUN_ID, t, id)
    id += batch.length
    events.push(...batch)
  }
  t += 400
  events.push({ ...blank, id, run_id: MOCK_RUN_ID, ts: iso(t), kind: 'run-end', source: '' })
  return { run_id: MOCK_RUN_ID, started_at: iso(start), finished_at: iso(t), running: false, force: false, sources: rows.map((r) => r.name), events }
}

/** Event ids of a run that started after `mockRun` (ids only ever grow). */
export const NEXT_RUN_FIRST_ID = 5001
export const NEXT_RUN_ID = 'demo0000000000000000000000000002'

/** The run after `mockRun`: the same fetches again, with new ids, ending `agoMs` before `now`. */
export function mockNextRun(now: number, agoMs = 0): CrawlRun {
  const run = mockRun(now, agoMs, NEXT_RUN_FIRST_ID)
  return { ...run, run_id: NEXT_RUN_ID, events: run.events.map((e) => ({ ...e, run_id: NEXT_RUN_ID })) }
}

/** That newer run while it is still going: only its first `count` events, no run-end yet. */
export function mockRunningRun(now: number, count: number): CrawlRun {
  const run = mockNextRun(now)
  return { ...run, finished_at: null, running: true, events: run.events.slice(0, count) }
}

/** The last full sweep: every enabled source with its most recent real fetch, oldest first. */
export function mockSweep(now: number, run: CrawlRun = mockRun(now)): CrawlSweep {
  const rows = ROWS.filter(isOn)
  const sources: SweepSource[] = []
  let id = 1
  // Older fetches first (they have lower ids than the newest run's events).
  const older = rows
    .map((row, index) => ({ row, index }))
    .filter(({ row }) => row.every > 300)
    .sort((a, b) => age(b.row, b.index) - age(a.row, a.index))
  for (const { row, index } of older) {
    const end = now - age(row, index)
    const events = fetchEvents(row, `demo${String(index).padStart(28, '0')}`, end, id)
    id += events.length
    sources.push(sweepSource(row, events, now))
  }
  for (const row of rows.filter((r) => r.every <= 300)) {
    const events = run.events.filter((e) => e.source === row.name)
    if (events.length > 0) sources.push(sweepSource(row, events, now))
  }
  return { sources }
}

function sweepSource(row: Row, events: CrawlEvent[], now: number): SweepSource {
  const end = events[events.length - 1] as CrawlEvent
  const ok = end.outcome === 'ok'
  const hadContent = ok || end.outcome === 'not-modified'
  return {
    source: row.name,
    run_id: end.run_id,
    fetched_at: end.ts,
    outcome: end.outcome ?? 'failed',
    reason: end.reason,
    items_new: end.items_new,
    items_updated: end.items_updated,
    items_seen: end.items_seen,
    last_ok_at: ok ? end.ts : hadContent ? iso(now - 3 * 3_600_000) : null,
    last_ok_items: hadContent ? row.seen : null,
    events,
  }
}

export function mockSources(now: number, run: CrawlRun = mockRun(now)): SourceHealth[] {
  const sweep = new Map(mockSweep(now, run).sources.map((s) => [s.source, s]))
  return ROWS.map((row): SourceHealth => {
    const enabled = isOn(row)
    const last = sweep.get(row.name)
    const failed = last?.outcome === 'failed' || last?.outcome === 'skipped'
    return {
      name: row.name,
      kind: row.kind,
      enabled,
      min_interval_seconds: row.every,
      last_started_at: enabled ? (last?.fetched_at ?? null) : null,
      last_finished_at: enabled ? (last?.fetched_at ?? null) : null,
      ok: enabled ? !failed : null,
      items_new: enabled ? (last?.items_new ?? 0) : null,
      items_updated: enabled ? (last?.items_updated ?? 0) : null,
      error: enabled && failed ? (last?.reason ?? null) : null,
      last_ok_at: enabled ? (last?.last_ok_at ?? null) : null,
    }
  })
}

type Story = [string, string, NewsItem['category'], string[], string[], NewsItem['importance'], number]
const STORIES: Story[] = [
  // public agencies: plain schedule items only
  ['FOMC: meeting dates and minutes schedule', 'fed-press', 'fed', ['fomc', 'rates'], [], 'high', 9],
  ['Schedule of speeches for this week', 'fed-speeches', 'fed', ['fed', 'calendar'], [], 'medium', 52],
  ['Governing Council: dates of the next monetary policy meetings', 'ecb-press', 'central-banks', ['ecb', 'rates'], [], 'high', 26],
  ['Calendar of monetary policy meetings', 'boj-news', 'central-banks', ['boj', 'rates'], [], 'medium', 58],
  ['Publication dates for next year', 'boe-news', 'central-banks', ['boe', 'calendar'], [], 'low', 130],
  ['Schedule of policy rate announcements', 'boc-press', 'central-banks', ['boc', 'calendar'], [], 'low', 190],
  ['Dates of the next monetary policy assessments', 'snb-press', 'central-banks', ['snb', 'calendar'], [], 'low', 170],
  ['Central bank speeches: list for this week', 'bis-speeches', 'central-banks', ['bis', 'speeches'], [], 'medium', 66],
  ['Release schedule of the weekly petroleum report', 'eia-press', 'energy', ['crude', 'inventories'], [], 'medium', 75],
  ['Holiday schedule for the Commitments of Traders report', 'cftc-press', 'regulation', ['calendar'], [], 'low', 150],
  ['Agenda of the next open meeting', 'sec-press', 'regulation', ['calendar'], [], 'medium', 88],
  // everything else: invented outlets and companies
  ['Northwind Tools beats estimates as drill sales jump', 'alpha-wire', 'earnings', ['earnings'], ['NWTL'], 'high', 14],
  ['Tariffs on imported steel set to rise in January', 'beacon-markets', 'geopolitics', ['tariffs'], [], 'medium', 22],
  ['Stocks end the day a little higher', 'beacon-markets', 'general', ['sp500', 'rates'], [], 'medium', 83],
  ['Bond yields climb ahead of next week’s CPI report', 'cobalt-economy', 'macro', ['rates', 'cpi'], [], 'medium', 31],
  ['Jobless claims edge down', 'cobalt-economy', 'macro', ['jobs'], [], 'medium', 38],
  ['Bluewhale Logistics opens a second hub', 'delta-business', 'company', ['logistics'], ['BWHL'], 'medium', 44],
  ['Growth estimate revised a little higher', 'cobalt-economy', 'macro', ['gdp'], [], 'medium', 61],
  ['Quarava Systems and Oakvale Instruments lead tech shares', 'delta-tech', 'company', ['software'], ['QRVA', 'OKVL'], 'medium', 70],
  ['Oil steadies in quiet trading', 'cobalt-energy', 'energy', ['oil'], [], 'medium', 95],
  ['Harbor Lane Foods raises its full-year forecast', 'alpha-wire', 'earnings', ['earnings', 'guidance'], ['HLDS'], 'medium', 63],
  ['Index futures little changed before the open', 'beacon-markets', 'general', ['futures'], [], 'medium', 12],
  ['Saltee Shipping wins a six-ship order', 'delta-business', 'company', ['orders'], ['SLTE'], 'medium', 49],
  ['Dollar firms after an inflation report', 'cobalt-economy', 'macro', ['dollar', 'inflation'], [], 'high', 18],
  ['European shares close higher', 'beacon-markets', 'general', ['europe'], [], 'low', 99],
  ['Shops get ready for the holiday season', 'delta-business', 'general', ['retail'], ['PLMR'], 'low', 110],
  ['Corsan Materials files an 8-K on a new credit facility', 'alpha-wire', 'company', ['8-k'], ['CRSN'], 'low', 135],
  ['Trade talks resume', 'alpha-wire', 'geopolitics', ['tariffs', 'trade'], [], 'medium', 73],
]

export function mockNews(now: number): NewsItem[] {
  return STORIES.map(([title, source, category, tags, tickers, importance, minutes], i) => ({
    id: 500 + i,
    title,
    summary: '',
    url: `https://news.example.com/story/${500 + i}`,
    source,
    sources: [source],
    published_at: iso(now - minutes * 60_000),
    category,
    tags,
    tickers,
    importance,
  })).sort((a, b) => Date.parse(b.published_at) - Date.parse(a.published_at))
}

/** Next releases, at their usual New York times (EST: UTC-5). */
export function mockCalendar(now: number): CalendarEvent[] {
  const day = (offset: number, hh: number, mm: number) => {
    const d = new Date(now)
    d.setUTCDate(d.getUTCDate() + offset)
    d.setUTCHours(hh, mm, 0, 0)
    return d
  }
  const rows: [string, string, number, number, number, string, CalendarEvent['importance']][] = [
    ['Gross Domestic Product (GDP), 2nd estimate', 'bea', 2, 13, 30, 'growth', 'high'],
    ['Personal Income and Outlays (PCE)', 'bea', 2, 15, 0, 'inflation', 'high'],
    ['Employment Situation (NFP)', 'fred', 9, 13, 30, 'jobs', 'high'],
    ['Consumer Price Index (CPI)', 'fred', 14, 13, 30, 'inflation', 'high'],
    ['FOMC rate decision', 'fomc', 15, 19, 0, 'fed', 'high'],
    ['FOMC press conference', 'fomc', 15, 19, 30, 'fed', 'high'],
    ['Durable goods orders', 'census', 1, 13, 30, 'growth', 'medium'],
    ['New home sales', 'census', 3, 15, 0, 'housing', 'medium'],
    ['ECB monetary policy decision', 'ecb-meetings', 16, 13, 15, 'central-banks', 'medium'],
    ['Weekly Petroleum Status Report', 'eia-petroleum', 1, 15, 30, 'energy', 'medium'],
    ['Commitments of Traders', 'cftc-cot', 4, 20, 30, 'positioning', 'low'],
  ]
  return rows.map(([name, source, offset, hh, mm, category, importance], i) => {
    const at = day(offset, hh, mm)
    const et = new Date(at.getTime() - 5 * 3_600_000).toISOString().replace('Z', '-05:00')
    return {
      id: 900 + i,
      name,
      country: 'US',
      category,
      scheduled_at: at.toISOString(),
      scheduled_at_et: et,
      importance,
      previous: null,
      forecast: null,
      actual: null,
      source,
      url: `https://calendar.example.com/event/${900 + i}`,
    }
  })
}
