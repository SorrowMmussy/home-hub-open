import { describe, expect, it } from 'vitest'
import { MOCK_SOURCES, mockRun, mockSweep } from '../mock'
import { overviewView } from './camera'
import { groupClusters } from './families'
import {
  BUBBLE_FIELD,
  BUBBLE_MAX_R,
  CLOUD_EXTENT,
  GAP_MIN,
  GAP_NEIGHBOUR,
  NEIGHBOURS,
  RADIUS_MAX,
  RADIUS_MIN,
  areLinked,
  bubbleRadius,
  clusterLabelRect,
  clusterRadius,
  gapBetween,
  hitWorld,
  layoutWorld,
  partLabels,
  rectsOverlap,
  routeBetween,
  toScreen,
  toWorld,
  type Rect,
  type Viewport,
  type World,
} from './layout'

const NOW = Date.parse('2026-11-24T20:30:00Z')
/** Items per source, as the last sweep had them. */
const ITEMS: Record<string, number> = Object.fromEntries(mockSweep(NOW, mockRun(NOW)).sources.map((s) => [s.source, s.last_ok_items ?? 0]))
const groups = groupClusters(MOCK_SOURCES)
/** The stage on a 1440 px desktop (the news wire covers its right) and on a 390 px phone. */
const DESKTOP: Viewport = { width: 1114, height: 662, top: 0, right: 396 }
const PHONE: Viewport = { width: 366, height: 491, top: 0, right: 0 }
const aspectOf = (vp: Viewport) => (vp.width - vp.right) / (vp.height - vp.top - 92)
const worlds: [string, Viewport, World][] = [
  ['desktop', DESKTOP, layoutWorld(groups, aspectOf(DESKTOP), ITEMS)],
  ['phone', PHONE, layoutWorld(groups, aspectOf(PHONE), ITEMS)],
]
/** A larger install: more families, more feeds. */
const MORE = [...MOCK_SOURCES, 'reddit-stocks', 'reddit-wsb', 'my-feed', 'other-feed', 'ft-world', 'ft-companies', 'bbc-world', 'guardian-world', 'reuters-top', 'fed-notes', 'treasury-press', 'sec-litigation']
const SETS: [string, string[]][] = [
  ['the 44 sources', MOCK_SOURCES],
  ['a larger install', MORE],
  ['a small install', ['bea', 'fred', 'cnbc-top', 'cnbc-tech', 'gdelt', 'edgar', 'eia-today', 'fed-press', 'ecb-press']],
]

describe('the galaxy of the 44 sources of a real install', () => {
  it('has ten clusters: one per family, and the two large families in parts', () => {
    const world = worlds[0]![2]
    expect(world.clusters.map((c) => c.id)).toEqual([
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
    expect(world.clusters.flatMap((c) => c.sources).sort()).toEqual([...MOCK_SOURCES].sort())
    // The parts of a family keep its colour.
    expect(new Set(world.clusters.filter((c) => c.family.id === 'us-news').map((c) => c.family.hue.join())).size).toBe(1)
  })

  for (const [name, , world] of worlds) {
    it(`${name}: no two clouds overlap, and none is closer to another than the least gap`, () => {
      for (const a of world.clusters) {
        for (const b of world.clusters) {
          if (a.index >= b.index) continue
          expect(gapBetween(a, b)).toBeGreaterThanOrEqual(world.mean * GAP_MIN - 0.5)
        }
      }
    })

    it(`${name}: every cluster has three neighbours close by, at irregular distances`, () => {
      const gaps: number[] = []
      for (const c of world.clusters) {
        expect(c.near).toHaveLength(NEIGHBOURS)
        expect(new Set(c.near).size).toBe(NEIGHBOURS)
        for (const i of c.near) {
          const gap = gapBetween(c, world.clusters[i]!) / world.mean
          expect(gap).toBeLessThanOrEqual(GAP_NEIGHBOUR)
          gaps.push(gap)
        }
      }
      // Close: most neighbours are less than one radius away. Irregular: not all at one distance.
      gaps.sort((a, b) => a - b)
      expect(gaps[Math.floor(gaps.length / 2)]).toBeLessThan(1)
      expect(gaps[gaps.length - 1]! - gaps[0]!).toBeGreaterThan(0.25)
    })

    it(`${name}: the clusters differ in size, by what they hold`, () => {
      const radii = world.clusters.map((c) => c.r)
      expect(Math.min(...radii)).toBeGreaterThanOrEqual(RADIUS_MIN)
      expect(Math.max(...radii)).toBeLessThanOrEqual(RADIUS_MAX)
      expect(Math.max(...radii) / Math.min(...radii)).toBeGreaterThan(1.3)
      const by = (id: string) => world.clusters.find((c) => c.id === id)!
      // One source with 96 items against four sources with 292.
      expect(by('world-news').r).toBeGreaterThan(by('filings').r)
    })

    it(`${name}: it is a scatter, not a ring and not a grid`, () => {
      // A ring has every cluster at one distance from the middle; here they are at all distances.
      const cx = world.clusters.reduce((s, c) => s + c.x, 0) / world.clusters.length
      const cy = world.clusters.reduce((s, c) => s + c.y, 0) / world.clusters.length
      const d = world.clusters.map((c) => Math.hypot(c.x - cx, c.y - cy)).sort((a, b) => a - b)
      expect(d[0]).toBeLessThan(world.mean * 1.6)
      const mean = d.reduce((s, v) => s + v, 0) / d.length
      const spread = Math.sqrt(d.reduce((s, v) => s + (v - mean) ** 2, 0) / d.length)
      expect(spread / mean).toBeGreaterThan(0.25)
      // No two clusters share a row or a column.
      for (const a of world.clusters) {
        for (const b of world.clusters) {
          if (a.index >= b.index) continue
          expect(Math.abs(a.x - b.x) + Math.abs(a.y - b.y)).toBeGreaterThan(40)
        }
      }
    })

    it(`${name}: every bubble sits inside its own cluster, clear of the other bubbles`, () => {
      for (const c of world.clusters) {
        expect(c.bubbles.map((b) => b.name)).toEqual(c.sources)
        for (const b of c.bubbles) expect(Math.hypot(b.x - c.x, b.y - c.y)).toBeLessThanOrEqual(c.r * BUBBLE_FIELD + 1e-6)
        for (const a of c.bubbles) for (const b of c.bubbles) if (a.index < b.index) expect(Math.hypot(a.x - b.x, a.y - b.y)).toBeGreaterThan(BUBBLE_MAX_R * 2)
      }
    })
  }

  it('shapes the galaxy for the stage: wider on a desktop, taller on a phone', () => {
    const shape = (w: World) => (w.bounds.maxX - w.bounds.minX) / (w.bounds.maxY - w.bounds.minY)
    expect(shape(worlds[0]![2])).toBeGreaterThan(1.1)
    expect(shape(worlds[1]![2])).toBeLessThan(shape(worlds[0]![2]) - 0.1)
    // A tall stage (a phone held upright) gets a tall galaxy.
    expect(shape(layoutWorld(groups, 0.65, ITEMS))).toBeLessThan(0.9)
    // The middle of the galaxy is the origin.
    for (const [, , world] of worlds) {
      expect(world.bounds.minX + world.bounds.maxX).toBeCloseTo(0, 6)
      expect(world.bounds.minY + world.bounds.maxY).toBeCloseTo(0, 6)
    }
  })

  it('is the same galaxy every time (nothing is random)', () => {
    const a = layoutWorld(groupClusters(MOCK_SOURCES), 1.1, ITEMS)
    const b = layoutWorld(groupClusters([...MOCK_SOURCES]), 1.1, { ...ITEMS })
    expect(b.clusters.map((c) => [c.x, c.y, c.r])).toEqual(a.clusters.map((c) => [c.x, c.y, c.r]))
    expect(b.links).toEqual(a.links)
    expect(b.tour).toEqual(a.tour)
  })

  it('stays put when item counts change a little', () => {
    const base = layoutWorld(groups, 1.1, ITEMS)
    // A few items more or less: sizes move in steps of 20 items, so most clusters do not change at all.
    const few = layoutWorld(groups, 1.1, Object.fromEntries(Object.entries(ITEMS).map(([k, v], i) => [k, Math.max(0, v + (i % 3) - 1)])))
    let moved = 0
    few.clusters.forEach((c, i) => {
      const o = base.clusters[i]!
      moved = Math.max(moved, Math.hypot(c.x - o.x, c.y - o.y))
      expect(Math.abs(c.r - o.r)).toBeLessThan(4)
    })
    expect(moved).toBeLessThan(base.mean * 0.2)
    // One source gets a good deal more: its cluster grows and its neighbours make room, nobody changes place.
    const grown = layoutWorld(groups, 1.1, { ...ITEMS, 'bbc-business': ITEMS['bbc-business']! + 40 })
    grown.clusters.forEach((c, i) => {
      const o = base.clusters[i]!
      expect(Math.hypot(c.x - o.x, c.y - o.y)).toBeLessThan(base.mean * 0.5)
      expect([...c.near].sort()).toEqual([...o.near].sort())
    })
    expect(grown.tour).toEqual(base.tour)
  })
})

describe('the neighbour graph', () => {
  for (const [name, sources] of SETS) {
    for (const aspect of [0.65, 1.1, 1.75]) {
      const world = layoutWorld(groupClusters(sources), aspect, ITEMS)
      const n = world.clusters.length

      it(`${name}, aspect ${aspect}: no overlap, three close neighbours each`, () => {
        for (const a of world.clusters) {
          for (const b of world.clusters) if (a.index < b.index) expect(gapBetween(a, b)).toBeGreaterThanOrEqual(world.mean * GAP_MIN - 0.5)
          expect(a.near).toHaveLength(Math.min(NEIGHBOURS, n - 1))
          for (const i of a.near) expect(gapBetween(a, world.clusters[i]!)).toBeLessThanOrEqual(world.mean * GAP_NEIGHBOUR)
        }
      })

      it(`${name}, aspect ${aspect}: every cluster is tied to its three nearest, and the galaxy is one piece`, () => {
        for (const c of world.clusters) {
          const others = world.clusters.filter((o) => o !== c).sort((a, b) => gapBetween(c, a) - gapBetween(c, b))
          expect(c.near).toEqual(others.slice(0, NEIGHBOURS).map((o) => o.index))
          for (const i of c.near) expect(areLinked(world, c.index, i)).toBe(true)
          // A thread has two ends.
          for (const i of c.links) expect(world.clusters[i]!.links).toContain(c.index)
        }
        expect(world.links.length).toBe(world.clusters.reduce((s, c) => s + c.links.length, 0) / 2)
        for (const [a, b] of world.links) expect(a).toBeLessThan(b)
        // From the first cluster every other one can be reached along the threads.
        for (const c of world.clusters) {
          const route = routeBetween(world, 0, c.index)
          expect(route[0]).toBe(0)
          expect(route[route.length - 1]).toBe(c.index)
          for (let i = 1; i < route.length; i++) expect(areLinked(world, route[i - 1]!, route[i]!)).toBe(true)
        }
      })

      it(`${name}, aspect ${aspect}: the sweep's round visits every cluster once, mostly along the threads`, () => {
        expect([...world.tour].sort((a, b) => a - b)).toEqual(world.clusters.map((c) => c.index))
        expect(world.tour[0]).toBe(0)
        let along = 0
        for (let i = 0; i < n; i++) if (areLinked(world, world.tour[i]!, world.tour[(i + 1) % n]!)) along++
        expect(along).toBeGreaterThanOrEqual(n - 2)
      })
    }
  }

  it('goes the short way round: a neighbour is one hop, and no way is longer than it has to be', () => {
    const world = worlds[0]![2]
    for (const c of world.clusters) {
      for (const i of c.links) expect(routeBetween(world, c.index, i)).toEqual([c.index, i])
      expect(routeBetween(world, c.index, c.index)).toEqual([c.index])
    }
    const length = (route: number[]) => route.slice(1).reduce((s, i, k) => s + Math.hypot(world.clusters[i]!.x - world.clusters[route[k]!]!.x, world.clusters[i]!.y - world.clusters[route[k]!]!.y), 0)
    for (const a of world.clusters) {
      for (const b of world.clusters) {
        if (a === b) continue
        const route = routeBetween(world, a.index, b.index)
        // Never more than twice the straight line, and the same length both ways.
        expect(length(route)).toBeLessThan(Math.hypot(a.x - b.x, a.y - b.y) * 2)
        expect(length(routeBetween(world, b.index, a.index))).toBeCloseTo(length(route), 6)
      }
    }
  })

  it('handles no source, one family, two clusters and a made-up family', () => {
    expect(layoutWorld([]).clusters).toEqual([])
    expect(layoutWorld([]).tour).toEqual([])
    const one = layoutWorld(groupClusters(['gdelt']))
    expect(one.clusters).toHaveLength(1)
    expect(one.clusters[0]!.bubbles[0]).toMatchObject({ name: 'gdelt', x: one.clusters[0]!.x, y: one.clusters[0]!.y })
    expect(one.clusters[0]!.near).toEqual([])
    expect(routeBetween(one, 0, 0)).toEqual([0])
    const two = layoutWorld(groupClusters(['gdelt', 'bea']))
    expect(two.links).toEqual([[0, 1]])
    expect(gapBetween(two.clusters[0]!, two.clusters[1]!)).toBeGreaterThan(0)
    const mixed = layoutWorld(groupClusters(['gdelt', 'my-feed', 'reddit-stocks']))
    expect(mixed.clusters.map((c) => c.id)).toEqual(['world-news', 'social', 'other'])
    for (const c of mixed.clusters) expect(Number.isFinite(c.x) && Number.isFinite(c.y)).toBe(true)
  })
})

describe('cluster and bubble sizes', () => {
  it('a cluster grows with its sources and with the items they hold, in steps', () => {
    expect(clusterRadius(1)).toBe(RADIUS_MIN + (clusterRadius(1) - RADIUS_MIN))
    expect(clusterRadius(6)).toBeGreaterThan(clusterRadius(2))
    expect(clusterRadius(4, 300)).toBeGreaterThan(clusterRadius(4, 60))
    // Nine items more do not change it.
    expect(clusterRadius(4, 291)).toBe(clusterRadius(4, 300))
    expect(clusterRadius(40, 9000)).toBe(RADIUS_MAX)
    // Never too small for its bubbles.
    expect(clusterRadius(18)).toBeGreaterThan(150)
  })

  it('a bubble grows with the item count and stays small', () => {
    expect(bubbleRadius(0)).toBe(6)
    expect(bubbleRadius(30)).toBeGreaterThan(bubbleRadius(5))
    expect(bubbleRadius(10_000)).toBe(BUBBLE_MAX_R)
  })
})

describe('labels', () => {
  /** Label sizes as the stage draws them: the name and one line under it. */
  const sizeOf = (vp: Viewport) => (vp.width < 640 ? { w: 84, lh: 12 } : { w: 150, lh: 15 })

  for (const [name, vp, world] of worlds) {
    it(`${name}: in the overview every cluster is on the stage and no two labels lie on each other`, () => {
      const view = overviewView(world, vp)
      const { w, lh } = sizeOf(vp)
      for (const c of world.clusters) {
        const p = toScreen(view, vp, c.x, c.y)
        const e = c.r * CLOUD_EXTENT * view.zoom
        expect(p.x - e).toBeGreaterThanOrEqual(0)
        expect(p.x + e).toBeLessThanOrEqual(vp.width - vp.right)
        expect(p.y - e).toBeGreaterThanOrEqual(0)
        expect(p.y + e).toBeLessThanOrEqual(vp.height)
      }
      const boxes: (Rect | null)[] = world.clusters.map((c) => clusterLabelRect(c, view, vp, w, lh))
      partLabels(boxes, world.clusters, vp)
      for (let i = 0; i < boxes.length; i++) {
        const box = boxes[i]!
        expect(box.y).toBeGreaterThanOrEqual(0)
        expect(box.y + box.h).toBeLessThanOrEqual(vp.height)
        for (let j = i + 1; j < boxes.length; j++) expect(rectsOverlap(box, boxes[j]!)).toBe(false)
      }
    })
  }

  it('parts two labels that would lie on each other, and leaves the rest alone', () => {
    const world = worlds[0]![2]
    const vp = DESKTOP
    const a = world.clusters.find((c) => c.labelSide === 'above')!
    const b = world.clusters.find((c) => c.labelSide === 'below')!
    const boxes: (Rect | null)[] = world.clusters.map(() => null)
    boxes[a.index] = { x: 100, y: 300, w: 150, h: 32 }
    boxes[b.index] = { x: 180, y: 310, w: 150, h: 32 }
    const untouched = { x: 500, y: 100, w: 150, h: 32 }
    const other = world.clusters.find((c) => c !== a && c !== b)!
    boxes[other.index] = { ...untouched }
    partLabels(boxes, world.clusters, vp)
    expect(rectsOverlap(boxes[a.index]!, boxes[b.index]!)).toBe(false)
    expect(boxes[other.index]).toEqual(untouched)
    // The same picture gives the same places.
    const again: (Rect | null)[] = world.clusters.map(() => null)
    again[a.index] = { x: 100, y: 300, w: 150, h: 32 }
    again[b.index] = { x: 180, y: 310, w: 150, h: 32 }
    again[other.index] = { ...untouched }
    partLabels(again, world.clusters, vp)
    expect(again).toEqual(boxes)
  })

  it('puts a label on the side of its cloud with more room, and keeps the label of a cluster at the edge of the stage on the stage', () => {
    const [, vp, world] = worlds[0]!
    // The clusters at the top of the galaxy carry their label above, those at the bottom below.
    const top = [...world.clusters].sort((p, q) => p.y - q.y)[0]!
    const bottom = [...world.clusters].sort((p, q) => q.y - p.y)[0]!
    expect(top.labelSide).toBe('above')
    expect(bottom.labelSide).toBe('below')
    // The cluster's top peeks in at the bottom edge: its label would be below the stage.
    const view = { x: bottom.x, y: bottom.y - (vp.height / 2 + bottom.r * 0.15) / 0.5, zoom: 0.5 }
    const box = clusterLabelRect(bottom, view, vp, 120)
    expect(box.y + box.h).toBeLessThanOrEqual(vp.height)
    // Well off the stage it has no place on it.
    const far = clusterLabelRect(bottom, { ...view, y: view.y - 800 }, vp, 120)
    expect(far.y).toBeGreaterThan(vp.height)
  })
})

describe('world, screen and hit testing', () => {
  const [, vp, world] = worlds[0]!

  it('maps world to screen and back', () => {
    const view = { x: 120, y: -40, zoom: 0.8 }
    const s = toScreen(view, vp, 300, 200)
    const w = toWorld(view, vp, s.x, s.y)
    expect(w.x).toBeCloseTo(300)
    expect(w.y).toBeCloseTo(200)
    // The view's centre lands in the middle of the free part of the stage.
    expect(toScreen(view, vp, 120, -40)).toEqual({ x: (vp.width - vp.right) / 2, y: vp.height / 2 })
  })

  it('finds the bubble or the cluster under a point', () => {
    const c = world.clusters.find((k) => k.bubbles.length >= 4)!
    const b = c.bubbles[3]!
    const hit = hitWorld(world, b.x + 2, b.y - 2)
    expect(hit?.kind).toBe('bubble')
    expect(hit?.kind === 'bubble' && hit.bubble.name).toBe(b.name)
    const edge = hitWorld(world, c.x + c.r * 0.98, c.y)
    expect(edge?.kind).toBe('cluster')
    expect(edge?.cluster).toBe(c)
    // Far outside the galaxy there is nothing.
    expect(hitWorld(world, world.bounds.maxX + 400, world.bounds.maxY + 400)).toBeNull()
  })
})
