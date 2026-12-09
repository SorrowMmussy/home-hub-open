import { describe, expect, it } from 'vitest'
import { MOCK_SOURCES } from '../mock'
import { DUST, FAR_CLUSTERS, buildBackdrop } from './backdrop'
import { groupClusters } from './families'
import { CLOUD_EXTENT, layoutWorld } from './layout'

const world = layoutWorld(groupClusters(MOCK_SOURCES), 1.25)

describe('the sky behind the galaxy', () => {
  it('is the same every time, and a fixed, small amount of work', () => {
    const a = buildBackdrop(world)
    const b = buildBackdrop(world)
    expect(Array.from(b.xs)).toEqual(Array.from(a.xs))
    expect(b.far).toEqual(a.far)
    expect(a.count).toBe(DUST)
    expect(a.far.length).toBeGreaterThanOrEqual(4)
    expect(a.far.length).toBeLessThanOrEqual(FAR_CLUSTERS)
  })

  it('lies deeper than the galaxy and reaches beyond it, so a camera at any cluster has dust all round', () => {
    const sky = buildBackdrop(world)
    for (let i = 0; i < sky.count; i++) {
      expect(sky.depth[i]).toBeGreaterThan(0.3)
      expect(sky.depth[i]).toBeLessThan(1)
    }
    // Looking at each cluster through a window of 900 x 800 world px: dust in every quarter of it.
    for (const c of world.clusters) {
      const quarters = [0, 0, 0, 0]
      for (let i = 0; i < sky.count; i++) {
        const k = sky.depth[i]!
        const x = (sky.xs[i]! - c.x) * k
        const y = (sky.ys[i]! - c.y) * k
        if (Math.abs(x) < 450 && Math.abs(y) < 400) quarters[(x < 0 ? 0 : 1) + (y < 0 ? 0 : 2)]!++
      }
      for (const n of quarters) expect(n).toBeGreaterThanOrEqual(3)
    }
  })

  it('puts the far clusters in the gaps: small, faint, each like one of the real ones, none behind a real one', () => {
    const sky = buildBackdrop(world)
    for (const far of sky.far) {
      expect(far.like).toBeGreaterThanOrEqual(0)
      expect(far.like).toBeLessThan(world.clusters.length)
      expect(far.size).toBeLessThan(0.4)
      expect(far.alpha).toBeLessThan(0.3)
      expect(far.depth).toBeLessThan(0.8)
      for (const c of world.clusters) expect(Math.hypot(far.x - c.x, far.y - c.y)).toBeGreaterThan(c.r * CLOUD_EXTENT * 0.9)
    }
  })

  it('copes with an empty galaxy', () => {
    const sky = buildBackdrop(layoutWorld([]))
    expect(sky.far).toEqual([])
    expect(sky.count).toBe(DUST)
  })
})
