// Canvas 2D drawing of the scene. The camera turns world px into screen px; the galaxy (star dust, far
// clusters, the threads between neighbours, the clusters, the bubbles) and the creature are drawn in
// world space, all text in screen space (so it stays one size). The creature itself is drawn by the
// spider style in use (../variants); everything else here is shared by all styles.
// Cheap frames: each cluster's cloud is painted once into a sprite (with
// its bloom) and the far clusters of the backdrop are the same sprites, small and dim; the cluster
// the spider works on has a second, sharp sprite at screen resolution, instead of thousands of
// vector primitives; the stage-sized pools of light are painted small and stretched; the dust is
// three batched paths; what is off screen is not drawn. Glow = additive blending. (Stacking canvases
// and repainting only the one that moves was tried and measured: it was slower.)

import { ago } from '../format'
import type { DrawContext } from '../variants/types'
import { buildBackdrop, type Backdrop } from './backdrop'
import type { Cloud } from './cloud'
import { itemsOf, type SourceState } from './crawl'
import { rgba, type Rgb } from './families'
import { GREY, INK, MONO, RED, TEAL, WHITE } from './ink'
import { CLOUD_EXTENT, bubbleRadius, clusterLabelRect, partLabels, toScreen, viewCentre, type Cluster, type ClusterId, type Point, type Rect, type View, type Viewport } from './layout'
import { clamp, easeOutBack, easeOutCubic, hashString, mulberry32 } from './rng'
import type { FamilyStats, SpiderScene } from './scene'
import { PACE, shortReason, type Tone } from './show'

export { INK, MONO } from './ink'

export const TONE_INK: Record<Tone, string> = {
  flag: INK.pink,
  number: INK.amber,
  ticker: INK.teal,
  plain: INK.ice,
  bad: INK.red,
  dim: INK.text2,
}

type Canvas = HTMLCanvasElement
export type MakeCanvas = (w: number, h: number) => Canvas

const defaultMakeCanvas: MakeCanvas = (w, h) => {
  const c = document.createElement('canvas')
  c.width = Math.max(1, Math.ceil(w))
  c.height = Math.max(1, Math.ceil(h))
  return c
}

export function statusWord(s: SourceState | undefined): string {
  switch (s?.status) {
    case 'reading':
      return 'reading'
    case 'ok':
      return 'done'
    case 'not-modified':
      return 'unchanged'
    case 'failed':
      return 'failed'
    case 'skipped':
      return 'blocked'
    case 'not-due':
      return 'not due'
    default:
      return 'queued'
  }
}

/** One line about a source: "30 items · 3m ago", "failed · HTTP 403 · 2h ago", "queued". */
export function sourceCaption(s: SourceState | undefined, now: number): string {
  if (!s || s.status === 'queued') return 'queued'
  if (s.status === 'reading') return s.host ? `reading · ${s.host}` : 'reading…'
  if (s.status === 'not-due') return 'not due in this run'
  const when = s.fetchedAt ? ` · ${ago(s.fetchedAt, now)}` : ''
  if (s.status === 'skipped') return `blocked · ${shortReason(s.reason)}${when}`
  if (s.status === 'failed') return `failed · ${shortReason(s.reason)}${when}`
  const n = itemsOf(s)
  const items = `${n} item${n === 1 ? '' : 's'}`
  if (s.status === 'not-modified') return `${items} · unchanged${when}`
  return `${items}${s.itemsNew > 0 ? ` · ${s.itemsNew} new` : ''}${when}`
}

/** The line under a family's name: "212/510 items · reading". `compact`: a phone, where every character counts. */
export function familyCaption(stats: FamilyStats, state: 'queued' | 'next' | 'reading' | 'done' | 'rest', compact = false): string {
  if (state === 'rest') {
    const sources = `${stats.sources} source${stats.sources === 1 ? '' : 's'}`
    if (stats.done === 0) return compact ? sources : `${sources} · no fetch yet`
    if (compact) return stats.failed ? `${stats.items} · ${stats.failed} failed` : `${stats.items} items`
    return `${stats.items} items · ${sources}${stats.failed ? ` · ${stats.failed} failed` : ''}`
  }
  const word = state === 'next' ? 'next' : state
  return `${stats.items}/${Math.max(stats.items, stats.itemsTotal)} items · ${word}`
}

/** The light layer has one pixel per this many css px. */
const LIGHT_SCALE = 6
/** A cloud of at least this many dots gets a sharp sprite when in focus; a smaller one is drawn as vectors. */
const SHARP_FROM = 600

type CloudPaths = { near: Path2D; mid: Path2D; far: Path2D; links: Path2D; nodes: Path2D }
/** A cluster's dots and links at screen resolution: `scale` sprite px per world px. */
type Sharp = { canvas: Canvas; scale: number }

export class Renderer {
  private ctx: CanvasRenderingContext2D
  private dpr = 1
  private w = 0
  private h = 0
  private bg: Canvas | null = null
  private sprites = new Map<string, Canvas>()
  private glowSprites = new Map<string, Canvas>()
  private dotSprites = new Map<string, Canvas>()
  private cloudPaths = new Map<ClusterId, CloudPaths>()
  private sharp = new Map<ClusterId, Sharp>()
  /** The threads between neighbours: all of them as one path, and each as [x1, y1, x2, y2] from cloud to cloud. */
  private threads: Path2D | null = null
  private threadEnds = new Float32Array(0)
  private backdropData: Backdrop | null = null
  /** The part of the world on screen this frame. */
  private x0 = 0
  private y0 = 0
  private x1 = 0
  private y1 = 0
  private worldVersion = -1
  private textWidths = new Map<string, number>()
  private heat = new Map<ClusterId, number>()
  private counts = new Map<ClusterId, number>()
  private labelBoxes: (Rect | null)[] = []
  private labelText: { name: string; caption: string; nameFont: string; subFont: string; lh: number; state: string; failed: number }[] = []
  /** Script time of the creature's draw call, ms (smoothed): for the perf probe. */
  creatureMs = 0
  private readonly cam: DrawContext
  private lastT = 0
  private view: View = { x: 0, y: 0, zoom: 1 }
  private p: Point = { x: 0, y: 0 }
  private q: Point = { x: 0, y: 0 }
  private scene: SpiderScene
  private makeCanvas: MakeCanvas

  constructor(ctx: CanvasRenderingContext2D, scene: SpiderScene, makeCanvas: MakeCanvas = defaultMakeCanvas) {
    this.ctx = ctx
    this.scene = scene
    this.makeCanvas = makeCanvas
    this.cam = { view: this.view, viewport: scene.viewport, px: 1, time: 0, still: false, makeCanvas }
  }

  resize(cssW: number, cssH: number, dpr: number): void {
    if (dpr !== this.dpr) this.sharp.clear()
    this.w = cssW
    this.h = cssH
    this.dpr = dpr
    this.bg = null
    this.textWidths.clear()
  }

  /** True when no part of a disc of world radius `r` round (x, y) is on screen. */
  private offScreen(x: number, y: number, r: number): boolean {
    return x + r < this.x0 || x - r > this.x1 || y + r < this.y0 || y - r > this.y1
  }

  // ------------------------------------------------------------------ cached pieces

  private glowSprite(rgb: Rgb): Canvas {
    const key = rgb.join(',')
    let c = this.glowSprites.get(key)
    if (c) return c
    const size = 256
    c = this.makeCanvas(size, size)
    const g = c.getContext('2d')
    if (g) {
      const grad = g.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2)
      grad.addColorStop(0, rgba(rgb, 0.55))
      grad.addColorStop(0.25, rgba(rgb, 0.2))
      grad.addColorStop(0.6, rgba(rgb, 0.05))
      grad.addColorStop(1, rgba(rgb, 0))
      g.fillStyle = grad
      g.fillRect(0, 0, size, size)
    }
    this.glowSprites.set(key, c)
    return c
  }

  private dotSprite(rgb: Rgb): Canvas {
    const key = rgb.join(',')
    let c = this.dotSprites.get(key)
    if (c) return c
    const size = 32
    c = this.makeCanvas(size, size)
    const g = c.getContext('2d')
    if (g) {
      const grad = g.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2)
      grad.addColorStop(0, 'rgba(255,255,255,1)')
      grad.addColorStop(0.18, rgba(rgb, 0.95))
      grad.addColorStop(0.45, rgba(rgb, 0.28))
      grad.addColorStop(1, rgba(rgb, 0))
      g.fillStyle = grad
      g.fillRect(0, 0, size, size)
    }
    this.dotSprites.set(key, c)
    return c
  }

  /** One cluster's cloud painted once, one world px per pixel: links, dots, then a soft bloom. */
  private clusterSprite(cluster: Cluster, cloud: Cloud): Canvas {
    const key = `${cluster.id}|${cluster.r.toFixed(0)}|${cloud.count}`
    let c = this.sprites.get(key)
    if (c) return c
    const ext = cluster.r * CLOUD_EXTENT + 8
    const size = Math.ceil(ext * 2)
    c = this.makeCanvas(size, size)
    const g = c.getContext('2d')
    if (!g) return c
    const rgb = cluster.family.hue
    const cx = size / 2
    const cy = size / 2
    const r = cluster.r
    g.lineWidth = 0.7
    g.strokeStyle = rgba(rgb, 0.3)
    g.beginPath()
    const L = cloud.links
    for (let i = 0; i < L.length; i += 2) {
      const a = L[i] as number
      const b = L[i + 1] as number
      g.moveTo(cx + (cloud.xs[a] as number) * r, cy + (cloud.ys[a] as number) * r)
      g.lineTo(cx + (cloud.xs[b] as number) * r, cy + (cloud.ys[b] as number) * r)
    }
    g.stroke()
    for (let i = 0; i < cloud.count; i++) {
      const x = cx + (cloud.xs[i] as number) * r
      const y = cy + (cloud.ys[i] as number) * r
      const d = Math.hypot(cloud.xs[i] as number, cloud.ys[i] as number)
      const s = (1.1 + (cloud.sizes[i] as number) * 0.9) * (d < 0.5 ? 1.1 : 0.9)
      g.fillStyle = rgba(rgb, clamp(0.95 - d * 0.35, 0.35, 0.95))
      g.fillRect(x - s / 2, y - s / 2, s, s)
    }
    for (const factor of [4, 9]) {
      const small = this.makeCanvas(Math.max(1, size / factor), Math.max(1, size / factor))
      const sg = small.getContext('2d')
      if (!sg) continue
      sg.imageSmoothingEnabled = true
      sg.drawImage(c, 0, 0, small.width, small.height)
      g.save()
      g.globalCompositeOperation = 'lighter'
      g.globalAlpha = factor === 4 ? 0.55 : 0.4
      g.imageSmoothingEnabled = true
      g.drawImage(small, 0, 0, size, size)
      g.restore()
    }
    this.sprites.set(key, c)
    return c
  }

  /** The same cloud as vector paths in world space (for the cluster in focus). */
  private pathsFor(cluster: Cluster, cloud: Cloud): CloudPaths {
    let p = this.cloudPaths.get(cluster.id)
    if (p) return p
    p = { near: new Path2D(), mid: new Path2D(), far: new Path2D(), links: new Path2D(), nodes: new Path2D() }
    const r = cluster.r
    for (let i = 0; i < cloud.count; i++) {
      const ux = cloud.xs[i] as number
      const uy = cloud.ys[i] as number
      const d = Math.hypot(ux, uy)
      const s = 1 + (cloud.sizes[i] as number) * 0.8
      const path = d < 0.45 ? p.near : d < 0.9 ? p.mid : p.far
      path.rect(cluster.x + ux * r - s / 2, cluster.y + uy * r - s / 2, s, s)
    }
    const L = cloud.links
    for (let i = 0; i < L.length; i += 2) {
      const a = L[i] as number
      const b = L[i + 1] as number
      p.links.moveTo(cluster.x + (cloud.xs[a] as number) * r, cluster.y + (cloud.ys[a] as number) * r)
      p.links.lineTo(cluster.x + (cloud.xs[b] as number) * r, cluster.y + (cloud.ys[b] as number) * r)
    }
    for (const i of cloud.nodes) {
      const x = cluster.x + (cloud.xs[i] as number) * r
      const y = cluster.y + (cloud.ys[i] as number) * r
      p.nodes.moveTo(x + 2.6, y)
      p.nodes.arc(x, y, 2.6, 0, Math.PI * 2)
    }
    this.cloudPaths.set(cluster.id, p)
    return p
  }

  /**
   * The cluster in focus, sharp: its links and dots drawn once at screen resolution, instead of some
   * 3000 vector primitives in every frame. Kept for the last two clusters in focus.
   */
  private sharpFor(cluster: Cluster, cloud: Cloud): Sharp {
    const zoom = this.scene.frameZoom(cluster)
    const scale = clamp(zoom * this.dpr, 1, 3)
    const have = this.sharp.get(cluster.id)
    if (have && Math.abs(have.scale - scale) < scale * 0.12) return have
    const ext = cluster.r * CLOUD_EXTENT + 8
    const size = Math.ceil(ext * 2 * scale)
    const canvas = this.makeCanvas(size, size)
    const made: Sharp = { canvas, scale }
    const g = canvas.getContext('2d')
    if (g) {
      const paths = this.pathsFor(cluster, cloud)
      const hue = cluster.family.hue
      const px = 1 / zoom
      g.setTransform(scale, 0, 0, scale, size / 2 - cluster.x * scale, size / 2 - cluster.y * scale)
      g.globalCompositeOperation = 'lighter'
      g.lineWidth = Math.max(0.6, 0.6 * px)
      g.strokeStyle = rgba(hue, 0.34)
      g.stroke(paths.links)
      g.fillStyle = rgba(hue, 0.95)
      g.fill(paths.near)
      g.fillStyle = rgba(hue, 0.72)
      g.fill(paths.mid)
      g.fillStyle = rgba(hue, 0.5)
      g.fill(paths.far)
      g.strokeStyle = rgba(hue, 0.8)
      g.lineWidth = Math.max(0.8, 0.8 * px)
      g.stroke(paths.nodes)
    }
    this.sharp.delete(cluster.id)
    this.sharp.set(cluster.id, made)
    if (this.sharp.size > 2) this.sharp.delete(this.sharp.keys().next().value as ClusterId)
    return made
  }

  /**
   * The threads of the neighbour graph, from cloud to cloud (they stop short of the dense middle of
   * each cluster, so a thread reads as a tie between two clouds and not as a spoke through them).
   */
  private links(): Path2D {
    if (this.threads) return this.threads
    const path = new Path2D()
    const world = this.scene.world
    const ends = new Float32Array(world.links.length * 4)
    world.links.forEach(([a, b], i) => {
      const p = world.clusters[a] as Cluster
      const q = world.clusters[b] as Cluster
      const d = Math.hypot(q.x - p.x, q.y - p.y) || 1
      const ux = (q.x - p.x) / d
      const uy = (q.y - p.y) / d
      ends[i * 4] = p.x + ux * p.r * 0.82
      ends[i * 4 + 1] = p.y + uy * p.r * 0.82
      ends[i * 4 + 2] = q.x - ux * q.r * 0.82
      ends[i * 4 + 3] = q.y - uy * q.r * 0.82
      path.moveTo(ends[i * 4] as number, ends[i * 4 + 1] as number)
      path.lineTo(ends[i * 4 + 2] as number, ends[i * 4 + 3] as number)
    })
    this.threads = path
    this.threadEnds = ends
    return path
  }

  private backdropFor(): Backdrop {
    if (!this.backdropData) this.backdropData = buildBackdrop(this.scene.world)
    return this.backdropData
  }

  /**
   * The background and every large pool of light, painted small (one pixel per LIGHT_SCALE css px)
   * and stretched over the stage in one go: soft gradients lose nothing, and a frame never blends
   * several stage-sized glows at full resolution.
   */
  private lightLayer(): { canvas: Canvas; g: CanvasRenderingContext2D | null } {
    if (!this.bg) this.bg = this.makeCanvas(Math.ceil(this.w / LIGHT_SCALE), Math.ceil(this.h / LIGHT_SCALE))
    return { canvas: this.bg, g: this.bg.getContext('2d') }
  }

  private measure(text: string, font: string): number {
    const key = `${font}|${text}`
    let w = this.textWidths.get(key)
    if (w === undefined) {
      if (this.textWidths.size > 600) this.textWidths.clear()
      this.ctx.font = font
      w = this.ctx.measureText(text).width
      this.textWidths.set(key, w)
    }
    return w
  }

  // ------------------------------------------------------------------ frame

  /** Draw one frame. `t` is seconds of animation time; `still`: reduced motion (nothing breathes). */
  draw(t: number, still: boolean): void {
    const ctx = this.ctx
    const scene = this.scene
    const { world, viewport: vp, show } = scene
    if (this.worldVersion !== scene.worldVersion) {
      this.worldVersion = scene.worldVersion
      this.cloudPaths.clear()
      this.sprites.clear()
      this.sharp.clear()
      this.threads = null
      this.backdropData = null
    }
    const dt = clamp(t - this.lastT, 0, 0.1)
    this.lastT = t
    const view = scene.currentView(this.view)
    const zoom = view.zoom
    const s = this.dpr
    ctx.setTransform(s, 0, 0, s, 0, 0)

    // Heat: how much each cluster is "the place to be" right now (eased, so colours cross-fade).
    const reading = show.phase === 'read' || show.phase === 'linger'
    for (const c of world.clusters) {
      const want = still ? 0 : reading && show.at === c.id ? 1 : show.phase === 'travel' && show.to === c.id ? clamp(0.25 + (show.t / Math.max(1, show.dur)) * 0.75, 0, 1) : 0
      const have = this.heat.get(c.id) ?? 0
      this.heat.set(c.id, have + (want - have) * Math.min(1, dt * 2.6))
    }

    const breath = still ? 0 : Math.sin(t * 1.25)
    const centre = viewCentre(vp)
    const creature = scene.creature
    const spiderScreen = toScreen(view, vp, creature.x, creature.y, this.q)

    // What is on screen, in world px (for culling).
    this.x0 = view.x - centre.x / zoom
    this.x1 = view.x + (this.w - centre.x) / zoom
    this.y0 = view.y - centre.y / zoom
    this.y1 = view.y + (this.h - centre.y) / zoom

    // Background: near-black, a vignette in the colour of the cluster the spider is on, and a teal
    // pool under the spider. Soft, so it is painted small and stretched over the stage in one go.
    const px = 1 / zoom // one screen px in world units
    const light = this.lightLayer()
    const lg = light.g
    if (lg) {
      const k = 1 / LIGHT_SCALE
      lg.globalCompositeOperation = 'source-over'
      lg.globalAlpha = 1
      lg.fillStyle = INK.bg
      lg.fillRect(0, 0, light.canvas.width, light.canvas.height)
      lg.globalCompositeOperation = 'lighter'
      for (const c of world.clusters) {
        const heat = this.heat.get(c.id) ?? 0
        const glow = this.glowSprite(c.family.hue)
        const p = toScreen(view, vp, c.x, c.y, this.p)
        // Every cloud has a faint haze of its own colour, so a neighbour reads as a place even while it is dim.
        const haze = c.r * zoom * 4.2
        if (p.x + haze / 2 > 0 && p.x - haze / 2 < this.w && p.y + haze / 2 > 0 && p.y - haze / 2 < this.h) {
          lg.globalAlpha = 0.16
          lg.drawImage(glow, (p.x - haze / 2) * k, (p.y - haze / 2) * k, haze * k, haze * k)
        }
        if (heat < 0.02) continue
        const big = Math.max(this.w, this.h) * 1.5
        lg.globalAlpha = 0.2 * heat
        lg.drawImage(glow, (p.x - big / 2) * k, (p.y - big / 2) * k, big * k, big * k)
        const size = c.r * zoom * 6.4
        lg.globalAlpha = (0.42 + 0.05 * breath) * heat
        lg.drawImage(glow, (p.x - size / 2) * k, (p.y - size / 2) * k, size * k, size * k)
      }
      const size = Math.max(150, 330 * zoom) * (1 + 0.04 * breath)
      lg.globalAlpha = 0.18 + 0.04 * breath
      lg.drawImage(this.glowSprite(TEAL), (spiderScreen.x - size / 2) * k, (spiderScreen.y - size / 2) * k, size * k, size * k)
    }
    ctx.globalCompositeOperation = 'source-over'
    ctx.globalAlpha = 1
    ctx.imageSmoothingEnabled = true
    ctx.drawImage(light.canvas, 0, 0, light.canvas.width * LIGHT_SCALE, light.canvas.height * LIGHT_SCALE)

    // ---- world space
    ctx.save()
    ctx.translate(centre.x, centre.y)
    ctx.scale(zoom, zoom)
    ctx.translate(-view.x, -view.y)
    this.deepSky(ctx, view, px)
    this.backdrop(ctx, px, t, still)
    if (!still) this.pulses(px, t)
    this.bubbles(px, t, still)
    if (!still) this.twinkles(t)
    // The creature: drawn by the style in use, in world space.
    const cam = this.cam
    cam.viewport = vp
    cam.px = px
    cam.time = t
    cam.still = still
    const t0 = performance.now()
    ctx.save()
    creature.draw(ctx, cam)
    ctx.restore()
    this.creatureMs += (performance.now() - t0 - this.creatureMs) * 0.05
    ctx.restore()

    // ---- screen space
    this.familyLabels(view, vp, dt, still)
    this.bubbleLabels(view, vp)
    if (!still) this.crawlerLabel(view, vp)
    if (!still) this.pops(view, vp)
    ctx.globalCompositeOperation = 'source-over'
    ctx.globalAlpha = 1
  }

  /**
   * Depth behind the galaxy: star dust along two faint spiral arms and a few far clusters. Both lie
   * "deeper" than the clusters, so they move less than the galaxy when the camera does (parallax):
   * a point of depth k is drawn at view + (p - view) k. The dust is three batched paths of small
   * squares (one per brightness); a far cluster is the sprite of one of the real clusters, small and
   * dim. Nothing here moves by itself.
   */
  private deepSky(g: CanvasRenderingContext2D, view: View, px: number): void {
    const sky = this.backdropFor()
    const scene = this.scene
    g.globalCompositeOperation = 'lighter'
    // Far clusters.
    for (const far of sky.far) {
      const c = scene.world.clusters[far.like]
      const cloud = c ? scene.clouds.get(c.id) : undefined
      if (!c || !cloud) continue
      const x = view.x + (far.x - view.x) * far.depth
      const y = view.y + (far.y - view.y) * far.depth
      const e = (c.r * CLOUD_EXTENT + 8) * far.size
      if (this.offScreen(x, y, e)) continue
      g.globalAlpha = far.alpha
      g.drawImage(this.clusterSprite(c, cloud), x - e, y - e, e * 2, e * 2)
    }
    // Dust: three tiers of brightness, one path each.
    const n = sky.count
    for (let tier = 0; tier < 3; tier++) {
      const size = (tier === 2 ? 1.9 : tier === 1 ? 1.4 : 1.1) * px
      g.beginPath()
      for (let i = tier; i < n; i += 3) {
        const k = sky.depth[i] as number
        const x = view.x + ((sky.xs[i] as number) - view.x) * k
        const y = view.y + ((sky.ys[i] as number) - view.y) * k
        if (x < this.x0 || x > this.x1 || y < this.y0 || y > this.y1) continue
        g.rect(x - size / 2, y - size / 2, size, size)
      }
      g.globalAlpha = tier === 2 ? 0.5 : tier === 1 ? 0.32 : 0.2
      g.fillStyle = tier === 2 ? INK.ice : rgba(TEAL, 1)
      g.fill()
    }
    g.globalAlpha = 1
  }

  /** The threads between neighbours, the lit ones of the cluster in focus, and the clusters, drawn into `g` (already in world space). */
  private backdrop(g: CanvasRenderingContext2D, px: number, t: number, still: boolean): void {
    const scene = this.scene
    g.globalCompositeOperation = 'lighter'
    g.globalAlpha = 1
    g.strokeStyle = rgba(TEAL, 0.16)
    g.lineWidth = Math.max(0.9, 0.8 * px)
    g.stroke(this.links())
    // The threads of a cluster in focus light up in its colour.
    const ends = this.threadEnds
    g.lineWidth = Math.max(1.2, 1.1 * px)
    scene.world.links.forEach(([a, b], i) => {
      const heat = Math.max(this.heat.get((scene.world.clusters[a] as Cluster).id) ?? 0, this.heat.get((scene.world.clusters[b] as Cluster).id) ?? 0)
      if (heat < 0.02) return
      const lit = (this.heat.get((scene.world.clusters[a] as Cluster).id) ?? 0) >= (this.heat.get((scene.world.clusters[b] as Cluster).id) ?? 0) ? a : b
      g.strokeStyle = rgba((scene.world.clusters[lit] as Cluster).family.hue, 0.3 * heat)
      g.beginPath()
      g.moveTo(ends[i * 4] as number, ends[i * 4 + 1] as number)
      g.lineTo(ends[i * 4 + 2] as number, ends[i * 4 + 3] as number)
      g.stroke()
    })
    for (const c of scene.world.clusters) {
      const cloud = scene.clouds.get(c.id)
      if (!cloud) continue
      const e = c.r * CLOUD_EXTENT + 8
      if (this.offScreen(c.x, c.y, e)) continue
      const heat = this.heat.get(c.id) ?? 0
      g.globalCompositeOperation = 'source-over'
      g.globalAlpha = this.cloudAlpha(c, t, still)
      g.drawImage(this.clusterSprite(c, cloud), c.x - e, c.y - e, e * 2, e * 2)
      if (heat < 0.04) continue
      // Crisp dots and links on top while the spider is here: one sharp sprite for a big cloud, the
      // vectors themselves for a small one (a phone's), where they are cheaper than the sprite.
      g.globalCompositeOperation = 'lighter'
      g.globalAlpha = heat
      if (cloud.count >= SHARP_FROM) {
        g.drawImage(this.sharpFor(c, cloud).canvas, c.x - e, c.y - e, e * 2, e * 2)
        continue
      }
      const paths = this.pathsFor(c, cloud)
      const hue = c.family.hue
      g.lineWidth = Math.max(0.6, 0.6 * px)
      g.strokeStyle = rgba(hue, 0.34)
      g.stroke(paths.links)
      g.fillStyle = rgba(hue, 0.95)
      g.fill(paths.near)
      g.fillStyle = rgba(hue, 0.72)
      g.fill(paths.mid)
      g.fillStyle = rgba(hue, 0.5)
      g.fill(paths.far)
      g.strokeStyle = rgba(hue, 0.8)
      g.lineWidth = Math.max(0.8, 0.8 * px)
      g.stroke(paths.nodes)
    }
  }

  /** How bright a cluster's cloud is: brighter the more of it is read, breathing a little, brightest in focus. In steps of 1/64. */
  private cloudAlpha(c: Cluster, t: number, still: boolean): number {
    const stats = this.scene.familyStats(c.id)
    const lit = stats.sources > 0 ? stats.done / stats.sources : 0
    const wave = still ? 1 : 0.93 + 0.07 * Math.sin(t * 1.1 + c.index * 1.7)
    return Math.round(clamp((0.5 + 0.2 * lit) * wave + (this.heat.get(c.id) ?? 0) * 0.5, 0, 1) * 64) / 64
  }

  /** Pulses run out along the threads of a cluster, to its neighbours, when items land. */
  private pulses(px: number, t: number): void {
    const ctx = this.ctx
    const scene = this.scene
    if (scene.sparks.length === 0) return
    this.links()
    const ends = this.threadEnds
    const links = scene.world.links
    ctx.globalCompositeOperation = 'lighter'
    for (const c of scene.world.clusters) {
      if ((this.heat.get(c.id) ?? 0) < 0.02) continue
      const sprite = this.dotSprite(c.family.hue)
      for (const spark of scene.sparks) {
        if (!c.sources.includes(spark.source)) continue
        const age = (scene.clock - spark.born) / 1100
        for (let i = 0; i < links.length; i++) {
          const link = links[i] as [number, number]
          if (link[0] !== c.index && link[1] !== c.index) continue
          // From this cluster's end of the thread to the other.
          const out = link[0] === c.index
          const ax = ends[i * 4 + (out ? 0 : 2)] as number
          const ay = ends[i * 4 + (out ? 1 : 3)] as number
          const bx = ends[i * 4 + (out ? 2 : 0)] as number
          const by = ends[i * 4 + (out ? 3 : 1)] as number
          const len = Math.hypot(bx - ax, by - ay) || 1
          for (let k = 0; k < 3; k++) {
            const p = age * 1.25 - k * 0.07
            if (p <= 0 || p >= 1) continue
            // A tremor across the thread as the pulse passes.
            const wob = Math.sin(t * 40 + k + i) * 2.5 * (1 - p)
            const size = (9 - k * 2) * Math.max(1, px)
            ctx.globalAlpha = (1 - p) * 0.9
            ctx.drawImage(sprite, ax + (bx - ax) * p - ((by - ay) / len) * wob - size / 2, ay + (by - ay) * p + ((bx - ax) / len) * wob - size / 2, size, size)
          }
        }
      }
    }
  }

  /** Every source is a small circle inside its family's cluster; its size follows its item count. */
  private bubbles(px: number, t: number, still: boolean): void {
    const ctx = this.ctx
    const scene = this.scene
    const state = scene.state
    for (const c of scene.world.clusters) {
      if (this.offScreen(c.x, c.y, c.r)) continue
      const hue = c.family.hue
      const heat = this.heat.get(c.id) ?? 0
      for (const b of c.bubbles) {
        const src = state.sources[b.name]
        const status = src?.status ?? 'queued'
        const glow = still ? 0 : scene.glow(b.name)
        const hot = scene.highlight === b.name
        const r = bubbleRadius(scene.itemsFor(b.name)) * (1 + 0.16 * glow)
        const rgb: Rgb = status === 'failed' ? RED : status === 'skipped' ? GREY : hue
        const known = status !== 'queued' && status !== 'reading'
        if (glow > 0.02) {
          const size = r * (5 + 2 * glow)
          ctx.globalCompositeOperation = 'lighter'
          ctx.globalAlpha = 0.85 * glow
          ctx.drawImage(this.glowSprite(rgb), b.x - size / 2, b.y - size / 2, size, size)
        }
        ctx.globalCompositeOperation = 'source-over'
        ctx.globalAlpha = 0.9
        ctx.fillStyle = 'rgba(2,9,12,0.92)'
        ctx.beginPath()
        ctx.arc(b.x, b.y, r, 0, Math.PI * 2)
        ctx.fill()
        ctx.globalAlpha = 0.14 + 0.12 * heat + 0.2 * glow
        ctx.fillStyle = rgba(rgb, 1)
        ctx.fill()
        ctx.globalAlpha = clamp((known ? (status === 'not-due' ? 0.5 : 0.9) : 0.5) + 0.3 * heat + glow, 0, 1)
        ctx.strokeStyle = glow > 0.5 ? rgba(WHITE, 1) : rgba(rgb, 1)
        ctx.lineWidth = Math.max(1.6 + 0.7 * heat + glow, 1.2 * px)
        if (status === 'skipped') ctx.setLineDash([3 * Math.max(1, px), 3 * Math.max(1, px)])
        ctx.beginPath()
        ctx.arc(b.x, b.y, r, 0, Math.PI * 2)
        ctx.stroke()
        ctx.setLineDash([])
        // Inside: a filled dot for content, a small ring for "unchanged", a cross for a failure.
        if (status === 'ok') {
          ctx.fillStyle = rgba(rgb, 1)
          ctx.beginPath()
          ctx.arc(b.x, b.y, r * 0.36, 0, Math.PI * 2)
          ctx.fill()
        } else if (status === 'not-modified') {
          ctx.lineWidth = Math.max(1, px)
          ctx.beginPath()
          ctx.arc(b.x, b.y, r * 0.36, 0, Math.PI * 2)
          ctx.stroke()
        } else if (status === 'failed') {
          const k = r * 0.38
          ctx.lineWidth = Math.max(1.3, 1.1 * px)
          ctx.beginPath()
          ctx.moveTo(b.x - k, b.y - k)
          ctx.lineTo(b.x + k, b.y + k)
          ctx.moveTo(b.x + k, b.y - k)
          ctx.lineTo(b.x - k, b.y + k)
          ctx.stroke()
        } else if (status === 'reading' && !still) {
          // Being read: a ring sweeps round the bubble.
          ctx.strokeStyle = rgba(WHITE, 0.9)
          ctx.lineWidth = Math.max(1.4, 1.2 * px)
          ctx.beginPath()
          ctx.arc(b.x, b.y, r + 3.5, t * 5, t * 5 + Math.PI * 1.1)
          ctx.stroke()
        }
        if (hot) {
          ctx.globalAlpha = 1
          ctx.strokeStyle = rgba(WHITE, 0.9)
          ctx.lineWidth = Math.max(1, px)
          ctx.setLineDash([3 * Math.max(1, px), 3 * Math.max(1, px)])
          ctx.beginPath()
          ctx.arc(b.x, b.y, r + 5 * Math.max(1, px), 0, Math.PI * 2)
          ctx.stroke()
          ctx.setLineDash([])
        }
      }
    }
  }

  private twinkles(t: number): void {
    const ctx = this.ctx
    const scene = this.scene
    ctx.globalCompositeOperation = 'lighter'
    const frame = Math.floor(t * 9)
    for (const c of scene.world.clusters) {
      const cloud = scene.clouds.get(c.id)
      if (!cloud || this.offScreen(c.x, c.y, c.r * CLOUD_EXTENT)) continue
      const heat = this.heat.get(c.id) ?? 0
      const n = heat > 0.3 ? Math.round(30 * heat) : 2
      const sprite = this.dotSprite(c.family.hue)
      const rand = mulberry32(hashString(c.id) ^ frame)
      for (let k = 0; k < n; k++) {
        const i = Math.floor(rand() * cloud.count)
        const a = Math.sin((((t * 9) % 1) + rand()) * Math.PI)
        const size = (heat > 0.3 ? 8 : 6) * (0.6 + a * 0.6)
        ctx.globalAlpha = (heat > 0.3 ? 0.9 : 0.45) * a
        ctx.drawImage(sprite, c.x + (cloud.xs[i] as number) * c.r - size / 2, c.y + (cloud.ys[i] as number) * c.r - size / 2, size, size)
      }
    }
  }

  // ------------------------------------------------------------------ text (screen space)

  private haloText(text: string, x: number, y: number, fill: string): void {
    const ctx = this.ctx
    ctx.lineJoin = 'round'
    ctx.strokeStyle = 'rgba(2,5,7,0.85)'
    ctx.lineWidth = 3.5
    ctx.strokeText(text, x, y)
    ctx.fillStyle = fill
    ctx.fillText(text, x, y)
  }

  /**
   * The name of every cluster on the stage and one line about it. Two rounds: first where each label
   * wants to be (above or below its cloud), then the ones that lie on each other are parted
   * (layout.ts, partLabels), then they are drawn.
   */
  private familyLabels(view: View, vp: Viewport, dt: number, still: boolean): void {
    const ctx = this.ctx
    const scene = this.scene
    const { show } = scene
    const compact = scene.compact
    const playing = scene.getSnapshot().mode !== 'idle' && !still
    const clusters = scene.world.clusters
    const boxes = this.labelBoxes
    const texts = this.labelText
    boxes.length = clusters.length
    for (let i = 0; i < clusters.length; i++) {
      const c = clusters[i] as Cluster
      boxes[i] = null
      const heat = this.heat.get(c.id) ?? 0
      const stats = scene.familyStats(c.id)
      // The item counter ticks up instead of jumping.
      const shown = this.counts.get(c.id) ?? stats.items
      const next = still || Math.abs(stats.items - shown) < 1 || stats.items < shown ? stats.items : shown + (stats.items - shown) * Math.min(1, dt * 5)
      this.counts.set(c.id, next)
      // A cluster that is out of view has no label (it would only cling to the edge of the stage).
      const at = toScreen(view, vp, c.x, c.y, this.p)
      const half = c.r * view.zoom * 0.6
      if (at.x < -half || at.x > this.w - vp.right + half) continue
      const here = show.at === c.id && (show.phase === 'read' || show.phase === 'linger')
      const state = !playing ? 'rest' : here ? 'reading' : show.phase === 'travel' && show.to === c.id ? 'next' : stats.done >= stats.sources ? 'done' : stats.done > 0 && stats.itemsTotal <= stats.items ? 'done' : 'queued'
      stats.items = Math.round(next)
      const caption = familyCaption(stats, state, compact)
      // Small on the stage (the overview, a phone): the short name.
      const name = heat < 0.5 && (compact || c.r * view.zoom < 70) ? c.short : c.label
      const big = heat > 0.5
      const nameFont = `600 ${big ? (compact ? 14 : 17) : compact ? 10.5 : 13}px ${MONO}`
      const subFont = `${compact ? 9 : 10.5}px ${MONO}`
      const lh = compact ? 12 : 15
      const width = Math.max(this.measure(name, nameFont), this.measure(caption, subFont))
      const box = clusterLabelRect(c, view, vp, width, lh)
      if (box.y > this.h - 6 || box.y + box.h < 6) continue
      boxes[i] = box
      texts[i] = { name, caption, nameFont, subFont, lh, state, failed: stats.failed }
    }
    partLabels(boxes, clusters, vp)
    ctx.globalCompositeOperation = 'source-over'
    ctx.textBaseline = 'alphabetic'
    ctx.textAlign = 'left'
    for (let i = 0; i < clusters.length; i++) {
      const box = boxes[i]
      const text = texts[i]
      if (!box || !text) continue
      const c = clusters[i] as Cluster
      const heat = this.heat.get(c.id) ?? 0
      const hue = c.family.hue
      const { name, caption, state, lh } = text
      const x = box.x + (box.w - this.measure(name, text.nameFont)) / 2
      const y = box.y + lh
      ctx.globalAlpha = clamp(0.62 + heat * 0.4 + (state === 'done' || state === 'rest' ? 0.2 : 0), 0, 1)
      ctx.font = text.nameFont
      if (heat > 0.5) {
        ctx.shadowColor = rgba(hue, 0.6)
        ctx.shadowBlur = 12
      }
      this.haloText(name, x, y, heat > 0.25 || state === 'rest' || state === 'done' ? rgba(hue, 1) : INK.text2)
      ctx.shadowBlur = 0
      ctx.font = text.subFont
      this.haloText(caption, box.x + (box.w - this.measure(caption, text.subFont)) / 2, y + lh, text.failed && state !== 'queued' ? 'rgba(255,120,128,0.9)' : INK.text2)
    }
    ctx.globalAlpha = 1
  }

  /** A source's name and one line about it, next to its bubble: only while the creature is on it or it is pointed at. */
  private bubbleLabels(view: View, vp: Viewport): void {
    const ctx = this.ctx
    const scene = this.scene
    const names = new Set<string>()
    if (scene.reading && scene.glow(scene.reading) > 0.05) names.add(scene.reading)
    // Every bubble the creature is on (touched and not let go yet).
    for (const [name, touch] of scene.touches) if (touch.off === null) names.add(name)
    if (scene.highlight) names.add(scene.highlight)
    if (names.size === 0) return
    const compact = scene.compact
    const nameFont = `600 ${compact ? 10.5 : 12}px ${MONO}`
    const subFont = `${compact ? 9 : 10.5}px ${MONO}`
    const now = Date.now()
    const body = toScreen(view, vp, scene.creature.x, scene.creature.y, this.q)
    ctx.globalCompositeOperation = 'source-over'
    ctx.textBaseline = 'alphabetic'
    const placed: { x: number; y: number; w: number; h: number }[] = []
    for (const name of names) {
      const hit = scene.bubbleOf(name)
      if (!hit) continue
      const p = toScreen(view, vp, hit.bubble.x, hit.bubble.y, this.p)
      const r = bubbleRadius(scene.itemsFor(name)) * view.zoom
      const main = name === scene.reading || name === scene.highlight
      const alpha = name === scene.highlight ? 1 : clamp(scene.glow(name) * 1.4, 0, 1)
      if (alpha < 0.05) continue
      const caption = sourceCaption(scene.state.sources[name], now)
      const w = Math.max(this.measure(name, nameFont), main ? this.measure(caption, subFont) : 0)
      // Away from the body, so the legs do not cross the text.
      let dx = p.x - body.x
      let dy = p.y - body.y
      const d = Math.hypot(dx, dy) || 1
      dx /= d
      dy /= d
      const left = dx < -0.15
      let x = left ? p.x - r - 9 - w : p.x + r + 9
      let y = p.y + dy * (r + 6) + 4
      // Not under the news wire.
      x = clamp(x, 4, Math.max(4, this.w - vp.right - w - 4))
      const h = main ? 28 : 14
      for (const o of placed) {
        if (x < o.x + o.w && o.x < x + w && y - 12 < o.y + o.h && o.y < y - 12 + h) y = o.y + o.h + 14
      }
      placed.push({ x, y: y - 12, w, h })
      ctx.globalAlpha = alpha
      ctx.textAlign = 'left'
      ctx.font = nameFont
      this.haloText(name, x, y, INK.text)
      if (main) {
        ctx.font = subFont
        this.haloText(caption, x, y + (compact ? 12 : 14), INK.text2)
      }
    }
    ctx.globalAlpha = 1
  }

  /** "crawler · cnbc-top", riding with the body. */
  private crawlerLabel(view: View, vp: Viewport): void {
    const scene = this.scene
    const { show } = scene
    if (show.phase === 'rest') return
    const ctx = this.ctx
    const cluster = scene.world.clusters.find((c) => c.id === (show.to ?? show.at))
    const what = show.phase === 'home' ? 'done' : (scene.reading ?? cluster?.short ?? '')
    if (!what) return
    const p = toScreen(view, vp, scene.creature.x, scene.creature.y, this.p)
    const text = `crawler · ${what}`
    const font = `${scene.compact ? 9.5 : 11}px ${MONO}`
    ctx.font = font
    ctx.textAlign = 'left'
    ctx.textBaseline = 'alphabetic'
    ctx.globalCompositeOperation = 'source-over'
    ctx.globalAlpha = 0.95
    const off = scene.creature.size * view.zoom * 1.15
    const x = clamp(p.x + off * 0.5, 4, Math.max(4, this.w - vp.right - this.measure(text, font) - 4))
    this.haloText(text, x, p.y + off + 12, cluster ? rgba(cluster.family.hue, 1) : INK.teal)
    ctx.globalAlpha = 1
  }

  /** Tag chips: each pops out of its source's bubble and joins a short stack beside the spider. */
  private pops(view: View, vp: Viewport): void {
    const scene = this.scene
    if (scene.pops.length === 0) return
    const ctx = this.ctx
    const compact = scene.compact
    const font = `${compact ? 10 : 11.5}px ${MONO}`
    const bh = compact ? 17 : 20
    const gap = compact ? 4 : 5
    const body = toScreen(view, vp, scene.creature.x, scene.creature.y, this.q)
    const reach = (scene.creature.size / 1.9) * view.zoom
    // Beside the creature, clear of most of what it reaches with.
    const aside = scene.creature.reach * 0.62 * view.zoom + 8
    const right = body.x < (this.w - vp.right) * 0.56
    const clock = scene.clock
    ctx.textBaseline = 'middle'
    ctx.textAlign = 'left'
    const pops = scene.pops
    for (let i = 0; i < pops.length; i++) {
      const pop = pops[i] as (typeof pops)[number]
      const age = clock - pop.born
      if (age < 0 || age > PACE.tagLife) continue
      // Newer chips push this one down the stack, smoothly.
      let rank = 0
      for (let j = i + 1; j < pops.length; j++) rank += easeOutCubic(clamp((clock - (pops[j] as (typeof pops)[number]).born) / 320, 0, 1))
      if (rank > (compact ? 3.5 : 6.5)) continue
      const tw = this.measure(pop.label, font)
      const bw = tw + 14
      // Beside the body; on a phone there is no room beside it, so the stack hangs below.
      const slotX = compact
        ? clamp(body.x - bw / 2 + (Math.round(rank) % 2) * 9, 6, Math.max(6, this.w - vp.right - bw - 6))
        : right
          ? body.x + aside + (Math.round(rank) % 2) * 9
          : body.x - aside - bw - (Math.round(rank) % 2) * 9
      const slotY = compact ? body.y + reach * 4.6 + rank * (bh + gap) : body.y - reach * 1.2 + rank * (bh + gap)
      const from = toScreen(view, vp, pop.x, pop.y, this.p)
      const fly = easeOutCubic(clamp(age / 420, 0, 1))
      let bx = from.x - bw / 2 + (slotX - (from.x - bw / 2)) * fly
      let by = from.y - bh / 2 + (slotY - (from.y - bh / 2)) * fly
      bx = clamp(bx, 4, Math.max(4, this.w - vp.right - bw - 4))
      by = clamp(by, 4, this.h - bh - 4)
      const grow = easeOutBack(clamp(age / 300, 0, 1))
      const fade = clamp((PACE.tagLife - age) / 800, 0, 1) * clamp(age / 100, 0, 1) * clamp(1.15 - rank / (compact ? 3.4 : 6), 0, 1)
      const ink = TONE_INK[pop.tone]
      ctx.globalCompositeOperation = 'source-over'
      if (fly < 1) {
        // A thread from the bubble while the chip flies out.
        ctx.globalAlpha = fade * (1 - fly) * 0.7
        ctx.strokeStyle = ink
        ctx.lineWidth = 0.8
        ctx.beginPath()
        ctx.moveTo(from.x, from.y)
        ctx.lineTo(bx + bw / 2, by + bh / 2)
        ctx.stroke()
      }
      ctx.save()
      ctx.translate(bx + bw / 2, by + bh / 2)
      ctx.scale(0.6 + 0.4 * grow, 0.6 + 0.4 * grow)
      ctx.globalAlpha = fade * 0.92
      ctx.fillStyle = pop.tone === 'flag' ? ink : 'rgba(2,8,10,0.9)'
      ctx.fillRect(-bw / 2, -bh / 2, bw, bh)
      ctx.globalAlpha = fade
      ctx.lineWidth = 1
      ctx.strokeStyle = ink
      ctx.strokeRect(-bw / 2 + 0.5, -bh / 2 + 0.5, bw - 1, bh - 1)
      ctx.font = font
      ctx.fillStyle = pop.tone === 'flag' ? '#1a0410' : pop.tone === 'dim' ? INK.text2 : ink
      ctx.fillText(pop.label, -bw / 2 + 7, 0.5)
      ctx.restore()
    }
    ctx.textBaseline = 'alphabetic'
    ctx.globalAlpha = 1
  }
}
