import { describe, expect, it } from 'vitest'
import { mockCalendar, mockNews, mockRun, mockSources } from './mock'
import {
  ET_TZ,
  ago,
  dayLabel,
  duration,
  hhmm,
  LOCAL_TZ,
  itemChip,
  chipTone,
  makeTagger,
  nextCrawl,
  nextDue,
  safeUrl,
  shortEvent,
  statusLine,
  statusText,
  took,
  upcoming,
} from './format'

const NOW = Date.parse('2026-11-24T20:30:00Z') // 15:30 in New York

describe('times', () => {
  it('shows local time by default and another zone on request', () => {
    expect(hhmm('2026-11-24T20:14:00Z')).toBe(hhmm('2026-11-24T20:14:00Z', LOCAL_TZ))
    expect(hhmm('2026-11-24T20:14:00Z', 'UTC')).toBe('20:14')
    expect(hhmm('2026-11-24T20:14:00Z', ET_TZ)).toBe('15:14')
    expect(hhmm('2026-07-01T12:30:00Z', ET_TZ)).toBe('08:30') // summer time
    expect(dayLabel('2026-11-26T13:30:00Z', ET_TZ)).toBe('Thu 26 Nov')
    expect(hhmm(null)).toBe('--:--')
    expect(hhmm('not a date')).toBe('--:--')
  })

  it('writes countdowns and ages compactly', () => {
    expect(duration(10_000)).toBe('now')
    expect(duration(3 * 60_000)).toBe('3m')
    expect(duration(65 * 60_000)).toBe('1h 05m')
    expect(duration(38 * 3_600_000)).toBe('1d 14h')
    expect(ago(new Date(NOW - 4 * 60_000).toISOString(), NOW)).toBe('4m ago')
    expect(ago(null, NOW)).toBe('never')
    expect(took(640)).toBe('0.6s')
    expect(took(72_000)).toBe('1m 12s')
  })
})

describe('status line', () => {
  const run = mockRun(NOW, 150_000)
  const sources = mockSources(NOW, run)

  it('reads like "last crawl 22:14 · 9/11 ok · 37 new · next in 3m"', () => {
    const line = statusLine({ finishedAt: run.finished_at, startedAt: run.started_at, running: false, ok: 9, total: 12, newItems: 35 }, sources, NOW)
    const last = hhmm(run.finished_at)
    expect(statusText(line)).toMatch(new RegExp(`^last crawl ${last} · 9/12 ok · 35 new · next in \\d+m$`))
  })

  it('says when a crawl is running', () => {
    const line = statusLine({ finishedAt: null, startedAt: run.started_at, running: true, ok: 3, total: 12, newItems: 4 }, sources, NOW)
    expect(statusText(line)).toBe(`crawl running since ${hhmm(run.started_at)} · 3/12 ok · 4 new so far`)
  })

  it('has a calm line before the first crawl', () => {
    expect(statusText(statusLine(null, [], NOW))).toBe('last crawl none yet · next due now')
  })

  it('takes the next crawl from the earliest due source, 15 min after a failure at most', () => {
    const s = mockSources(NOW, run)
    // Something is always due within five minutes (the 5-minute feeds ran a few minutes ago).
    expect(nextCrawl(s)).toBeGreaterThan(NOW)
    expect(nextCrawl(s)).toBeLessThanOrEqual(NOW + 300_000)
    expect(nextCrawl(s)).toBe(Math.min(...s.filter((x) => x.enabled).map((x) => nextDue(x)!)))
    const bea = s.find((x) => x.name === 'bea')!
    expect(nextDue(bea)).toBe(Date.parse(bea.last_started_at!) + 6 * 3_600_000)
    expect(nextDue({ ...bea, ok: false })).toBe(Date.parse(bea.last_started_at!) + 15 * 60_000)
    const never = s.map((x) => (x.name === 'gdelt' ? { ...x, last_started_at: null } : x))
    expect(nextCrawl(never)).toBeNull()
  })
})

describe('links and lists', () => {
  it('only follows http(s) links from feeds', () => {
    expect(safeUrl('https://news.example.com/a?b=1')).toBe('https://news.example.com/a?b=1')
    expect(safeUrl('javascript:alert(1)')).toBeNull()
    expect(safeUrl('data:text/html,hi')).toBeNull()
    expect(safeUrl('not a url')).toBeNull()
  })

  it('lists the next five high-impact events, soonest first, future only', () => {
    const events = mockCalendar(NOW)
    const past = { ...events[0]!, id: 1, scheduled_at: new Date(NOW - 60_000).toISOString() }
    const low = { ...events[0]!, id: 2, importance: 'low' as const }
    const next = upcoming([...events, past, low].reverse(), NOW)
    expect(next).toHaveLength(5)
    expect(next.map((e) => e.id)).toEqual([900, 901, 902, 903, 904])
  })
})

describe('tag chips', () => {
  it('labels an item by ticker, then tag, then category', () => {
    expect(itemChip({ tickers: ['NVDA'], tags: ['earnings'], category: 'earnings' })).toBe('NVDA · ticker')
    expect(itemChip({ tickers: [], tags: ['fed', 'rates'], category: 'fed' })).toBe('rates · fed')
    expect(itemChip({ tickers: [], tags: ['tariffs'], category: 'geopolitics' })).toBe('tariffs · geopolitics')
    expect(itemChip({ tickers: [], tags: [], category: 'macro' })).toBe('macro')
  })

  it('gives each source the chips of its own stories, the important ones first, never made-up ones', () => {
    const tagger = makeTagger(mockNews(NOW), mockCalendar(NOW))
    expect(tagger('alpha-wire', 1)).toEqual([{ label: 'NWTL · ticker', tone: 'flag' }])
    expect(tagger('delta-tech', 6)).toEqual([{ label: 'QRVA · ticker', tone: 'ticker' }])
    expect(tagger('cobalt-economy', 2)).toEqual([
      { label: 'dollar · macro', tone: 'flag' },
      { label: 'rates · macro', tone: 'number' },
    ])
    expect(tagger('beacon-markets', 3)).toEqual([
      { label: 'futures · general', tone: 'plain' },
      { label: 'tariffs · geopolitics', tone: 'plain' },
      { label: 'sp500 · general', tone: 'plain' },
    ])
    expect(tagger('fred', 2)).toEqual([
      { label: 'NFP · calendar', tone: 'flag' },
      { label: 'CPI · calendar', tone: 'flag' },
    ])
    expect(tagger('census', 1)).toEqual([{ label: 'Durable goods ord… · calendar', tone: 'number' }])
    expect(tagger('unknown', 3)).toEqual([])
    expect(tagger('alpha-wire', 0)).toEqual([])
  })

  it('colours a chip by what the story is', () => {
    expect(chipTone({ tickers: ['AAPL'], category: 'company', importance: 'high' })).toBe('flag')
    expect(chipTone({ tickers: ['AAPL'], category: 'company', importance: 'medium' })).toBe('ticker')
    expect(chipTone({ tickers: [], category: 'central-banks', importance: 'low' })).toBe('number')
    expect(chipTone({ tickers: [], category: 'general', importance: 'medium' })).toBe('plain')
  })

  it('shortens event names', () => {
    expect(shortEvent('Consumer Price Index (CPI)')).toBe('CPI')
    expect(shortEvent('FOMC rate decision')).toBe('FOMC rate decision')
    expect(shortEvent('A very long release name indeed')).toBe('A very long relea…')
  })
})
