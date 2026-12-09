// What every spider style has to do, whatever it looks like. Each style found in this folder (and the
// plain dot) is put through whole sweeps of the 44-source fixture on three stages. A new style needs
// no test of its own to be covered here; tests of what is special about it go in its own folder.
import { describe, expect, it } from 'vitest'
import { frameCluster } from '../engine/camera'
import { toScreen } from '../engine/layout'
import { SpiderScene } from '../engine/scene'
import { PACE_RATE } from '../engine/show'
import { mockRun, mockSources, mockSweep } from '../mock'
import { VARIANTS } from './index'
import { plainSpider } from './plain'
import type { DrawContext, SpiderVariant } from './types'

const NOW = Date.parse('2026-11-24T20:30:00Z')
const run = mockRun(NOW)
const sweep = mockSweep(NOW, run)
const sources = mockSources(NOW, run)
  .filter((s) => s.enabled)
  .map((s) => ({ name: s.name, kind: s.kind }))

/** The stage on a desktop (the news wire covers its right), on a phone and on a very wide screen. */
const STAGES = [
  ['desktop', 1114, 662, 396],
  ['phone', 366, 491, 0],
  ['wide', 1920, 700, 396],
] as const

function sweepOn(variant: SpiderVariant, width: number, height: number, right: number) {
  const scene = new SpiderScene([], { loop: false, width, height, variant })
  scene.resize(width, height, { top: 0, right })
  scene.setSources(sources)
  scene.load(sweep, run, true)
  return scene
}

/** Play a whole sweep, a sixtieth of a second of show time per frame, until the show is over. */
function whole(scene: SpiderScene, each: () => void) {
  for (let i = 0; i < 16_000 && scene.getSnapshot().mode !== 'idle'; i++) {
    scene.tick(1000 / 60 / PACE_RATE)
    each()
  }
  expect(scene.getSnapshot().mode).toBe('idle')
}

/**
 * A stand-in for a 2D canvas context: every method is there and does nothing, every property can be
 * set. It counts save / restore and remembers the state a creature must not leave changed.
 */
function fakeContext() {
  const state = { saves: 0, restores: 0, calls: 0 }
  const store: Record<string, unknown> = { globalAlpha: 1, globalCompositeOperation: 'source-over' }
  const ctx = new Proxy(store, {
    get(target, key: string) {
      if (key in target) return target[key]
      if (key === 'canvas') return { width: 1440, height: 900 }
      return (...args: unknown[]) => {
        state.calls++
        if (key === 'save') state.saves++
        if (key === 'restore') state.restores++
        if (key === 'measureText') return { width: String(args[0]).length * 7 }
        if (key === 'createRadialGradient' || key === 'createLinearGradient') return { addColorStop() {} }
        if (key === 'getImageData') return { data: new Uint8ClampedArray(4) }
        return undefined
      }
    },
    set(target, key: string, value) {
      target[key] = value
      return true
    },
  }) as unknown as CanvasRenderingContext2D
  return { ctx, state }
}

const fakeCanvas = (width: number, height: number) => ({ width, height, getContext: () => fakeContext().ctx }) as unknown as HTMLCanvasElement

const STYLES: [string, SpiderVariant][] = [...VARIANTS, plainSpider].map((v) => [v.id, v])

describe.each(STYLES)('spider style "%s"', (_id, variant) => {
  it('says what it is', () => {
    expect(variant.id).toMatch(/^[a-z0-9][a-z0-9-]*$/)
    expect(variant.name.length).toBeGreaterThan(2)
    expect(variant.name.length).toBeLessThanOrEqual(24)
    expect(variant.description.length).toBeGreaterThan(10)
    expect(variant.description.length).toBeLessThanOrEqual(120)
  })

  it.each(STAGES)('%s: stays on the stage in every frame of a whole sweep, and is on the cluster it reads', (_name, width, height, right) => {
    const scene = sweepOn(variant, width, height, right)
    const creature = scene.creature
    expect(creature.size).toBeGreaterThan(0)
    expect(creature.reach).toBeGreaterThanOrEqual(creature.size)
    const box = { minX: 0, minY: 0, maxX: 0, maxY: 0 }
    const view = { x: 0, y: 0, zoom: 1 }
    const p = { x: 0, y: 0 }
    const q = { x: 0, y: 0 }
    let least = Infinity
    let reading = 0
    let away = 0
    whole(scene, () => {
      creature.bounds(box)
      for (const v of [creature.x, creature.y, box.minX, box.minY, box.maxX, box.maxY]) expect(Number.isFinite(v)).toBe(true)
      // The box is round the body, and no larger than the creature says it reaches (in the air it may be drawn a little larger).
      expect(box.minX).toBeLessThanOrEqual(creature.x)
      expect(box.maxX).toBeGreaterThanOrEqual(creature.x)
      expect(box.maxX - box.minX).toBeLessThanOrEqual(creature.reach * 3.2)
      expect(box.maxY - box.minY).toBeLessThanOrEqual(creature.reach * 3.2)
      scene.currentView(view)
      toScreen(view, scene.viewport, box.minX, box.minY, p)
      toScreen(view, scene.viewport, box.maxX, box.maxY, q)
      least = Math.min(least, p.x, p.y, width - right - q.x, height - q.y)
      // Once a stay is under way the body is on that cluster.
      const show = scene.show
      if (show.phase === 'read' && show.t > 1500) {
        const c = scene.world.clusters.find((k) => k.id === show.at)!
        reading++
        if (Math.hypot(creature.x - c.x, creature.y - c.y) > c.r * 1.15) away++
      }
    })
    expect(least).toBeGreaterThan(2)
    expect(reading).toBeGreaterThan(1000)
    expect(away / reading).toBeLessThan(0.02)
  })

  it.each(STAGES)('%s: the camera glides through the whole sweep: no cut, no shake, never away from the view it is heading for', (_name, width, height, right) => {
    const scene = sweepOn(variant, width, height, right)
    const view = { ...scene.currentView() }
    const now = { x: 0, y: 0, zoom: 1 }
    let mx = 0
    let my = 0
    let mz = 0
    let fastest = 0
    let jolt = 0
    let zoomJolt = 0
    let away = 0
    let heading = ''
    let left = Infinity
    let moved = 0
    whole(scene, () => {
      scene.currentView(now)
      // What the picture moved by in this frame, screen px, and how much that differs from the frame before.
      const dx = (now.x - view.x) * now.zoom
      const dy = (now.y - view.y) * now.zoom
      const dz = Math.log(now.zoom / view.zoom)
      fastest = Math.max(fastest, Math.hypot(dx, dy))
      jolt = Math.max(jolt, Math.hypot(dx - mx, dy - my))
      zoomJolt = Math.max(zoomJolt, Math.abs(dz - mz))
      moved += Math.hypot(dx, dy)
      mx = dx
      my = dy
      mz = dz
      view.x = now.x
      view.y = now.y
      view.zoom = now.zoom
      // While it reads a cluster: the distance to that cluster's view only shrinks.
      const show = scene.show
      const cluster = show.phase === 'read' || show.phase === 'linger' ? scene.world.clusters.find((c) => c.id === show.at) : undefined
      if (!cluster) {
        heading = ''
        return
      }
      const frame = frameCluster(scene.world, cluster, scene.viewport, scene.creature.reach)
      const d = Math.hypot(now.x - frame.x, now.y - frame.y)
      if (heading === cluster.id) away = Math.max(away, d - left)
      heading = cluster.id
      left = d
    })
    expect(moved).toBeGreaterThan(800) // it did travel
    // A few px per frame at most (a frame here is 11 ms), and the speed never changes by more than a
    // px from one frame to the next: no cut, no shake.
    expect(fastest).toBeLessThan(7)
    expect(jolt).toBeLessThan(1)
    expect(zoomJolt).toBeLessThan(0.003)
    expect(away).toBeLessThan(0.1)
  })

  it('reaches for the bubbles: most sources light because the creature got there, not because time ran out', () => {
    const scene = sweepOn(variant, 1114, 662, 396)
    const asked = new Map<string, number>()
    const lit = new Map<string, number>()
    whole(scene, () => {
      if (scene.reading && !asked.has(scene.reading)) asked.set(scene.reading, scene.clock)
      for (const [name, t] of scene.touches) if (!lit.has(name) && asked.has(name)) lit.set(name, t.on - asked.get(name)!)
    })
    expect(lit.size).toBe(44)
    const reached = [...lit.values()].filter((wait) => wait < 880).length
    expect(reached).toBeGreaterThanOrEqual(22)
  })

  it('gives the same motion for the same show', () => {
    const trace = () => {
      const scene = sweepOn(variant, 1114, 662, 396)
      const out: number[] = []
      for (let i = 0; i < 1500; i++) {
        scene.tick(1000 / 60)
        out.push(scene.creature.x, scene.creature.y)
      }
      return out
    }
    expect(trace()).toEqual(trace())
  })

  it('draws itself, moving and still, and leaves the canvas as it found it', () => {
    const scene = sweepOn(variant, 1114, 662, 396)
    const { ctx, state } = fakeContext()
    const camera: DrawContext = { view: scene.currentView(), viewport: scene.viewport, px: 1, time: 0, still: false, makeCanvas: fakeCanvas }
    for (let i = 0; i < 900; i++) {
      scene.tick(1000 / 60)
      scene.currentView(camera.view)
      camera.px = 1 / camera.view.zoom
      camera.time = scene.time
      camera.still = i % 300 === 299
      scene.creature.draw(ctx, camera)
      expect(state.saves).toBe(state.restores)
    }
    expect(state.calls).toBeGreaterThan(900)
  })

  it('costs little: the update of a frame takes a small fraction of a millisecond in this test', () => {
    const scene = sweepOn(variant, 1440, 1000, 396)
    for (let i = 0; i < 600; i++) scene.tick(1000 / 60)
    const t0 = performance.now()
    const frames = 3000
    for (let i = 0; i < frames; i++) scene.tick(1000 / 60)
    // The whole scene, creature included. The budget for the creature in a browser is 4 ms a frame
    // (update + draw, see README.md); a tick that takes a millisecond here has no chance of that.
    expect((performance.now() - t0) / frames).toBeLessThan(1)
  })

  it('rests when the show is over: calm, and where it was', () => {
    const scene = sweepOn(variant, 1114, 662, 396)
    whole(scene, () => {})
    for (let i = 0; i < 600; i++) scene.tick(1000 / 60)
    const at = { x: scene.creature.x, y: scene.creature.y }
    let calm = 0
    for (let i = 0; i < 600; i++) {
      scene.tick(1000 / 60)
      if (scene.isCalm()) calm++
    }
    expect(calm / 600).toBeGreaterThan(0.5)
    expect(Math.hypot(scene.creature.x - at.x, scene.creature.y - at.y)).toBeLessThan(scene.creature.size)
  })
})
