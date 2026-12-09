// The show: real crawl events, played at a calm pace. A crawl may take two seconds or four minutes;
// the spider always takes its time. Fetches wait in a queue as "visits" (one source, one fetch); the
// spider walks to a family's cluster, reads every queued source of that family there, and moves on.
// Nothing is skipped to catch up. One table of times (PACE) drives everything; the speed control
// scales the clock that feeds it. Pure logic: no geometry, no DOM.

import type { CrawlEvent, CrawlSweep } from '../types'
import { isNotDue } from './crawl'
import { FAMILIES, familyOf } from './families'
import { clamp } from './rng'

/**
 * Show time per real time at speed 1x. The whole show (walk, read, jump, tags, camera) runs on one
 * clock, and that clock runs this much faster than the times below say: they are the first pace, which
 * proved a third too slow. So at 1x a 3000 ms walk takes 2000 ms on the wall.
 */
export const PACE_RATE = 1.5

/** Times in ms of show time (divide by PACE_RATE for real time at speed 1x). */
export const PACE = {
  /** Walking from one cluster to the next (scaled a little by the distance). */
  travel: 3000,
  /** Legs settling on a cluster before the first source is read. */
  settle: 650,
  /** A stay: base + per source, kept between min and max. */
  readBase: 3000,
  readPerSource: 760,
  readMin: 5500,
  readMax: 13000,
  /** One tag chip at most every... */
  tagEvery: 700,
  /** One leg re-plants every... */
  replant: 400,
  /** Leaving: the rear legs hold on this long, then let go one by one over `release`. */
  latch: 900,
  release: 1000,
  /** A foot stays on a bubble this long after its source is read. */
  linger: 800,
  /** Pause on the last cluster before the show ends. */
  lastLook: 1200,
  /** Rest before a looping sweep starts over. */
  loopHold: 3200,
  /** A tag chip's life next to the spider. */
  tagLife: 3600,
} as const

/** Visits kept waiting; older ones beyond this are applied without a show and counted as overflow. */
export const QUEUE_CAP = 64
export const MAX_PER_STAY = 18

export type Tone = 'flag' | 'number' | 'ticker' | 'plain' | 'bad' | 'dim'
export type TagLabel = { label: string; tone: Tone }
/** Up to `count` chip labels for a source ("NVDA · ticker", "CPI · calendar"), best first. */
export type Tagger = (source: string, count: number) => TagLabel[]

/** One real fetch of one source: its source-start, its requests and its source-end. */
export type Visit = {
  source: string
  /** The cluster the source sits in: its family's id, or the scene's id for a part of a split family. */
  family: string
  events: CrawlEvent[]
  end: CrawlEvent
  /** Items of the source's last good read (from the sweep; a 304 has none of its own). */
  lastOkItems: number | null
}

export type Kinds = Record<string, string | undefined>

export const visitItems = (v: Visit) => (v.end.outcome === 'ok' ? v.end.items_seen : Math.max(v.end.items_seen, v.lastOkItems ?? 0))

/** The last full sweep as visits. */
export function visitsFromSweep(sweep: CrawlSweep | null | undefined, kinds: Kinds = {}): Visit[] {
  const out: Visit[] = []
  for (const s of sweep?.sources ?? []) {
    const end = [...s.events].reverse().find((e) => e.kind === 'source-end')
    if (!end || isNotDue(end)) continue
    out.push({ source: s.source, family: familyOf(s.source, kinds[s.source]), events: s.events, end, lastOkItems: s.last_ok_items })
  }
  return out
}

export type Sorted = {
  /** Real fetches, in the order they ended. */
  visits: Visit[]
  /** Everything else, to apply at once: run-start / run-end and the "not due" skips. */
  instant: CrawlEvent[]
  /** Events of sources that have started but not ended yet. */
  open: CrawlEvent[]
}

/** Split a run's events (or a batch of live ones, after `open` from the last batch) into visits. */
export function sortEvents(events: CrawlEvent[], kinds: Kinds = {}, open: CrawlEvent[] = []): Sorted {
  const pending = new Map<string, CrawlEvent[]>()
  const add = (e: CrawlEvent) => {
    const key = `${e.run_id}|${e.source}`
    const list = pending.get(key) ?? []
    if (e.kind === 'source-start') list.length = 0
    list.push(e)
    pending.set(key, list)
    return key
  }
  for (const e of open) add(e)
  const visits: Visit[] = []
  const instant: CrawlEvent[] = []
  for (const e of events) {
    if (e.kind === 'run-start' || e.kind === 'run-end' || !e.source) {
      instant.push(e)
      continue
    }
    const key = add(e)
    if (e.kind !== 'source-end') continue
    const group = pending.get(key) ?? [e]
    pending.delete(key)
    if (isNotDue(e)) instant.push(...group)
    else visits.push({ source: e.source, family: familyOf(e.source, kinds[e.source]), events: group, end: e, lastOkItems: null })
  }
  return { visits, instant, open: [...pending.values()].flat().sort((a, b) => a.id - b.id) }
}

const FAMILY_RANK = new Map<string, number>(FAMILIES.map((f, i) => [f.id, i]))

/**
 * A sweep in travelling order: cluster by cluster, oldest fetch first inside a cluster. `rank` gives
 * a cluster's place in the round (the scene passes the galaxy's tour); without it, table order.
 */
export function sweepOrder(visits: Visit[], rank: (cluster: string) => number = (id) => FAMILY_RANK.get(id) ?? 99): Visit[] {
  return [...visits].sort((a, b) => rank(a.family) - rank(b.family) || Date.parse(a.end.ts) - Date.parse(b.end.ts) || a.end.id - b.end.id)
}

// ------------------------------------------------------------------ one stay

export type Cue =
  /** A leg reaches for the source's bubble. */
  | { at: number; kind: 'touch'; source: string }
  /** A crawl event becomes visible (state, log, counters). */
  | { at: number; kind: 'event'; event: CrawlEvent; visit: Visit }
  | { at: number; kind: 'tag'; source: string; label: string; tone: Tone }
  /** The leg may leave the bubble. */
  | { at: number; kind: 'release'; source: string }

export type StayPlan = {
  family: string
  visits: Visit[]
  /** Length of the stay, ms. */
  readMs: number
  /** Sorted by time (ms from arrival). */
  cues: Cue[]
  /** Items the stay reads in total. */
  items: number
}

/** A few words for a skip or failure reason ('not due', 'robots.txt', 'HTTP 403'). */
export function shortReason(reason: string | null | undefined): string {
  if (!reason) return 'see log'
  if (reason.startsWith('min-interval')) return 'not due'
  if (reason.startsWith('robots')) return 'robots.txt'
  const http = /HTTP (\d{3})/.exec(reason)
  if (http) return `HTTP ${http[1]}`
  if (/timeout/i.test(reason)) return 'timeout'
  if (/key/i.test(reason)) return 'no key'
  return reason.length > 16 ? `${reason.slice(0, 15)}…` : reason
}

/** The chips one visit pops: what the source carries, or why it carries nothing. */
export function visitTags(v: Visit, tagger: Tagger, allowance: number): TagLabel[] {
  const e = v.end
  if (e.outcome === 'failed') return [{ label: `${shortReason(e.reason)} · failed`, tone: 'bad' }]
  if (e.outcome === 'skipped') return [{ label: `${shortReason(e.reason)} · blocked`, tone: 'dim' }]
  if (e.outcome === 'not-modified') return [{ label: 'unchanged · 304', tone: 'dim' }]
  const room = Math.max(1, allowance)
  const labels = tagger(v.source, room).slice(0, room)
  if (labels.length === 0) return [{ label: e.items_new > 0 ? `${e.items_new} new · ${v.source}` : `${e.items_seen} items · ${v.source}`, tone: 'plain' }]
  const more = e.items_seen - labels.length
  if (room >= 2 && labels.length === room && more > 0) labels[room - 1] = { label: `+${more + 1} more`, tone: 'dim' }
  return labels
}

/** How long the spider stays on a cluster to read `n` sources. */
export function readMs(n: number): number {
  return clamp(PACE.readBase + PACE.readPerSource * n, PACE.readMin, PACE.readMax)
}

/** Time a stay: every source gets a slot; its events spread over the slot; tags never come faster than PACE.tagEvery. */
export function planStay(family: string, visits: Visit[], tagger: Tagger): StayPlan {
  const n = Math.max(1, visits.length)
  const base = readMs(visits.length)
  const slot = (base - PACE.settle - 500) / n
  const allowance = Math.max(1, Math.floor((base - PACE.settle) / PACE.tagEvery / n))
  const cues: Cue[] = []
  let tagAt = -Infinity
  let last = 0
  visits.forEach((v, i) => {
    const t0 = PACE.settle + i * slot
    const t1 = t0 + slot * 0.86
    cues.push({ at: t0, kind: 'touch', source: v.source })
    const inner = v.events.filter((e) => e !== v.end && e.kind !== 'source-start')
    for (const e of v.events) {
      if (e.kind === 'source-start') cues.push({ at: t0, kind: 'event', event: e, visit: v })
    }
    inner.forEach((e, k) => cues.push({ at: t0 + ((k + 1) / (inner.length + 1)) * (t1 - t0), kind: 'event', event: e, visit: v }))
    cues.push({ at: t1, kind: 'event', event: v.end, visit: v })
    let lastTag = t1
    for (const tag of visitTags(v, tagger, allowance)) {
      tagAt = Math.max(t1 + 40, tagAt + PACE.tagEvery)
      lastTag = tagAt
      cues.push({ at: tagAt, kind: 'tag', source: v.source, label: tag.label, tone: tag.tone })
    }
    const release = Math.max(t1 + PACE.linger, lastTag + 250)
    cues.push({ at: release, kind: 'release', source: v.source })
    last = Math.max(last, release)
  })
  cues.sort((a, b) => a.at - b.at)
  return { family, visits, readMs: Math.max(base, last + 300), cues, items: visits.reduce((s, v) => s + visitItems(v), 0) }
}

/** Walking time for a distance in world px. */
export function travelMs(distance: number): number {
  return PACE.travel * clamp(Math.sqrt(Math.max(0, distance) / 520), 0.85, 1.4)
}

// ------------------------------------------------------------------ the director

export type ShowPhase =
  /** Nothing to do. */
  | 'rest'
  /** On the way to a cluster. */
  | 'travel'
  /** On a cluster, reading its sources. */
  | 'read'
  /** A last look at the cluster after the queue ran dry. */
  | 'linger'
  /** The show is ending: the camera pulls back to the whole galaxy. */
  | 'home'

export type Show = {
  phase: ShowPhase
  /** Ms into the phase, and its length. */
  t: number
  dur: number
  /** The cluster the spider reads (null: on the way, or at rest). */
  at: string | null
  /** Where the current move started (null: from rest). */
  from: string | null
  /** Where it walks to, or what it reads. */
  to: string | null
  plan: StayPlan | null
  /** Next cue of the plan. */
  cursor: number
  queue: Visit[]
  /** Visits played since the queue was last empty at rest. */
  played: number
  /** Visits applied without a show because the queue was full. */
  overflow: number
}

export const newShow = (): Show => ({ phase: 'rest', t: 0, dur: 0, at: null, from: null, to: null, plan: null, cursor: 0, queue: [], played: 0, overflow: 0 })

export type ShowHost = {
  tagger: Tagger
  /** Time of a move between two clusters (from null: from rest; to null: the end of the show), ms at speed 1. */
  travelMs(from: string | null, to: string | null): number
  cue(cue: Cue): void
  depart(from: string | null, to: string | null, ms: number): void
  arrive(at: string | null): void
  /** Home again with an empty queue. */
  idle(): void
}

/** Queue visits. Returns the ones that no longer fit (oldest first): apply those without a show. */
export function enqueue(show: Show, visits: Visit[]): Visit[] {
  show.queue.push(...visits)
  const extra = show.queue.length - QUEUE_CAP
  if (extra <= 0) return []
  show.overflow += extra
  return show.queue.splice(0, extra)
}

/** The next stay: the family of the first waiting visit, and every waiting visit of that family. */
export function takeStay(queue: Visit[]): Visit[] {
  const first = queue[0]
  if (!first) return []
  const taken: Visit[] = []
  for (let i = 0; i < queue.length && taken.length < MAX_PER_STAY; ) {
    const v = queue[i] as Visit
    if (v.family === first.family) {
      taken.push(v)
      queue.splice(i, 1)
    } else i++
  }
  return taken
}

function begin(show: Show, host: ShowHost): boolean {
  const visits = takeStay(show.queue)
  if (visits.length === 0) return false
  const family = (visits[0] as Visit).family
  show.plan = planStay(family, visits, host.tagger)
  show.cursor = 0
  show.t = 0
  if (show.at === family) {
    // More to read where it already stands (live visits that came in later).
    show.phase = 'read'
    show.dur = show.plan.readMs
    show.to = family
    return true
  }
  show.from = show.at
  show.to = family
  show.phase = 'travel'
  show.dur = host.travelMs(show.at, family)
  show.at = null
  host.depart(show.from, family, show.dur)
  return true
}

/** Advance the show by `dt` ms of show time. Cues and walks are reported to the host as they happen. */
export function stepShow(show: Show, dt: number, host: ShowHost): void {
  let left = Math.max(0, dt)
  for (let guard = 0; guard < 8; guard++) {
    if (show.phase === 'rest') {
      if (!begin(show, host)) return
      continue
    }
    const room = show.dur - show.t
    const step = Math.min(left, Math.max(0, room))
    show.t += step
    left -= step
    if (show.phase === 'read' && show.plan) {
      const cues = show.plan.cues
      while (show.cursor < cues.length && (cues[show.cursor] as Cue).at <= show.t) host.cue(cues[show.cursor++] as Cue)
    }
    if (show.t < show.dur) return
    switch (show.phase) {
      case 'travel':
        show.phase = 'read'
        show.at = show.to
        show.t = 0
        show.dur = show.plan?.readMs ?? 0
        host.arrive(show.at)
        break
      case 'read':
        show.played += show.plan?.visits.length ?? 0
        show.plan = null
        if (!begin(show, host)) {
          show.phase = 'linger'
          show.t = 0
          show.dur = PACE.lastLook
        }
        break
      case 'linger':
        if (!begin(show, host)) {
          show.from = show.at
          show.to = null
          show.phase = 'home'
          show.t = 0
          show.dur = host.travelMs(show.at, null)
          show.at = null
          host.depart(show.from, null, show.dur)
        }
        break
      case 'home':
        show.phase = 'rest'
        show.t = 0
        show.dur = 0
        show.from = null
        host.arrive(null)
        if (show.queue.length === 0) {
          show.played = 0
          host.idle()
          return
        }
        break
    }
    if (left <= 0 && show.phase !== 'rest') return
  }
}

/** Drop everything still waiting or half played; returns the events not shown yet, in order. */
export function drain(show: Show): CrawlEvent[] {
  const out: CrawlEvent[] = []
  if (show.plan) {
    for (let i = show.cursor; i < show.plan.cues.length; i++) {
      const cue = show.plan.cues[i] as Cue
      if (cue.kind === 'event') out.push(cue.event)
    }
  }
  for (const v of show.queue) out.push(...v.events)
  show.queue = []
  show.plan = null
  show.cursor = 0
  // A stay with nothing left to read ends now; a walk under way still arrives.
  if (show.phase === 'read') show.dur = show.t
  return out
}

/** Length of a whole show for these visits (walks included), ms at speed 1. For tests. */
export function showLength(visits: Visit[], tagger: Tagger, walk: (from: string | null, to: string | null) => number): number {
  const show = newShow()
  enqueue(show, visits)
  let total = 0
  let done = false
  const host: ShowHost = { tagger, travelMs: walk, cue: () => {}, depart: () => {}, arrive: () => {}, idle: () => (done = true) }
  for (let i = 0; i < 1_000_000 && !done; i++) {
    stepShow(show, 50, host)
    total += 50
  }
  return total
}
