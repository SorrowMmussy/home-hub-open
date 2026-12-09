// The scene: crawl state + show + galaxy + camera + the creature of the chosen style, in one plain
// object the canvas draws and React subscribes to (useSyncExternalStore). No DOM: the stage component
// feeds it time and size. Everything here is shared by every spider style; the creature itself (how it
// looks, how it travels and reads) is a variant (../variants), told what the show does through
// `ShowState` and its events.
//
// Two views of the same crawl log:
//   sweep  - per source, its most recent real fetch (the default: every source shows what it last read);
//   latest - only the newest run (most sources are "not due" in a 5-minute run).
// Either way the spider plays the fetches at show pace (show.ts). Live events join the queue: the
// fetches a running crawl has finished (also the ones from before the page opened) are played one
// by one, and while a crawl has nothing to show (a slow source, nothing due) the sweep goes on.

import type { CrawlEvent, CrawlLive, CrawlRun, CrawlSweep } from '../types'
import { plainSpider } from '../variants/plain'
import type { Creature, Foothold, Move, ShowEvent, ShowState, SpiderContext, SpiderVariant } from '../variants/types'
import { cameraAt, cameraSettled, cameraView, clusterZoom, frameCluster, frameTravel, overviewView, snapCamera, stepCamera, type Box, type Camera } from './camera'
import { buildCloud, dotsPerCluster, nearestDot, type Cloud } from './cloud'
import { applyAll, applyEvent, atRest, initialState, itemsOf, mergeOrder, type CrawlState, type SourceState } from './crawl'
import { groupClusters } from './families'
import { COMPACT_WIDTH, clusterRadius, layoutWorld, routeBetween, type Bubble, type Cluster, type ClusterId, type Point, type View, type Viewport, type World } from './layout'
import { clamp } from './rng'
import { PACE, PACE_RATE, drain, enqueue, newShow, sortEvents, stepShow, sweepOrder, travelMs, visitItems, visitsFromSweep, type Cue, type Kinds, type Show, type ShowHost, type ShowPhase, type Tagger, type Tone, type Visit } from './show'

export type Mode = 'idle' | 'replay' | 'live'
export type ViewMode = 'sweep' | 'latest'
export const SPEEDS = [0.5, 1, 2] as const

export type Snapshot = {
  state: CrawlState
  mode: Mode
  view: ViewMode
  loop: boolean
  speed: number
  /** There is something to replay in this view. */
  hasData: boolean
  /** The cluster the spider reads or travels to (its id), and that cluster's label. */
  family: ClusterId | null
  label: string | null
  phase: ShowPhase
  /** Fetches waiting for their turn, and how many were applied without a show (queue full). */
  waiting: number
  overflow: number
}

/** A tag chip: it pops out of a source bubble and joins the stack next to the spider. */
export type Pop = { id: number; source: string; label: string; tone: Tone; born: number; x: number; y: number }

/** Items arriving from a source: pulses run out along the cluster's threads (and a creature may show them its own way). */
export type Spark = { id: number; source: string; count: number; born: number }

/** When a bubble was touched and let go (show clock, ms); drives its glow. */
export type Touch = { on: number; off: number | null }

export type FamilyStats = {
  sources: number
  /** Sources with a result in the current picture. */
  done: number
  failed: number
  /** Items read so far, and the items this playthrough will have read when it is through. */
  items: number
  itemsTotal: number
}

/**
 * The newest event the loaded picture has taken in: /crawl/live is followed from here. That is the
 * end of the newest run as loaded. The sweep is a second request and may already hold later fetches
 * of a crawl that is running; those still have to come through the live feed to be played (their
 * source-start is waiting in the run), so they do not move the cursor.
 */
export function liveCursor(sweep: CrawlSweep | null | undefined, run: CrawlRun | null | undefined): number {
  let max = 0
  for (const e of run?.events ?? []) max = Math.max(max, e.id)
  if (max > 0) return max
  for (const s of sweep?.sources ?? []) for (const e of s.events) max = Math.max(max, e.id)
  return max
}

export const NO_VIEWPORT: Viewport = { width: 960, height: 600, top: 0, right: 0 }
const POP_LIMIT = 9
const SPARK_LIFE = 1100
/** The end of a show: the creature stays where it is and the camera starts to pull back, ms. */
const HOME_MS = 900
/** A move inside one cluster (the first source of a show on the cluster the creature rests on), ms. */
const SHUFFLE_MS = 1100
/** A bubble lights without the creature on it when it did not get there in this time, ms. */
const TOUCH_PATIENCE = 900
const BOX: Box = { minX: 0, minY: 0, maxX: 0, maxY: 0 }
const noTags: Tagger = () => []
const FINAL = new Set<SourceState['status']>(['ok', 'not-modified', 'failed', 'skipped', 'not-due'])

export class SpiderScene {
  state: CrawlState
  show: Show = newShow()
  /** Show clock in ms: moves with the speed control, stops while hidden or paused. */
  clock = 0
  /** Real seconds of animation (breathing, twinkles). */
  time = 0
  reduced: boolean
  paused = false
  speed = 1
  loop: boolean
  view: ViewMode = 'sweep'
  world: World
  viewport: Viewport
  camera: Camera
  /** The spider style in use and its creature. */
  variant: SpiderVariant
  creature: Creature
  clouds = new Map<ClusterId, Cloud>()
  pops: Pop[] = []
  sparks: Spark[] = []
  touches = new Map<string, Touch>()
  /** A source to point out (hovered or focused in the table). */
  highlight: string | null = null
  /** The source bubble the spider is attending to. */
  reading: string | null = null
  /** Changes when the world is laid out again (the renderer drops its caches). */
  worldVersion = 0

  private playing: 'replay' | 'live' | null = null
  private tagger: Tagger = noTags
  private configured: string[] = []
  private kinds: Kinds = {}
  private sweepVisits: Visit[] = []
  private runEvents: CrawlEvent[] = []
  private open: CrawlEvent[] = []
  private pendingEnd: CrawlEvent | null = null
  private expected = new Map<string, number>()
  /** The move under way, and the one just planned for the show (show.ts asks for its time, then starts it). */
  private move: Move | null = null
  private planned: Move | null = null
  /** The cluster the creature is on, or was on last (index into the world's clusters). */
  private here = 0
  /** Script time of the creature's update per frame, ms (smoothed): for the perf probe. */
  creatureMs = 0
  /** What the creature has not been told yet. */
  private events: ShowEvent[] = []
  private telling = false
  /** Sources whose bubble waits for the creature, with the show clock of the request. */
  private waiting = new Map<string, number>()
  /** The cluster of every source, and every cluster's place in the sweep's round. */
  private keys = new Map<string, ClusterId>()
  private rank = new Map<ClusterId, number>()
  /** Items per source as the last sweep had them (they set the clusters' sizes). */
  private weights: Record<string, number> = {}
  private hasData = false
  private frames = new Map<ClusterId, View>()
  private loopAt: number | null = null
  private peek: { family: ClusterId; until: number } | null = null
  private seq = 0
  /** Newest event id already taken in (live events at or below it are repeats). */
  private seenId = 0
  private dots = 0
  private listeners = new Set<() => void>()
  private snap: Snapshot
  private target: View = { x: 0, y: 0, zoom: 1 }
  private readonly host: ShowHost
  private readonly ctx: SpiderContext
  private readonly told: ShowState

  constructor(order: string[], options: { reduced?: boolean; loop?: boolean; width?: number; height?: number; variant?: SpiderVariant } = {}) {
    this.configured = [...order]
    this.reduced = options.reduced ?? false
    this.loop = options.loop ?? false
    this.state = initialState(order)
    this.viewport = { ...NO_VIEWPORT, width: options.width ?? NO_VIEWPORT.width, height: options.height ?? NO_VIEWPORT.height }
    this.world = this.layout()
    this.camera = cameraAt(overviewView(this.world, this.viewport))
    this.host = {
      tagger: (source, count) => this.tagger(source, count),
      travelMs: (from, to) => this.moveMs(from, to),
      cue: (cue) => this.onCue(cue),
      depart: (from, to) => this.onDepart(from, to),
      arrive: (at) => this.onArrive(at),
      idle: () => this.onIdle(),
    }
    const start = () => this.homeSpot()
    this.ctx = {
      world: () => this.world,
      viewport: () => this.viewport,
      ground: (x, y, out) => this.foothold(x, y, out),
      touched: (source) => this.onTouched(source),
      seed: 7,
      get start() {
        return start()
      },
    }
    this.told = { phase: 'rest', t: 0, dur: 0, clock: 0, time: 0, move: null, cluster: null, reading: null, stay: [], events: this.events, world: this.world }
    this.rebuildClouds()
    this.variant = options.variant ?? plainSpider
    this.creature = this.variant.createSpider(this.ctx)
    this.placeHome()
    this.targetView()
    this.snap = this.makeSnapshot()
  }

  // ---------------------------------------------------------------- the creature

  /**
   * Change the spider style. The new creature stands where the old one was heading (the cluster it
   * was on or travelling to) and picks the show up from there.
   */
  setVariant(variant: SpiderVariant): void {
    if (variant === this.variant) return
    this.variant = variant
    this.creature = variant.createSpider(this.ctx)
    this.frames.clear()
    this.events.length = 0
    this.waiting.clear()
    const show = this.show
    const target = show.phase === 'travel' ? this.cluster(show.to) : undefined
    if (target) this.here = target.index
    this.move = null
    const at = this.world.clusters[this.here]
    this.placeAt(at ? at.x : 0, at ? at.y : 0)
    if (at && (show.phase === 'read' || show.phase === 'linger')) {
      this.events.push({ kind: 'arrive', cluster: at })
      const hit = this.reading ? this.bubbleOf(this.reading) : null
      if (hit && this.reading) this.events.push({ kind: 'touch', source: this.reading, bubble: hit.bubble, cluster: hit.cluster, next: this.bubbleAfter(this.reading) })
    }
    this.tell(0)
    if (!this.instant()) snapCamera(this.camera, this.targetView())
  }

  /** Hand the creature what happened and `dt` seconds of show time. */
  private tell(dt: number): void {
    if (this.telling) return
    const show = this.show
    const s = this.told
    s.phase = show.phase
    s.t = show.t
    s.dur = show.dur
    s.clock = this.clock
    s.time = this.time
    s.move = show.phase === 'travel' ? this.move : null
    s.cluster = this.world.clusters[this.here] ?? null
    const hit = this.reading ? this.bubbleOf(this.reading) : null
    s.reading = hit && this.reading ? { source: this.reading, bubble: hit.bubble } : null
    s.stay.length = 0
    if (show.phase === 'read' && show.plan) {
      for (const v of show.plan.visits) {
        const b = this.bubbleOf(v.source)
        if (b) s.stay.push(b.bubble)
      }
    }
    s.world = this.world
    this.telling = true
    const t0 = performance.now()
    try {
      this.creature.update(dt, s)
    } finally {
      if (dt > 0) this.creatureMs += (performance.now() - t0 - this.creatureMs) * 0.05
      this.telling = false
      this.events.length = 0
    }
  }

  /** Put the creature somewhere at once (no animation). */
  private placeAt(x: number, y: number): void {
    this.events.push({ kind: 'place', x, y, cluster: this.world.clusters[this.here] ?? null })
    this.tell(0)
  }

  /** Where a show starts: the middle of the first cluster of the round. */
  private homeSpot(): Point {
    const c = this.world.clusters[this.world.tour[0] ?? 0]
    return c ? { x: c.x, y: c.y } : { x: 0, y: 0 }
  }

  private placeHome(): void {
    this.here = this.world.tour[0] ?? 0
    this.move = null
    const p = this.homeSpot()
    this.placeAt(p.x, p.y)
  }

  /** The creature says it has reached a source's bubble: the bubble lights now. */
  private onTouched(source: string): void {
    if (!this.waiting.has(source)) return
    this.waiting.delete(source)
    this.touches.set(source, { on: this.clock, off: null })
  }

  /** Lay the clusters out (the sources, their kinds, the items they hold and the stage's shape decide). */
  private layout(): World {
    const world = layoutWorld(groupClusters(this.state.order, this.kinds), this.aspect(), this.weights)
    this.keys.clear()
    this.rank.clear()
    for (const c of world.clusters) for (const name of c.sources) this.keys.set(name, c.id)
    world.tour.forEach((index, place) => this.rank.set((world.clusters[index] as Cluster).id, place))
    return world
  }

  /** Visits carry the id of the cluster their source sits in (a family may be several clusters). */
  private keyed<T extends Visit>(visits: T[]): T[] {
    for (const v of visits) v.family = this.keys.get(v.source) ?? v.family
    return visits
  }

  // ---------------------------------------------------------------- React glue

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }

  getSnapshot = (): Snapshot => this.snap

  private mode(): Mode {
    return this.playing ?? 'idle'
  }

  private makeSnapshot(): Snapshot {
    return {
      state: this.state,
      mode: this.mode(),
      view: this.view,
      loop: this.loop,
      speed: this.speed,
      hasData: this.hasData,
      family: this.show.to ?? this.show.at,
      label: this.cluster(this.show.to ?? this.show.at)?.label ?? null,
      phase: this.show.phase,
      waiting: this.show.queue.length,
      overflow: this.show.overflow,
    }
  }

  private emit(): void {
    // Whatever was decided outside a frame (a load, a skip, reduced motion) reaches the creature now.
    if (this.events.length > 0) this.tell(0)
    const s = this.snap
    const show = this.show
    if (
      s.state === this.state &&
      s.mode === this.mode() &&
      s.view === this.view &&
      s.loop === this.loop &&
      s.speed === this.speed &&
      s.hasData === this.hasData &&
      s.family === (show.to ?? show.at) &&
      s.phase === show.phase &&
      s.waiting === show.queue.length &&
      s.overflow === show.overflow
    )
      return
    this.snap = this.makeSnapshot()
    for (const l of this.listeners) l()
  }

  // ---------------------------------------------------------------- inputs

  setTagger(tagger: Tagger): void {
    this.tagger = tagger
  }

  /** The enabled sources (from /sources), with their kind (news / calendar). */
  setSources(sources: { name: string; kind?: string }[]): void {
    const names = sources.map((s) => s.name)
    // The same sources again (the panels reload them after every crawl): the galaxy stays as it is.
    // Laying it out again would move the spider in the middle of a jump.
    if (names.join('|') === this.configured.join('|') && sources.every((s) => this.kinds[s.name] === s.kind)) return
    this.configured = names
    this.kinds = Object.fromEntries(sources.map((s) => [s.name, s.kind]))
    const merged = mergeOrder(this.configured, this.state.order)
    if (merged.join('|') !== this.state.order.join('|')) {
      const fresh = initialState(merged)
      this.state = { ...this.state, order: merged, sources: { ...fresh.sources, ...this.state.sources }, version: this.state.version + 1 }
    }
    this.relayout()
    this.emit()
  }

  setReduced(reduced: boolean): void {
    if (this.reduced === reduced) return
    this.reduced = reduced
    if (reduced) this.finishNow()
    this.emit()
  }

  /** Paused by the user: the picture freezes; the show goes on from there when resumed. */
  setPaused(paused: boolean): void {
    this.paused = paused
  }

  setLoop(loop: boolean): void {
    this.loop = loop
    if (!loop) this.loopAt = null
    else if (this.playing === null && this.viewVisits().length > 0 && !this.reduced) this.loopAt = this.clock + PACE.loopHold
    this.emit()
  }

  setSpeed(speed: number): void {
    this.speed = clamp(speed, 0.25, 4)
    this.emit()
  }

  setHighlight(source: string | null): void {
    this.highlight = source
  }

  /** Look at one family for a few seconds (only while the spider rests). */
  peekAt(family: ClusterId | null): void {
    this.peek = family ? { family, until: this.time + 7 } : null
  }

  /**
   * The crawl log as loaded: the last full sweep and the newest run. The current view is replayed
   * once (`autoplay`) or shown. A crawl that is running goes first: what it has fetched so far is
   * played right away, on top of the sweep, and the rest joins the queue as it arrives. If it has
   * fetched nothing yet (nothing was due so far, or its first source is slow), the sweep is replayed
   * meanwhile, as long as there is one: the spider never waits for a crawl.
   */
  load(sweep: CrawlSweep | null, run: CrawlRun | null, autoplay: boolean): void {
    this.sweepVisits = visitsFromSweep(sweep, this.kinds)
    this.runEvents = run ? [...run.events] : []
    this.seenId = liveCursor(sweep, run)
    this.open = []
    this.pendingEnd = null
    this.ensureOrder([...this.sweepVisits.map((v) => v.source), ...(run?.sources ?? [])])
    this.weigh()
    this.keyed(this.sweepVisits)
    if (run?.running) {
      const sorted = sortEvents(run.events, this.kinds)
      this.keyed(sorted.visits)
      this.open = sorted.open
      this.mergeIntoSweep(sorted.visits)
      this.hasData = this.viewVisits().length > 0
      if (this.instant() || sorted.visits.length > 0 || !this.hasData) {
        this.clearStage()
        this.resetShow()
        // The picture so far: the sweep. What this run has fetched waits for the spider to read it
        // (reduced motion: it is all there at once).
        const queued = new Set(this.instant() ? [] : sorted.visits.map((v) => v.source))
        const shown = this.sweepVisits.filter((v) => !queued.has(v.source))
        this.state = { ...this.finalState(shown, sorted.instant), running: true }
        this.playing = 'live'
        if (!this.instant()) this.queueLive(sorted.visits.map((v) => ({ ...v, lastOkItems: this.lastOk(v.source) })))
        this.emit()
        return
      }
    }
    this.hasData = this.viewVisits().length > 0
    this.start(autoplay)
  }

  setView(view: ViewMode): void {
    if (this.view === view) return
    this.view = view
    this.hasData = this.viewVisits().length > 0
    if (this.playing === 'live') {
      this.emit()
      return
    }
    this.start(true)
  }

  /** Replay the current view from the start (reduced motion: show its result at once). */
  replay(): void {
    if (this.playing === 'live') return
    this.start(true)
  }

  /** Stop the show and put everything that was still waiting on the page at once. */
  finishNow(): void {
    const rest = drain(this.show)
    this.state = applyAll(this.state, rest, (e) => ({ lastOkItems: this.lastOk(e.source) }))
    if (this.pendingEnd) this.state = applyEvent(this.state, this.pendingEnd)
    this.pendingEnd = null
    this.state = atRest(this.state)
    this.expected.clear()
    this.reading = null
    for (const t of this.touches.values()) t.off ??= this.clock
    this.waiting.clear()
    this.events.push({ kind: 'rest' })
    this.playing = null
    this.loopAt = null
    if (this.instant()) this.resetShow()
    this.emit()
  }

  /**
   * New events from /crawl/live. Real fetches join the queue (and end a replay: a real crawl beats
   * one); the rest (run-start, run-end, "not due" skips) applies at once. A batch without a fetch
   * never holds the show up: a replay of the sweep goes on, and so does the loop.
   */
  ingestLive(live: CrawlLive): void {
    const fresh = live.events.filter((e) => e.id > this.seenId)
    if (fresh.length === 0) return
    this.seenId = fresh.reduce((m, e) => Math.max(m, e.id), this.seenId)
    for (const e of fresh) {
      if (this.runEvents[0]?.run_id !== e.run_id) this.runEvents = []
      this.runEvents.push(e)
    }
    const sorted = sortEvents(fresh, this.kinds, this.open)
    this.open = sorted.open
    // The sweep is not changed by a batch without a fetch, so a replay of it plays on. (The newest
    // run is: in that view its replay ends here, as it does for a fetch.)
    if (this.playing === 'replay' && (sorted.visits.length > 0 || this.view === 'latest')) this.finishNow()
    this.ensureOrder(fresh.map((e) => e.source).filter(Boolean))
    this.keyed(sorted.visits)
    this.mergeIntoSweep(sorted.visits)
    this.hasData = this.viewVisits().length > 0
    if (this.playing === 'replay') {
      this.emit()
      return
    }
    // What gets no show does not move the step line either: that says what the spider is doing,
    // not which source the crawl has just left alone.
    const { phase, phaseSource, phaseHost, active } = this.state
    for (const e of sorted.instant) {
      if (e.kind === 'run-end') this.pendingEnd = e
      else {
        if (e.kind === 'run-start' && this.pendingEnd) {
          this.state = applyEvent(this.state, this.pendingEnd)
          this.pendingEnd = null
        }
        this.state = applyEvent(this.state, e)
      }
    }
    if (sorted.instant.length > 0) this.state = { ...this.state, phase, phaseSource, phaseHost, active }
    if (this.instant()) {
      this.state = applyAll(this.state, sorted.visits.flatMap((v) => v.events))
      if (this.pendingEnd) this.state = atRest(applyEvent(this.state, this.pendingEnd))
      this.pendingEnd = null
      this.playing = this.state.running ? 'live' : null
      this.emit()
      return
    }
    if (sorted.visits.length > 0) {
      this.queueLive(sorted.visits)
    } else if (this.show.phase === 'rest' && this.show.queue.length === 0) {
      // Home with nothing queued. The crawl's end, if this was it, is on the page now. Otherwise the
      // spider only waits for the crawl when this view has nothing at all to show yet; with a
      // sweep to show, the loop goes on.
      if (this.pendingEnd) this.onIdle()
      else if (!this.hasData) this.playing = this.state.running ? 'live' : null
      else if (this.playing === null && this.loop && this.loopAt === null) this.loopAt = this.clock + PACE.loopHold
    }
    this.emit()
  }

  /** Fetches of a running crawl take their turn in the show. */
  private queueLive(visits: Visit[]): void {
    if (visits.length === 0) return
    this.loopAt = null
    this.playing = 'live'
    for (const v of visits) this.expected.set(v.source, visitItems(v))
    const dropped = enqueue(this.show, visits)
    this.state = applyAll(this.state, dropped.flatMap((v) => v.events))
  }

  // ---------------------------------------------------------------- starting a playthrough

  /** Events apply at once and nothing walks: reduced motion. */
  instant(): boolean {
    return this.reduced
  }

  private viewVisits(): Visit[] {
    if (this.view === 'sweep') return sweepOrder(this.sweepVisits, (id) => this.rank.get(id) ?? 99)
    return this.keyed(sortEvents(this.runEvents, this.kinds).visits).map((v) => ({ ...v, lastOkItems: this.lastOk(v.source) }))
  }

  private lastOk(source: string): number | null {
    return this.sweepVisits.find((v) => v.source === source)?.lastOkItems ?? null
  }

  /** The picture when every visit has been played. */
  private finalState(visits: Visit[], instantEvents: CrawlEvent[] = []): CrawlState {
    let s: CrawlState = { ...initialState(this.state.order), version: this.state.version + 1 }
    s = applyAll(s, instantEvents)
    for (const v of visits) s = applyAll(s, v.events, () => ({ lastOkItems: v.lastOkItems }))
    return atRest({ ...s, running: false })
  }

  private start(animate: boolean): void {
    const visits = this.viewVisits()
    const sorted = this.view === 'latest' ? sortEvents(this.runEvents, this.kinds) : null
    const ends = sorted?.instant.filter((e) => e.kind === 'run-end') ?? []
    const first = sorted?.instant.filter((e) => e.kind !== 'run-end') ?? []
    this.clearStage()
    this.pendingEnd = null
    if (!animate || this.instant() || visits.length === 0) {
      this.state = this.finalState(visits, sorted?.instant ?? [])
      this.playing = null
      if (this.instant()) this.resetShow()
      else if (this.loop && visits.length > 0) this.loopAt = this.clock + PACE.loopHold
      this.emit()
      return
    }
    let base: CrawlState = { ...initialState(this.state.order), version: this.state.version + 1 }
    base = applyAll(base, first)
    this.state = { ...base, phase: 'plan', running: this.view === 'latest' }
    this.pendingEnd = ends[ends.length - 1] ?? null
    for (const v of visits) this.expected.set(v.source, visitItems(v))
    this.show.played = 0
    this.show.overflow = 0
    enqueue(this.show, visits)
    this.playing = 'replay'
    this.emit()
  }

  /** Drop what the last playthrough left on the stage: the queue, chips, glows, the creature's hold on bubbles. */
  private clearStage(): void {
    drain(this.show)
    this.pops = []
    this.sparks = []
    this.touches.clear()
    this.expected.clear()
    this.reading = null
    this.loopAt = null
    this.waiting.clear()
    this.events.push({ kind: 'rest' })
  }

  /** The spider where a show starts, standing still, the whole galaxy in view (no animation). */
  private resetShow(): void {
    this.show = newShow()
    this.pops = []
    this.sparks = []
    this.events.length = 0
    this.placeHome()
    snapCamera(this.camera, this.targetView())
  }

  /**
   * The items every source held in the last sweep set the clusters' sizes. They are taken in when a
   * crawl log is loaded (never in the middle of a show), and the galaxy is laid out again only if a
   * cluster's size really changes (sizes move in steps, so a few items more or less change nothing).
   */
  private weigh(): void {
    const weights: Record<string, number> = {}
    for (const v of this.sweepVisits) weights[v.source] = visitItems(v)
    this.weights = weights
    const changed = this.world.clusters.some((c) => clusterRadius(c.sources.length, c.sources.reduce((s, name) => s + (weights[name] ?? 0), 0)) !== c.r)
    if (changed) this.relayout()
  }

  private ensureOrder(names: string[]): void {
    const merged = mergeOrder(mergeOrder(this.configured, this.state.order), names)
    if (merged.length === this.state.order.length) return
    const fresh = initialState(merged)
    this.state = { ...this.state, order: merged, sources: { ...fresh.sources, ...this.state.sources }, version: this.state.version + 1 }
    this.relayout()
  }

  /** A fresh fetch replaces that source's entry in the sweep (so the next replay shows it). */
  private mergeIntoSweep(visits: Visit[]): void {
    for (const v of visits) {
      const old = this.sweepVisits.findIndex((x) => x.source === v.source)
      const lastOkItems = v.end.outcome === 'ok' ? v.end.items_seen : old >= 0 ? (this.sweepVisits[old] as Visit).lastOkItems : null
      const merged = { ...v, lastOkItems }
      if (old >= 0) this.sweepVisits[old] = merged
      else this.sweepVisits.push(merged)
    }
  }

  // ---------------------------------------------------------------- the show's callbacks

  private cluster(id: ClusterId | null): Cluster | undefined {
    return id ? this.world.clusters.find((c) => c.id === id) : undefined
  }

  bubbleOf(source: string): { cluster: Cluster; bubble: Bubble } | null {
    for (const cluster of this.world.clusters) {
      const bubble = cluster.bubbles.find((b) => b.name === source)
      if (bubble) return { cluster, bubble }
    }
    return null
  }

  /**
   * How long a move takes (show.ts asks before it starts one). To a cluster: the way there along the
   * threads of the neighbour graph, a usual time for every stretch of it, and whatever more the
   * creature says it needs (`planMove`). To nowhere (the show ends): a moment for the camera.
   */
  private moveMs(_from: ClusterId | null, to: ClusterId | null): number {
    const target = this.cluster(to)
    if (!target) return to ? SHUFFLE_MS : HOME_MS
    const move = this.planMove(target)
    this.planned = move
    return move.ms
  }

  private planMove(target: Cluster): Move {
    const clusters = this.world.clusters
    const from = clusters[this.here] ?? target
    const route = routeBetween(this.world, from.index, target.index).map((i) => clusters[i] as Cluster)
    const creature = this.creature
    const path: Point[] = [{ x: creature.x, y: creature.y }]
    for (let i = 1; i < route.length; i++) path.push({ x: (route[i] as Cluster).x, y: (route[i] as Cluster).y })
    // A move inside one cluster (the show starts on the cluster the creature rests on).
    const within = from === target
    if (within) path.push({ x: target.x, y: target.y })
    let ms = 0
    for (let i = 1; i < path.length; i++) ms += travelMs(Math.hypot((path[i] as Point).x - (path[i - 1] as Point).x, (path[i] as Point).y - (path[i - 1] as Point).y))
    if (within) ms = SHUFFLE_MS
    const first = this.show.plan?.visits[0]
    const move: Move = { path, clusters: within ? [from, target] : [from, ...route.slice(1)], first: first ? (this.bubbleOf(first.source)?.bubble ?? null) : null, ms }
    creature.planMove?.(move)
    // The creature may ask for more time and for its own spot in the cluster, not for less or for elsewhere.
    move.ms = Math.max(ms, Number.isFinite(move.ms) ? move.ms : ms)
    const end = move.path[move.path.length - 1] as Point
    const off = Math.hypot(end.x - target.x, end.y - target.y)
    if (!(off <= target.r)) {
      end.x = off > 0 ? target.x + ((end.x - target.x) / off) * target.r : target.x
      end.y = off > 0 ? target.y + ((end.y - target.y) / off) * target.r : target.y
    }
    return move
  }

  /** The bubble of the source the stay reads after `source`, if any. */
  private bubbleAfter(source: string): Bubble | null {
    const visits = this.show.plan?.visits ?? []
    const at = visits.findIndex((v) => v.source === source)
    const after = at >= 0 ? visits[at + 1] : undefined
    return after ? (this.bubbleOf(after.source)?.bubble ?? null) : null
  }

  private onDepart(_from: ClusterId | null, to: ClusterId | null): void {
    this.reading = null
    this.peek = null
    for (const t of this.touches.values()) t.off ??= this.clock
    this.waiting.clear()
    const target = this.cluster(to)
    if (!to) {
      // The show ends where the creature is: it rests there.
      this.move = null
      this.events.push({ kind: 'rest' })
      if (this.pendingEnd) {
        this.state = applyEvent(this.state, this.pendingEnd)
        this.pendingEnd = null
      }
      this.state = atRest(this.state)
      return
    }
    this.move = target ? (this.planned ?? this.planMove(target)) : null
    this.planned = null
    if (this.move) this.events.push({ kind: 'depart', move: this.move })
    // On its way to the next cluster: nothing is being read.
    this.state = { ...this.state, phase: 'fetch', phaseSource: null, phaseHost: null, active: null, version: this.state.version + 1 }
  }

  private onArrive(at: ClusterId | null): void {
    const cluster = this.cluster(at)
    this.move = null
    if (!cluster) return
    this.here = cluster.index
    this.events.push({ kind: 'arrive', cluster })
  }

  private onIdle(): void {
    if (this.pendingEnd) {
      this.state = applyEvent(this.state, this.pendingEnd)
      this.pendingEnd = null
    }
    this.state = atRest({ ...this.state, running: false })
    this.playing = null
    this.expected.clear()
    this.loopAt = this.loop && this.viewVisits().length > 0 ? this.clock + PACE.loopHold : null
  }

  private onCue(cue: Cue): void {
    switch (cue.kind) {
      case 'touch': {
        const hit = this.bubbleOf(cue.source)
        this.reading = cue.source
        if (!hit) {
          this.touches.set(cue.source, { on: this.clock, off: null })
          break
        }
        // The creature reaches for the bubble; it lights when the creature says it is there (or after a moment).
        this.events.push({ kind: 'touch', source: cue.source, bubble: hit.bubble, cluster: hit.cluster, next: this.bubbleAfter(cue.source) })
        this.waiting.set(cue.source, this.clock)
        break
      }
      case 'event': {
        this.state = applyEvent(this.state, cue.event, { lastOkItems: cue.visit.lastOkItems })
        if (cue.event.kind === 'source-end') {
          this.expected.delete(cue.event.source)
          const items = cue.event.items_seen
          const ok = cue.event.outcome === 'ok'
          this.events.push({ kind: 'read', source: cue.event.source, items: ok ? items : 0, ok })
          if (ok && items > 0) {
            this.sparks.push({ id: ++this.seq, source: cue.event.source, count: clamp(4 + Math.round(Math.sqrt(items) * 2), 5, 26), born: this.clock })
          }
        }
        break
      }
      case 'tag': {
        const hit = this.bubbleOf(cue.source)
        this.pops.push({ id: ++this.seq, source: cue.source, label: cue.label, tone: cue.tone, born: this.clock, x: hit?.bubble.x ?? this.creature.x, y: hit?.bubble.y ?? this.creature.y })
        if (this.pops.length > POP_LIMIT) this.pops.splice(0, this.pops.length - POP_LIMIT)
        break
      }
      case 'release': {
        this.events.push({ kind: 'release', source: cue.source })
        this.waiting.delete(cue.source)
        const t = this.touches.get(cue.source)
        if (t) t.off ??= this.clock
        else this.touches.set(cue.source, { on: this.clock - 400, off: this.clock })
        break
      }
    }
  }

  // ---------------------------------------------------------------- time and size

  /** Advance by `dtMs` of visible, unpaused time. Returns true when the crawl state changed. */
  tick(dtMs: number): boolean {
    const real = clamp(dtMs, 0, 100)
    const dt = real * this.speed * PACE_RATE
    this.time += real / 1000
    const before = this.state
    if (!this.instant()) {
      this.clock += dt
      if (this.loopAt !== null && this.clock >= this.loopAt && this.playing === null) {
        this.loopAt = null
        this.start(true)
      }
      stepShow(this.show, dt, this.host)
      // A bubble the creature did not get to in time lights anyway.
      if (this.waiting.size > 0) {
        for (const [source, since] of this.waiting) {
          if (this.clock - since < TOUCH_PATIENCE) continue
          this.waiting.delete(source)
          this.touches.set(source, { on: this.clock, off: null })
        }
      }
      this.tell(dt / 1000)
      while (this.pops.length > 0 && this.clock - (this.pops[0] as Pop).born >= PACE.tagLife) this.pops.shift()
      while (this.sparks.length > 0 && this.clock - (this.sparks[0] as Spark).born >= SPARK_LIFE) this.sparks.shift()
    }
    stepCamera(this.camera, this.targetView(), (real / 1000) * Math.max(1, this.speed) * PACE_RATE)
    this.emit()
    return this.state !== before
  }

  /** Where the camera wants to be right now. */
  targetView(out: View = this.target): View {
    const show = this.show
    const vp = this.viewport
    const focus = this.cluster(show.phase === 'travel' ? show.to : show.at)
    if (this.instant() || !focus || show.phase === 'home' || show.phase === 'rest') {
      const peeked = this.peek && this.time < this.peek.until && show.phase === 'rest' && !this.instant() ? this.cluster(this.peek.family) : undefined
      if (peeked) {
        out.x = peeked.x
        out.y = peeked.y
        out.zoom = clusterZoom(peeked, vp)
        return out
      }
      const o = overviewView(this.world, vp)
      out.x = o.x
      out.y = o.y
      out.zoom = o.zoom
      return out
    }
    const reach = this.creature.reach
    const end = this.move ? this.move.path[this.move.path.length - 1] : undefined
    if (show.phase !== 'travel' || !end) {
      const frame = this.frame(focus)
      out.x = frame.x
      out.y = frame.y
      out.zoom = frame.zoom
      return out
    }
    // A move: the camera eases to the view of the cluster the spider travels to, starting when the
    // move starts, so it has all but arrived when the spider gets going. That view is changed as
    // little as it takes to hold the creature as drawn and the place it will stand on: moved over,
    // or (a narrow stage, a long way) further out, closing in as the spider comes across.
    this.creature.bounds(BOX)
    BOX.minX = Math.min(BOX.minX, end.x - reach)
    BOX.minY = Math.min(BOX.minY, end.y - reach)
    BOX.maxX = Math.max(BOX.maxX, end.x + reach)
    BOX.maxY = Math.max(BOX.maxY, end.y + reach)
    return frameTravel(this.world, null, focus, vp, reach, BOX, out)
  }

  /** The box round the creature as it is drawn, world px. */
  spiderBox(out: Box = { minX: 0, minY: 0, maxX: 0, maxY: 0 }): Box {
    return this.creature.bounds(out)
  }

  /** The reading view of a cluster (camera.ts, frameCluster), worked out once per layout, stage size and style. */
  private frame(cluster: Cluster): View {
    let view = this.frames.get(cluster.id)
    if (!view) {
      view = frameCluster(this.world, cluster, this.viewport, this.creature.reach)
      this.frames.set(cluster.id, view)
    }
    return view
  }

  /** The zoom the reading view of a cluster has (the renderer sizes its sharp sprite for it). */
  frameZoom(cluster: Cluster): number {
    return this.frame(cluster).zoom
  }

  /** What the camera shows right now. */
  currentView(out: View = { x: 0, y: 0, zoom: 1 }): View {
    return cameraView(this.camera, out)
  }

  /** Bubble size follows the items a source holds (or is about to show in this playthrough). */
  itemsFor(source: string): number {
    return this.expected.get(source) ?? itemsOf(this.state.sources[source])
  }

  /**
   * Nothing is happening but the breathing: the spider rests, the camera has arrived, no chip or
   * particle is in flight. The stage then draws at 30 fps to save battery.
   */
  isCalm(): boolean {
    if (this.show.phase !== 'rest' || this.show.queue.length > 0) return false
    if (this.creature.still && !this.creature.still()) return false
    return this.pops.length === 0 && this.sparks.length === 0 && cameraSettled(this.camera, this.targetView())
  }

  resize(width: number, height: number, reserve: { top: number; right: number } = { top: 0, right: 0 }): void {
    const vp: Viewport = { width: Math.max(1, width), height: Math.max(1, height), top: clamp(reserve.top, 0, height * 0.3), right: clamp(reserve.right, 0, width * 0.4) }
    const old = this.viewport
    const same = (a: number, b: number) => Math.abs(a - b) < 0.5
    if (same(vp.width, old.width) && same(vp.height, old.height) && same(vp.top, old.top) && same(vp.right, old.right)) return
    this.viewport = vp
    this.frames.clear()
    if (Math.abs(this.aspect() - this.world.aspect) > 0.04 || this.dots !== dotsPerCluster(vp.width, Math.max(1, this.world.clusters.length))) this.relayout()
    else snapCamera(this.camera, this.targetView())
  }

  get compact(): boolean {
    return this.viewport.width < COMPACT_WIDTH
  }

  private aspect(): number {
    const vp = this.viewport
    const w = Math.max(1, vp.width - vp.right)
    const h = Math.max(1, vp.height - vp.top - 92)
    return Math.round(clamp(w / h, 0.6, 1.8) * 20) / 20
  }

  /** Lay the galaxy out again (the sources, their sizes or the stage's shape changed) and keep the spider on it. */
  private relayout(): void {
    const show = this.show
    const was = this.world.clusters[this.here]?.id ?? null
    this.world = this.layout()
    this.worldVersion++
    this.frames.clear()
    this.rebuildClouds()
    this.waiting.clear()
    this.keyed(this.sweepVisits)
    this.keyed(show.queue)
    if (show.plan) this.keyed(show.plan.visits)
    // Mid-move: the creature is put where it was going; the stay begins when the move's time is up.
    const at = (show.phase === 'travel' ? this.cluster(show.to) : undefined) ?? this.cluster(was) ?? this.world.clusters[this.world.tour[0] ?? 0]
    this.move = null
    this.planned = null
    this.here = at ? at.index : 0
    this.placeAt(at ? at.x : 0, at ? at.y : 0)
    snapCamera(this.camera, this.targetView())
  }

  private rebuildClouds(): void {
    const dots = dotsPerCluster(this.viewport.width, Math.max(1, this.world.clusters.length))
    if (dots !== this.dots) this.clouds.clear()
    this.dots = dots
    for (const c of this.world.clusters) if (!this.clouds.has(c.id)) this.clouds.set(c.id, buildCloud(c.id, dots))
  }

  /** Where a foot lands near (x, y): on a dot inside a cluster, on the spot itself in the open. */
  private foothold(x: number, y: number, out: Foothold): Foothold {
    const clusters = this.world.clusters
    for (let i = 0; i < clusters.length; i++) {
      const c = clusters[i] as Cluster
      const reach = c.r * 1.2
      if (Math.abs(x - c.x) > reach || Math.abs(y - c.y) > reach) continue
      const cloud = this.clouds.get(c.id)
      if (!cloud) break
      const k = nearestDot(cloud, (x - c.x) / c.r, (y - c.y) / c.r)
      const px = c.x + (cloud.xs[k] as number) * c.r
      const py = c.y + (cloud.ys[k] as number) * c.r
      if (Math.hypot(px - x, py - y) > 44) continue
      out.x = px
      out.y = py
      out.kind = 1
      out.cluster = c.index
      return out
    }
    out.x = x
    out.y = y
    out.kind = 0
    out.cluster = -1
    return out
  }

  // ---------------------------------------------------------------- numbers for labels

  familyStats(id: ClusterId): FamilyStats {
    const cluster = this.cluster(id)
    const out: FamilyStats = { sources: cluster?.sources.length ?? 0, done: 0, failed: 0, items: 0, itemsTotal: 0 }
    for (const name of cluster?.sources ?? []) {
      const s = this.state.sources[name]
      const waiting = this.expected.get(name)
      if (s && FINAL.has(s.status) && waiting === undefined) {
        out.done++
        if (s.status === 'failed') out.failed++
        out.items += itemsOf(s)
        out.itemsTotal += itemsOf(s)
      } else {
        out.itemsTotal += waiting ?? 0
      }
    }
    return out
  }

  /** How brightly a bubble glows from being touched, 0..1. */
  glow(source: string): number {
    const t = this.touches.get(source)
    if (!t) return 0
    const up = clamp((this.clock - t.on) / 260, 0, 1)
    if (t.off === null) return up
    return up * clamp(1 - (this.clock - t.off) / 1500, 0, 1)
  }
}
