import { describe, expect, it } from 'vitest'
import { PACER, canvasDpr, newPacer, pace, pacerFloor } from './motion'

/** Feed `ms` of frames that each take `frame` ms; returns how often the pixel ratio changed. */
function feed(p: ReturnType<typeof newPacer>, frame: number, ms: number): number {
  let changes = 0
  for (let t = 0; t < ms; t += frame) if (pace(p, frame)) changes++
  return changes
}

describe('adaptive pixel ratio', () => {
  it('starts at the device ratio and stays there while frames are fast', () => {
    const p = newPacer(canvasDpr(2))
    expect(p.dpr).toBe(2)
    expect(feed(p, 16.7, 60_000)).toBe(0)
    expect(p.dpr).toBe(2)
  })

  it('steps down after a second and a half of slow frames, to half the device ratio at most', () => {
    const p = newPacer(2)
    feed(p, 26, 1200)
    expect(p.dpr).toBe(2) // not yet
    feed(p, 26, 1500)
    expect(p.dpr).toBe(1.75)
    feed(p, 26, 30_000)
    expect(p.dpr).toBe(1)
    expect(pacerFloor(2)).toBe(1)
  })

  it('takes two steps at once when frames are very slow', () => {
    const p = newPacer(2)
    feed(p, 45, 2600)
    expect(p.dpr).toBe(1.5)
  })

  it('goes a little below 1 on a device without a GPU to speak of, never below 0.75', () => {
    const p = newPacer(1)
    feed(p, 40, 30_000)
    expect(p.dpr).toBe(0.75)
    expect(pacerFloor(1)).toBe(0.75)
    expect(pacerFloor(1.5)).toBe(0.75)
  })

  it('comes back up when frames are fast again, and waits longer each time it had to come down', () => {
    const p = newPacer(2)
    feed(p, 26, 3700) // down to 1.5 in two steps
    expect(p.dpr).toBe(1.5)
    const patience = p.patience
    expect(patience).toBe(PACER.raiseAfter * 4)
    feed(p, 16.7, patience - 2000)
    expect(p.dpr).toBe(1.5) // not yet
    feed(p, 16.7, 4000)
    expect(p.dpr).toBe(1.75)
    feed(p, 16.7, 2 * patience + 4000)
    expect(p.dpr).toBe(2)
  })

  it('does not flicker between two sizes: in-between frame times change nothing, a pause is not a slow frame', () => {
    const p = newPacer(2)
    expect(feed(p, 20, 60_000)).toBe(0)
    expect(pace(p, 5000)).toBe(false)
    expect(pace(p, 0)).toBe(false)
    expect(p.dpr).toBe(2)
  })
})
