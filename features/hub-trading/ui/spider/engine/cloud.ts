// One family = one cluster: a cloud of tiny dots, each linked to its 2 nearest neighbours.
// Built once per family (seeded by its name) in unit coordinates (radius 1) and scaled when drawn.

import { clamp, gaussian, hashString, mulberry32 } from './rng'

export type Cloud = {
  count: number
  /** Dot positions, unit radius around (0, 0); most dots sit within 1, strands reach ~1.35. */
  xs: Float32Array
  ys: Float32Array
  /** Dot size factor 0.5..1.6 (a few bright "nodes" are larger). */
  sizes: Float32Array
  /** Links as index pairs [a0, b0, a1, b1, ...], each pair once. */
  links: Uint32Array
  /** Indices of the larger ring nodes. */
  nodes: number[]
}

export const NEIGHBOURS = 2

/** How many dots per cluster: ~1000 on a desktop; phones get fewer so every frame stays cheap. */
export function dotsPerCluster(width: number, clusters: number): number {
  const budget = width < 640 ? 3200 : width < 1100 ? 6400 : 9000
  return clamp(Math.floor(budget / Math.max(1, clusters)), 160, 1000)
}

export function buildCloud(name: string, count: number): Cloud {
  const rand = mulberry32(hashString(name))
  const n = Math.max(3, Math.floor(count))
  const xs = new Float32Array(n)
  const ys = new Float32Array(n)
  const sizes = new Float32Array(n)

  // A dense core, a softer halo and 3-5 curved strands, so every swarm has its own ragged outline.
  const strands = 3 + Math.floor(rand() * 3)
  const strandAngles = Array.from({ length: strands }, () => rand() * Math.PI * 2)
  const strandBend = Array.from({ length: strands }, () => (rand() - 0.5) * 1.6)
  for (let i = 0; i < n; i++) {
    const pick = rand()
    let x: number
    let y: number
    if (pick < 0.55) {
      x = gaussian(rand) * 0.34
      y = gaussian(rand) * 0.34
    } else if (pick < 0.8) {
      const a = rand() * Math.PI * 2
      const d = 0.45 + rand() * 0.55
      x = Math.cos(a) * d + gaussian(rand) * 0.08
      y = Math.sin(a) * d + gaussian(rand) * 0.08
    } else {
      const s = Math.floor(rand() * strands)
      const t = rand() ** 0.8
      const a = (strandAngles[s] ?? 0) + (strandBend[s] ?? 0) * t
      const d = 0.2 + t * 1.15
      x = Math.cos(a) * d + gaussian(rand) * 0.05
      y = Math.sin(a) * d + gaussian(rand) * 0.05
    }
    const len = Math.hypot(x, y)
    if (len > 1.38) {
      x = (x / len) * 1.38
      y = (y / len) * 1.38
    }
    xs[i] = x
    ys[i] = y
    sizes[i] = 0.5 + rand() * 0.7
  }
  const nodes: number[] = []
  const nodeCount = Math.max(2, Math.round(n / 140))
  for (let k = 0; k < nodeCount; k++) {
    const i = Math.floor(rand() * n)
    sizes[i] = 1.6
    nodes.push(i)
  }
  return { count: n, xs, ys, sizes, links: nearestLinks(xs, ys, NEIGHBOURS), nodes }
}

/**
 * Link each point to its `k` nearest neighbours (deduplicated). A uniform grid keeps this close to
 * linear; it runs once per swarm, never per frame.
 */
export function nearestLinks(xs: Float32Array, ys: Float32Array, k: number): Uint32Array {
  const n = xs.length
  if (n < 2) return new Uint32Array(0)
  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (let i = 0; i < n; i++) {
    const x = xs[i] as number
    const y = ys[i] as number
    if (x < minX) minX = x
    if (x > maxX) maxX = x
    if (y < minY) minY = y
    if (y > maxY) maxY = y
  }
  const side = Math.max(1, Math.ceil(Math.sqrt(n / 2)))
  const cw = (maxX - minX) / side || 1
  const ch = (maxY - minY) / side || 1
  const cell = (x: number, y: number) => [
    Math.min(side - 1, Math.floor((x - minX) / cw)),
    Math.min(side - 1, Math.floor((y - minY) / ch)),
  ]
  const buckets: number[][] = Array.from({ length: side * side }, () => [])
  for (let i = 0; i < n; i++) {
    const [cx, cy] = cell(xs[i] as number, ys[i] as number)
    buckets[(cy as number) * side + (cx as number)]?.push(i)
  }

  const seen = new Set<number>()
  const out: number[] = []
  const bestI = new Array<number>(k)
  const bestD = new Array<number>(k)
  for (let i = 0; i < n; i++) {
    const x = xs[i] as number
    const y = ys[i] as number
    const [cx, cy] = cell(x, y) as [number, number]
    bestI.fill(-1)
    bestD.fill(Infinity)
    // Grow the search ring until k neighbours are found and the ring cannot hold anything closer.
    for (let ring = 0; ring <= side; ring++) {
      for (let gy = cy - ring; gy <= cy + ring; gy++) {
        if (gy < 0 || gy >= side) continue
        for (let gx = cx - ring; gx <= cx + ring; gx++) {
          if (gx < 0 || gx >= side) continue
          if (Math.max(Math.abs(gx - cx), Math.abs(gy - cy)) !== ring) continue
          for (const j of buckets[gy * side + gx] ?? []) {
            if (j === i) continue
            const dx = (xs[j] as number) - x
            const dy = (ys[j] as number) - y
            const d = dx * dx + dy * dy
            const worst = bestD[k - 1] as number
            if (d < worst) {
              let p = k - 1
              while (p > 0 && (bestD[p - 1] as number) > d) {
                bestD[p] = bestD[p - 1] as number
                bestI[p] = bestI[p - 1] as number
                p--
              }
              bestD[p] = d
              bestI[p] = j
            }
          }
        }
      }
      const reach = ring * Math.min(cw, ch)
      if ((bestI[k - 1] as number) >= 0 && (bestD[k - 1] as number) <= reach * reach) break
    }
    for (const j of bestI) {
      if (j < 0) continue
      const a = Math.min(i, j)
      const b = Math.max(i, j)
      const key = a * n + b
      if (!seen.has(key)) {
        seen.add(key)
        out.push(a, b)
      }
    }
  }
  return Uint32Array.from(out)
}

/** Index of the dot nearest to a unit-space point (linear scan; only used when a leg steps). */
export function nearestDot(web: Cloud, ux: number, uy: number): number {
  let best = 0
  let bestD = Infinity
  for (let i = 0; i < web.count; i++) {
    const dx = (web.xs[i] as number) - ux
    const dy = (web.ys[i] as number) - uy
    const d = dx * dx + dy * dy
    if (d < bestD) {
      bestD = d
      best = i
    }
  }
  return best
}
