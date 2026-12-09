// The globe crawler on the galaxy: what this style adds to the contract every style keeps
// (../contract.test.ts). Feet that are latched do not slide, a move stretches the tentacles and lets
// them go in a ripple, nothing jumps from one frame to the next, and the same show gives the same motion.
import { describe, expect, it } from 'vitest'
import { areLinked } from '../../engine/layout'
import { SpiderScene } from '../../engine/scene'
import { mockRun, mockSources, mockSweep } from '../../mock'
import { VARIANTS } from '../index'
import type { Cluster, DrawContext, Move, ShowEvent, ShowState, SpiderContext } from '../types'
import { BODY_R, FLY, FOOT_CAP, FOOT_MIN, FREE, GlobeCrawler, HOLD, LATCHED, LEGS, REACH, SIZE, STRETCH_MAX } from './creature'
import globe from './index'

const NOW = Date.parse('2026-11-24T20:30:00Z')
const run = mockRun(NOW)
const sweep = mockSweep(NOW, run)
const sources = mockSources(NOW, run)
  .filter((s) => s.enabled)
  .map((s) => ({ name: s.name, kind: s.kind }))

/** One frame at 60 fps and speed 1x, ms on the wall (the show runs 1.5 times faster: 25 ms of show time). */
const FRAME = 1000 / 60

function newScene(options: { reduced?: boolean } = {}) {
  const scene = new SpiderScene([], { loop: false, ...options, width: 1114, height: 662, variant: globe })
  scene.resize(1114, 662, { top: 0, right: 396 })
  scene.setSources(sources)
  return scene
}

const crawlerOf = (scene: SpiderScene) => scene.creature as GlobeCrawler

/** Play frame after frame until the show is over (or `frames` are played). */
function play(scene: SpiderScene, frames: number, each: (frame: number) => void) {
  for (let i = 0; i < frames && scene.getSnapshot().mode !== 'idle'; i++) {
    scene.tick(FRAME)
    each(i)
  }
}

/** Play until the first move from one cluster to another has begun. */
function untilLeaving(scene: SpiderScene) {
  for (let i = 0; i < 4000 && !(scene.show.phase === 'travel' && scene.show.from !== null); i++) scene.tick(FRAME)
  expect(scene.show.phase).toBe('travel')
}

const lengthOf = (c: GlobeCrawler, i: number) => Math.hypot(c.footX[i]! - c.x, c.footY[i]! - c.y)
const count = (_c: GlobeCrawler, test: (i: number) => boolean) => Array.from({ length: LEGS }, (_, i) => i).filter(test).length

/** Is (x, y) a dot of some cluster's cloud, or a source's bubble? */
function onDotOrBubble(scene: SpiderScene, x: number, y: number): boolean {
  for (const c of scene.world.clusters) {
    if (Math.hypot(x - c.x, y - c.y) > c.r * 1.5) continue
    if (c.bubbles.some((b) => b.x === x && b.y === y)) return true
    const cloud = scene.clouds.get(c.id)!
    for (let k = 0; k < cloud.count; k++) if (Math.abs(c.x + cloud.xs[k]! * c.r - x) < 1e-6 && Math.abs(c.y + cloud.ys[k]! * c.r - y) < 1e-6) return true
  }
  return false
}

describe('the globe crawler as a spider style', () => {
  it('is the default style: the first on offer', () => {
    expect(VARIANTS[0]).toBe(globe)
    expect(globe.id).toBe('globe')
    const scene = newScene()
    const c = crawlerOf(scene)
    expect(c).toBeInstanceOf(GlobeCrawler)
    expect(c.size).toBe(SIZE)
    expect(c.reach).toBe(REACH)
    expect(c.footX.length).toBe(20)
  })

  it('stands on the first cluster with its feet on dots, all tentacles outside the body', () => {
    const scene = newScene()
    const c = crawlerOf(scene)
    const home = scene.world.clusters[scene.world.tour[0]!]!
    expect({ x: c.x, y: c.y }).toEqual({ x: home.x, y: home.y })
    expect(count(c, (i) => c.state[i] === LATCHED)).toBeGreaterThanOrEqual(14)
    expect(count(c, (i) => c.state[i] === FLY)).toBe(0)
    for (let i = 0; i < LEGS; i++) {
      expect(lengthOf(c, i)).toBeGreaterThanOrEqual(FOOT_MIN - 1e-9)
      if (c.state[i] !== LATCHED) continue
      expect(c.anchor[i]).toBe(home.index)
      expect(onDotOrBubble(scene, c.footX[i]!, c.footY[i]!)).toBe(true)
      expect(lengthOf(c, i)).toBeLessThan(REACH + 30)
    }
    // No two feet on one dot.
    const spots = new Set(Array.from({ length: LEGS }, (_, i) => (c.state[i] === LATCHED ? `${c.footX[i]},${c.footY[i]}` : `free ${i}`)))
    expect(spots.size).toBe(LEGS)
    expect(c.still()).toBe(true)
  })

  it('reduced motion: stands still on the first cluster, nothing in flight', () => {
    const scene = newScene({ reduced: true })
    scene.load(sweep, run, true)
    scene.tick(500)
    const c = crawlerOf(scene)
    const home = scene.world.clusters[scene.world.tour[0]!]!
    expect({ x: c.x, y: c.y }).toEqual({ x: home.x, y: home.y })
    expect(count(c, (i) => c.state[i] === FLY)).toBe(0)
    expect(c.tailA).toBe(0)
  })

  it('a latched foot does not slide: it is on its dot or bubble, to the last digit, until it lets go', () => {
    const scene = newScene()
    scene.load(sweep, run, true)
    const c = crawlerOf(scene)
    const x = new Float64Array(LEGS)
    const y = new Float64Array(LEGS)
    const seq = new Uint32Array(LEGS)
    const was = new Uint8Array(LEGS)
    let held = 0
    let latches = 0
    let onBubble = 0
    play(scene, 2400, () => {
      for (let i = 0; i < LEGS; i++) {
        const st = c.state[i]!
        if (st >= LATCHED && was[i]! >= LATCHED && seq[i] === c.latchSeq[i]) {
          expect(c.footX[i]).toBe(x[i])
          expect(c.footY[i]).toBe(y[i])
          held++
        }
        if (st >= LATCHED && seq[i] !== c.latchSeq[i]) {
          // It has just latched: onto a dot of a cloud, or onto a bubble.
          expect(onDotOrBubble(scene, c.footX[i]!, c.footY[i]!)).toBe(true)
          latches++
        }
        if (st === HOLD) {
          // On the bubble of the source it holds, and that bubble is lit.
          const hit = scene.bubbleOf(c.source[i]!)!
          expect({ x: c.footX[i], y: c.footY[i] }).toEqual({ x: hit.bubble.x, y: hit.bubble.y })
          expect(scene.touches.get(c.source[i]!)?.off).toBeNull()
          onBubble++
        }
        x[i] = c.footX[i]!
        y[i] = c.footY[i]!
        seq[i] = c.latchSeq[i]!
        was[i] = st
      }
    })
    expect(held).toBeGreaterThan(20_000)
    expect(latches).toBeGreaterThan(150)
    expect(onBubble).toBeGreaterThan(400)
  })

  it('no tentacle runs through the body, and none is longer than it can stretch', () => {
    const scene = newScene()
    scene.load(sweep, run, true)
    const c = crawlerOf(scene)
    const cv = new Float64Array(8)
    const offBubble = new Uint8Array(LEGS)
    let longest = 0
    play(scene, 2400, () => {
      for (let i = 0; i < LEGS; i++) {
        const st = c.state[i]!
        const len = lengthOf(c, i)
        longest = Math.max(longest, len)
        // A foot reaching for a bubble goes where the bubble is, and comes out from under the body
        // again when it lets go; every other foot stays out of the globe.
        if (c.source[i] !== null) offBubble[i] = 1
        else if (len >= FOOT_MIN - 1e-6) offBubble[i] = 0
        if (!offBubble[i]) expect(len).toBeGreaterThan(BODY_R)
        if (st === FREE || st === FLY) expect(len).toBeLessThanOrEqual(FOOT_CAP + 1e-6)
        if (st === LATCHED) expect(len).toBeLessThan(STRETCH_MAX + 10)
        if (len < BODY_R * 1.6) continue
        // The tentacle leaves the rim on its foot's side, and its curve stays clear of the middle.
        c.legCurve(i, scene.time, cv, 0)
        expect((cv[0]! - c.x) * (c.footX[i]! - c.x) + (cv[1]! - c.y) * (c.footY[i]! - c.y)).toBeGreaterThan(0)
        for (const t of [0.25, 0.5, 0.75]) {
          const m = 1 - t
          const px = m * m * m * cv[0]! + 3 * m * m * t * cv[2]! + 3 * m * t * t * cv[4]! + t * t * t * cv[6]!
          const py = m * m * m * cv[1]! + 3 * m * m * t * cv[3]! + 3 * m * t * t * cv[5]! + t * t * t * cv[7]!
          expect(Math.hypot(px - c.x, py - c.y)).toBeGreaterThan(BODY_R * 0.8)
        }
      }
    })
    // On a move they do stretch: well over what they are while reading.
    expect(longest).toBeGreaterThan(240)
  })

  it('travels elastically: feet stay on the old cluster and stretch, let go in a ripple, and latch onto the new one', () => {
    const scene = newScene()
    scene.load(sweep, run, true)
    const c = crawlerOf(scene)
    untilLeaving(scene)
    const from = scene.world.clusters[scene.world.tour[0]!]!
    const to = scene.world.clusters[scene.world.tour[1]!]!
    expect(scene.show.to).toBe(to.id)
    expect(areLinked(scene.world, from.index, to.index)).toBe(true)
    const start = { x: c.x, y: c.y }
    const way = Math.hypot(to.x - start.x, to.y - start.y)
    const dir = { x: (to.x - start.x) / way, y: (to.y - start.y) / way }
    const onOld = (i: number) => c.state[i]! >= LATCHED && c.anchor[i] === from.index
    const onNew = (i: number) => c.state[i]! >= LATCHED && c.anchor[i] === to.index
    expect(count(c, onOld)).toBeGreaterThanOrEqual(14)
    // The dragline is fixed where it left (the move is one frame old).
    expect(Math.hypot(c.tailX - start.x, c.tailY - start.y)).toBeLessThan(1)

    const before = Array.from({ length: LEGS }, (_, i) => onOld(i))
    const letGo: { frame: number; leg: number; ahead: number; length: number }[] = []
    let mostAtOnce = 0
    let between = 0
    let longest = 0
    let frame = 0
    while (scene.show.phase === 'travel' && frame < 600) {
      const body = { x: c.x, y: c.y }
      const feet = Array.from({ length: LEGS }, (_, i) => ({ x: c.footX[i]!, y: c.footY[i]! }))
      scene.tick(FRAME)
      frame++
      let now = 0
      for (let i = 0; i < LEGS; i++) {
        if (before[i] && !onOld(i)) {
          now++
          const f = feet[i]!
          const length = Math.hypot(f.x - body.x, f.y - body.y)
          letGo.push({ frame, leg: i, ahead: ((f.x - body.x) * dir.x + (f.y - body.y) * dir.y) / length, length })
        }
        before[i] = onOld(i)
        if (onOld(i)) longest = Math.max(longest, lengthOf(c, i))
      }
      mostAtOnce = Math.max(mostAtOnce, now)
      if (count(c, onOld) >= 3 && count(c, onNew) >= 3) between++
    }
    // A ripple: a few at a time (never more than two in one frame), over more than half a second on the wall.
    expect(letGo.length).toBeGreaterThanOrEqual(14)
    expect(mostAtOnce).toBeLessThanOrEqual(2)
    expect(letGo.at(-1)!.frame - letGo[0]!.frame).toBeGreaterThan(36)
    expect(new Set(letGo.map((l) => l.frame)).size).toBeGreaterThanOrEqual(10)
    // The feet in the body's way go first; the ones behind hold on and are stretched long before they go.
    for (const l of letGo.slice(0, 3)) expect(l.ahead).toBeGreaterThan(0)
    const behind = letGo.filter((l) => l.ahead < 0)
    expect(behind.length).toBeGreaterThanOrEqual(6)
    expect(Math.max(...behind.map((l) => l.length))).toBeGreaterThan(220)
    expect(longest).toBeGreaterThan(220)
    expect(longest).toBeLessThan(STRETCH_MAX + 10)
    // For a while it hangs between the two clusters: feet on both.
    expect(between).toBeGreaterThan(12)
    // Arrived: the body is on the new cluster; soon no foot is on the old one and most are on the new.
    expect(scene.show.phase).toBe('read')
    expect(Math.hypot(c.x - to.x, c.y - to.y)).toBeLessThan(to.r)
    for (let i = 0; i < 90; i++) scene.tick(FRAME)
    expect(count(c, onOld)).toBe(0)
    expect(count(c, onNew)).toBeGreaterThanOrEqual(10)
  })

  it('moves smoothly: no jump of the body, a foot or a curve from one frame to the next, and no jolt at either end of a move', () => {
    const scene = newScene()
    scene.load(sweep, run, true)
    const c = crawlerOf(scene)
    const cv = new Float64Array(LEGS * 8)
    const last = new Float64Array(LEGS * 8)
    for (let i = 0; i < LEGS; i++) c.legCurve(i, scene.time, last, i * 8)
    let x = c.x
    let y = c.y
    let speed = 0
    let phase = scene.show.phase
    let fastest = 0
    let jolt = 0
    let footFastest = 0
    let curveFastest = 0
    const starts: number[] = []
    const ends: number[] = []
    play(scene, 20_000, () => {
      const v = Math.hypot(c.x - x, c.y - y)
      fastest = Math.max(fastest, v)
      jolt = Math.max(jolt, Math.abs(v - speed))
      if (scene.show.phase !== phase) {
        // The first frame of a move, and the first frame of the stay after it.
        if (scene.show.phase === 'travel') starts.push(v)
        else if (phase === 'travel') ends.push(v)
        phase = scene.show.phase
      }
      x = c.x
      y = c.y
      speed = v
      for (let i = 0; i < LEGS; i++) {
        const o = i * 8
        c.legCurve(i, scene.time, cv, o)
        footFastest = Math.max(footFastest, Math.hypot(cv[o + 6]! - last[o + 6]!, cv[o + 7]! - last[o + 7]!))
        for (let k = 0; k < 6; k += 2) curveFastest = Math.max(curveFastest, Math.hypot(cv[o + k]! - last[o + k]!, cv[o + k + 1]! - last[o + k + 1]!))
      }
      last.set(cv)
    })
    expect(scene.getSnapshot().mode).toBe('idle')
    expect(starts.length).toBeGreaterThanOrEqual(10)
    // World px per frame (a frame is 25 ms of show time; the reading view shows a world px as 0.6 to 0.75 screen px).
    expect(fastest).toBeGreaterThan(4)
    expect(fastest).toBeLessThan(10)
    expect(jolt).toBeLessThan(0.45)
    for (const v of starts) expect(v).toBeLessThan(0.6)
    for (const v of ends) expect(v).toBeLessThan(1.6)
    expect(footFastest).toBeLessThan(26)
    expect(curveFastest).toBeLessThan(30)
  })

  it('gives the same motion for the same show, down to every foot, whatever the frame times', () => {
    const trace = () => {
      const scene = newScene()
      scene.load(sweep, run, true)
      const c = crawlerOf(scene)
      const out: number[] = []
      for (let i = 0; i < 1800; i++) {
        scene.tick(i % 7 === 3 ? 41 : i % 5 === 0 ? 9 : FRAME)
        out.push(c.x, c.y, ...c.footX, ...c.footY, ...c.state)
      }
      return out
    }
    expect(trace()).toEqual(trace())
  })

  it('comes through a stalled frame: half a second at once moves nothing further than a move would', () => {
    const scene = newScene()
    scene.load(sweep, run, true)
    const c = crawlerOf(scene)
    untilLeaving(scene)
    for (let i = 0; i < 20; i++) scene.tick(FRAME)
    scene.tick(400)
    for (let i = 0; i < LEGS; i++) {
      expect(Number.isFinite(c.footX[i]! + c.footY[i]!)).toBe(true)
      if (c.state[i] !== HOLD) expect(lengthOf(c, i)).toBeLessThan(FOOT_CAP + 10)
    }
    const box = c.bounds({ minX: 0, minY: 0, maxX: 0, maxY: 0 })
    expect(box.maxX - box.minX).toBeLessThan(REACH * 3.2)
    expect(box.maxY - box.minY).toBeLessThan(REACH * 3.2)
  })

  it('rests when the show is over: every foot down or drawn in, nothing in flight, the dragline gone', () => {
    const scene = newScene()
    scene.load(sweep, run, true)
    play(scene, 20_000, () => {})
    for (let i = 0; i < 600; i++) scene.tick(FRAME)
    const c = crawlerOf(scene)
    expect(c.still()).toBe(true)
    expect(count(c, (i) => c.state[i] === FLY || c.state[i] === HOLD)).toBe(0)
    expect(count(c, (i) => c.state[i] === LATCHED)).toBeGreaterThanOrEqual(10)
    expect(c.tailA).toBeLessThan(0.01)
    expect(c.aimA).toBeLessThan(0.01)
    const feet = [...c.footX, ...c.footY]
    for (let i = 0; i < 300; i++) scene.tick(FRAME)
    expect([...c.footX, ...c.footY]).toEqual(feet)
  })
})

describe('the globe crawler on a move by way of a cluster between', () => {
  /** Drive a creature by hand: the scene only supplies the galaxy and the footholds. */
  function byHand() {
    const scene = newScene()
    const ctx = (scene as unknown as { ctx: SpiderContext }).ctx
    const c = new GlobeCrawler(ctx)
    const world = scene.world
    const events: ShowEvent[] = []
    const show: ShowState = { phase: 'rest', t: 0, dur: 0, clock: 0, time: 0, move: null, cluster: null, reading: null, stay: [], events, world }
    const tell = (dt: number, ...what: ShowEvent[]) => {
      events.length = 0
      events.push(...what)
      show.clock += dt * 1000
      show.time += dt / 1.5
      c.update(dt, show)
    }
    return { scene, world, c, show, tell }
  }

  it('glides through the middle cluster without stopping, stretch after stretch, and ends where the move ends', () => {
    const { world, c, show, tell } = byHand()
    // Three clusters in a row along two threads.
    const a = world.clusters[world.tour[0]!]!
    const b = world.clusters[a.links[0]!]!
    const far = world.clusters[b.links.find((k) => k !== a.index && !a.links.includes(k)) ?? b.links.find((k) => k !== a.index)!]!
    const clusters: Cluster[] = [a, b, far]
    const move: Move = { path: [{ x: a.x, y: a.y }, { x: b.x, y: b.y }, { x: far.x, y: far.y }], clusters, first: far.bubbles[0] ?? null, ms: 6400 }
    tell(0, { kind: 'place', x: a.x, y: a.y, cluster: a })
    c.planMove(move)
    const end = move.path[2]!
    expect(Math.hypot(end.x - far.x, end.y - far.y)).toBeLessThan(far.r)
    show.phase = 'travel'
    show.move = move
    tell(0, { kind: 'depart', move })
    let x = c.x
    let y = c.y
    let speed = 0
    let jolt = 0
    let slowest = Infinity
    let nearest = Infinity
    const anchors = new Set<number>()
    for (let i = 0; i < 256; i++) {
      tell(0.025)
      const v = Math.hypot(c.x - x, c.y - y)
      jolt = Math.max(jolt, Math.abs(v - speed))
      if (i > 60 && i < 200) slowest = Math.min(slowest, v)
      nearest = Math.min(nearest, Math.hypot(c.x - b.x, c.y - b.y))
      x = c.x
      y = c.y
      speed = v
      for (let k = 0; k < LEGS; k++) if (c.state[k]! >= LATCHED) anchors.add(c.anchor[k]!)
      for (let k = 0; k < LEGS; k++) if (c.state[k] !== HOLD) expect(lengthOf(c, k)).toBeLessThan(FOOT_CAP + 10)
    }
    // It went by way of the middle cluster (cutting the corner a little), never stopping there, and held onto all three in turn.
    expect(nearest).toBeLessThan(b.r)
    expect(slowest).toBeGreaterThan(1.5)
    expect(jolt).toBeLessThan(0.6)
    expect(anchors.has(a.index) && anchors.has(b.index) && anchors.has(far.index)).toBe(true)
    show.phase = 'read'
    show.move = null
    tell(0.025, { kind: 'arrive', cluster: far })
    for (let i = 0; i < 120; i++) tell(0.025)
    expect(Math.hypot(c.x - end.x, c.y - end.y)).toBeLessThan(30)
    expect(count(c, (k) => c.state[k]! >= LATCHED && c.anchor[k] !== far.index)).toBe(0)
  })

  it('draws itself in few canvas calls', () => {
    const { c, tell, scene } = byHand()
    let calls = 0
    const store: Record<string, unknown> = {}
    const g = new Proxy(store, {
      get: (target, key: string) => (key in target ? target[key] : () => (calls++, key === 'createRadialGradient' ? { addColorStop() {} } : undefined)),
      set: (target, key: string, value) => ((target[key] = value), true),
    }) as unknown as CanvasRenderingContext2D
    const camera: DrawContext = { view: { x: 0, y: 0, zoom: 0.7 }, viewport: scene.viewport, px: 1 / 0.7, time: 3, still: false, makeCanvas: (width, height) => ({ width, height, getContext: () => g }) as unknown as HTMLCanvasElement }
    tell(0.025)
    c.draw(g, camera)
    calls = 0
    c.draw(g, camera)
    // (The guide asks for about 150 a frame.)
    expect(calls).toBeGreaterThan(80)
    expect(calls).toBeLessThan(190)
  })
})
