import { describe, expect, it } from 'vitest'
import { MOCK_SOURCES, mockRun, mockSweep } from '../mock'
import type { CrawlEvent } from '../types'
import { LOG_LIMIT, applyAll, applyEvent, atRest, initialState, isNotDue, itemsOf, mergeOrder, requestTone, summarize, totals } from './crawl'

const NOW = Date.parse('2026-11-24T20:30:00Z')
const run = mockRun(NOW)
const sweep = mockSweep(NOW, run)
const ev = (kind: CrawlEvent['kind'], source: string) => run.events.find((e) => e.kind === kind && e.source === source)!
const sweepEvents = sweep.sources.flatMap((s) => s.events)
const lastOk = (e: CrawlEvent) => ({ lastOkItems: sweep.sources.find((s) => s.source === e.source)?.last_ok_items ?? null })

describe('crawl reducer', () => {
  it('starts with every source queued and the spider resting', () => {
    const s = initialState(MOCK_SOURCES)
    expect(s.phase).toBe('rest')
    expect(s.active).toBeNull()
    expect(Object.values(s.sources).every((x) => x.status === 'queued')).toBe(true)
    expect(summarize(s, false)).toMatch(/No crawl recorded yet/)
  })

  it('plans on run-start, reads on source-start, asks robots.txt first, then fetches', () => {
    let s = applyEvent(initialState(MOCK_SOURCES), run.events[0]!)
    expect(s.phase).toBe('plan')
    expect(s.running).toBe(true)
    expect(s.runId).toBe(run.run_id)
    s = applyEvent(s, ev('source-start', 'cnbc-top'))
    expect(s.phase).toBe('fetch')
    expect(s.active).toBe('cnbc-top')
    expect(s.sources['cnbc-top']!.status).toBe('reading')
    const robots = run.events.find((e) => e.source === 'cnbc-top' && e.path === '/robots.txt')!
    s = applyEvent(s, robots)
    expect(s.phase).toBe('robots')
    expect(s.phaseHost).toBe('www.cnbc.com')
    const page = run.events.find((e) => e.source === 'cnbc-top' && e.path !== '/robots.txt' && e.kind === 'request')!
    s = applyEvent(s, page)
    expect(s.phase).toBe('fetch')
    expect(s.requests).toBe(2)
    expect(s.log).toHaveLength(2)
    s = applyEvent(s, ev('source-end', 'cnbc-top'))
    expect(s.phase).toBe('read')
    expect(s.sources['cnbc-top']).toMatchObject({ status: 'ok', itemsNew: 6, itemsSeen: 30, lastOkItems: 30 })
    expect(s.sources['cnbc-top']!.fetchedAt).toBe(ev('source-end', 'cnbc-top').ts)
    expect(s.log[s.log.length - 1]).toMatchObject({ what: '+6 new · 30 seen', status: 'ok', tone: 'ok' })
  })

  it('shows the last full sweep: every source with what it last really fetched', () => {
    const s = applyAll(initialState(MOCK_SOURCES), sweepEvents, lastOk)
    const t = totals(s)
    expect(t).toEqual({ total: 44, ok: 42, failed: 1, skipped: 1, notDue: 0, queued: 0, done: 44 })
    expect(s.sources.treasury).toMatchObject({ status: 'skipped', reason: expect.stringContaining('robots.txt') })
    expect(s.sources['investing-stocks']).toMatchObject({ status: 'failed', reason: 'HTTP 429 from www.investing.com' })
    // A 304 reads nothing new, but the feed still holds its items.
    expect(s.sources['fed-speeches']).toMatchObject({ status: 'not-modified', itemsSeen: 0, lastOkItems: 15 })
    expect(itemsOf(s.sources['fed-speeches'])).toBe(15)
    expect(s.seenItems).toBeGreaterThan(1000)
    expect(s.seenItems).toBe(Object.values(s.sources).reduce((n, x) => n + itemsOf(x), 0))
  })

  it('does not count a "not due" skip as a failure, and keeps what the source last read', () => {
    const skip = ev('source-end', 'gdelt')
    expect(isNotDue(skip)).toBe(true)
    expect(isNotDue(ev('source-end', 'cnbc-top'))).toBe(false)
    // On top of the sweep: nothing changes for gdelt.
    const swept = applyAll(initialState(MOCK_SOURCES), sweepEvents, lastOk)
    const after = applyAll(swept, [ev('source-start', 'gdelt'), skip])
    expect(after.sources.gdelt).toMatchObject({ status: 'ok', itemsSeen: 164 })
    expect(after.sources.gdelt!.fetchedAt).toBe(swept.sources.gdelt!.fetchedAt)
    expect(after.log[after.log.length - 1]).toMatchObject({ what: 'not due yet', tone: 'dim' })
    // In the newest run alone it is "not due": not ok, not failed, not blocked.
    const alone = applyAll(initialState(MOCK_SOURCES), run.events)
    expect(alone.sources.gdelt!.status).toBe('not-due')
    expect(totals(alone)).toEqual({ total: 44, ok: 19, failed: 1, skipped: 0, notDue: 24, queued: 0, done: 44 })
    expect(alone.running).toBe(false)
    expect(alone.finishedAt).toBe(run.finished_at)
  })

  it('replaces a source\'s numbers when it is fetched again, it does not add them up', () => {
    const swept = applyAll(initialState(MOCK_SOURCES), sweepEvents, lastOk)
    const again = sweep.sources.find((s) => s.source === 'cnbc-top')!.events.map((e) => ({ ...e, id: e.id + 9000, items_new: e.kind === 'source-end' ? 2 : 0 }))
    const after = applyAll(swept, again)
    expect(after.newItems).toBe(swept.newItems - 6 + 2)
    expect(after.seenItems).toBe(swept.seenItems)
    expect(after.requests).toBe(swept.requests)
    expect(after.lastEventId).toBe(Math.max(...again.map((e) => e.id)))
  })

  it('tolerates a source nobody configured and keeps the log short', () => {
    let s = applyEvent(initialState(['bea']), { ...ev('source-start', 'cnbc-top'), source: 'surprise' })
    expect(s.order).toEqual(['bea', 'surprise'])
    expect(s.sources.surprise!.status).toBe('reading')
    const req = run.events.find((e) => e.kind === 'request')!
    for (let i = 0; i < LOG_LIMIT + 30; i++) s = applyEvent(s, { ...req, id: 5000 + i })
    expect(s.log).toHaveLength(LOG_LIMIT)
    expect(s.log[s.log.length - 1]!.id).toBe(5000 + LOG_LIMIT + 29)
  })

  it('treats a missing robots.txt as fine and a refusal as a warning', () => {
    expect(requestTone({ outcome: 'http-error', path: '/robots.txt', status: 404 })).toBe('dim')
    expect(requestTone({ outcome: 'http-error', path: '/feed.xml', status: 404 })).toBe('bad')
    expect(requestTone({ outcome: 'robots', path: '/x', status: null })).toBe('warn')
    expect(requestTone({ outcome: 'not-modified', path: '/x', status: 304 })).toBe('dim')
    expect(requestTone({ outcome: 'ok', path: '/x', status: 200 })).toBe('ok')
  })

  it('rests on demand and merges source lists', () => {
    const s = applyEvent(applyEvent(initialState(MOCK_SOURCES), run.events[0]!), ev('source-start', 'cnbc-top'))
    const r = atRest(s)
    expect(r).toMatchObject({ phase: 'rest', active: null, phaseSource: null })
    expect(atRest(r)).toBe(r)
    expect(mergeOrder(['a', 'b'], ['b', 'c'])).toEqual(['a', 'b', 'c'])
  })

  it('applying a fetch a second time changes nothing but the order of the log (a fetch the page held, read again live)', () => {
    const fetch = run.events.filter((e) => e.source === 'cnbc-top')
    const other = run.events.filter((e) => e.source === 'cnbc-economy')
    const once = applyAll(applyAll(initialState(MOCK_SOURCES), fetch), other)
    const twice = applyAll(once, fetch)
    expect(twice.sources['cnbc-top']).toEqual(once.sources['cnbc-top'])
    expect(twice).toMatchObject({ requests: once.requests, seenItems: once.seenItems, newItems: once.newItems })
    // Each event is listed once (the rows are keyed by event id); the fetch read again is at the end.
    expect(twice.log.length).toBe(once.log.length)
    expect(new Set(twice.log.map((l) => l.id)).size).toBe(twice.log.length)
    expect(twice.log.at(-1)!.id).toBe(fetch.at(-1)!.id)
  })

  it('sums up a crawl in one sentence', () => {
    const swept = applyAll(initialState(MOCK_SOURCES), sweepEvents, lastOk)
    expect(summarize(swept, false)).toBe(`Crawl finished. 42 of 44 sources ok, 1 failed, 1 blocked, ${swept.seenItems} items read, ${swept.newItems} new.`)
    const mid = applyEvent(initialState(MOCK_SOURCES), ev('source-start', 'cnbc-top'))
    expect(summarize(mid, true)).toBe('Crawl in progress. Reading cnbc-top. 0 of 44 sources done, 0 items read, 0 new so far.')
  })
})
