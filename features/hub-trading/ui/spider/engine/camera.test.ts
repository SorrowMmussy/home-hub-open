import { describe, expect, it } from 'vitest'
import { MOCK_SOURCES, mockRun, mockSweep } from '../mock'
import {
  FOCUS_SHARE,
  FOCUS_SHARE_MIN,
  cameraAt,
  cameraSettled,
  cameraView,
  clusterZoom,
  damp,
  frameCluster,
  frameTravel,
  keepInView,
  overviewView,
  snapCamera,
  stepCamera,
} from './camera'
import { groupClusters } from './families'
import { CLOUD_EXTENT, layoutWorld, toScreen, type Cluster, type View, type Viewport, type World } from './layout'

describe('camera', () => {
  it('glides to its target without overshooting or bouncing (critically damped)', () => {
    const cam = cameraAt({ x: 0, y: 0, zoom: 0.4 })
    const target = { x: 600, y: -200, zoom: 1.2 }
    let lastX = 0
    let lastZoom = 0.4
    for (let i = 0; i < 60 * 6; i++) {
      stepCamera(cam, target, 1 / 60)
      const v = cameraView(cam)
      expect(v.x).toBeGreaterThanOrEqual(lastX - 1e-9)
      expect(v.x).toBeLessThanOrEqual(600 + 1e-6)
      expect(v.zoom).toBeGreaterThanOrEqual(lastZoom - 1e-9)
      expect(v.zoom).toBeLessThanOrEqual(1.2 + 1e-6)
      lastX = v.x
      lastZoom = v.zoom
    }
    expect(cameraSettled(cam, target)).toBe(true)
  })

  it('takes two to three seconds to arrive', () => {
    const cam = cameraAt({ x: 0, y: 0, zoom: 1 })
    const target = { x: 500, y: 0, zoom: 1 }
    for (let i = 0; i < 60; i++) stepCamera(cam, target, 1 / 60)
    expect(cameraView(cam).x).toBeLessThan(400) // still on its way after 1 s
    for (let i = 0; i < 120; i++) stepCamera(cam, target, 1 / 60)
    expect(cameraView(cam).x).toBeGreaterThan(480) // nearly there after 3 s
  })

  it('ends up in the same place whatever the frame rate', () => {
    const a = cameraAt({ x: 0, y: 0, zoom: 0.5 })
    const b = cameraAt({ x: 0, y: 0, zoom: 0.5 })
    const target = { x: 300, y: 100, zoom: 1 }
    for (let i = 0; i < 120; i++) stepCamera(a, target, 1 / 120)
    for (let i = 0; i < 10; i++) stepCamera(b, target, 1 / 10)
    expect(cameraView(a).x).toBeCloseTo(cameraView(b).x, 6)
    expect(cameraView(a).zoom).toBeCloseTo(cameraView(b).zoom, 6)
  })

  it('can jump (reduced motion, a resize)', () => {
    const cam = cameraAt({ x: 0, y: 0, zoom: 1 })
    snapCamera(cam, { x: 50, y: 60, zoom: 2 })
    expect(cameraView(cam)).toEqual({ x: 50, y: 60, zoom: 2 })
    expect(cameraSettled(cam, { x: 50, y: 60, zoom: 2 })).toBe(true)
  })
})

describe('damp: the critically damped spring every easing uses', () => {
  it('arrives without passing its goal, from rest or with a push toward it', () => {
    for (const v0 of [0, 300]) {
      const s = { x: 0, v: v0 }
      let last = 0
      for (let i = 0; i < 600; i++) {
        damp(s, 100, 6, 1 / 60)
        expect(s.x).toBeGreaterThanOrEqual(last - 1e-9)
        expect(s.x).toBeLessThanOrEqual(100 + 1e-9)
        last = s.x
      }
      expect(s.x).toBeCloseTo(100, 3)
      expect(Math.abs(s.v)).toBeLessThan(1e-3)
    }
  })

  it('is exact for any step size: one long step equals many short ones, and a huge step cannot blow up', () => {
    const a = { x: 5, v: -40 }
    const b = { x: 5, v: -40 }
    for (let i = 0; i < 240; i++) damp(a, 80, 4, 1 / 240)
    damp(b, 80, 4, 1)
    expect(b.x).toBeCloseTo(a.x, 9)
    expect(b.v).toBeCloseTo(a.v, 9)
    const c = { x: 0, v: 0 }
    damp(c, 50, 30, 10)
    expect(c.x).toBeCloseTo(50, 6)
    // No time, no change.
    expect(damp({ x: 3, v: 2 }, 50, 30, 0)).toEqual({ x: 3, v: 2 })
  })
})

const NOW = Date.parse('2026-11-24T20:30:00Z')
const ITEMS: Record<string, number> = Object.fromEntries(mockSweep(NOW, mockRun(NOW)).sources.map((s) => [s.source, s.last_ok_items ?? 0]))
/** The stage on a 1440 px desktop (the news wire covers its right), on a 390 px phone and on a very wide screen. */
const DESKTOP: Viewport = { width: 1114, height: 662, top: 0, right: 396 }
const PHONE: Viewport = { width: 366, height: 491, top: 0, right: 0 }
const WIDE: Viewport = { width: 1800, height: 800, top: 0, right: 420 }
const aspectOf = (vp: Viewport) => Math.min(1.8, Math.max(0.6, (vp.width - vp.right) / (vp.height - vp.top - 92)))
const galaxy = (vp: Viewport, sources = MOCK_SOURCES) => layoutWorld(groupClusters(sources), aspectOf(vp), ITEMS)
const MORE = [...MOCK_SOURCES, 'reddit-stocks', 'reddit-wsb', 'my-feed', 'other-feed', 'ft-world', 'ft-companies', 'bbc-world', 'guardian-world', 'reuters-top', 'fed-notes', 'treasury-press', 'sec-litigation']
/** How far a creature may reach from its body (a long-legged one): the frame leaves room for it at the cluster's edge. */
const REACH = 174

/** How far a disc is outside the free part of the stage, screen px (0: all of it is on). */
function outside(view: View, vp: Viewport, x: number, y: number, r: number): number {
  const p = toScreen(view, vp, x, y)
  const k = r * view.zoom
  return Math.max(0, k - p.x, p.x + k - (vp.width - vp.right), k - (p.y - vp.top), p.y + k - vp.height)
}

describe('frameCluster: the reading view', () => {
  it('desktop: the cluster about a third of the stage wide, whole, with its three nearest neighbours whole on the stage', () => {
    const vp = DESKTOP
    const world = galaxy(vp)
    const w = vp.width - vp.right
    const shares: number[] = []
    for (const c of world.clusters) {
      const view = frameCluster(world, c, vp, REACH)
      // The cluster itself: all of its cloud, with room for the spider standing at its edge.
      expect(outside(view, vp, c.x, c.y, c.r * 1.12)).toBe(0)
      const share = (2 * c.r * view.zoom) / w
      shares.push(share)
      expect(share).toBeGreaterThan(0.2)
      expect(share).toBeLessThan(0.38)
      // Its three nearest: every one of them whole.
      expect(c.near).toHaveLength(3)
      for (const i of c.near) expect(outside(view, vp, world.clusters[i]!.x, world.clusters[i]!.y, world.clusters[i]!.r)).toBeLessThan(0.5)
      // Not far off centre.
      const p = toScreen(view, vp, c.x, c.y)
      expect(Math.abs(p.x - w / 2)).toBeLessThanOrEqual(w * 0.24 + 1)
      expect(Math.abs(p.y - vp.height / 2)).toBeLessThanOrEqual(vp.height * 0.24 + 1)
      // Wider than the close-up, never wider than the whole galaxy.
      expect(view.zoom).toBeLessThan(clusterZoom(c, vp))
      expect(view.zoom).toBeGreaterThan(overviewView(world, vp).zoom)
    }
    // A cluster of mean size is 30 to 35 % of the stage when its neighbours leave it the room; on
    // average the clusters are a little under that (a small cluster is a little smaller on purpose).
    const mean = shares.reduce((s, v) => s + v, 0) / shares.length
    expect(mean).toBeGreaterThan(0.26)
    expect(mean).toBeLessThan(0.35)
    expect(Math.max(...shares)).toBeGreaterThan(0.3)
  })

  it('aims for a third of the stage and gives way only as far as the neighbours need', () => {
    const vp = DESKTOP
    const world = galaxy(vp)
    const w = vp.width - vp.right
    for (const c of world.clusters) {
      const zoom = frameCluster(world, c, vp, REACH).zoom
      const size = Math.sqrt(world.mean / c.r)
      expect(zoom).toBeLessThanOrEqual(((FOCUS_SHARE * w) / (2 * world.mean)) * size + 1e-9)
      expect(zoom).toBeGreaterThanOrEqual(((FOCUS_SHARE_MIN * w) / (2 * world.mean)) * size - 1e-9)
    }
  })

  it('uses about one zoom for every cluster of a galaxy, so a jump is mostly a pan', () => {
    for (const vp of [DESKTOP, PHONE, WIDE]) {
      const world = galaxy(vp)
      const zooms = world.clusters.map((c) => frameCluster(world, c, vp, REACH).zoom)
      expect(Math.max(...zooms) / Math.min(...zooms)).toBeLessThan(1.45)
    }
  })

  it('phone: the cluster whole and larger, its nearest neighbour whole and the near side of the second on the stage', () => {
    const vp = PHONE
    const world = galaxy(vp)
    for (const c of world.clusters) {
      const view = frameCluster(world, c, vp, REACH)
      expect(outside(view, vp, c.x, c.y, c.r * 1.12)).toBe(0)
      const share = (2 * c.r * view.zoom) / vp.width
      expect(share).toBeGreaterThan(0.28)
      expect(share).toBeLessThan(0.6)
      const [first, second] = c.near.map((i) => world.clusters[i]!) as [Cluster, Cluster]
      // The nearest: at least nine tenths of its cloud's width is on the stage.
      expect(outside(view, vp, first.x, first.y, first.r)).toBeLessThan(first.r * view.zoom * 0.2)
      // The second: its side toward the cluster in focus.
      const d = Math.hypot(c.x - second.x, c.y - second.y)
      expect(outside(view, vp, second.x + ((c.x - second.x) / d) * second.r * 0.5, second.y + ((c.y - second.y) / d) * second.r * 0.5, 0)).toBeLessThan(0.5)
    }
  })

  it('a very wide stage and a larger install: still the three nearest on the stage', () => {
    for (const [vp, world] of [
      [WIDE, galaxy(WIDE)],
      [DESKTOP, galaxy(DESKTOP, MORE)],
      [WIDE, galaxy(WIDE, MORE)],
    ] as [Viewport, World][]) {
      for (const c of world.clusters) {
        const view = frameCluster(world, c, vp, REACH)
        expect(outside(view, vp, c.x, c.y, c.r * 1.12)).toBe(0)
        for (const i of c.near) {
          const o = world.clusters[i]!
          // Whole, or (the third, when the stage is too small for all of it at the least zoom) all but a sliver.
          expect(outside(view, vp, o.x, o.y, o.r)).toBeLessThan(o.r * view.zoom * 0.3)
        }
      }
    }
  })

  it('takes a cluster, its id or its index, and falls back to the overview for one it does not know', () => {
    const world = galaxy(DESKTOP)
    const c = world.clusters[3]!
    const view = frameCluster(world, c, DESKTOP, REACH)
    expect(frameCluster(world, c.id, DESKTOP, REACH)).toEqual(view)
    expect(frameCluster(world, c.index, DESKTOP, REACH)).toEqual(view)
    expect(frameCluster(world, 'no-such-cluster', DESKTOP)).toEqual(overviewView(world, DESKTOP))
    // More reach, more room round the cluster: never closer.
    expect(frameCluster(world, c, DESKTOP, 400).zoom).toBeLessThanOrEqual(view.zoom)
  })
})

describe('overview and close-up', () => {
  it('the overview holds every cluster with its strands', () => {
    for (const vp of [DESKTOP, PHONE, WIDE]) {
      const world = galaxy(vp)
      const view = overviewView(world, vp)
      for (const c of world.clusters) expect(outside(view, vp, c.x, c.y, c.r * CLOUD_EXTENT)).toBe(0)
    }
  })

  it('the close-up of one cluster fits the stage with room to spare', () => {
    for (const vp of [DESKTOP, PHONE]) {
      const world = galaxy(vp)
      for (const c of world.clusters) {
        const zoom = clusterZoom(c, vp)
        // The dense cloud always fits; on a phone only its loose strands may run off the sides.
        expect(c.r * 2.25 * zoom).toBeLessThanOrEqual((vp.width - vp.right) * 0.92)
        expect(c.r * CLOUD_EXTENT * 2 * zoom).toBeLessThanOrEqual(vp.height * 0.8)
        expect(zoom).toBeGreaterThan(overviewView(world, vp).zoom * 1.5)
      }
    }
  })
})

describe('keepInView and frameTravel: the view on a move', () => {
  const vp = DESKTOP
  const world = galaxy(vp)

  it('keeps a box on the stage by moving the view as little as it takes, or zooming out when it must', () => {
    const w = vp.width - vp.right
    const inside = (v: View, x: number, y: number, pad: number) => {
      const p = toScreen(v, vp, x, y)
      return p.x >= pad - 1e-6 && p.x <= w - pad + 1e-6 && p.y >= pad - 1e-6 && p.y <= vp.height - pad + 1e-6
    }
    // Already in view: nothing changes.
    expect(keepInView({ x: 0, y: 0, zoom: 0.5 }, vp, -100, -100, 100, 100, 20)).toEqual({ x: 0, y: 0, zoom: 0.5 })
    // Off to one side: the view moves just far enough, the zoom stays.
    const moved = keepInView({ x: 0, y: 0, zoom: 0.5 }, vp, 900, -50, 1000, 50, 20)
    expect(moved.zoom).toBe(0.5)
    expect(moved.y).toBe(0)
    expect(toScreen(moved, vp, 1000, 0).x).toBeCloseTo(w - 20)
    // Too large for the stage at this zoom: further out, and then all of it is in.
    const out = keepInView({ x: 0, y: 0, zoom: 0.5 }, vp, -1200, -300, 1200, 300, 20)
    expect(out.zoom).toBeLessThan(0.5)
    expect(inside(out, -1200, -300, 20)).toBe(true)
    expect(inside(out, 1200, 300, 20)).toBe(true)
    // A box that moves a little moves the view a little (the camera follows it without a jump).
    let last = keepInView({ x: 0, y: 0, zoom: 0.5 }, vp, 0, 0, 100, 100, 20)
    for (let x = 0; x <= 2400; x += 4) {
      const v = keepInView({ x: 0, y: 0, zoom: 0.5 }, vp, -200, -100, x, 100, 20)
      expect(Math.abs(v.x - last.x)).toBeLessThanOrEqual(4.01)
      expect(Math.abs(Math.log(v.zoom / last.zoom))).toBeLessThan(0.01)
      last = { ...v }
    }
  })

  it('frames a move: the cluster it goes to with its neighbours, and the middle of the one it leaves', () => {
    for (const to of world.clusters) {
      for (const i of to.links) {
        const from = world.clusters[i]!
        const view = frameTravel(world, from, to, vp, REACH)
        const reading = frameCluster(world, to, vp, REACH)
        // The target cluster is whole, the place it leaves is on the stage.
        expect(outside(view, vp, to.x, to.y, to.r)).toBeLessThan(0.5)
        expect(outside(view, vp, from.x, from.y, from.r * 0.5)).toBeLessThan(0.5)
        // Never closer than the reading view, and the same view when that already holds both.
        expect(view.zoom).toBeLessThanOrEqual(reading.zoom + 1e-9)
        if (outside(reading, vp, from.x, from.y, from.r * 0.5 + 90) === 0) expect(view).toEqual(reading)
      }
    }
  })

  it('holds a box as well (the creature and the spot it lands on) and closes in on the reading view as the box shrinks onto the target', () => {
    const to = world.clusters[0]!
    const from = world.clusters[to.links[0]!]!
    const reading = frameCluster(world, to, vp, REACH)
    let last: View | null = null
    for (let k = 0; k <= 100; k++) {
      // The creature on its way from one middle to the other.
      const x = from.x + ((to.x - from.x) * k) / 100
      const y = from.y + ((to.y - from.y) * k) / 100
      const box = { minX: Math.min(x, to.x) - 120, minY: Math.min(y, to.y) - 120, maxX: Math.max(x, to.x) + 120, maxY: Math.max(y, to.y) + 120 }
      const view = frameTravel(world, null, to, vp, REACH, box)
      expect(outside(view, vp, x, y, 100)).toBe(0)
      if (last) {
        // No jump from one step of the way to the next, and it only ever closes in.
        expect(Math.hypot(view.x - last.x, view.y - last.y)).toBeLessThan(12)
        expect(view.zoom).toBeGreaterThanOrEqual(last.zoom - 1e-9)
      }
      last = { ...view }
    }
    expect(last).toEqual(reading)
    // Nothing to hold: the reading view.
    expect(frameTravel(world, null, to, vp, REACH)).toEqual(reading)
  })
})
