// The world the spider lives in: a small galaxy. Every cluster (a source family, or a part of a
// large one) is a star cloud of its own size; they lie scattered and close to each other, loosely
// along the arms of a spiral, and each is tied to its three nearest by a thread (the neighbour
// graph the spider travels along). Every source is a small bubble inside its cluster.
// World units are CSS pixels at zoom 1; the camera (camera.ts) decides what part is on screen.
// Pure geometry; no DOM. Deterministic: the same clusters give the same galaxy.

import type { ClusterGroup, Family } from './families'
import { clamp, hashString } from './rng'

export type Point = { x: number; y: number }

export type Bubble = {
  name: string
  /** World position. */
  x: number
  y: number
  /** Index inside its cluster. */
  index: number
}

/** A cluster's id: its family's, or `family/publisher` for a part of a split family. */
export type ClusterId = string

export type Cluster = {
  id: ClusterId
  family: Family
  /** "US news · CNBC"; `short` for tight places. */
  label: string
  short: string
  index: number
  x: number
  y: number
  /** Cloud radius (most dots sit inside it; strands reach CLOUD_EXTENT times further). */
  r: number
  sources: string[]
  bubbles: Bubble[]
  /** Where the label goes: the side with more room. */
  labelSide: 'above' | 'below'
  /** The nearest other clusters (by the gap between the clouds), nearest first: up to NEIGHBOURS. */
  near: number[]
  /** Every cluster this one is tied to in the graph: its nearest, and those it is one of the nearest of. */
  links: number[]
}

export type World = {
  clusters: Cluster[]
  /** The neighbour graph as pairs of cluster indices [a, b], a < b, each once. */
  links: [number, number][]
  /** The order a sweep visits the clusters in: a round trip along the threads where it can. */
  tour: number[]
  /** Mean cluster radius (the camera's yardstick). */
  mean: number
  /** Everything the overview must show (clusters with their strands). */
  bounds: { minX: number; minY: number; maxX: number; maxY: number }
  /** The aspect ratio the galaxy was shaped for. */
  aspect: number
}

export const COMPACT_WIDTH = 640
/** How far a cluster's loose strands reach beyond its radius. */
export const CLOUD_EXTENT = 1.4
/** How many other clusters every cluster is tied to (and the reading view shows). */
export const NEIGHBOURS = 3
/** Free space between two clouds, in mean radii: never less than MIN, and neighbours settle at LO..HI. */
export const GAP_MIN = 0.45
export const GAP_LO = 0.5
export const GAP_HI = 1.05
/** A cluster's three nearest are never further than this (gap between the clouds, mean radii). */
export const GAP_NEIGHBOUR = 1.5
/** Source bubbles stay inside this fraction of the cluster radius. */
export const BUBBLE_FIELD = 0.72
export const BUBBLE_MIN_R = 6
export const BUBBLE_MAX_R = 16.5
export const RADIUS_MIN = 104
export const RADIUS_MAX = 190
/** The spider's body stays inside this share of a cluster's radius while it reads there (its legs reach the rest). */
export const STAND_FIELD = 0.7
const GOLDEN = Math.PI * (3 - Math.sqrt(5))
/** Items count toward a cluster's size in steps of this many, so a few items more or less change nothing. */
const ITEM_STEP = 20

/**
 * Cluster radius for `n` sources holding `items` items: more of either, a larger cloud (item counts
 * make the sizes differ; with none known yet the sources alone decide). Never too small for its
 * bubbles.
 */
export function clusterRadius(n: number, items = 0): number {
  const sources = Math.max(1, n)
  const weight = sources + Math.round(Math.max(0, items) / ITEM_STEP) / 2
  const room = Math.min(RADIUS_MAX, 96 + 13 * Math.sqrt(sources))
  return clamp(88 + 7.6 * weight, Math.max(RADIUS_MIN, room), RADIUS_MAX)
}

/** Bubble radius from its item count (area grows with the count). */
export function bubbleRadius(items: number): number {
  return clamp(5.5 + 1.15 * Math.sqrt(Math.max(0, items)), BUBBLE_MIN_R, BUBBLE_MAX_R)
}

/** Bubbles of one cluster, tidy: a ring for a few sources, a sunflower (phyllotaxis) for many. */
export function placeBubbles(sources: string[], cx: number, cy: number, r: number): Bubble[] {
  const n = sources.length
  const field = r * BUBBLE_FIELD
  return sources.map((name, index) => {
    if (n === 1) return { name, index, x: cx, y: cy }
    if (n <= 6) {
      const ring = field * (n === 2 ? 0.5 : 0.66)
      const a = -Math.PI / 2 + (index / n) * Math.PI * 2 + (n === 2 ? Math.PI / 2 : 0)
      return { name, index, x: cx + Math.cos(a) * ring, y: cy + Math.sin(a) * ring }
    }
    const d = field * Math.sqrt((index + 0.6) / n)
    const a = index * GOLDEN - Math.PI / 2
    return { name, index, x: cx + Math.cos(a) * d, y: cy + Math.sin(a) * d }
  })
}

/** A number in [0, 1) from a string: the galaxy's only source of irregularity. */
const hash01 = (key: string) => hashString(key) / 4294967296

/**
 * The slots of a sunflower in the order of its three arms (0 3 6 .., 1 4 7 .., 2 5 8 ..): slots that
 * follow each other in an arm lie next to each other, so clusters handed over in table order (the
 * parts of a split family one after the other) come to lie along an arm.
 */
function armSlots(n: number): number[] {
  const out: number[] = []
  for (let arm = 0; arm < 3; arm++) for (let k = arm; k < n; k += 3) out.push(k)
  return out
}

/**
 * Lay the clusters out as a galaxy. `aspect` is the stage's width / height: a wide stage gets a wide
 * galaxy, a phone a tall one. `items`: items per source, where known (they make a cluster larger).
 *
 * How: every cluster starts on a sunflower spiral (a slot per cluster, a little off its place by a
 * hash of its id), then the clouds are pulled toward the middle and pushed apart until each pair
 * keeps its own gap (0.5 to 1.05 mean radii, from a hash of the two ids): close, irregular, no two
 * clouds overlapping. That is done twice: first with sizes from the number of sources alone, which
 * decides who lies where; then, starting from there, with the real sizes. Nothing is random, and the
 * items a source holds only enter the second, gentle step: a cluster that grows a little moves its
 * neighbours a little and nobody changes place.
 */
export function layoutWorld(groups: ClusterGroup[], aspect = 1.6, items: Record<string, number> = {}): World {
  const q = clamp(Number.isFinite(aspect) && aspect > 0 ? aspect : 1.6, 0.6, 1.8)
  const n = groups.length
  const radii = groups.map((g) =>
    clusterRadius(
      g.sources.length,
      g.sources.reduce((s, name) => s + (items[name] ?? 0), 0),
    ),
  )
  // The sizes the arrangement is found with: from the number of sources alone.
  const plain = groups.map((g) => clusterRadius(g.sources.length))
  const average = (list: number[]) => (list.length > 0 ? list.reduce((s, r) => s + r, 0) / list.length : 140)
  const mean = average(radii)
  const sx = Math.sqrt(q)
  const sy = 1 / sx
  const xs = new Float64Array(n)
  const ys = new Float64Array(n)
  // Every pair's own gap (as a share of the mean radius), and which pairs are parts of one family.
  const gaps = new Float64Array(n * n)
  const kin = new Uint8Array(n * n)
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      const a = (groups[i] as ClusterGroup).id
      const b = (groups[j] as ClusterGroup).id
      gaps[i * n + j] = gaps[j * n + i] = GAP_LO + (GAP_HI - GAP_LO) * hash01(a < b ? `${a}~${b}` : `${b}~${a}`)
      kin[i * n + j] = kin[j * n + i] = (groups[i] as ClusterGroup).family.id === (groups[j] as ClusterGroup).family.id ? 1 : 0
    }
  }
  const order = new Int32Array(NEIGHBOURS + 1)
  const over = new Float64Array(NEIGHBOURS + 1)

  /**
   * Pull the clouds (radii `rs`, mean `m`) toward the middle and push them apart, `rounds` times;
   * the pull starts at `gravity` and fades out.
   */
  const settle = (rs: number[], m: number, rounds: number, gravity: number, cohesion: number) => {
    const separate = (floor: number) => {
      for (let i = 0; i < n; i++) {
        for (let j = i + 1; j < n; j++) {
          let dx = (xs[j] as number) - (xs[i] as number)
          let dy = (ys[j] as number) - (ys[i] as number)
          let d = Math.hypot(dx, dy)
          if (d < 1e-6) {
            // Two clusters on one spot: part them along a direction of their own.
            const a = (i * 7 + j * 13) * GOLDEN
            dx = Math.cos(a)
            dy = Math.sin(a)
            d = 1
          }
          const want = (rs[i] as number) + (rs[j] as number) + m * Math.max(floor, gaps[i * n + j] as number)
          let move = 0
          if (d < want) move = (d - want) / 2
          // The parts of one family drift together.
          else if (kin[i * n + j] === 1 && floor === 0) move = (d - want) * 0.03
          if (move === 0) continue
          const ux = (dx / d) * move
          const uy = (dy / d) * move
          xs[i] = (xs[i] as number) + ux
          ys[i] = (ys[i] as number) + uy
          xs[j] = (xs[j] as number) - ux
          ys[j] = (ys[j] as number) - uy
        }
      }
    }
    // A cluster out on a limb moves in on its nearest three until each is as near as that pair's gap.
    const gather = () => {
      for (let i = 0; i < n; i++) {
        let count = 0
        for (let j = 0; j < n; j++) {
          if (j === i) continue
          const excess = Math.hypot((xs[j] as number) - (xs[i] as number), (ys[j] as number) - (ys[i] as number)) - (rs[i] as number) - (rs[j] as number) - m * (gaps[i * n + j] as number)
          // Insertion into the nearest so far (by how far beyond their gap they are).
          let at = Math.min(count, NEIGHBOURS)
          while (at > 0 && (over[at - 1] as number) > excess) {
            if (at < NEIGHBOURS) {
              over[at] = over[at - 1] as number
              order[at] = order[at - 1] as number
            }
            at--
          }
          if (at < NEIGHBOURS) {
            over[at] = excess
            order[at] = j
          }
          if (count < NEIGHBOURS) count++
        }
        for (let k = 0; k < count; k++) {
          const excess = over[k] as number
          if (excess <= 0) continue
          const j = order[k] as number
          const dx = (xs[j] as number) - (xs[i] as number)
          const dy = (ys[j] as number) - (ys[i] as number)
          const d = Math.hypot(dx, dy) || 1
          xs[i] = (xs[i] as number) + (dx / d) * excess * cohesion
          ys[i] = (ys[i] as number) + (dy / d) * excess * cohesion
        }
      }
    }
    for (let round = 0; round < rounds; round++) {
      // Gravity, fading out: stronger across the galaxy's short side, so it keeps the stage's shape.
      const pull = gravity * (1 - round / rounds)
      for (let i = 0; i < n; i++) {
        xs[i] = (xs[i] as number) * (1 - pull / q)
        ys[i] = (ys[i] as number) * (1 - pull * q)
      }
      gather()
      separate(0)
    }
    // No gravity any more: nothing is closer than the least gap.
    for (let round = 0; round < 60; round++) separate(GAP_MIN)
  }

  // 1. The arrangement: who lies where. From the sources alone, so it does not depend on item counts.
  const mean0 = average(plain)
  const slots = armSlots(n)
  const spacing = (mean0 * (2 + (GAP_LO + GAP_HI) / 2)) / 1.9
  for (let i = 0; i < n; i++) {
    const id = (groups[i] as ClusterGroup).id
    const k = slots[i] as number
    const d = spacing * Math.sqrt(k + 0.5)
    const a = 0.6 + k * GOLDEN
    xs[i] = (Math.cos(a) * d + (hash01(`${id}|x`) - 0.5) * spacing * 0.3) * sx
    ys[i] = (Math.sin(a) * d + (hash01(`${id}|y`) - 0.5) * spacing * 0.3) * sy
  }
  settle(plain, mean0, 420, 0.035, 0.4)
  // 2. The fit: the same arrangement, scaled to the sizes the clusters really have, and eased until
  // every cloud has its room again. A cluster that grew a little moves its neighbours a little.
  for (let i = 0; i < n; i++) {
    xs[i] = ((xs[i] as number) * mean) / mean0
    ys[i] = ((ys[i] as number) * mean) / mean0
  }
  settle(radii, mean, 90, 0.012, 0.25)

  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (let i = 0; i < n; i++) {
    const e = (radii[i] as number) * CLOUD_EXTENT
    minX = Math.min(minX, (xs[i] as number) - e)
    maxX = Math.max(maxX, (xs[i] as number) + e)
    minY = Math.min(minY, (ys[i] as number) - e)
    maxY = Math.max(maxY, (ys[i] as number) + e)
  }
  if (n === 0) {
    minX = minY = -200
    maxX = maxY = 200
  }
  // The middle of the galaxy is the origin.
  const ox = (minX + maxX) / 2
  const oy = (minY + maxY) / 2
  const clusters = groups.map((g, index): Cluster => {
    const x = (xs[index] as number) - ox
    const y = (ys[index] as number) - oy
    const r = radii[index] as number
    return { id: g.id, family: g.family, label: g.label, short: g.short, index, x, y, r, sources: [...g.sources], bubbles: placeBubbles(g.sources, x, y, r), labelSide: 'above', near: [], links: [] }
  })
  const links = linkNeighbours(clusters)
  for (const c of clusters) c.labelSide = labelSideOf(c, clusters)
  const world: World = { clusters, links, tour: [], mean, bounds: { minX: minX - ox, minY: minY - oy, maxX: maxX - ox, maxY: maxY - oy }, aspect: q }
  world.tour = planTour(world)
  return world
}

// ------------------------------------------------------------------ the neighbour graph

/** Free space between the clouds of two clusters, world px. */
export function gapBetween(a: Cluster, b: Cluster): number {
  return Math.hypot(a.x - b.x, a.y - b.y) - a.r - b.r
}

/**
 * Tie every cluster to its nearest (NEIGHBOURS of them, by the gap between the clouds). Should that
 * leave the galaxy in pieces, the two nearest clusters of different pieces are tied as well, until it
 * is one. Fills `near` and `links` of every cluster; returns the threads.
 */
function linkNeighbours(clusters: Cluster[]): [number, number][] {
  const n = clusters.length
  const linked = new Set<number>()
  const tie = (a: number, b: number) => linked.add(Math.min(a, b) * n + Math.max(a, b))
  for (const c of clusters) {
    c.near = clusters
      .filter((o) => o !== c)
      .sort((p, o) => gapBetween(c, p) - gapBetween(c, o) || p.index - o.index)
      .slice(0, NEIGHBOURS)
      .map((o) => o.index)
    for (const o of c.near) tie(c.index, o)
  }
  // One piece?
  const piece = clusters.map((c) => c.index)
  const find = (i: number): number => (piece[i] === i ? i : (piece[i] = find(piece[i] as number)))
  for (const key of linked) piece[find(Math.floor(key / n))] = find(key % n)
  for (;;) {
    let best: [number, number] | null = null
    let least = Infinity
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        if (find(i) === find(j)) continue
        const gap = gapBetween(clusters[i] as Cluster, clusters[j] as Cluster)
        if (gap < least) {
          least = gap
          best = [i, j]
        }
      }
    }
    if (!best) break
    tie(best[0], best[1])
    piece[find(best[0])] = find(best[1])
  }
  const out: [number, number][] = [...linked].sort((a, b) => a - b).map((key) => [Math.floor(key / n), key % n])
  for (const [a, b] of out) {
    ;(clusters[a] as Cluster).links.push(b)
    ;(clusters[b] as Cluster).links.push(a)
  }
  return out
}

export function areLinked(world: World, a: number, b: number): boolean {
  return (world.clusters[a] as Cluster | undefined)?.links.includes(b) ?? false
}

/**
 * The way from cluster `from` to cluster `to` along the threads, as cluster indices (both ends
 * included): the shortest by distance. The graph is one piece, so there always is one.
 */
export function routeBetween(world: World, from: number, to: number): number[] {
  const n = world.clusters.length
  if (from === to || from < 0 || to < 0 || from >= n || to >= n) return [to]
  const dist = new Float64Array(n).fill(Infinity)
  const prev = new Int32Array(n).fill(-1)
  const done = new Uint8Array(n)
  dist[from] = 0
  for (;;) {
    let at = -1
    for (let i = 0; i < n; i++) if (!done[i] && (at < 0 || (dist[i] as number) < (dist[at] as number))) at = i
    if (at < 0 || dist[at] === Infinity || at === to) break
    done[at] = 1
    const a = world.clusters[at] as Cluster
    for (const o of a.links) {
      const b = world.clusters[o] as Cluster
      const d = (dist[at] as number) + Math.hypot(a.x - b.x, a.y - b.y)
      if (d < (dist[o] as number)) {
        dist[o] = d
        prev[o] = at
      }
    }
  }
  const out = [to]
  for (let at = prev[to] as number; at >= 0; at = prev[at] as number) out.unshift(at)
  return out[0] === from ? out : [from, to]
}

/**
 * The order a sweep reads the clusters in: a round trip that starts at the first cluster and follows
 * the threads wherever it can (a hop between two clusters that are not tied counts two and a half
 * times its length). Nearest-first, then improved by reversing stretches of it (2-opt) until nothing
 * gets shorter. A handful of clusters: this is instant.
 */
function planTour(world: World): number[] {
  const n = world.clusters.length
  if (n <= 2) return world.clusters.map((c) => c.index)
  const cost = (a: number, b: number) => {
    const p = world.clusters[a] as Cluster
    const o = world.clusters[b] as Cluster
    return Math.hypot(p.x - o.x, p.y - o.y) * (areLinked(world, a, b) ? 1 : 2.5)
  }
  const tour = [0]
  const left = new Set(world.clusters.slice(1).map((c) => c.index))
  while (left.size > 0) {
    const at = tour[tour.length - 1] as number
    let best = -1
    for (const o of left) if (best < 0 || cost(at, o) < cost(at, best) - 1e-9) best = o
    tour.push(best)
    left.delete(best)
  }
  for (let guard = 0; guard < 200; guard++) {
    let better = false
    for (let i = 1; i < n - 1; i++) {
      for (let j = i + 1; j < n; j++) {
        const a = tour[i - 1] as number
        const b = tour[i] as number
        const c = tour[j] as number
        const d = tour[(j + 1) % n] as number
        if (cost(a, c) + cost(b, d) < cost(a, b) + cost(c, d) - 1e-6) {
          for (let lo = i, hi = j; lo < hi; lo++, hi--) {
            const t = tour[lo] as number
            tour[lo] = tour[hi] as number
            tour[hi] = t
          }
          better = true
        }
      }
    }
    if (!better) break
  }
  return tour
}

/** Above or below: the side where the label is further from every other cloud. */
function labelSideOf(c: Cluster, clusters: Cluster[]): 'above' | 'below' {
  const room = (side: -1 | 1) => {
    const y = c.y + side * (c.r * 1.08 + 30)
    let least = Infinity
    for (const o of clusters) if (o !== c) least = Math.min(least, Math.hypot(o.x - c.x, o.y - y) - o.r)
    return least
  }
  const above = room(-1)
  const below = room(1)
  if (Math.abs(above - below) < 12) return c.y > 0 ? 'below' : 'above'
  return above > below ? 'above' : 'below'
}

// ------------------------------------------------------------------ world and screen

/** The stage in CSS px, and the parts covered by HTML overlays (step title on top, news wire right). */
export type Viewport = { width: number; height: number; top: number; right: number }

export type View = { x: number; y: number; zoom: number }

/** Centre of the free part of the stage: where the camera's focus point lands on screen. */
export function viewCentre(vp: Viewport): Point {
  return { x: (vp.width - vp.right) / 2, y: vp.top + (vp.height - vp.top) / 2 }
}

export function toScreen(view: View, vp: Viewport, x: number, y: number, out: Point = { x: 0, y: 0 }): Point {
  const c = viewCentre(vp)
  out.x = c.x + (x - view.x) * view.zoom
  out.y = c.y + (y - view.y) * view.zoom
  return out
}

export function toWorld(view: View, vp: Viewport, sx: number, sy: number, out: Point = { x: 0, y: 0 }): Point {
  const c = viewCentre(vp)
  out.x = view.x + (sx - c.x) / view.zoom
  out.y = view.y + (sy - c.y) / view.zoom
  return out
}

// ------------------------------------------------------------------ hit testing and labels

export type Hit = { kind: 'bubble'; cluster: Cluster; bubble: Bubble } | { kind: 'cluster'; cluster: Cluster }

/** What is under a world point: a source bubble (generous radius), else a cluster. */
export function hitWorld(world: World, x: number, y: number, slack = 8): Hit | null {
  let best: Hit | null = null
  let bestD = Infinity
  for (const cluster of world.clusters) {
    if (Math.hypot(x - cluster.x, y - cluster.y) > cluster.r * CLOUD_EXTENT + slack) continue
    for (const bubble of cluster.bubbles) {
      const d = Math.hypot(x - bubble.x, y - bubble.y)
      if (d <= BUBBLE_MAX_R + slack && d < bestD) {
        best = { kind: 'bubble', cluster, bubble }
        bestD = d
      }
    }
    if (!best && Math.hypot(x - cluster.x, y - cluster.y) <= cluster.r * 1.1 + slack) best = { kind: 'cluster', cluster }
  }
  return best
}

export type Rect = { x: number; y: number; w: number; h: number }

export const rectsOverlap = (p: Rect, q: Rect) => p.x < q.x + q.w && q.x < p.x + p.w && p.y < q.y + q.h && q.y < p.y + p.h

/** Room kept for a label above and below the galaxy in the overview, screen px. */
export const LABEL_ROOM = 46

/**
 * Screen box of a cluster's label (two lines: name and caption), centred above or below its cloud and
 * kept inside the stage. `width` is the wider of the two lines.
 */
export function clusterLabelRect(cluster: Cluster, view: View, vp: Viewport, width: number, lineHeight = 15, out: Rect = { x: 0, y: 0, w: 0, h: 0 }): Rect {
  const p = toScreen(view, vp, cluster.x, cluster.y)
  const reach = cluster.r * 1.08 * view.zoom + 8
  const h = lineHeight * 2 + 2
  let y = cluster.labelSide === 'above' ? p.y - reach - h : p.y + reach
  // A cluster that is only partly on the stage (a neighbour at the edge of the wide view) keeps its
  // label on the stage, as long as some of its dense cloud is.
  const core = cluster.r * 0.5 * view.zoom
  if (p.y + core > vp.top && p.y - core < vp.height) y = clamp(y, vp.top + 4, Math.max(vp.top + 4, vp.height - h - 6))
  out.x = clamp(p.x - width / 2, 4, Math.max(4, vp.width - vp.right - width - 4))
  out.y = y
  out.w = width
  out.h = h
  return out
}

/**
 * Part labels that lie on each other. `boxes[i]` is the label of `clusters[i]` (null: not shown) and
 * is moved in place: a label that overlaps one placed before it steps away from its own cloud (up if
 * it sits above it, down if below), or the other way when the stage ends there. A few passes settle
 * a stage full of labels; the order is the clusters' own, so the same picture gives the same places.
 */
export function partLabels(boxes: (Rect | null)[], clusters: Cluster[], vp: Viewport, gap = 3): void {
  const top = vp.top + 4
  for (let pass = 0; pass < 6; pass++) {
    let moved = false
    for (let i = 0; i < boxes.length; i++) {
      const box = boxes[i]
      if (!box) continue
      for (let j = 0; j < boxes.length; j++) {
        const other = boxes[j]
        // A label yields to the ones before it; from the second pass on, to any it still lies on.
        if (!other || j === i || (pass === 0 && j > i)) continue
        if (!(box.x < other.x + other.w + gap && other.x < box.x + box.w + gap && box.y < other.y + other.h + gap && other.y < box.y + box.h + gap)) continue
        const up = other.y - gap - box.h
        const down = other.y + other.h + gap
        const wantUp = (clusters[i] as Cluster).labelSide === 'above'
        const fitsUp = up >= top
        const fitsDown = down + box.h <= vp.height - 4
        box.y = (wantUp && fitsUp) || !fitsDown ? up : down
        moved = true
      }
    }
    if (!moved) return
  }
}
