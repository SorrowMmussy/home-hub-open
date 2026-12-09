import { describe, expect, it } from 'vitest'
import { buildCloud, dotsPerCluster, nearestDot, nearestLinks } from './cloud'

function bruteNearest(xs: Float32Array, ys: Float32Array, i: number, k: number): number[] {
  const d = Array.from(xs, (_, j) => ({ j, d: j === i ? Infinity : (xs[j]! - xs[i]!) ** 2 + (ys[j]! - ys[i]!) ** 2 }))
  return d
    .sort((a, b) => a.d - b.d)
    .slice(0, k)
    .map((x) => x.j)
}

describe('buildCloud', () => {
  it('is the same swarm for the same source, and a different one for another source', () => {
    const a = buildCloud('fed-press', 300)
    const b = buildCloud('fed-press', 300)
    const c = buildCloud('gdelt', 300)
    expect(Array.from(a.xs)).toEqual(Array.from(b.xs))
    expect(Array.from(a.links)).toEqual(Array.from(b.links))
    expect(Array.from(a.xs)).not.toEqual(Array.from(c.xs))
  })

  it('keeps every dot near the unit disc and links each dot to its 2 nearest neighbours', () => {
    const web = buildCloud('cnbc-top', 400)
    expect(web.count).toBe(400)
    for (let i = 0; i < web.count; i++) expect(Math.hypot(web.xs[i]!, web.ys[i]!)).toBeLessThanOrEqual(1.381)
    const pairs = new Set<string>()
    for (let i = 0; i < web.links.length; i += 2) {
      const a = web.links[i]!
      const b = web.links[i + 1]!
      expect(a).not.toBe(b)
      expect(a).toBeLessThan(b)
      pairs.add(`${a}-${b}`)
    }
    expect(pairs.size * 2).toBe(web.links.length) // no duplicates
    for (let i = 0; i < web.count; i += 37) {
      for (const j of bruteNearest(web.xs, web.ys, i, 2)) {
        expect(pairs.has(`${Math.min(i, j)}-${Math.max(i, j)}`)).toBe(true)
      }
    }
  })

  it('matches brute force on scattered points', () => {
    const xs = Float32Array.from([0, 1, 2, 10, 10.5, -3, 4, 4.2])
    const ys = Float32Array.from([0, 0, 0, 10, 10, 2, -1, -1.3])
    const links = nearestLinks(xs, ys, 2)
    const set = new Set<string>()
    for (let i = 0; i < links.length; i += 2) set.add(`${links[i]}-${links[i + 1]}`)
    for (let i = 0; i < xs.length; i++) {
      for (const j of bruteNearest(xs, ys, i, 2)) expect(set.has(`${Math.min(i, j)}-${Math.max(i, j)}`)).toBe(true)
    }
  })

  it('finds the dot nearest a point', () => {
    const web = buildCloud('x', 200)
    const k = nearestDot(web, web.xs[17]!, web.ys[17]!)
    expect(Math.hypot(web.xs[k]! - web.xs[17]!, web.ys[k]! - web.ys[17]!)).toBe(0)
  })
})

describe('dotsPerCluster', () => {
  it('caps the dots: about 1000 per swarm at most, far fewer on a phone', () => {
    expect(dotsPerCluster(1400, 4)).toBe(1000)
    expect(dotsPerCluster(1400, 12)).toBe(750)
    expect(dotsPerCluster(380, 12)).toBeLessThanOrEqual(270)
    expect(dotsPerCluster(380, 12) * 12).toBeLessThanOrEqual(3200)
    expect(dotsPerCluster(380, 60)).toBe(160)
  })
})
