// What lies behind the galaxy, for depth: star dust and a few far clusters. Built once per layout,
// seeded (the same galaxy has the same sky), drawn by render.ts with a little parallax. Pure data.

import { CLOUD_EXTENT, type World } from './layout'
import { gaussian, mulberry32 } from './rng'

export type FarCluster = {
  x: number
  y: number
  /** Which real cluster it looks like (its cloud's sprite is used, small and dim). */
  like: number
  /** Size as a share of that cluster's, its brightness, and how deep it lies (see `depth` below). */
  size: number
  alpha: number
  depth: number
}

export type Backdrop = {
  /** Dust grains: world position and depth. A grain of depth k is drawn at view + (p - view) k, so 1 is the galaxy's own plane and smaller is further away. */
  count: number
  xs: Float32Array
  ys: Float32Array
  depth: Float32Array
  far: FarCluster[]
}

export const DUST = 420
export const FAR_CLUSTERS = 9

/**
 * Dust: two thirds along two soft spiral arms that wind out of the middle of the galaxy, the rest
 * spread evenly. Far clusters: in the gaps, where no real cluster is near (a far cluster behind a
 * real one would only muddy it).
 */
export function buildBackdrop(world: World, seed = 20261125): Backdrop {
  const rand = mulberry32(seed)
  const b = world.bounds
  const cx = (b.minX + b.maxX) / 2
  const cy = (b.minY + b.maxY) / 2
  // The dust lies deeper than the galaxy, so it has to reach further out to fill the stage.
  const rx = Math.max(400, (b.maxX - b.minX) / 2) * 2.4
  const ry = Math.max(400, (b.maxY - b.minY) / 2) * 2.4
  const xs = new Float32Array(DUST)
  const ys = new Float32Array(DUST)
  const depth = new Float32Array(DUST)
  for (let i = 0; i < DUST; i++) {
    let x: number
    let y: number
    if (rand() < 0.66) {
      const arm = rand() < 0.5 ? 0 : Math.PI
      const t = rand() ** 0.75
      const a = arm + 0.5 + t * 4.4
      const d = 0.08 + t * 0.92
      x = Math.cos(a) * d + gaussian(rand) * (0.05 + 0.07 * t)
      y = Math.sin(a) * d + gaussian(rand) * (0.05 + 0.07 * t)
    } else {
      x = rand() * 2 - 1
      y = rand() * 2 - 1
    }
    xs[i] = cx + x * rx
    ys[i] = cy + y * ry
    depth[i] = 0.42 + rand() * 0.4
  }
  const far: FarCluster[] = []
  const n = world.clusters.length
  for (let tries = 0; tries < 400 && far.length < FAR_CLUSTERS && n > 0; tries++) {
    const x = cx + (rand() * 2 - 1) * rx * 0.62
    const y = cy + (rand() * 2 - 1) * ry * 0.62
    const like = Math.floor(rand() * n)
    const size = 0.2 + rand() * 0.16
    const alpha = 0.16 + rand() * 0.12
    const k = 0.5 + rand() * 0.22
    // Clear of every real cluster (where it would be drawn when the camera looks at that cluster) and of the other far ones.
    let free = true
    for (const c of world.clusters) if (Math.hypot(x - c.x, y - c.y) < c.r * CLOUD_EXTENT * 0.9) free = false
    for (const f of far) if (Math.hypot(x - f.x, y - f.y) < 260) free = false
    if (free) far.push({ x, y, like, size, alpha, depth: k })
  }
  return { count: DUST, xs, ys, depth, far }
}
