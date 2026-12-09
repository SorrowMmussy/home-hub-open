import { describe, expect, it, vi } from 'vitest'
import { mockNextRun, mockRun, mockRunningRun, mockSources, mockSweep } from '../mock'
import type { CrawlLive, CrawlRun, CrawlSweep } from '../types'
import { plainSpider } from '../variants/plain'
import type { Creature, Move, ShowEvent, ShowState, SpiderVariant } from '../variants/types'
import { frameCluster, overviewView } from './camera'
import { isNotDue, totals } from './crawl'
import { areLinked, toScreen } from './layout'
import { canvasDpr, framePlan, prefersReducedMotion } from './motion'
import { SpiderScene, liveCursor } from './scene'
import { PACE, PACE_RATE } from './show'

// The scene with the plainest creature (a dot): everything here is what every spider style shares.
// What a style adds is tested in its own folder, and ../variants/contract.test.ts runs every style
// through a whole sweep.

const NOW = Date.parse('2026-11-24T20:30:00Z')
const run = mockRun(NOW)
const sweep = mockSweep(NOW, run)
const sources = mockSources(NOW, run)
  .filter((s) => s.enabled)
  .map((s) => ({ name: s.name, kind: s.kind }))

function newScene(options: { reduced?: boolean; loop?: boolean; variant?: SpiderVariant } = {}) {
  const scene = new SpiderScene([], { ...options, width: 1114, height: 662 })
  scene.resize(1114, 662, { top: 0, right: 396 })
  scene.setSources(sources)
  return scene
}

/**
 * Run the scene for `ms` of show time at speed 1x, one sixtieth of a second of show time per frame;
 * `each` sees every frame. (Show time is what PACE counts in; on the wall it passes PACE_RATE times faster.)
 */
function play(scene: SpiderScene, ms: number, each: () => void = () => {}) {
  for (let t = 0; t < ms; t += 1000 / 60) {
    scene.tick(1000 / 60 / PACE_RATE)
    each()
  }
}

/** Play for `ms` and return the longest stretch (ms) the spider had nothing to do. */
function longestRest(scene: SpiderScene, ms: number, each: () => void = () => {}): number {
  let longest = 0
  let now = 0
  play(scene, ms, () => {
    now = scene.show.phase === 'rest' ? now + 1000 / 60 : 0
    longest = Math.max(longest, now)
    each()
  })
  return longest
}

/** The sources the spider reads, in order, as `play` goes: pass the result's `see` as `each`. */
function watchReads(scene: SpiderScene) {
  const read: string[] = []
  return {
    read,
    see: () => {
      if (scene.reading && scene.reading !== read[read.length - 1]) read.push(scene.reading)
    },
  }
}

/**
 * A creature that writes down what it is told and is wherever the show wants it at once. `touches`:
 * whether it says it has reached a bubble.
 */
function recorder(touches = true) {
  const events: ShowEvent[] = []
  const states: ShowState['phase'][] = []
  const moves: Move[] = []
  let dts = 0
  const variant: SpiderVariant = {
    id: 'recorder',
    name: 'Recorder',
    description: 'Test double.',
    createSpider(ctx) {
      const creature: Creature & { x: number; y: number } = {
        x: ctx.start.x,
        y: ctx.start.y,
        size: 10,
        reach: 30,
        update(dt, show) {
          dts += dt
          if (states[states.length - 1] !== show.phase) states.push(show.phase)
          for (const e of show.events) {
            events.push(e)
            if (e.kind === 'place') {
              creature.x = e.x
              creature.y = e.y
            } else if (e.kind === 'depart') {
              moves.push({ ...e.move, path: e.move.path.map((p) => ({ ...p })) })
              const end = e.move.path[e.move.path.length - 1]!
              creature.x = end.x
              creature.y = end.y
            } else if (e.kind === 'touch' && touches) ctx.touched(e.source)
          }
        },
        draw() {},
        bounds(out) {
          out.minX = creature.x - 10
          out.maxX = creature.x + 10
          out.minY = creature.y - 10
          out.maxY = creature.y + 10
          return out
        },
      }
      return creature
    },
  }
  return { variant, events, states, moves, seconds: () => dts }
}

describe('reduced motion', () => {
  it('reads the media query, and plans still frames instead of an animation loop', () => {
    const matchMedia = vi.fn().mockReturnValue({ matches: true })
    expect(prefersReducedMotion({ matchMedia } as never)).toBe(true)
    expect(matchMedia).toHaveBeenCalledWith('(prefers-reduced-motion: reduce)')
    expect(prefersReducedMotion({} as never)).toBe(false)
    expect(framePlan({ reduced: true, paused: false, visible: true, onScreen: true })).toBe('still')
    expect(framePlan({ reduced: false, paused: true, visible: true, onScreen: true })).toBe('still')
    expect(framePlan({ reduced: false, paused: false, visible: true, onScreen: true })).toBe('animate')
    expect(framePlan({ reduced: false, paused: false, visible: false, onScreen: true })).toBe('sleep')
    expect(framePlan({ reduced: false, paused: false, visible: true, onScreen: false })).toBe('sleep')
  })

  it('shows the whole sweep at once: no move, a still spider on the first cluster, the whole galaxy in view', () => {
    const rec = recorder()
    const scene = newScene({ reduced: true, variant: rec.variant })
    scene.load(sweep, run, true)
    expect(scene.getSnapshot().mode).toBe('idle')
    expect(scene.state.phase).toBe('rest')
    expect(totals(scene.state)).toMatchObject({ total: 44, ok: 42, failed: 1, skipped: 1, queued: 0 })
    scene.tick(500)
    const home = scene.world.clusters[scene.world.tour[0]!]!
    expect({ x: scene.creature.x, y: scene.creature.y }).toEqual({ x: home.x, y: home.y })
    // The creature was put there, told to rest, and never given time or a move.
    expect(rec.events.some((e) => e.kind === 'place')).toBe(true)
    expect(rec.events.every((e) => e.kind === 'place' || e.kind === 'rest')).toBe(true)
    expect(rec.seconds()).toBe(0)
    expect(scene.currentView()).toEqual(overviewView(scene.world, scene.viewport))
    scene.replay()
    expect(scene.getSnapshot().mode).toBe('idle')
    expect(scene.pops).toEqual([])
  })

  it('applies live events immediately instead of animating them', () => {
    const scene = newScene({ reduced: true })
    const going = mockRunningRun(NOW, 10)
    const full = mockRunningRun(NOW, 41)
    scene.load(sweep, going, true)
    expect(scene.state.running).toBe(true)
    scene.ingestLive({ run_id: full.run_id, running: true, last_event_id: full.events[40]!.id, events: full.events.slice(10, 41) })
    expect(scene.state.lastEventId).toBe(full.events[40]!.id)
    expect(scene.show.queue).toEqual([])
    expect(scene.getSnapshot().mode).toBe('live')
    // The crawl ends: "live" ends with it (it used to stay, with the replay button off for good).
    const whole = mockNextRun(NOW)
    scene.ingestLive({ run_id: whole.run_id, running: false, last_event_id: whole.events.at(-1)!.id, events: whole.events.slice(41) })
    expect(scene.getSnapshot().mode).toBe('idle')
    expect(scene.state.running).toBe(false)
    expect(totals(scene.state).queued).toBe(0)
  })

  it('caps the canvas pixel ratio at 2', () => {
    expect(canvasDpr(3)).toBe(2)
    expect(canvasDpr(1.5)).toBe(1.5)
    expect(canvasDpr(undefined)).toBe(1)
  })
})

describe('the last full sweep (default view)', () => {
  it('lays the 44 sources out as a galaxy of 10 clusters and starts every source queued', () => {
    const scene = newScene()
    scene.load(sweep, run, true)
    expect(scene.world.clusters.map((c) => c.id)).toEqual([
      'us-official',
      'central-banks/boc',
      'central-banks/boe',
      'macro',
      'energy',
      'filings',
      'us-news/cnbc',
      'us-news/marketwatch',
      'us-news/nyt',
      'world-news',
    ])
    const snap = scene.getSnapshot()
    expect(snap).toMatchObject({ mode: 'replay', view: 'sweep', hasData: true, waiting: 44 })
    expect(totals(snap.state).queued).toBe(44)
    expect(scene.familyStats('us-news/cnbc')).toEqual({ sources: 6, done: 0, failed: 0, items: 0, itemsTotal: 180 })
    // The items of the sweep made the clusters differ in size.
    const radii = scene.world.clusters.map((c) => c.r)
    expect(Math.max(...radii) / Math.min(...radii)).toBeGreaterThan(1.3)
  })

  it('reads the clusters in the order of the round, each one once, every source of a cluster in one stay', () => {
    const scene = newScene({ loop: false })
    scene.load(sweep, run, true)
    scene.setSpeed(2)
    const stays: string[] = []
    const watch = watchReads(scene)
    play(scene, 80_000, () => {
      watch.see()
      if (scene.show.phase === 'read' && scene.show.at && stays[stays.length - 1] !== scene.show.at) stays.push(scene.show.at)
    })
    expect(stays).toEqual(scene.world.tour.map((i) => scene.world.clusters[i]!.id))
    expect([...watch.read].sort()).toEqual(sources.map((s) => s.name).sort())
    // Along the threads of the neighbour graph where the round can.
    let along = 0
    for (let i = 1; i < scene.world.tour.length; i++) if (areLinked(scene.world, scene.world.tour[i - 1]!, scene.world.tour[i]!)) along++
    expect(along).toBeGreaterThanOrEqual(scene.world.tour.length - 2)
  })

  it('goes to the first cluster, reads its sources one by one, and counts up', () => {
    const rec = recorder()
    const scene = newScene({ variant: rec.variant })
    scene.load(sweep, run, true)
    const first = scene.world.clusters[0]!
    play(scene, 3600)
    expect(scene.getSnapshot()).toMatchObject({ family: 'us-official', label: 'US Fed & agencies' })
    expect(scene.show.phase).toBe('read')
    play(scene, 5000)
    // The creature was told: a move, the arrival, then for every source a touch, its result and the release.
    const kinds = rec.events.map((e) => e.kind)
    expect(kinds.indexOf('depart')).toBeGreaterThanOrEqual(0)
    expect(kinds.indexOf('arrive')).toBeGreaterThan(kinds.indexOf('depart'))
    expect(kinds.indexOf('touch')).toBeGreaterThan(kinds.indexOf('arrive'))
    const touched = rec.events.filter((e) => e.kind === 'touch')
    expect(touched.length).toBeGreaterThanOrEqual(4)
    for (const e of touched) {
      if (e.kind !== 'touch') continue
      expect(first.sources).toContain(e.source)
      expect(e.cluster).toBe(first)
      expect(e.bubble).toBe(first.bubbles.find((b) => b.name === e.source))
    }
    // Each touch names the bubble that follows it in the stay.
    for (let i = 0; i + 1 < touched.length; i++) {
      const [a, b] = [touched[i]!, touched[i + 1]!]
      if (a.kind === 'touch' && b.kind === 'touch') expect(a.next).toBe(b.bubble)
    }
    const read = rec.events.filter((e) => e.kind === 'read')
    expect(read.length).toBeGreaterThanOrEqual(3)
    expect(read.some((e) => e.kind === 'read' && e.ok && e.items > 0)).toBe(true)
    expect(rec.events.some((e) => e.kind === 'release')).toBe(true)
    const stats = scene.familyStats('us-official')
    expect(stats.done).toBeGreaterThanOrEqual(3)
    expect(stats.items).toBeGreaterThan(0)
    expect(stats.items).toBeLessThan(stats.itemsTotal)
    expect(scene.state.log.length).toBeGreaterThan(5)
    // The camera has closed in on the cluster, but not far: its three nearest neighbours are whole on the stage.
    const view = scene.currentView()
    expect(view.zoom).toBeGreaterThan(overviewView(scene.world, scene.viewport).zoom * 1.2)
    for (const c of [first, ...first.near.map((i) => scene.world.clusters[i]!)]) {
      const p = toScreen(view, scene.viewport, c.x, c.y)
      const r = c.r * view.zoom
      expect(p.x - r).toBeGreaterThan(-3)
      expect(p.x + r).toBeLessThan(scene.viewport.width - scene.viewport.right + 3)
      expect(p.y - r).toBeGreaterThan(-3)
      expect(p.y + r).toBeLessThan(scene.viewport.height + 3)
    }
  })

  it('tells the creature the show as it is: the phase, the cluster it is on, the source and the bubbles of the stay', () => {
    const seen: { phase: string; cluster: string | undefined; reading: string | undefined; stay: number; move: boolean }[] = []
    const base = recorder()
    const variant: SpiderVariant = {
      ...base.variant,
      createSpider(ctx) {
        const inner = base.variant.createSpider(ctx)
        const update = inner.update.bind(inner)
        inner.update = (dt, show) => {
          seen.push({ phase: show.phase, cluster: show.cluster?.id, reading: show.reading?.source, stay: show.stay.length, move: show.move !== null })
          expect(show.world).toBe(ctx.world())
          expect(show.t).toBeLessThanOrEqual(show.dur + 1e-6)
          update(dt, show)
        }
        return inner
      },
    }
    const scene = newScene({ variant })
    scene.load(sweep, run, true)
    play(scene, 12_000)
    const travel = seen.filter((s) => s.phase === 'travel')
    const read = seen.filter((s) => s.phase === 'read')
    expect(travel.length).toBeGreaterThan(50)
    expect(travel.every((s) => s.move && s.stay === 0)).toBe(true)
    expect(read.length).toBeGreaterThan(200)
    expect(read.every((s) => !s.move)).toBe(true)
    // A stay knows all its bubbles from the start, and which cluster it is on.
    const first = read.filter((s) => s.cluster === 'us-official')
    expect(first.every((s) => s.stay === 7)).toBe(true)
    expect(new Set(first.map((s) => s.reading).filter(Boolean)).size).toBeGreaterThanOrEqual(5)
  })

  it('lights a bubble when the creature says it is there, or after 0.9 s when it never does', () => {
    for (const touches of [true, false]) {
      const scene = newScene({ variant: recorder(touches).variant })
      scene.load(sweep, run, true)
      const first = scene.world.clusters[0]!
      const lit = new Map<string, number>()
      const asked = new Map<string, number>()
      play(scene, 14_000, () => {
        if (scene.show.at !== first.id) return
        if (scene.reading && !asked.has(scene.reading)) asked.set(scene.reading, scene.clock)
        for (const [name, t] of scene.touches) if (!lit.has(name)) lit.set(name, t.on)
      })
      // Every source of the stay got its turn.
      expect([...lit.keys()].sort()).toEqual([...first.sources].sort())
      for (const [name, at] of lit) {
        const wait = at - asked.get(name)!
        if (touches) expect(wait).toBeLessThan(40)
        else {
          expect(wait).toBeGreaterThanOrEqual(900)
          expect(wait).toBeLessThan(960)
        }
      }
    }
  })

  it('ignores a creature that says it reached a bubble nobody asked it to reach', () => {
    let touched: (source: string) => void = () => {}
    const base = recorder(false)
    const variant: SpiderVariant = { ...base.variant, createSpider: (ctx) => ((touched = ctx.touched), base.variant.createSpider(ctx)) }
    const scene = newScene({ variant })
    scene.load(sweep, run, true)
    play(scene, 1000)
    touched('gdelt')
    touched('no-such-source')
    expect(scene.touches.size).toBe(0)
  })

  it('pops tags from the bubbles, one at a time', () => {
    const scene = newScene()
    scene.setTagger((source, count) => [{ label: `${source} story`, tone: 'ticker' as const }].slice(0, count))
    scene.load(sweep, run, true)
    const born: number[] = []
    const seen = new Set<number>()
    play(scene, 12_000, () => {
      for (const p of scene.pops) {
        if (seen.has(p.id)) continue
        seen.add(p.id)
        born.push(p.born)
        const hit = scene.bubbleOf(p.source)!
        expect({ x: p.x, y: p.y }).toEqual({ x: hit.bubble.x, y: hit.bubble.y })
      }
    })
    expect(born.length).toBeGreaterThanOrEqual(5)
    for (let i = 1; i < born.length; i++) expect(born[i]! - born[i - 1]!).toBeGreaterThanOrEqual(PACE.tagEvery - 20)
  })

  it('plans a move along the threads: by way of other clusters to one that is not a neighbour', () => {
    const rec = recorder()
    const scene = newScene({ loop: false, variant: rec.variant })
    scene.load(sweep, run, false)
    const world = scene.world
    const near = world.clusters[world.tour[0]!]!
    // A cluster the resting spider's cluster is not tied to; a new crawl fetches one of its sources.
    const far = world.clusters.find((c) => c !== near && !areLinked(world, near.index, c.index))!
    const fetch = sweep.sources.find((s) => far.sources.includes(s.source) && s.events.some((e) => e.kind === 'source-end' && e.outcome === 'ok'))!
    const source = fetch.source
    const events = fetch.events.map((e, i) => ({ ...e, id: 900_000 + i, run_id: 'a-new-run' }))
    scene.ingestLive({ run_id: 'a-new-run', running: true, last_event_id: events.at(-1)!.id, events })
    play(scene, 20_000)
    expect(scene.world).toBe(world)
    expect(rec.moves).toHaveLength(1)
    const move = rec.moves[0]!
    expect(move.clusters[0]).toBe(near)
    expect(move.clusters.at(-1)).toBe(far)
    expect(move.clusters.length).toBeGreaterThan(2)
    expect(move.path).toHaveLength(move.clusters.length)
    expect(move.path[0]).toEqual({ x: near.x, y: near.y })
    for (let i = 1; i < move.clusters.length; i++) {
      // Every stretch follows a thread, and every way-point is the middle of its cluster.
      expect(areLinked(world, move.clusters[i - 1]!.index, move.clusters[i]!.index)).toBe(true)
      expect(move.path[i]).toEqual({ x: move.clusters[i]!.x, y: move.clusters[i]!.y })
    }
    // A usual time for every stretch.
    const stretches = move.clusters.length - 1
    expect(move.ms).toBeGreaterThanOrEqual(PACE.travel * 0.85 * stretches)
    expect(move.ms).toBeLessThanOrEqual(PACE.travel * 1.4 * stretches)
    // It knows what it reads first there.
    expect(move.first).toBe(far.bubbles.find((b) => b.name === source))
    expect(scene.reading === source || scene.touches.has(source)).toBe(true)
  })

  it('a show that starts on the cluster the spider rests on begins with a short move inside it', () => {
    const rec = recorder()
    const scene = newScene({ loop: false, variant: rec.variant })
    scene.load(sweep, run, true)
    play(scene, 500)
    const home = scene.world.clusters[scene.world.tour[0]!]!
    expect(rec.moves[0]!.clusters).toEqual([home, home])
    expect(rec.moves[0]!.ms).toBeLessThan(PACE.travel * 0.5)
  })

  it('lets the creature ask for more time and for its own spot in the cluster, not for less or for somewhere else', () => {
    const asks: ((move: Move) => void)[] = [
      (move) => {
        move.ms += 700
        const end = move.path[move.path.length - 1]!
        end.x += 40
      },
      (move) => {
        move.ms = 10
        move.path[move.path.length - 1] = { x: 99_999, y: 0 }
      },
    ]
    const got: Move[] = []
    for (const ask of asks) {
      const base = recorder()
      const variant: SpiderVariant = {
        ...base.variant,
        createSpider(ctx) {
          const inner = base.variant.createSpider(ctx)
          inner.planMove = ask
          return inner
        },
      }
      const scene = newScene({ variant })
      scene.load(sweep, run, true)
      play(scene, 500)
      got.push(base.moves[0]!)
      // The show gives the move the time the creature asked for.
      expect(scene.show.dur).toBe(base.moves[0]!.ms)
    }
    const plain = recorder()
    const scene = newScene({ variant: plain.variant })
    scene.load(sweep, run, true)
    play(scene, 500)
    const usual = plain.moves[0]!
    const target = usual.clusters[usual.clusters.length - 1]!
    expect(got[0]!.ms).toBeCloseTo(usual.ms + 700, 6)
    expect(got[0]!.path.at(-1)).toEqual({ x: target.x + 40, y: target.y })
    expect(got[1]!.ms).toBeCloseTo(usual.ms, 6)
    const end = got[1]!.path.at(-1)!
    expect(Math.hypot(end.x - target.x, end.y - target.y)).toBeLessThanOrEqual(target.r + 1e-6)
  })

  it('ends with the real picture and the spider resting where it finished; with loop on it starts over', () => {
    const scene = newScene({ loop: true })
    scene.load(sweep, run, true)
    scene.setSpeed(2)
    let done = false
    play(scene, 80_000, () => {
      if (scene.getSnapshot().mode === 'idle') done = true
    })
    expect(done).toBe(true)
    // Loop: after a rest the sweep plays again.
    expect(scene.getSnapshot().mode).toBe('replay')

    const rec = recorder()
    const once = newScene({ loop: false, variant: rec.variant })
    once.load(sweep, run, true)
    once.setSpeed(2)
    play(once, 80_000)
    const snap = once.getSnapshot()
    expect(snap.mode).toBe('idle')
    expect(snap.phase).toBe('rest')
    expect(totals(snap.state)).toMatchObject({ total: 44, ok: 42, failed: 1, skipped: 1, queued: 0, notDue: 0 })
    expect(once.familyStats('us-news/nyt')).toEqual({ sources: 4, done: 4, failed: 1, items: 89, itemsTotal: 89 })
    // There is no way home: it rests on the last cluster of the round, and was told so.
    const last = once.world.clusters[once.world.tour.at(-1)!]!
    expect(Math.hypot(once.creature.x - last.x, once.creature.y - last.y)).toBeLessThan(last.r)
    expect(rec.events.at(-1)?.kind).toBe('rest')
    expect(rec.states.at(-1)).toBe('rest')
    expect(rec.moves).toHaveLength(once.world.clusters.length)
    // At rest it is calm (the stage then draws at 30 fps) and the whole galaxy is in view.
    play(once, 8000)
    expect(once.isCalm()).toBe(true)
    expect(once.currentView().zoom).toBeCloseTo(overviewView(once.world, once.viewport).zoom, 2)
  })

  it('"skip to end" shows everything at once and lets the spider rest where it is', () => {
    const rec = recorder()
    const scene = newScene({ loop: false, variant: rec.variant })
    scene.load(sweep, run, true)
    play(scene, 6000)
    const at = { x: scene.creature.x, y: scene.creature.y }
    scene.finishNow()
    expect(scene.getSnapshot().mode).toBe('idle')
    expect(totals(scene.state).queued).toBe(0)
    expect(scene.state.active).toBeNull()
    expect(rec.events.at(-1)?.kind).toBe('rest')
    play(scene, 9000)
    expect(scene.show.phase).toBe('rest')
    expect({ x: scene.creature.x, y: scene.creature.y }).toEqual(at)
  })

  it('goes half as fast at 0.5x and twice as fast at 2x, and hands the creature show time', () => {
    const at = (speed: number) => {
      const rec = recorder()
      const scene = newScene({ variant: rec.variant })
      scene.load(sweep, run, true)
      scene.setSpeed(speed)
      play(scene, 4000)
      // What the creature was given adds up to the show clock.
      expect(rec.seconds() * 1000).toBeCloseTo(scene.clock, 3)
      return scene.clock
    }
    expect(at(2) / at(1)).toBeCloseTo(2, 1)
    expect(at(0.5) / at(1)).toBeCloseTo(0.5, 1)
  })

  it('runs the show one and a half times as fast as its times say', () => {
    expect(PACE_RATE).toBe(1.5)
    const scene = newScene()
    scene.load(sweep, run, true)
    for (let i = 0; i < 120; i++) scene.tick(1000 / 60)
    expect(scene.clock).toBeCloseTo(2000 * PACE_RATE, 0)
  })
})

describe('the camera', () => {
  it('while the spider reads, looks at that cluster with its neighbours; on a move, holds the creature and the spot it travels to', () => {
    const scene = newScene({ loop: false })
    scene.load(sweep, run, true)
    const view = { x: 0, y: 0, zoom: 1 }
    const box = { minX: 0, minY: 0, maxX: 0, maxY: 0 }
    let reads = 0
    let moves = 0
    play(scene, 40_000, () => {
      const show = scene.show
      const target = scene.targetView()
      if (show.phase === 'read') {
        reads++
        expect(target).toEqual(frameCluster(scene.world, show.at!, scene.viewport, scene.creature.reach))
      }
      if (show.phase === 'travel') {
        moves++
        // The creature as drawn is on the stage, all the way.
        scene.spiderBox(box)
        scene.currentView(view)
        const p = toScreen(view, scene.viewport, box.minX, box.minY)
        const q = toScreen(view, scene.viewport, box.maxX, box.maxY)
        expect(Math.min(p.x, p.y, 1114 - 396 - q.x, 662 - q.y)).toBeGreaterThan(0)
      }
    })
    expect(reads).toBeGreaterThan(500)
    expect(moves).toBeGreaterThan(300)
  })
})

describe('latest run only', () => {
  it('visits only what that run really fetched; the rest is "not due", not a failure', () => {
    const scene = newScene({ loop: false })
    scene.view = 'latest'
    scene.load(sweep, run, true)
    const snap = scene.getSnapshot()
    expect(snap).toMatchObject({ mode: 'replay', view: 'latest', waiting: 20 })
    expect(totals(snap.state)).toMatchObject({ notDue: 24, queued: 20, failed: 0 })
    scene.finishNow()
    expect(totals(scene.state)).toEqual({ total: 44, ok: 19, failed: 1, skipped: 0, notDue: 24, queued: 0, done: 44 })
    expect(scene.state.running).toBe(false)
    expect(scene.state.finishedAt).toBe(run.finished_at)
  })

  it('switches between the two views', () => {
    const scene = newScene({ reduced: true })
    scene.load(sweep, run, true)
    expect(totals(scene.state).notDue).toBe(0)
    scene.setView('latest')
    expect(scene.getSnapshot().view).toBe('latest')
    expect(totals(scene.state).notDue).toBe(24)
    scene.setView('sweep')
    expect(totals(scene.state)).toMatchObject({ ok: 42, notDue: 0 })
  })
})

describe('live crawl', () => {
  const full = mockNextRun(NOW)
  const live = (from: number, to: number, running = true): CrawlLive => ({ run_id: full.run_id, running, last_event_id: full.events[to - 1]!.id, events: full.events.slice(from, to) })

  it('queues fresh fetches behind the show and never skips one, however fast they arrive', () => {
    const scene = newScene({ loop: false })
    scene.load(sweep, run, false)
    expect(scene.getSnapshot().mode).toBe('idle')
    const before = scene.state.sources.gdelt!.fetchedAt
    // The whole run arrives in one poll.
    scene.ingestLive(live(0, full.events.length, false))
    const snap = scene.getSnapshot()
    expect(snap.mode).toBe('live')
    expect(snap.waiting).toBe(20)
    // "Not due" sources keep what they last read.
    expect(scene.state.sources.gdelt).toMatchObject({ status: 'ok', fetchedAt: before })
    const touched = new Set<string>()
    scene.setSpeed(2)
    play(scene, 40_000, () => {
      if (scene.reading) touched.add(scene.reading)
    })
    expect(touched.size).toBe(20)
    expect(scene.getSnapshot().mode).toBe('idle')
    expect(scene.state.running).toBe(false)
    expect(scene.state.sources['cnbc-top']!.fetchedAt).toBe(full.events.find((e) => e.kind === 'source-end' && e.source === 'cnbc-top')!.ts)
    // The same events again change nothing.
    scene.ingestLive(live(0, full.events.length, false))
    expect(scene.getSnapshot().mode).toBe('idle')
  })

  // The shapes the hub really writes (crawl_log.py): a source that is being fetched has only its
  // source-start in the log; its requests are written together with its source-end. So between the
  // two a poll brings nothing, however long the fetch takes.
  /** How many events the hub holds while `source` is being fetched. */
  const during = (source: string) => full.events.findIndex((e) => e.kind === 'source-start' && e.source === source) + 1
  const going = (count: number): CrawlRun => ({ ...full, running: true, finished_at: null, events: full.events.slice(0, count) })
  const fetchedIn = (from: number, to: number) => full.events.slice(from, to).filter((e) => e.kind === 'source-end' && !isNotDue(e)).map((e) => e.source)

  it('the page opens mid-crawl: the spider starts at once with what this run has fetched, then follows it, then loops the sweep', () => {
    const scene = newScene({ loop: true })
    const cut = during('bbc-business')
    const done = fetchedIn(0, cut)
    expect(done.length).toBe(18)
    scene.load(sweep, going(cut), true)
    let snap = scene.getSnapshot()
    expect(snap.mode).toBe('live')
    expect(snap.waiting).toBe(18)
    expect(scene.state.running).toBe(true)
    // What this run fetched waits for the spider; everything else shows the sweep. No step is claimed yet.
    expect(scene.state.sources['fed-press']!.status).toBe('queued')
    expect(scene.state.sources.gdelt!.status).toBe('ok')
    expect(totals(scene.state)).toMatchObject({ total: 44, queued: 18 })
    expect(scene.state.phase).toBe('rest')
    // It sets off with the first frame, for the family of the first fetch.
    scene.tick(1000 / 60)
    snap = scene.getSnapshot()
    expect(snap.phase).toBe('travel')
    expect(snap.family).toBe('us-official')
    const watch = watchReads(scene)
    expect(longestRest(scene, 12_000, watch.see)).toBeLessThan(100)
    expect(watch.read.slice(0, 2)).toEqual(['fed-press', 'fed-speeches'])
    // bbc-business ends (its requests come with its end), then the rest of the run in one more poll.
    scene.ingestLive(live(cut, cut + 3))
    scene.ingestLive(live(cut + 3, full.events.length, false))
    expect(scene.getSnapshot().mode).toBe('live')
    // Until the queue is through: every fetch of the run is read once, nothing is skipped.
    let rest = 0
    let longest = 0
    for (let i = 0; i < 6000 && scene.getSnapshot().mode === 'live'; i++) {
      scene.tick(1000 / 60)
      watch.see()
      rest = scene.show.phase === 'rest' ? rest + 1000 / 60 : 0
      longest = Math.max(longest, rest)
    }
    expect(scene.getSnapshot().mode).toBe('idle')
    expect(longest).toBeLessThan(100)
    expect([...watch.read].sort()).toEqual(fetchedIn(0, full.events.length).sort())
    expect(new Set(scene.state.log.map((l) => l.id)).size).toBe(scene.state.log.length)
    expect(scene.getSnapshot().overflow).toBe(0)
    expect(scene.state.running).toBe(false)
    expect(totals(scene.state).queued).toBe(0)
    expect(scene.state.sources['bbc-business']!.fetchedAt).toBe(full.events.find((e) => e.kind === 'source-end' && e.source === 'bbc-business')!.ts)
    // The crawl is over: the sweep goes on (loop), after the usual pause and no longer.
    expect(longestRest(scene, PACE.loopHold + 2000)).toBeLessThan(PACE.loopHold + 100)
    expect(scene.getSnapshot().mode).toBe('replay')
  })

  it('the page opens mid-crawl before anything was fetched (a slow first source): the sweep plays meanwhile, the fetch plays when it comes', () => {
    const scene = newScene({ loop: true })
    const cut = during('fed-press')
    expect(fetchedIn(0, cut)).toEqual([])
    scene.load(sweep, going(cut), true)
    // The bug: "live" with nothing in the queue, and the spider sat still until the source answered.
    expect(scene.getSnapshot().mode).toBe('replay')
    const watch = watchReads(scene)
    expect(longestRest(scene, 40_000, watch.see)).toBeLessThan(100)
    expect(watch.read.length).toBeGreaterThan(10)
    // The slow source answers at last.
    scene.ingestLive(live(cut, cut + 3))
    expect(scene.getSnapshot().mode).toBe('live')
    watch.read.length = 0
    play(scene, 12_000, watch.see)
    expect(watch.read).toEqual(['fed-press'])
    expect(scene.state.sources['fed-press']!.fetchedAt).toBe(full.events[cut + 2]!.ts)
  })

  it('with the page open: a crawl that has nothing to show yet does not park the spider', () => {
    const scene = newScene({ loop: true })
    scene.load(sweep, run, false)
    expect(scene.getSnapshot().mode).toBe('idle')
    // One poll: run-start, nine sources "not due", fed-press started (and slow).
    scene.ingestLive(live(0, during('fed-press')))
    expect(scene.getSnapshot().mode).toBe('idle')
    // "Not due" is no step: the line does not say "what is new at cftc-cot?" about a source left alone.
    expect(scene.state).toMatchObject({ phase: 'rest', phaseSource: null, active: null })
    const watch = watchReads(scene)
    expect(longestRest(scene, 40_000, watch.see)).toBeLessThan(PACE.loopHold + 100)
    expect(scene.getSnapshot().mode).toBe('replay')
    expect(watch.read.length).toBeGreaterThan(10)
  })

  it('with the loop off the spider rests, but is not stuck in "live": replay stays available', () => {
    const scene = newScene({ loop: false })
    scene.load(sweep, run, false)
    scene.ingestLive(live(0, during('fed-press')))
    play(scene, 5000)
    expect(scene.getSnapshot().mode).toBe('idle')
    scene.replay()
    expect(scene.getSnapshot().mode).toBe('replay')
  })

  it('a poll without a fetch leaves a replay of the sweep alone', () => {
    const scene = newScene()
    scene.load(sweep, run, true)
    play(scene, 9000)
    const plan = scene.show.plan
    const done = totals(scene.state).done
    const waiting = scene.getSnapshot().waiting
    expect(plan).not.toBeNull()
    scene.ingestLive(live(0, during('fed-press')))
    expect(scene.getSnapshot()).toMatchObject({ mode: 'replay', waiting })
    expect(scene.show.plan).toBe(plan)
    expect(totals(scene.state).done).toBe(done)
    // In "latest run only" the run on show has changed: that replay ends, as before.
    const latest = newScene()
    latest.view = 'latest'
    latest.load(sweep, run, true)
    play(latest, 9000)
    latest.ingestLive(live(0, during('fed-press')))
    expect(latest.getSnapshot().mode).not.toBe('replay')
  })

  it('events arrive faster than the show: they queue up, every fetch is read once, the spider never waits while one is queued', () => {
    const scene = newScene({ loop: false })
    scene.load(sweep, run, false)
    const watch = watchReads(scene)
    let most = 0
    let idleWithWork = 0
    const each = () => {
      watch.see()
      const snap = scene.getSnapshot()
      most = Math.max(most, snap.waiting)
      if (snap.waiting > 0 && scene.show.phase === 'rest') idleWithWork++
    }
    // The whole run in 13 polls of 1.5 s (a poll may cut a fetch in two: its end comes with the next).
    for (let sent = 0; sent < full.events.length; sent += 10) {
      const to = Math.min(full.events.length, sent + 10)
      scene.ingestLive(live(sent, to, to < full.events.length))
      play(scene, 1500, each)
    }
    expect(most).toBeGreaterThan(8)
    expect(scene.getSnapshot().mode).toBe('live')
    play(scene, 60_000, each)
    expect(watch.read.slice().sort()).toEqual(fetchedIn(0, full.events.length).sort())
    expect(watch.read.length).toBe(20)
    expect(idleWithWork).toBeLessThanOrEqual(13)
    expect(scene.getSnapshot()).toMatchObject({ mode: 'idle', waiting: 0, overflow: 0 })
    expect(scene.state.running).toBe(false)
    expect(totals(scene.state).queued).toBe(0)
  })

  it('follows the feed from the end of the loaded run, so a fetch only the sweep has seen is still played', () => {
    // /crawl/latest answered while cnbc-top was being fetched; /crawl/sweep a moment later, with its result.
    const cut = during('cnbc-top')
    const early = going(cut)
    const fresh = full.events.filter((e) => e.source === 'cnbc-top')
    const later: CrawlSweep = { sources: sweep.sources.map((s) => (s.source === 'cnbc-top' ? { ...s, run_id: full.run_id, fetched_at: fresh.at(-1)!.ts, events: fresh } : s)) }
    expect(liveCursor(later, early)).toBe(early.events.at(-1)!.id)
    expect(liveCursor(later, null)).toBe(fresh.at(-1)!.id)
    expect(liveCursor(null, null)).toBe(0)
    const scene = newScene()
    scene.load(later, early, true)
    const before = scene.getSnapshot().waiting
    scene.ingestLive(live(cut, cut + 3))
    expect(scene.getSnapshot().waiting).toBe(before + 1)
    expect(scene.show.queue.at(-1)!.source).toBe('cnbc-top')
    const watch = watchReads(scene)
    play(scene, 30_000, watch.see)
    expect(watch.read.filter((s) => s === 'cnbc-top')).toEqual(['cnbc-top'])
    expect(new Set(scene.state.log.map((l) => l.id)).size).toBe(scene.state.log.length)
  })

  it('a real crawl beats a replay: the replay is finished at once, the fresh fetches play', () => {
    const scene = newScene()
    scene.load(sweep, run, true)
    play(scene, 5000)
    expect(scene.getSnapshot().mode).toBe('replay')
    scene.ingestLive(live(0, 60))
    expect(scene.getSnapshot().mode).toBe('live')
    expect(totals(scene.state).queued + totals(scene.state).ok).toBeGreaterThan(40)
  })

  it('counts what no longer fits in the queue instead of dropping it silently', () => {
    const scene = newScene()
    scene.load(sweep, run, false)
    const flood = Array.from({ length: 80 }, (_, i) =>
      full.events.filter((e) => e.source === 'cnbc-top').map((e, k) => ({ ...e, id: 9000 + i * 10 + k, source: `extra-${i}` })),
    ).flat()
    scene.ingestLive({ run_id: full.run_id, running: true, last_event_id: 9999, events: flood })
    const snap = scene.getSnapshot()
    expect(snap.waiting).toBe(64)
    expect(snap.overflow).toBe(16)
    // The overflow is on the page already.
    expect(scene.state.sources['extra-0']!.status).toBe('ok')
    expect(scene.state.sources['extra-79']!.status).toBe('queued')
  })
})

describe('stage', () => {
  it('keeps the galaxy and the spider where they are when the same sources are set again (the panels reload after a crawl)', () => {
    const scene = newScene()
    scene.load(sweep, run, true)
    play(scene, 600)
    expect(scene.getSnapshot().phase).toBe('travel')
    const version = scene.worldVersion
    const at = { x: scene.creature.x, y: scene.creature.y }
    scene.setSources(sources.map((s) => ({ ...s })))
    expect(scene.worldVersion).toBe(version)
    expect({ x: scene.creature.x, y: scene.creature.y }).toEqual(at)
    // A new source does change the galaxy.
    scene.setSources([...sources, { name: 'brand-new-feed', kind: 'news' }])
    expect(scene.worldVersion).toBe(version + 1)
    expect(scene.state.order).toContain('brand-new-feed')
    expect(scene.world.clusters.some((c) => c.id === 'other')).toBe(true)
  })

  it('re-lays the galaxy when the stage changes shape and keeps the spider on the cluster it reads', () => {
    const rec = recorder()
    const scene = newScene({ variant: rec.variant })
    scene.load(sweep, run, true)
    play(scene, 6000)
    const version = scene.worldVersion
    const wide = (scene.world.bounds.maxX - scene.world.bounds.minX) / (scene.world.bounds.maxY - scene.world.bounds.minY)
    scene.resize(366, 700, { top: 0, right: 0 })
    expect(scene.worldVersion).toBeGreaterThan(version)
    expect(scene.compact).toBe(true)
    expect((scene.world.bounds.maxX - scene.world.bounds.minX) / (scene.world.bounds.maxY - scene.world.bounds.minY)).toBeLessThan(wide)
    const here = scene.world.clusters.find((c) => c.id === 'us-official')!
    expect({ x: scene.creature.x, y: scene.creature.y }).toEqual({ x: here.x, y: here.y })
    expect(rec.events.at(-1)).toMatchObject({ kind: 'place', x: here.x, y: here.y, cluster: here })
    play(scene, 3000)
    expect(scene.show.phase).toBe('read')
  })

  it('keeps the sizes of the clusters through a show: items that arrive do not move the galaxy', () => {
    const scene = newScene({ loop: false })
    scene.load(sweep, run, true)
    const version = scene.worldVersion
    const next = mockNextRun(NOW)
    scene.ingestLive({ run_id: next.run_id, running: false, last_event_id: next.events.at(-1)!.id, events: next.events })
    play(scene, 20_000)
    expect(scene.worldVersion).toBe(version)
  })

  it('changes the spider style in the middle of a show: the new creature picks the show up where it is', () => {
    const scene = newScene({ loop: false })
    scene.load(sweep, run, true)
    play(scene, 6000)
    expect(scene.show.phase).toBe('read')
    const here = scene.world.clusters.find((c) => c.id === scene.show.at)!
    const rec = recorder()
    scene.setVariant(rec.variant)
    expect(scene.variant).toBe(rec.variant)
    // Placed on the cluster being read, told that it reads there, and which source.
    expect(rec.events.map((e) => e.kind).slice(0, 2)).toEqual(['place', 'arrive'])
    expect({ x: scene.creature.x, y: scene.creature.y }).toEqual({ x: here.x, y: here.y })
    if (scene.reading) expect(rec.events[2]).toMatchObject({ kind: 'touch', source: scene.reading })
    const watch = watchReads(scene)
    play(scene, 30_000, watch.see)
    expect(rec.moves.length).toBeGreaterThanOrEqual(3)
    expect(watch.read.length).toBeGreaterThan(8)
    // In the middle of a move: it stands on the cluster the move was heading for.
    while (scene.show.phase !== 'travel') scene.tick(1000 / 60)
    const to = scene.world.clusters.find((c) => c.id === scene.show.to)!
    scene.setVariant(plainSpider)
    expect({ x: scene.creature.x, y: scene.creature.y }).toEqual({ x: to.x, y: to.y })
    // The same style again changes nothing.
    const same = scene.creature
    scene.setVariant(plainSpider)
    expect(scene.creature).toBe(same)
  })

  it('points a source out and looks at a cluster on request', () => {
    const scene = newScene({ loop: false })
    scene.load(sweep, run, false)
    play(scene, 500)
    scene.setHighlight('gdelt')
    expect(scene.highlight).toBe('gdelt')
    const overview = overviewView(scene.world, scene.viewport)
    scene.peekAt('world-news')
    const target = scene.targetView()
    const cluster = scene.world.clusters.find((c) => c.id === 'world-news')!
    expect({ x: target.x, y: target.y }).toEqual({ x: cluster.x, y: cluster.y })
    expect(target.zoom).toBeGreaterThan(overview.zoom * 1.5)
    play(scene, 8000 * PACE_RATE)
    expect(scene.targetView().zoom).toBeCloseTo(overview.zoom)
  })
})
