// How the globe crawler is drawn (Canvas 2D, world space), back to front: the dragline and the line
// ahead, a dark shade and the glow, all twenty tentacles as one path (stroked twice: a dark edge, then
// the light line), the feet as one path of rings, the globe (a dark disc, the wireframe of a slowly
// turning sphere, the teal outline), the red core, and the pulses that run up a tentacle when items
// arrive. No objects are made per frame; glows are cached sprites.

import { rgba, type Rgb } from '../../engine/families'
import { CORE, INK, TEAL, WHITE } from '../../engine/ink'
import { clamp } from '../../engine/rng'
import type { DrawContext } from '../types'
import { BODY_R, HOLD, LEGS, PULSE_LIFE, type GlobeCrawler } from './creature'

type Canvas = HTMLCanvasElement

/** Radius of a latched foot's ring, world px. */
export const FOOT_R = 5.2
const TAU = Math.PI * 2
/** The sphere is seen a little from above: its parallels are ellipses this flat. */
const ELEVATION = 0.38
const PARALLELS = [-0.95, -0.42, 0.08, 0.6, 1.05]
const MERIDIANS = 4
const DARK = '#020608'
const LINE = 'rgb(190,232,228)'
const CORE_INK = '#ff4a62'
const BEADS = 4

export class Painter {
  private readonly glows = new Map<Rgb | string, Canvas>()
  /** This frame's tentacles: 8 numbers each (legCurve). */
  private readonly curves = new Float64Array(LEGS * 8)
  /** The time the wobble and the turning run on: it stops while the picture is still. */
  private time = 0

  /** A soft round glow in one colour (`rgb`), or the dark shade under the body (`'shade'`). */
  private glow(cam: DrawContext, key: Rgb | 'shade' | 'bead'): Canvas {
    let c = this.glows.get(key)
    if (c) return c
    const size = key === 'bead' ? 32 : 192
    c = cam.makeCanvas(size, size)
    const g = c.getContext('2d')
    if (g) {
      const grad = g.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2)
      if (key === 'shade') {
        grad.addColorStop(0, 'rgba(2,6,8,0.86)')
        grad.addColorStop(0.5, 'rgba(2,6,8,0.6)')
        grad.addColorStop(1, 'rgba(2,6,8,0)')
      } else if (key === 'bead') {
        grad.addColorStop(0, 'rgba(255,255,255,1)')
        grad.addColorStop(0.3, rgba(WHITE, 0.6))
        grad.addColorStop(1, rgba(WHITE, 0))
      } else {
        grad.addColorStop(0, rgba(key, 0.5))
        grad.addColorStop(0.3, rgba(key, 0.2))
        grad.addColorStop(0.65, rgba(key, 0.05))
        grad.addColorStop(1, rgba(key, 0))
      }
      g.fillStyle = grad
      g.fillRect(0, 0, size, size)
    }
    this.glows.set(key, c)
    return c
  }

  paint(g: CanvasRenderingContext2D, c: GlobeCrawler, cam: DrawContext): void {
    if (!cam.still) this.time = cam.time
    const t = this.time
    const px = cam.px
    const x = c.x
    const y = c.y
    const R = BODY_R
    const cv = this.curves
    g.lineCap = 'round'
    g.lineJoin = 'round'

    // ---- the dragline (back to where it left, and the one before while it fades) and the line ahead
    g.strokeStyle = LINE
    g.lineWidth = Math.max(1, 1.1 * px)
    this.line(g, c.oldX, c.oldY, x, y, 0.3 * c.oldA)
    this.line(g, c.tailX, c.tailY, x, y, 0.34 * c.tailA)
    this.line(g, c.aimX, c.aimY, x, y, 0.26 * c.aimA)

    // ---- under everything: a dark shade (so it reads on a bright cloud) and the glow, tinted by the cluster
    g.globalAlpha = 0.9
    g.drawImage(this.glow(cam, 'shade'), x - R * 2, y - R * 2, R * 4, R * 4)
    g.globalCompositeOperation = 'lighter'
    g.globalAlpha = 0.5
    g.drawImage(this.glow(cam, TEAL), x - R * 2.6, y - R * 2.6, R * 5.2, R * 5.2)
    if (c.tint > 0.02 && c.hue !== TEAL) {
      g.globalAlpha = 0.34 * c.tint
      g.drawImage(this.glow(cam, c.hue), x - R * 3.1, y - R * 3.1, R * 6.2, R * 6.2)
    }
    g.globalCompositeOperation = 'source-over'

    // ---- the tentacles: one path, a dark edge under a light line
    g.beginPath()
    for (let i = 0; i < LEGS; i++) {
      const o = i * 8
      c.legCurve(i, t, cv, o)
      g.moveTo(cv[o] as number, cv[o + 1] as number)
      g.bezierCurveTo(cv[o + 2] as number, cv[o + 3] as number, cv[o + 4] as number, cv[o + 5] as number, cv[o + 6] as number, cv[o + 7] as number)
    }
    g.globalAlpha = 0.5
    g.strokeStyle = DARK
    g.lineWidth = Math.max(3.4, 3 * px)
    g.stroke()
    g.globalAlpha = 0.92
    g.strokeStyle = '#e2fffa'
    g.lineWidth = Math.max(1.5, 1.25 * px)
    g.stroke()

    // ---- the feet: a ring with a dot in it (small while the foot is on nothing)
    const dot = Math.max(1.3, 1.1 * px)
    g.beginPath()
    for (let i = 0; i < LEGS; i++) {
      const fx = c.footX[i] as number
      const fy = c.footY[i] as number
      const r = Math.max(FOOT_R, 3.2 * px) * (c.ring[i] as number)
      g.moveTo(fx + r, fy)
      g.arc(fx, fy, r, 0, TAU)
      if ((c.ring[i] as number) > 0.8) g.rect(fx - dot / 2, fy - dot / 2, dot, dot)
    }
    g.globalAlpha = 0.6
    g.fillStyle = DARK
    g.fill()
    g.globalAlpha = 0.95
    g.strokeStyle = '#eafffb'
    g.lineWidth = Math.max(1.2, 1.1 * px)
    g.stroke()
    // Every fourth foot has a second, faint ring round it while it is latched.
    g.beginPath()
    for (let i = 1; i < LEGS; i += 4) {
      const grip = ((c.ring[i] as number) - 0.62) / 0.38
      if (grip <= 0) continue
      const r = Math.max(FOOT_R, 3.2 * px) * (1 + 1.1 * grip)
      g.moveTo((c.footX[i] as number) + r, c.footY[i] as number)
      g.arc(c.footX[i] as number, c.footY[i] as number, r, 0, TAU)
    }
    g.globalAlpha = 0.4
    g.lineWidth = Math.max(1, 0.9 * px)
    g.stroke()
    // A foot on the bubble of a source being read: a second, wider ring in the cluster's colour.
    let holding = false
    for (let i = 0; i < LEGS; i++) {
      if (c.state[i] !== HOLD) continue
      if (!holding) g.beginPath()
      holding = true
      const r = Math.max(FOOT_R, 3.2 * px) * (2.1 + (cam.still ? 0 : 0.25 * Math.sin(t * 5 + i)))
      g.moveTo((c.footX[i] as number) + r, c.footY[i] as number)
      g.arc(c.footX[i] as number, c.footY[i] as number, r, 0, TAU)
    }
    if (holding) {
      g.globalAlpha = 0.75
      g.strokeStyle = rgba(c.hue, 1)
      g.lineWidth = Math.max(1, 0.9 * px)
      g.stroke()
    }

    // ---- the globe: a slowly turning sphere of wire in a teal outline
    g.save()
    g.transform(c.s11, c.s12, c.s12, c.s22, x, y)
    g.beginPath()
    g.arc(0, 0, R, 0, TAU)
    g.globalAlpha = 0.8
    g.fillStyle = '#04201f'
    g.fill()
    g.globalAlpha = 1
    g.strokeStyle = INK.teal
    g.lineWidth = Math.max(2.2, 1.7 * px)
    g.stroke()
    // The wire: parallels (flat ellipses up the axis) and meridians (great circles through the poles, turning).
    g.rotate(-0.3 + 0.2 * Math.sin(t * 0.17))
    g.beginPath()
    const flat = Math.sin(ELEVATION)
    const rise = Math.cos(ELEVATION)
    for (let k = 0; k < PARALLELS.length; k++) {
      const lat = PARALLELS[k] as number
      const rx = R * Math.cos(lat)
      const cy = -R * Math.sin(lat) * rise
      g.moveTo(rx, cy)
      g.ellipse(0, cy, rx, rx * flat, 0, 0, TAU)
    }
    const spin = t * 0.42
    for (let k = 0; k < MERIDIANS; k++) {
      const lon = spin + (k * Math.PI) / MERIDIANS
      // The normal of the meridian's plane as seen: the ellipse is narrow along it.
      const nx = Math.cos(lon)
      const ny = -Math.sin(lon) * flat
      const narrow = Math.max(0.5, R * Math.abs(Math.sin(lon) * rise))
      const turn = Math.atan2(ny, nx)
      g.moveTo(narrow * Math.cos(turn), narrow * Math.sin(turn))
      g.ellipse(0, 0, narrow, R, turn, 0, TAU)
    }
    g.globalAlpha = 0.78
    g.lineWidth = Math.max(1, 0.85 * px)
    g.stroke()
    g.restore()

    // ---- the core: a red square that turns, in its glow; it beats, and flares when items arrive
    const beat = cam.still ? 0 : Math.sin(t * (2.2 + 2.4 * c.tint))
    const flare = c.flash
    g.globalCompositeOperation = 'lighter'
    g.globalAlpha = clamp(0.62 + 0.12 * beat + 0.38 * flare, 0, 1)
    const halo = R * (1.5 + 0.1 * beat + 1.2 * flare)
    g.drawImage(this.glow(cam, CORE), x - halo / 2, y - halo / 2, halo, halo)
    g.globalCompositeOperation = 'source-over'
    const half = R * (0.2 + 0.012 * beat + 0.07 * flare)
    const ca = Math.cos(t * 0.6) * half
    const sa = Math.sin(t * 0.6) * half
    g.beginPath()
    g.moveTo(x + ca - sa, y + sa + ca)
    g.lineTo(x - ca - sa, y - sa + ca)
    g.lineTo(x - ca + sa, y - sa - ca)
    g.lineTo(x + ca + sa, y + sa - ca)
    g.closePath()
    g.globalAlpha = 1
    g.fillStyle = CORE_INK
    g.fill()
    g.globalAlpha = 0.35 + 0.4 * flare
    g.strokeStyle = '#ffd9df'
    g.lineWidth = Math.max(1, 0.9 * px)
    g.stroke()
    g.globalAlpha = 1

    if (!cam.still) this.pulses(g, c, cam)
  }

  private line(g: CanvasRenderingContext2D, x0: number, y0: number, x1: number, y1: number, alpha: number): void {
    if (alpha < 0.01) return
    g.globalAlpha = alpha
    g.beginPath()
    g.moveTo(x0, y0)
    g.lineTo(x1, y1)
    g.stroke()
  }

  /** Items arriving: a few beads of light run from the foot up the tentacle into the body. */
  private pulses(g: CanvasRenderingContext2D, c: GlobeCrawler, cam: DrawContext): void {
    const cv = this.curves
    let any = false
    for (let k = 0; k < c.pulseLeg.length; k++) {
      const leg = c.pulseLeg[k] as number
      if (leg < 0) continue
      const age = (c.clock - (c.pulseBorn[k] as number)) / PULSE_LIFE
      if (age < 0 || age > 1) continue
      if (!any) g.globalCompositeOperation = 'lighter'
      any = true
      const bead = this.glow(cam, 'bead')
      const o = leg * 8
      for (let b = 0; b < BEADS; b++) {
        // 1 at the foot, 0 at the body.
        const s = 1 - (age * 1.3 - b * 0.1)
        if (s < 0 || s > 1) continue
        const m = 1 - s
        const k0 = m * m * m
        const k1 = 3 * m * m * s
        const k2 = 3 * m * s * s
        const k3 = s * s * s
        const bx = k0 * (cv[o] as number) + k1 * (cv[o + 2] as number) + k2 * (cv[o + 4] as number) + k3 * (cv[o + 6] as number)
        const by = k0 * (cv[o + 1] as number) + k1 * (cv[o + 3] as number) + k2 * (cv[o + 5] as number) + k3 * (cv[o + 7] as number)
        const size = Math.max(11, 7 * cam.px) * (1 - 0.12 * b)
        g.globalAlpha = 0.95 - 0.15 * b
        g.drawImage(bead, bx - size / 2, by - size / 2, size, size)
      }
    }
    if (any) {
      g.globalCompositeOperation = 'source-over'
      g.globalAlpha = 1
    }
  }
}
