import { describe, expect, it } from 'vitest'
import { MOCK_SOURCES, mockRun, mockSweep } from '../mock'
import type { CrawlEvent } from '../types'
import { FAMILIES } from './families'
import {
  MAX_PER_STAY,
  PACE,
  QUEUE_CAP,
  drain,
  enqueue,
  newShow,
  planStay,
  readMs,
  shortReason,
  showLength,
  sortEvents,
  stepShow,
  sweepOrder,
  takeStay,
  travelMs,
  visitTags,
  visitsFromSweep,
  type Cue,
  type ShowHost,
  type Tagger,
  type Visit,
} from './show'

const NOW = Date.parse('2026-11-24T20:30:00Z')
const run = mockRun(NOW)
const sweep = mockSweep(NOW, run)
const visits = visitsFromSweep(sweep)
const tagger: Tagger = (source, count) => Array.from({ length: Math.min(count, 3) }, (_, i) => ({ label: `${source}#${i}`, tone: 'plain' as const }))
const noTags: Tagger = () => []
const of = (source: string) => visits.find((v) => v.source === source)!

type Log = { cues: Cue[]; walks: string[]; arrivals: (string | null)[]; idle: number }
function host(log: Log, t: Tagger = tagger): ShowHost {
  return {
    tagger: t,
    travelMs: () => PACE.travel,
    cue: (c) => log.cues.push(c),
    depart: (from, to) => log.walks.push(`${from ?? 'hub'}>${to ?? 'hub'}`),
    arrive: (at) => log.arrivals.push(at),
    idle: () => log.idle++,
  }
}
const newLog = (): Log => ({ cues: [], walks: [], arrivals: [], idle: 0 })
function play(show: ReturnType<typeof newShow>, h: ShowHost, ms: number, step = 16): void {
  for (let t = 0; t < ms; t += step) stepShow(show, step, h)
}

describe('visits', () => {
  it('turns the sweep into one visit per source: every enabled source has one', () => {
    expect(visits).toHaveLength(44)
    expect(new Set(visits.map((v) => v.source))).toEqual(new Set(MOCK_SOURCES))
    for (const v of visits) {
      expect(v.events[0]!.kind).toBe('source-start')
      expect(v.end.kind).toBe('source-end')
      expect(v.events.every((e) => e.source === v.source)).toBe(true)
    }
    expect(of('fed-speeches').lastOkItems).toBe(15) // a 304 still knows what the feed holds
  })

  it('splits a run into real fetches and things to apply at once ("not due" is not a visit)', () => {
    const sorted = sortEvents(run.events)
    expect(sorted.visits.map((v) => v.source)).toEqual(MOCK_SOURCES.filter((s) => run.events.some((e) => e.source === s && e.kind === 'request')))
    expect(sorted.visits).toHaveLength(20)
    expect(sorted.instant[0]!.kind).toBe('run-start')
    expect(sorted.instant[sorted.instant.length - 1]!.kind).toBe('run-end')
    const skipped = sorted.instant.filter((e) => e.kind === 'source-end')
    expect(skipped).toHaveLength(24)
    expect(skipped.every((e) => e.reason?.startsWith('min-interval'))).toBe(true)
    expect(sorted.open).toEqual([])
  })

  it('carries a half-read source over to the next batch of live events', () => {
    const events = run.events.filter((e) => e.source === 'cnbc-top')
    const first = sortEvents(events.slice(0, 2))
    expect(first.visits).toEqual([])
    expect(first.open).toHaveLength(2)
    const second = sortEvents(events.slice(2), {}, first.open)
    expect(second.visits).toHaveLength(1)
    expect(second.visits[0]!.events).toEqual(events)
    expect(second.open).toEqual([])
  })

  it('walks a sweep family by family round the web, oldest fetch first inside a family', () => {
    const ordered = sweepOrder(visits)
    const families = ordered.map((v) => v.family).filter((f, i, all) => f !== all[i - 1])
    expect(families).toEqual(FAMILIES.map((f) => f.id).filter((id) => visits.some((v) => v.family === id)))
    for (let i = 1; i < ordered.length; i++) {
      if (ordered[i]!.family !== ordered[i - 1]!.family) continue
      expect(Date.parse(ordered[i]!.end.ts)).toBeGreaterThanOrEqual(Date.parse(ordered[i - 1]!.end.ts))
    }
  })
})

describe('planStay: one cluster, read slowly', () => {
  const usNews = visits.filter((v) => v.family === 'us-news')
  const plan = planStay('us-news', usNews, tagger)

  it('stays 5.5 to 13 seconds, longer for a bigger family', () => {
    expect(readMs(1)).toBe(PACE.readMin)
    expect(readMs(4)).toBeGreaterThan(readMs(1))
    expect(readMs(40)).toBe(PACE.readMax)
    expect(plan.readMs).toBeGreaterThanOrEqual(readMs(15))
    expect(plan.readMs).toBeLessThanOrEqual(PACE.readMax + 2500)
  })

  it('touches every source, shows every one of its events once, in order, then lets go', () => {
    expect(usNews).toHaveLength(15)
    for (const v of usNews) {
      const mine = plan.cues.filter((c) => ('source' in c ? c.source === v.source : c.visit === v))
      const kinds = mine.map((c) => (c.kind === 'event' ? c.event.kind : c.kind))
      expect(kinds[0]).toBe('touch')
      expect(kinds.filter((k) => k === 'touch')).toHaveLength(1)
      expect(kinds.filter((k) => k === 'release')).toHaveLength(1)
      const events = mine.filter((c): c is Extract<Cue, { kind: 'event' }> => c.kind === 'event').map((c) => c.event)
      expect(events).toEqual(v.events)
      const touch = mine.find((c) => c.kind === 'touch')!.at
      const end = mine.find((c) => c.kind === 'event' && c.event.kind === 'source-end')!.at
      const release = mine.find((c) => c.kind === 'release')!.at
      expect(end).toBeGreaterThan(touch)
      expect(release).toBeGreaterThanOrEqual(end + PACE.linger)
    }
    expect(plan.cues.map((c) => c.at)).toEqual([...plan.cues.map((c) => c.at)].sort((a, b) => a - b))
    expect(plan.cues.every((c) => c.at >= PACE.settle && c.at <= plan.readMs)).toBe(true)
    expect(plan.items).toBe(usNews.reduce((n, v) => n + v.end.items_seen, 0))
  })

  it('pops a tag at most every 0.7 s, and at least one per source', () => {
    const tags = plan.cues.filter((c) => c.kind === 'tag')
    expect(tags.length).toBeGreaterThanOrEqual(usNews.length)
    for (let i = 1; i < tags.length; i++) expect(tags[i]!.at - tags[i - 1]!.at).toBeGreaterThanOrEqual(PACE.tagEvery - 0.001)
  })

  it('gives a small family more tags per source', () => {
    const energy = visits.filter((v) => v.family === 'energy')
    const small = planStay('energy', energy, tagger)
    expect(small.readMs).toBeGreaterThanOrEqual(PACE.readMin)
    expect(small.cues.filter((c) => c.kind === 'tag').length).toBeGreaterThan(energy.length)
  })
})

describe('visitTags', () => {
  it('says what a source carries, or why it carries nothing', () => {
    expect(visitTags(of('cnbc-top'), tagger, 2)).toEqual([
      { label: 'cnbc-top#0', tone: 'plain' },
      { label: '+29 more', tone: 'dim' },
    ])
    expect(visitTags(of('cnbc-top'), tagger, 1)).toEqual([{ label: 'cnbc-top#0', tone: 'plain' }])
    expect(visitTags(of('cnbc-top'), noTags, 3)).toEqual([{ label: '6 new · cnbc-top', tone: 'plain' }])
    expect(visitTags(of('boe-speeches'), noTags, 3)).toEqual([{ label: '50 items · boe-speeches', tone: 'plain' }])
    expect(visitTags(of('fed-speeches'), tagger, 3)).toEqual([{ label: 'unchanged · 304', tone: 'dim' }])
    expect(visitTags(of('investing-stocks'), tagger, 3)).toEqual([{ label: 'HTTP 429 · failed', tone: 'bad' }])
    expect(visitTags(of('treasury'), tagger, 3)).toEqual([{ label: 'robots.txt · blocked', tone: 'dim' }])
  })

  it('shortens reasons', () => {
    expect(shortReason('min-interval · next due 23:40 UTC')).toBe('not due')
    expect(shortReason('HUB_TRADING_FRED_API_KEY is not set')).toBe('no key')
    expect(shortReason('read timeout after 20 s')).toBe('timeout')
    expect(shortReason(null)).toBe('see log')
  })
})

describe('the show', () => {
  it('walks 2.5 to 4.2 seconds between clusters', () => {
    expect(travelMs(520)).toBe(PACE.travel)
    expect(travelMs(50)).toBeGreaterThanOrEqual(2500)
    expect(travelMs(5000)).toBeLessThanOrEqual(4200)
  })

  it('plays a whole sweep of 44 sources in about a minute and a half, visiting every family once', () => {
    const ms = showLength(sweepOrder(visits), tagger, () => PACE.travel)
    expect(ms).toBeGreaterThan(75_000)
    expect(ms).toBeLessThan(120_000)

    const log = newLog()
    const show = newShow()
    enqueue(show, sweepOrder(visits))
    play(show, host(log), ms + 2000)
    expect(log.idle).toBe(1)
    expect(log.walks).toEqual([
      'hub>us-official',
      'us-official>central-banks',
      'central-banks>macro',
      'macro>energy',
      'energy>filings',
      'filings>us-news',
      'us-news>world-news',
      'world-news>hub',
    ])
    expect(log.arrivals).toEqual(['us-official', 'central-banks', 'macro', 'energy', 'filings', 'us-news', 'world-news', null])
    // Nothing skipped: every event of every source was shown exactly once.
    const shown = log.cues.filter((c): c is Extract<Cue, { kind: 'event' }> => c.kind === 'event').map((c) => c.event.id)
    const all = visits.flatMap((v) => v.events.map((e: CrawlEvent) => e.id))
    expect([...shown].sort((a, b) => a - b)).toEqual([...all].sort((a, b) => a - b))
    expect(log.cues.filter((c) => c.kind === 'touch')).toHaveLength(44)
    expect(show.phase).toBe('rest')
  })

  it('reads at the same pace however fast the real crawl was', () => {
    // The whole run squeezed into one millisecond still takes the spider its time.
    const fast: Visit[] = visits.map((v) => ({ ...v, events: v.events.map((e) => ({ ...e, ts: run.started_at })) }))
    const tied = (list: Visit[]) => showLength(sweepOrder(list), tagger, () => PACE.travel)
    expect(tied(fast)).toBe(tied(visits))
  })

  it('reads a second batch for the cluster it stands on without walking away', () => {
    const log = newLog()
    const show = newShow()
    const h = host(log)
    enqueue(show, [of('cnbc-top')])
    play(show, h, PACE.travel + 2000)
    expect(show.phase).toBe('read')
    enqueue(show, [of('wsj-markets'), of('bbc-business')])
    play(show, h, 30_000)
    expect(log.walks).toEqual(['hub>us-news', 'us-news>world-news', 'world-news>hub'])
    expect(log.cues.filter((c) => c.kind === 'touch').map((c) => c.kind === 'touch' && c.source)).toEqual(['cnbc-top', 'wsj-markets', 'bbc-business'])
  })

  it('takes a last look, then walks home; a fetch that comes in meanwhile turns it round', () => {
    const log = newLog()
    const show = newShow()
    const h = host(log)
    enqueue(show, [of('gdelt')])
    play(show, h, PACE.travel + 100)
    play(show, h, show.plan!.readMs + 300)
    expect(show.phase).toBe('linger')
    enqueue(show, [of('edgar')])
    play(show, h, PACE.lastLook + 200)
    expect(show.phase).toBe('travel')
    expect(log.walks).toEqual(['hub>world-news', 'world-news>filings'])
  })

  it('groups the queue by family and never takes more than a stay can read', () => {
    const queue = [of('cnbc-top'), of('gdelt'), of('cnbc-tech'), of('bea'), of('wsj-markets')]
    expect(takeStay(queue).map((v) => v.source)).toEqual(['cnbc-top', 'cnbc-tech', 'wsj-markets'])
    expect(queue.map((v) => v.source)).toEqual(['gdelt', 'bea'])
    const many = Array.from({ length: MAX_PER_STAY + 5 }, () => of('cnbc-top'))
    expect(takeStay(many)).toHaveLength(MAX_PER_STAY)
    expect(many).toHaveLength(5)
    expect(takeStay([])).toEqual([])
  })

  it('caps the queue: the oldest fetches beyond it are handed back, counted as overflow', () => {
    const show = newShow()
    const flood = Array.from({ length: QUEUE_CAP + 12 }, (_, i) => ({ ...of('cnbc-top'), source: `s${i}` }))
    const dropped = enqueue(show, flood)
    expect(dropped.map((v) => v.source)).toEqual(flood.slice(0, 12).map((v) => v.source))
    expect(show.queue).toHaveLength(QUEUE_CAP)
    expect(show.overflow).toBe(12)
    expect(enqueue(newShow(), flood.slice(0, 3))).toEqual([])
  })

  it('can be cut short: everything not shown yet comes back, in order, exactly once', () => {
    const log = newLog()
    const show = newShow()
    const h = host(log)
    enqueue(show, sweepOrder(visits))
    play(show, h, PACE.travel + 3000)
    const shown = log.cues.filter((c): c is Extract<Cue, { kind: 'event' }> => c.kind === 'event').map((c) => c.event.id)
    expect(shown.length).toBeGreaterThan(0)
    const rest = drain(show).map((e) => e.id)
    expect([...shown, ...rest].sort((a, b) => a - b)).toEqual(visits.flatMap((v) => v.events.map((e) => e.id)).sort((a, b) => a - b))
    expect(show.queue).toEqual([])
    // The spider then goes home.
    play(show, h, PACE.lastLook + PACE.travel + 500)
    expect(show.phase).toBe('rest')
    expect(log.idle).toBe(1)
  })
})
