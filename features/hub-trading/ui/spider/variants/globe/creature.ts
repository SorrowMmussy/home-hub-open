// The globe crawler (style "globe"): a wireframe globe with a red core on twenty thin
// tentacles. Each tentacle ends in a small ring foot that latches onto one dot of the
// cluster's cloud (or onto a source's bubble while that source is read).
//
//   reading   the body drifts slowly through the cluster; one tentacle at a time lets go of its dot and
//             latches onto one nearer to where it wants to be.
//   travel    the body glides along the thread to the next cluster. The feet in its way let go first
//             and reach ahead; the others stay on the old cluster's dots and stretch into long strands,
//             each up to a limit of its own, so they let go in a ripple and reach forward for the dots
//             of the new cluster. For a while the body hangs between both clusters.
//
// A latched foot never moves (it is the dot); a foot in flight eases from where it was to where it
// goes; a free foot follows the body on a spring. Everything is closed-form easing in show time, so
// the motion is the same at any frame rate and speed, and the same show gives the same motion.
// How it is drawn: draw.ts.

import { damp, type Damped } from '../../engine/camera'
import type { Rgb } from '../../engine/families'
import { TEAL } from '../../engine/ink'
import { STAND_FIELD } from '../../engine/layout'
import { clamp, mulberry32 } from '../../engine/rng'
import type { Box, Bubble, Cluster, Creature, DrawContext, Foothold, Move, Point, ShowState, SpiderContext } from '../types'
import { Painter } from './draw'

export const LEGS = 20
/** Radius of the globe, world px. */
export const BODY_R = 44
/** What labels and chips keep clear of. */
export const SIZE = 50
/** What the camera leaves round a cluster for it (a tentacle while reading is 60 to 215 px long). */
export const REACH = 190

/** What a tentacle's foot is doing. */
export const FREE = 0 // on nothing: it follows the body, curled
export const FLY = 1 // on its way to a dot or a bubble
export const LATCHED = 2 // on a dot
export const HOLD = 3 // on the bubble of a source being read

/** No foot that is not latched is nearer to the middle of the body than this, or further than FOOT_CAP. */
export const FOOT_MIN = BODY_R + 8
export const FOOT_CAP = 284
/** A latched tentacle lets go at the latest when it is this long (a foot on a bubble being read is exempt). */
export const STRETCH_MAX = 262
/** While reading, a tentacle longer than this looks for a nearer dot at once. */
const READ_MAX = 215
/** On a move, the first tentacles let go at this length, the last at STRETCH_LAST: the ripple. */
const STRETCH_FIRST = 150
const STRETCH_LAST = 256
/** How far ahead a tentacle latches on a move; the four scouts reach further. */
const FORWARD_MAX = 255
const SCOUT_MAX = 276
const SCOUTS = 5
/** On a move, a foot on the cluster ahead moves on when the body has passed it by this much, world px. */
const PASSED = 70

/** The body follows its target on a spring: rad/s on a move, and while it drifts through a cluster. */
const RATE_TRAVEL = 9
const RATE_READ = 2.2
/** The glide along the thread takes this share of a move's time; the rest is for settling. */
const GLIDE_SHARE = 0.9
/** A free foot follows its place beside the body at this rate, rad/s; one that just let go starts at RATE_RECOIL (it comes in softly, it does not snap back). */
const RATE_HOVER = 11
const RATE_RECOIL = 3.6
/** While reading, one tentacle re-latches at most every REPLANT s; on a move one lets go every LET_GO s and one latches every LATCH s. */
const REPLANT = 0.24
const LET_GO = 0.065
const LATCH = 0.05
/** How far a foot may be from where its tentacle wants it before it counts as strained, world px. */
const STRAIN = 70
/** A tentacle that has been on one dot for 1 / RESTLESS s moves on even if nothing strains it. */
const RESTLESS = 1 / 7
/** How much the home direction of a tentacle pulls its root round the rim (the foot's direction counts 1). */
const ROOT_HOME = 0.55
/** A root follows its place on the rim at ROOT_RATE (1/s), and turns no faster than ROOT_TURN rad/s. */
const ROOT_RATE = 22
const ROOT_TURN = 8
/** How much the tentacles lean toward the bubble being read (their home direction counts 1). */
const LEAN = 0.85
/** How far the body stops from the bubble it reads first, world px. */
const STAND_OFF = 96
const MAX_POINTS = 12
const MAX_PULSES = 4
/** A pulse runs up a tentacle for this long, s of show time. */
export const PULSE_LIFE = 0.75
const STEP_MAX = 1 / 40
const IDLE = 0
const TRAVEL = 1
const READ = 2

const at = (a: Float64Array, i: number) => a[i] as number
/** 0 to 1 with no speed and no acceleration at either end. */
const smoother = (u: number) => u * u * u * (u * (u * 6 - 15) + 10)
/** A foot in flight: a quick start, a gentle landing, no speed at either end. */
function flight(u: number): number {
  const s = 1 - (1 - u) ** 1.35
  return s * s * (3 - 2 * s)
}

export class GlobeCrawler implements Creature {
  readonly size = SIZE
  readonly reach = REACH

  // ---- the tentacles (all arrays are per tentacle)
  readonly state = new Uint8Array(LEGS)
  readonly footX = new Float64Array(LEGS)
  readonly footY = new Float64Array(LEGS)
  /** The cluster a latched foot (or the goal of a flying one) is on; -1 for none. */
  readonly anchor = new Int16Array(LEGS).fill(-1)
  /** Counts up whenever the tentacle latches: a foot with the same count has not let go in between. */
  readonly latchSeq = new Uint32Array(LEGS)
  /** The source a foot holds, or is on its way to. */
  readonly source: (string | null)[] = new Array<string | null>(LEGS).fill(null)
  /** Where the tentacle leaves the body when nothing pulls it elsewhere (unit vector), and how long it likes to be. */
  readonly homeX = new Float64Array(LEGS)
  readonly homeY = new Float64Array(LEGS)
  readonly rest = new Float64Array(LEGS)
  /** How large the foot's ring is drawn (1 latched, small when free) and how much the tentacle curls. */
  readonly ring = new Float64Array(LEGS)
  readonly curl = new Float64Array(LEGS)
  /** Where on the rim the tentacle leaves the body: a unit vector from the middle (turnRoot). */
  readonly rootX = new Float64Array(LEGS)
  readonly rootY = new Float64Array(LEGS)
  private readonly hover = new Float64Array(LEGS)
  private readonly limit = new Float64Array(LEGS)
  private readonly curlK = new Float64Array(LEGS)
  private readonly wobA = new Float64Array(LEGS)
  private readonly wobB = new Float64Array(LEGS)
  private readonly wobS = new Float64Array(LEGS)
  private readonly scout = new Uint8Array(LEGS)
  private readonly age = new Float64Array(LEGS)
  private readonly tried = new Float64Array(LEGS)
  // A flight: from (a fixed spot, or the free foot's place if it was free) to a fixed spot.
  private readonly fromX = new Float64Array(LEGS)
  private readonly fromY = new Float64Array(LEGS)
  private readonly toX = new Float64Array(LEGS)
  private readonly toY = new Float64Array(LEGS)
  private readonly bowX = new Float64Array(LEGS)
  private readonly bowY = new Float64Array(LEGS)
  private readonly flown = new Float64Array(LEGS)
  private readonly flightS = new Float64Array(LEGS)
  private readonly fromFree = new Uint8Array(LEGS)
  private readonly landAs = new Uint8Array(LEGS)
  // The place of a free foot (a spring that follows the body).
  private readonly hx = new Float64Array(LEGS)
  private readonly hy = new Float64Array(LEGS)
  private readonly hvx = new Float64Array(LEGS)
  private readonly hvy = new Float64Array(LEGS)
  private readonly hRate = new Float64Array(LEGS).fill(RATE_HOVER)
  // How far a foot that is on nothing is held off its way, so it stays out of the body.
  private readonly ox = new Float64Array(LEGS)
  private readonly oy = new Float64Array(LEGS)
  /** The nearest the foot may be to the middle of the body: FOOT_MIN, or less for a moment after it let go of a bubble under the body (it comes out, it does not jump out). */
  private readonly floor = new Float64Array(LEGS).fill(FOOT_MIN)

  // ---- the body
  private readonly px: Damped = { x: 0, v: 0 }
  private readonly py: Damped = { x: 0, v: 0 }
  private goalX = 0
  private goalY = 0
  private mode = IDLE
  /** Speed of the body, world px per s of show time. */
  speed = 0
  /** The body's shape: a circle of BODY_R stretched by this symmetric matrix (a little along its way). */
  s11 = 1
  s12 = 0
  s22 = 1
  /** Its own show clock, s, and the real time of the last update. */
  clock = 0
  time = 0

  // ---- the move under way
  private readonly pathX = new Float64Array(MAX_POINTS)
  private readonly pathY = new Float64Array(MAX_POINTS)
  private readonly pathAt = new Float64Array(MAX_POINTS)
  private points = 0
  private total = 0
  private moveT = 0
  private moveS = 1
  private seg = -1
  private segT = 0
  /** Between two clusters (the tentacles stretch); a move inside one cluster is a drift. */
  private cross = false
  private dests: Cluster[] = []
  private dest: Cluster | null = null
  private dirX = 1
  private dirY = 0
  private tx = 0
  private ty = 0
  private letGoIn = 0
  private latchIn = 0
  private replantIn = 0

  // ---- the stay
  private cluster: Cluster | null = null
  /** What it reads: the bubble it touched last. */
  private focusX = 0
  private focusY = 0
  private focusOn = false

  // ---- what the painter shows besides the body and the tentacles
  /** The dragline back to where the body left (and the one before, fading), and the line ahead to where it goes. */
  tailX = 0
  tailY = 0
  tailA = 0
  oldX = 0
  oldY = 0
  oldA = 0
  aimX = 0
  aimY = 0
  aimA = 0
  private tailOn = 0
  private aimOn = 0
  /** The colour of the cluster it reads and how much of it is in the glow, 0 to 1. */
  hue: Rgb = TEAL
  tint = 0
  /** The core flares when items arrive, 1 to 0. */
  flash = 0
  /** Pulses running up a tentacle: which one and since when (clock, s). */
  readonly pulseLeg = new Int8Array(MAX_PULSES).fill(-1)
  readonly pulseBorn = new Float64Array(MAX_PULSES)

  private readonly ctx: SpiderContext
  private readonly rand: () => number
  private readonly painter = new Painter()
  private readonly hit: Foothold = { x: 0, y: 0, kind: 0, cluster: -1 }
  private idealX = 0
  private idealY = 0
  private readonly cv = new Float64Array(8)

  constructor(ctx: SpiderContext) {
    this.ctx = ctx
    this.rand = mulberry32((ctx.seed ^ 0x9e3779b9) >>> 0)
    const rand = this.rand
    for (let i = 0; i < LEGS; i++) {
      const a = ((i + 0.5 + (rand() - 0.5) * 0.8) / LEGS) * Math.PI * 2 - Math.PI / 2
      this.homeX[i] = Math.cos(a)
      this.homeY[i] = Math.sin(a)
      // Every third is long (114 to 184 px from the middle of the body), the others short (62 to 107).
      this.rest[i] = i % 3 === 0 ? BODY_R + 70 + 70 * rand() : BODY_R + 18 + 45 * rand()
      this.hover[i] = 16 + 30 * rand()
      this.curlK[i] = 0.75 + 0.5 * rand()
      this.wobA[i] = rand() * Math.PI * 2
      this.wobB[i] = rand() * Math.PI * 2
      this.wobS[i] = 0.7 + rand() * 0.9
    }
    this.place(ctx.start.x, ctx.start.y, null)
  }

  get x(): number {
    return this.px.x
  }

  get y(): number {
    return this.py.x
  }

  // ---------------------------------------------------------------- what the show asks for

  update(dt: number, show: ShowState): void {
    this.time = show.time
    for (const e of show.events) {
      switch (e.kind) {
        case 'place':
          this.place(e.x, e.y, e.cluster)
          break
        case 'depart':
          this.depart(e.move)
          break
        case 'arrive':
          this.cluster = e.cluster
          this.hue = e.cluster.family.hue
          this.mode = READ
          // Until the first source is touched it leans into the cluster it has come to.
          this.focusX = e.cluster.x
          this.focusY = e.cluster.y
          this.focusOn = true
          if (this.points > 0) {
            this.goalX = at(this.pathX, this.points - 1)
            this.goalY = at(this.pathY, this.points - 1)
          } else {
            this.goalX = this.px.x
            this.goalY = this.py.x
          }
          this.keepInside(e.cluster)
          this.aimOn = 0
          break
        case 'touch':
          this.touch(e.source, e.bubble, e.cluster, e.next)
          break
        case 'read':
          if (e.items > 0) this.pulse(e.source)
          break
        case 'release':
          for (let i = 0; i < LEGS; i++) {
            if (this.source[i] !== e.source) continue
            this.source[i] = null
            // The foot stays where it is, as on any dot, until its tentacle wants to be elsewhere.
            if (this.state[i] === HOLD) this.state[i] = LATCHED
            else this.landAs[i] = LATCHED
            this.age[i] = 0
          }
          break
        case 'rest':
          this.letGoOfBubbles()
          this.mode = IDLE
          this.goalX = this.px.x
          this.goalY = this.py.x
          this.aimOn = 0
          this.tailOn = 0
          break
      }
    }
    if (dt <= 0) return
    const steps = Math.min(24, Math.ceil(dt / STEP_MAX))
    const h = dt / steps
    for (let k = 0; k < steps; k++) this.step(h)
    this.shape()
  }

  /** Stand somewhere at once: every tentacle on the dot nearest to where it likes to be, nothing in motion. */
  private place(x: number, y: number, cluster: Cluster | null): void {
    this.px.x = this.goalX = x
    this.py.x = this.goalY = y
    this.px.v = this.py.v = 0
    this.speed = 0
    this.mode = IDLE
    this.cluster = cluster
    this.focusOn = false
    this.hue = cluster ? cluster.family.hue : TEAL
    this.tint = 0
    this.flash = 0
    this.points = 0
    this.seg = -1
    this.cross = false
    this.dest = null
    this.tailA = this.oldA = this.aimA = this.tailOn = this.aimOn = 0
    this.pulseLeg.fill(-1)
    this.letGoIn = this.latchIn = this.replantIn = 0
    this.state.fill(FREE)
    this.anchor.fill(-1)
    for (let i = 0; i < LEGS; i++) {
      this.source[i] = null
      this.scout[i] = 0
      this.age[i] = i * 0.31
      this.tried[i] = 0
      this.hvx[i] = this.hvy[i] = 0
      this.ox[i] = this.oy[i] = 0
      this.floor[i] = FOOT_MIN
      this.hRate[i] = RATE_HOVER
      this.hx[i] = this.footX[i] = x + at(this.homeX, i) * (BODY_R + at(this.hover, i))
      this.hy[i] = this.footY[i] = y + at(this.homeY, i) * (BODY_R + at(this.hover, i))
      this.ring[i] = 0.42
      this.curl[i] = 0.42 * at(this.curlK, i)
    }
    for (let i = 0; i < LEGS; i++) {
      const ix = x + at(this.homeX, i) * at(this.rest, i)
      const iy = y + at(this.homeY, i) * at(this.rest, i)
      if (!this.findDot(i, ix, iy, 0, READ_MAX - 15, -1)) continue
      this.state[i] = LATCHED
      this.footX[i] = this.hit.x
      this.footY[i] = this.hit.y
      this.anchor[i] = this.hit.cluster
      this.latchSeq[i] = at2(this.latchSeq, i) + 1
      this.ring[i] = 1
      this.curl[i] = 0.2 * at(this.curlK, i)
    }
    for (let i = 0; i < LEGS; i++) this.turnRoot(i, 0)
    this.shape()
  }

  /** A move begins: take its way-points; between two clusters the tentacles stretch (enterStretch). */
  private depart(move: Move): void {
    this.letGoOfBubbles()
    const n = Math.min(move.path.length, MAX_POINTS)
    let total = 0
    for (let i = 0; i < n; i++) {
      const p = move.path[i] as Point
      this.pathX[i] = p.x
      this.pathY[i] = p.y
      if (i > 0) total += Math.hypot(p.x - at(this.pathX, i - 1), p.y - at(this.pathY, i - 1))
      this.pathAt[i] = total
    }
    // (The last way-point always counts, however many there are.)
    const last = move.path[move.path.length - 1]
    if (last && n > 0 && move.path.length > n) {
      this.pathX[n - 1] = last.x
      this.pathY[n - 1] = last.y
    }
    this.points = n
    this.total = total
    this.moveT = 0
    this.moveS = Math.max(0.2, (move.ms / 1000) * GLIDE_SHARE)
    this.dests.length = 0
    for (let i = 0; i < n; i++) this.dests.push(move.clusters[Math.min(i, move.clusters.length - 1)] as Cluster)
    const first = move.clusters[0]
    const target = move.clusters[move.clusters.length - 1]
    this.cross = n >= 2 && first !== target && total > 60
    this.mode = TRAVEL
    this.seg = -1
    this.dest = null
    this.aimOn = 0
    if (this.cross) {
      // Every tentacle lets go at a length of its own: that is the ripple.
      for (let i = 0; i < LEGS; i++) this.limit[i] = STRETCH_FIRST + (STRETCH_LAST - STRETCH_FIRST) * this.rand()
      this.enterStretch(0)
    }
  }

  /** The body enters stretch `k` of the move's way (from way-point k to k + 1). */
  private enterStretch(k: number): void {
    const x0 = at(this.pathX, k)
    const y0 = at(this.pathY, k)
    const x1 = at(this.pathX, k + 1)
    const y1 = at(this.pathY, k + 1)
    const d = Math.hypot(x1 - x0, y1 - y0) || 1
    this.seg = k
    this.segT = 0
    this.dirX = (x1 - x0) / d
    this.dirY = (y1 - y0) / d
    this.dest = this.dests[k + 1] ?? null
    // The dragline runs back to where this stretch began, the line ahead to where it ends.
    this.oldX = this.tailX
    this.oldY = this.tailY
    this.oldA = this.tailA
    this.tailX = k === 0 ? this.px.x : x0
    this.tailY = k === 0 ? this.py.x : y0
    this.tailA = 0
    this.tailOn = 1
    this.aimX = x1
    this.aimY = y1
    this.aimOn = 1
    // The four tentacles that point most the way it goes are the scouts: they reach for the next cluster first.
    this.scout.fill(0)
    for (let s = 0; s < SCOUTS; s++) {
      let best = -1
      let most = -Infinity
      for (let i = 0; i < LEGS; i++) {
        if (this.scout[i]) continue
        const f = at(this.homeX, i) * this.dirX + at(this.homeY, i) * this.dirY
        if (f > most) {
          most = f
          best = i
        }
      }
      // (1 to 5: the first aims deepest into the cluster ahead, so they go out one after the other.)
      if (best >= 0) this.scout[best] = s + 1
    }
  }

  /** Reach for a source's bubble with the tentacle that points its way, and drift to where it is easy to hold. */
  private touch(source: string, bubble: Bubble, cluster: Cluster, next: Bubble | null): void {
    this.cluster = cluster
    this.hue = cluster.family.hue
    this.focusX = bubble.x
    this.focusY = bubble.y
    this.focusOn = true
    const bx = this.px.x
    const by = this.py.x
    const d = Math.hypot(bubble.x - bx, bubble.y - by)
    if (this.mode !== TRAVEL) {
      // Beside the bubble, on the side of the one that follows (or of the middle of the cluster).
      let ax = (next ? next.x : cluster.x) - bubble.x
      let ay = (next ? next.y : cluster.y) - bubble.y
      let al = Math.hypot(ax, ay)
      if (al < 1) {
        ax = bx - bubble.x
        ay = by - bubble.y
        al = Math.hypot(ax, ay)
      }
      if (al < 1) {
        ax = 1
        ay = 0
        al = 1
      }
      const sx = bubble.x + (ax / al) * STAND_OFF
      const sy = bubble.y + (ay / al) * STAND_OFF
      // Near enough already: only most of the way, so the body keeps drifting, never hurries.
      const share = d > BODY_R + 24 && d < 150 ? 0.7 : 1
      this.goalX = bx + (sx - bx) * share
      this.goalY = by + (sy - by) * share
      this.keepInside(cluster)
    }
    let best = -1
    let least = Infinity
    const ux = d > 1 ? (bubble.x - bx) / d : 1
    const uy = d > 1 ? (bubble.y - by) / d : 0
    for (let i = 0; i < LEGS; i++) {
      const st = this.state[i] as number
      // A foot on a bubble that is still being read stays there.
      if (this.source[i] !== null) continue
      const cost = Math.acos(clamp(at(this.homeX, i) * ux + at(this.homeY, i) * uy, -1, 1)) + (st === FLY ? 1.2 : st === FREE ? -0.3 : 0)
      if (cost < least) {
        least = cost
        best = i
      }
    }
    if (best < 0) return
    this.launch(best, bubble.x, bubble.y, HOLD, cluster.index)
    this.source[best] = source
  }

  /** Items arrived from a source: a pulse runs up the tentacle that holds it, and the core flares. */
  private pulse(source: string): void {
    const leg = this.source.indexOf(source)
    if (leg < 0) return
    this.flash = 1
    let slot = 0
    for (let k = 0; k < MAX_PULSES; k++) {
      if ((this.pulseLeg[k] as number) < 0) {
        slot = k
        break
      }
      if (at(this.pulseBorn, k) < at(this.pulseBorn, slot)) slot = k
    }
    this.pulseLeg[slot] = leg
    this.pulseBorn[slot] = this.clock
  }

  /** Feet on bubbles become feet on dots (they stay where they are); a tentacle on its way to a bubble lands as on a dot. */
  private letGoOfBubbles(): void {
    for (let i = 0; i < LEGS; i++) {
      if (this.state[i] === HOLD) this.state[i] = LATCHED
      if (this.state[i] === FLY) this.landAs[i] = LATCHED
      this.source[i] = null
    }
  }

  /** Keep the body's goal inside the part of the cluster it stands in while reading. */
  private keepInside(c: Cluster): void {
    const max = c.r * STAND_FIELD * 0.94
    const d = Math.hypot(this.goalX - c.x, this.goalY - c.y)
    if (d <= max) return
    this.goalX = c.x + ((this.goalX - c.x) / d) * max
    this.goalY = c.y + ((this.goalY - c.y) / d) * max
  }

  /** Before a move: end beside the bubble that is read first, on the side it comes from, so a tentacle only has to reach. */
  planMove(move: Move): void {
    const last = move.path.length - 1
    const target = move.clusters[move.clusters.length - 1]
    const from = move.path[last - 1]
    const first = move.first
    if (!target || !from || !first || last < 1) return
    let dx = from.x - first.x
    let dy = from.y - first.y
    let d = Math.hypot(dx, dy)
    if (d < 1) {
      dx = target.x - first.x
      dy = target.y - first.y
      d = Math.hypot(dx, dy)
    }
    if (d < 1) return
    let x = first.x + (dx / d) * STAND_OFF
    let y = first.y + (dy / d) * STAND_OFF
    const max = target.r * STAND_FIELD * 0.94
    const off = Math.hypot(x - target.x, y - target.y)
    if (off > max) {
      x = target.x + ((x - target.x) / off) * max
      y = target.y + ((y - target.y) / off) * max
    }
    move.path[last] = { x, y }
  }

  // ---------------------------------------------------------------- one step

  private step(h: number): void {
    this.clock += h
    // ---- the body
    if (this.mode === TRAVEL && this.points >= 2) {
      this.moveT += h
      const u = clamp(this.moveT / this.moveS, 0, 1)
      // A slow start (the tentacles hold it back), then the glide, then a soft stop.
      const k = this.along(this.total * smoother(u ** 1.15))
      if (this.cross && k !== this.seg) this.enterStretch(k)
      damp(this.px, this.tx, RATE_TRAVEL, h)
      damp(this.py, this.ty, RATE_TRAVEL, h)
    } else if (this.mode === READ) {
      // Never quite still while it reads: a slow wander of a few px round where it wants to be.
      const t = this.clock
      damp(this.px, this.goalX + 12 * Math.sin(t * 0.83 + 1.1) + 5 * Math.sin(t * 1.9), RATE_READ, h)
      damp(this.py, this.goalY + 10 * Math.cos(t * 0.71) + 5 * Math.sin(t * 1.6 + 2), RATE_READ, h)
    } else {
      damp(this.px, this.goalX, RATE_READ, h)
      damp(this.py, this.goalY, RATE_READ, h)
    }
    const bx = this.px.x
    const by = this.py.x
    this.speed = Math.hypot(this.px.v, this.py.v)
    const stretching = this.mode === TRAVEL && this.cross
    const lean = stretching ? 0.7 * clamp(this.speed / 200, 0, 1) : 0

    // ---- the feet
    const ease = 1 - Math.exp(-9 * h)
    const slide = Math.exp(-7 * h)
    const out = 1 - Math.exp(-7 * h)
    for (let i = 0; i < LEGS; i++) {
      const st = this.state[i] as number
      if (st === FREE || (st === FLY && this.fromFree[i])) {
        // Its place beside the body: out along its home direction, swept forward on a move.
        let dx = at(this.homeX, i) + this.dirX * lean
        let dy = at(this.homeY, i) + this.dirY * lean
        const dl = Math.hypot(dx, dy)
        if (dl < 0.2) {
          dx = at(this.homeX, i)
          dy = at(this.homeY, i)
        } else {
          dx /= dl
          dy /= dl
        }
        const out = BODY_R + at(this.hover, i)
        const rate = at(this.hRate, i)
        springAt(this.hx, this.hvx, i, bx + dx * out, rate, h)
        springAt(this.hy, this.hvy, i, by + dy * out, rate, h)
        this.hRate[i] = rate + (RATE_HOVER - rate) * (1 - Math.exp(-2.2 * h))
      }
      if (st === FREE) {
        this.footX[i] = at(this.hx, i)
        this.footY[i] = at(this.hy, i)
        this.tried[i] = at(this.tried, i) + h
      } else if (st === FLY) {
        const u = at(this.flown, i) + h / at(this.flightS, i)
        if (u >= 1) {
          // There. (If it had to go round the body, it first comes all the way in: no step at the end.)
          this.flown[i] = 1
          this.footX[i] = at(this.toX, i)
          this.footY[i] = at(this.toY, i)
          const off = Math.hypot(at(this.ox, i), at(this.oy, i))
          const under = this.landAs[i] !== HOLD && Math.hypot(at(this.toX, i) - bx, at(this.toY, i) - by) < FOOT_MIN
          if (under) this.free(i, at(this.toX, i) + at(this.ox, i), at(this.toY, i) + at(this.oy, i))
          else if (off < 0.5) this.land(i)
        } else {
          this.flown[i] = u
          const e = flight(u)
          const sx = this.fromFree[i] ? at(this.hx, i) : at(this.fromX, i)
          const sy = this.fromFree[i] ? at(this.hy, i) : at(this.fromY, i)
          const bow = Math.sin(Math.PI * u)
          this.footX[i] = sx + (at(this.toX, i) - sx) * e + at(this.bowX, i) * bow
          this.footY[i] = sy + (at(this.toY, i) - sy) * e + at(this.bowY, i) * bow
        }
      } else {
        this.age[i] = at(this.age, i) + h
      }
      const now = this.state[i] as number
      if (now < LATCHED) {
        // Not on anything: never inside the body, never further than a tentacle can stretch. Where
        // its way leads through the body the foot is held off by (ox, oy), which fades once the way is
        // clear again: it slides round the rim and no foot ever jumps from one side to the other.
        const rawX = at(this.footX, i)
        const rawY = at(this.footY, i)
        let fx = rawX + at(this.ox, i) * slide - bx
        let fy = rawY + at(this.oy, i) * slide - by
        let d = Math.hypot(fx, fy)
        if (now === FLY && this.landAs[i] === HOLD) {
          // (A reach for a bubble goes straight there, wherever the bubble is.)
          fx = rawX - bx
          fy = rawY - by
        } else {
          const least = at(this.floor, i)
          if (least < FOOT_MIN) this.floor[i] = least > FOOT_MIN - 0.05 ? FOOT_MIN : least + (FOOT_MIN - least) * out
          if (d < least) {
            const ux = d > 1e-6 ? fx / d : at(this.homeX, i)
            const uy = d > 1e-6 ? fy / d : at(this.homeY, i)
            fx = ux * least
            fy = uy * least
          }
        }
        this.ox[i] = bx + fx - rawX
        this.oy[i] = by + fy - rawY
        d = Math.hypot(fx, fy)
        if (d > FOOT_CAP) {
          fx *= FOOT_CAP / d
          fy *= FOOT_CAP / d
        }
        this.footX[i] = bx + fx
        this.footY[i] = by + fy
      }
      this.turnRoot(i, h)
      // How it is drawn follows what it does, softly.
      const ringTo = now >= LATCHED ? 1 : now === FLY ? 0.62 : 0.42
      const curlTo = (now >= LATCHED ? 0.2 : now === FLY ? 0.28 : 0.42) * at(this.curlK, i)
      this.ring[i] = at(this.ring, i) + (ringTo - at(this.ring, i)) * ease
      this.curl[i] = at(this.curl, i) + (curlTo - at(this.curl, i)) * ease
    }

    if (stretching) this.stretchRules(h)
    else this.crawlRules(h)

    // ---- lines, glow, pulses
    const fade = 1 - Math.exp(-4 * h)
    this.tailA += (this.tailOn - this.tailA) * fade
    this.aimA += (this.aimOn - this.aimA) * fade
    this.oldA -= this.oldA * (1 - Math.exp(-2.5 * h))
    this.tint += ((this.mode === READ ? 1 : 0) - this.tint) * (1 - Math.exp(-2 * h))
    this.flash -= this.flash * (1 - Math.exp(-3.5 * h))
    for (let k = 0; k < MAX_PULSES; k++) if ((this.pulseLeg[k] as number) >= 0 && this.clock - at(this.pulseBorn, k) > PULSE_LIFE) this.pulseLeg[k] = -1
  }

  /** The point `s` px along the way-points, into (tx, ty); returns the stretch it is on. */
  private along(s: number): number {
    const n = this.points
    let k = 0
    while (k < n - 2 && s > at(this.pathAt, k + 1)) k++
    const a = at(this.pathAt, k)
    const b = at(this.pathAt, k + 1)
    const u = b > a ? clamp((s - a) / (b - a), 0, 1) : 1
    this.tx = at(this.pathX, k) + (at(this.pathX, k + 1) - at(this.pathX, k)) * u
    this.ty = at(this.pathY, k) + (at(this.pathY, k + 1) - at(this.pathY, k)) * u
    return k
  }

  // ---------------------------------------------------------------- which tentacle moves next

  /**
   * On a cluster (reading, resting, a move inside it): one tentacle at a time. A free one latches if
   * there is a dot where it likes to be; else the most strained one moves to a nearer dot. A
   * tentacle that is too long, or whose foot the body is about to cover, moves at once.
   */
  private crawlRules(h: number): void {
    const bx = this.px.x
    const by = this.py.x
    const reading = this.mode !== IDLE
    const here = this.mode === READ && this.cluster ? this.cluster.index : -2
    // A foot the body is about to cover lets go before it gets there.
    const near = FOOT_MIN + 3 + this.speed * 0.06
    this.replantIn -= h
    let best = -1
    let most = 1
    let away = false
    for (let i = 0; i < LEGS; i++) {
      const st = this.state[i] as number
      let score: number
      if (st === FREE) {
        score = 1.15 + at(this.tried, i)
      } else if (st === LATCHED) {
        const len = Math.hypot(at(this.footX, i) - bx, at(this.footY, i) - by)
        if (len > READ_MAX || len < near) {
          this.reseat(i, true)
          continue
        }
        this.ideal(i)
        score = Math.hypot(at(this.footX, i) - this.idealX, at(this.footY, i) - this.idealY) / STRAIN
        // Still on the cluster it came from: it is next. While it reads, no tentacle stays on one dot for ever.
        if (here >= 0 && this.anchor[i] !== here) score += 2
        if (reading) score += at(this.age, i) * RESTLESS
      } else {
        continue
      }
      if (score > most) {
        most = score
        best = i
        away = st === LATCHED && here >= 0 && this.anchor[i] !== here
      }
    }
    if (best < 0 || this.replantIn > 0) return
    // Many strained at once (just arrived): catch up faster, still one at a time.
    this.replantIn = most > 2.2 ? REPLANT / 3 : this.mode === TRAVEL ? REPLANT / 2 : REPLANT
    // (A foot still on another cluster comes over even if there is no dot for it here.)
    this.reseat(best, away)
  }

  /**
   * Where tentacle `i` likes its foot while on a cluster, into (idealX, idealY): out along its home
   * direction, a little ahead of a drifting body, and leaning toward what it reads (the bubble it
   * touched last): the tentacles on that side reach further, those behind stay short. So the legs
   * are never an even star, and they shift when the next source is read.
   */
  private ideal(i: number): void {
    const bx = this.px.x + this.px.v * 0.3
    const by = this.py.x + this.py.v * 0.3
    let dx = at(this.homeX, i)
    let dy = at(this.homeY, i)
    let len = at(this.rest, i)
    if (this.focusOn) {
      const fx = this.focusX - bx
      const fy = this.focusY - by
      const fl = Math.hypot(fx, fy)
      if (fl > 24) {
        const hx = dx + (fx / fl) * LEAN
        const hy = dy + (fy / fl) * LEAN
        const hl = Math.hypot(hx, hy)
        if (hl > 0.2) {
          dx = hx / hl
          dy = hy / hl
        }
        len = Math.min(len * (0.78 + 0.5 * Math.max(0, (dx * fx + dy * fy) / fl)), READ_MAX - 24)
      }
    }
    this.idealX = bx + dx * len
    this.idealY = by + dy * len
  }

  /** Move tentacle `i` to a dot near where it likes to be. `must`: it cannot stay where it is (it goes free if there is none). */
  private reseat(i: number, must: boolean): void {
    this.ideal(i)
    this.tried[i] = 0
    const latched = this.state[i] === LATCHED
    // (While it reads, only dots of the cluster it reads: a neighbour's loose strands may be in reach too.)
    const on = this.mode === READ && this.cluster ? this.cluster.index : -1
    if (this.findDot(i, this.idealX, this.idealY, this.mode === IDLE ? 0 : 30, READ_MAX - 15, on, latched)) {
      this.launch(i, this.hit.x, this.hit.y, LATCHED, this.hit.cluster)
    } else if (must) {
      this.free(i)
    } else if (latched) {
      this.age[i] = at(this.age, i) * 0.5
    }
  }

  /**
   * Between two clusters. A latched tentacle lets go when its foot is in the body's way (those first,
   * the furthest ahead first), when it is as long as its own limit, or at the latest at STRETCH_MAX;
   * one every LET_GO s. A tentacle that let go latches onto a dot of the cluster ahead as soon as one
   * is in reach (the scouts reach furthest); one every LATCH s.
   */
  private stretchRules(h: number): void {
    const bx = this.px.x
    const by = this.py.x
    const dest = this.dest ? this.dest.index : -2
    const near = FOOT_MIN + 3 + this.speed * 0.06
    this.segT += h
    this.letGoIn -= h
    this.latchIn -= h
    let go = -1
    let most = 0
    let seek = -1
    let longest = 0.1
    for (let i = 0; i < LEGS; i++) {
      const st = this.state[i] as number
      if (st === FREE) {
        if (at(this.tried, i) > longest) {
          longest = at(this.tried, i)
          seek = i
        }
        continue
      }
      if (st !== LATCHED) continue
      const dx = at(this.footX, i) - bx
      const dy = at(this.footY, i) - by
      const len = Math.hypot(dx, dy)
      if (len > STRETCH_MAX || len < near) {
        this.letGo(i)
        continue
      }
      let score: number
      const along = dx * this.dirX + dy * this.dirY
      if (this.anchor[i] === dest) {
        // On the cluster ahead already: it holds on while the body is pulled in toward the foot and
        // past it, and moves on (hand over hand) once it is well behind.
        score = (-along - PASSED) / 40
      } else {
        const ahead = along / len
        score = ahead > 0.15 ? (this.segT > 0.05 ? 1 + ahead : 0) : (len - at(this.limit, i)) / 40
      }
      if (score > most) {
        most = score
        go = i
      }
    }
    if (go >= 0 && this.letGoIn <= 0) {
      this.letGoIn = LET_GO
      this.letGo(go)
    }
    if (seek >= 0 && this.latchIn <= 0) {
      this.tried[seek] = 0
      if (this.reachAhead(seek)) this.latchIn = LATCH
    }
  }

  /** On a move: let go of a dot, and reach for one ahead if there is one (else the foot comes back to the body). */
  private letGo(i: number): void {
    if (!this.reachAhead(i)) this.free(i)
  }

  /**
   * On a move: send tentacle `i` to a dot of the cluster ahead, if one is in reach. A scout aims into
   * that cluster; the others first try where they like to be (their home direction swept forward)
   * and, with no dot there, reach into the cluster ahead like a scout: so more and more strands run
   * forward while the last ones still hold on behind.
   */
  private reachAhead(i: number): boolean {
    const dest = this.dest
    if (!dest) return false
    const other = this.state[i] === LATCHED
    const scout = this.scout[i] as number
    if (scout > 0) {
      if (this.aimInto(i, dest, 0.42 + 0.1 * scout) && this.findDot(i, this.idealX, this.idealY, 26, SCOUT_MAX, dest.index, other)) return this.sendTo(i)
    }
    this.idealAhead(i)
    if (this.findDot(i, this.idealX, this.idealY, 26, FORWARD_MAX, dest.index, other)) return this.sendTo(i)
    if (scout === 0 && this.aimInto(i, dest, 0.38 + 0.58 * (((i * 7) % LEGS) / LEGS)) && this.findDot(i, this.idealX, this.idealY, 26, FORWARD_MAX, dest.index, other)) return this.sendTo(i)
    return false
  }

  private sendTo(i: number): boolean {
    this.launch(i, this.hit.x, this.hit.y, LATCHED, this.hit.cluster)
    return true
  }

  /**
   * Aim tentacle `i` into the cluster ahead, into (idealX, idealY): `deep` radii from its middle on
   * the side the body comes from, a little to the tentacle's own side of the thread. False when
   * that is out of reach, or when the body is that far in already.
   */
  private aimInto(i: number, dest: Cluster, deep: number): boolean {
    const bx = this.px.x
    const by = this.py.x
    const ux = bx - dest.x
    const uy = by - dest.y
    const ul = Math.hypot(ux, uy) || 1
    const side = clamp((this.dirX * at(this.homeY, i) - this.dirY * at(this.homeX, i)) * 1.6, -0.7, 0.7)
    const c = Math.cos(side)
    const s = Math.sin(side)
    // As deep as it likes, or as deep as it can reach from here, if that is on the cloud at all.
    const out = Math.min(ul, Math.max(dest.r * deep, Math.min(ul - SCOUT_MAX + 14, dest.r * 1.05)))
    this.idealX = dest.x + ((ux * c - uy * s) / ul) * out
    this.idealY = dest.y + ((ux * s + uy * c) / ul) * out
    const d = Math.hypot(this.idealX - bx, this.idealY - by)
    return d <= SCOUT_MAX && d > BODY_R + 40
  }

  /** Where tentacle `i` likes its foot on a move, into (idealX, idealY). */
  private idealAhead(i: number): void {
    const bx = this.px.x
    const by = this.py.x
    // The others: their home direction swept forward, and further out the more they point ahead.
    const sweep = 0.9 * clamp(this.speed / 200, 0.25, 1)
    let dx = at(this.homeX, i) + this.dirX * sweep
    let dy = at(this.homeY, i) + this.dirY * sweep
    const dl = Math.hypot(dx, dy)
    if (dl < 0.2) {
      dx = at(this.homeX, i)
      dy = at(this.homeY, i)
    } else {
      dx /= dl
      dy /= dl
    }
    const fwd = Math.max(0, dx * this.dirX + dy * this.dirY)
    const rest = at(this.rest, i)
    const len = rest + Math.max(0, FORWARD_MAX - 12 - rest) * fwd ** 1.5
    this.idealX = bx + dx * len
    this.idealY = by + dy * len
  }

  /**
   * A dot near (x, y) for tentacle `i`, into `hit`: on a cluster (on `cluster`, if given), no other
   * foot on it, not under the body and no further than `far` from it. Tries (x, y), then twice a
   * spot up to `jitter` px beside it. `other`: not the dot it is on now.
   */
  private findDot(i: number, x: number, y: number, jitter: number, far: number, cluster: number, other = false): boolean {
    const bx = this.px.x
    const by = this.py.x
    const hit = this.hit
    const tries = jitter > 0 ? 3 : 1
    for (let t = 0; t < tries; t++) {
      const qx = t === 0 ? x : x + (this.rand() - 0.5) * 2 * jitter
      const qy = t === 0 ? y : y + (this.rand() - 0.5) * 2 * jitter
      this.ctx.ground(qx, qy, hit)
      if (hit.kind !== 1 || (cluster >= 0 && hit.cluster !== cluster)) continue
      const d = Math.hypot(hit.x - bx, hit.y - by)
      if (d < BODY_R + 30 || d > far) continue
      if (other && Math.hypot(hit.x - at(this.footX, i), hit.y - at(this.footY, i)) < 10) continue
      let taken = false
      for (let j = 0; j < LEGS && !taken; j++) {
        if (j === i) continue
        const st = this.state[j] as number
        if (st === FREE) continue
        const ox = st === FLY ? at(this.toX, j) : at(this.footX, j)
        const oy = st === FLY ? at(this.toY, j) : at(this.footY, j)
        taken = (ox - hit.x) ** 2 + (oy - hit.y) ** 2 < 49
      }
      if (!taken) return true
    }
    return false
  }

  // ---------------------------------------------------------------- a foot lets go, flies, lands

  /** Send the foot of tentacle `i` to (x, y): from where it is, round the body if that is in the way. */
  private launch(i: number, x: number, y: number, landAs: number, cluster: number): void {
    const fx = at(this.footX, i)
    const fy = at(this.footY, i)
    const wasFree = this.state[i] === FREE
    if (!wasFree) {
      // From a fixed spot (a dot it was on). A foot already in flight starts again from where it is.
      this.fromX[i] = fx
      this.fromY[i] = fy
      this.ox[i] = this.oy[i] = 0
    } else {
      // From its place beside the body, which goes on following the body while the foot leaves it.
      this.hx[i] = fx
      this.hy[i] = fy
      this.ox[i] = this.oy[i] = 0
    }
    this.floor[i] = Math.min(FOOT_MIN, Math.hypot(fx - this.px.x, fy - this.py.x))
    this.fromFree[i] = wasFree ? 1 : 0
    this.toX[i] = x
    this.toY[i] = y
    this.flown[i] = 0
    const sx = x - fx
    const sy = y - fy
    const dist = Math.hypot(sx, sy)
    // A reach for a bubble is in time for the show (the bubble lights 0.9 s after it was asked for at the latest).
    this.flightS[i] = landAs === HOLD ? clamp(0.2 + dist * 0.0018, 0.28, 0.66) : clamp(0.24 + dist * 0.0018, 0.32, 1.05)
    this.landAs[i] = landAs
    this.anchor[i] = cluster
    this.state[i] = FLY
    // The straight way would pass through (or close by) the body: bow out, away from it.
    let bowX = 0
    let bowY = 0
    if (dist > 1) {
      const bx = this.px.x - fx
      const by = this.py.x - fy
      const p = (bx * sx + by * sy) / (dist * dist)
      if (p > 0.05 && p < 0.95) {
        // (nx, ny): to the left of the way; `off`: how far the body is to that side.
        const nx = -sy / dist
        const ny = sx / dist
        const off = bx * nx + by * ny
        const clear = BODY_R + 34
        if (Math.abs(off) < clear) {
          const home = at(this.homeX, i) * nx + at(this.homeY, i) * ny
          const side = Math.abs(off) > 2 ? (off > 0 ? -1 : 1) : home >= 0 ? 1 : -1
          const by2 = (clear - Math.abs(off)) * 1.1 * side
          bowX = nx * by2
          bowY = ny * by2
        }
      }
    }
    this.bowX[i] = bowX
    this.bowY[i] = bowY
  }

  private land(i: number): void {
    const x = at(this.toX, i)
    const y = at(this.toY, i)
    const as = this.landAs[i] as number
    // The body moved on meanwhile and the dot is out of reach: do not latch.
    if (as === LATCHED && Math.hypot(x - this.px.x, y - this.py.x) > STRETCH_MAX) {
      this.free(i)
      return
    }
    this.state[i] = as
    this.footX[i] = x
    this.footY[i] = y
    this.ox[i] = this.oy[i] = 0
    this.age[i] = 0
    this.latchSeq[i] = at2(this.latchSeq, i) + 1
    const source = this.source[i]
    if (as === HOLD && source) this.ctx.touched(source)
  }

  /** The foot of tentacle `i` is on nothing from now on: it comes back to its place beside the body. */
  private free(i: number, x = at(this.footX, i), y = at(this.footY, i)): void {
    this.state[i] = FREE
    this.anchor[i] = -1
    this.source[i] = null
    this.tried[i] = 0
    this.hx[i] = this.footX[i] = x
    this.hy[i] = this.footY[i] = y
    this.ox[i] = this.oy[i] = 0
    this.floor[i] = Math.min(FOOT_MIN, Math.hypot(x - this.px.x, y - this.py.x))
    this.hvx[i] = this.hvy[i] = 0
    this.hRate[i] = RATE_RECOIL
  }

  // ---------------------------------------------------------------- shape

  /** The body's outline: nearly a circle, a little longer one way (that way turns slowly), and longer along its way on a move. */
  private shape(): void {
    const turn = -0.7 + 0.6 * Math.sin(this.time * 0.21)
    let c = 0.06 * Math.cos(turn)
    let s = 0.06 * Math.sin(turn)
    if (this.speed > 1) {
      const k = (0.11 * clamp(this.speed / 260, 0, 1)) / (this.speed * this.speed)
      c += k * (this.px.v * this.px.v - this.py.v * this.py.v)
      s += k * 2 * this.px.v * this.py.v
    }
    this.s11 = 1 + c
    this.s12 = s
    this.s22 = 1 - c
  }

  /**
   * Turn the root of tentacle `i` toward where it belongs: on the side of its foot, pulled a little
   * toward its home direction (so the roots of a bundle fan out along the rim and no tentacle runs
   * through the body); for a foot under the body, its home direction. It turns at a limited rate
   * (`h` s; 0: at once), so a root never flips from one side of the body to the other.
   */
  private turnRoot(i: number, h: number): void {
    const hx = at(this.homeX, i)
    const hy = at(this.homeY, i)
    const dx = at(this.footX, i) - this.px.x
    const dy = at(this.footY, i) - this.py.x
    const len = Math.hypot(dx, dy)
    const near = clamp((len - BODY_R * 0.4) / (BODY_R * 0.9), 0, 1)
    // (A foot close to the rim pulls its root straight to it.)
    const pull = ROOT_HOME * clamp((len - FOOT_MIN) / 60, 0.15, 1) + 1 - near
    let tx = (len > 1e-6 ? dx / len : hx) * near + hx * pull
    let ty = (len > 1e-6 ? dy / len : hy) * near + hy * pull
    const tl = Math.hypot(tx, ty)
    if (tl < 1e-6) return
    tx /= tl
    ty /= tl
    if (h <= 0) {
      this.rootX[i] = tx
      this.rootY[i] = ty
      return
    }
    const ex = at(this.rootX, i)
    const ey = at(this.rootY, i)
    const turn = Math.atan2(ex * ty - ey * tx, ex * tx + ey * ty)
    const a = clamp(turn * (1 - Math.exp(-ROOT_RATE * h)), -ROOT_TURN * h, ROOT_TURN * h)
    const c = Math.cos(a)
    const sn = Math.sin(a)
    this.rootX[i] = ex * c - ey * sn
    this.rootY[i] = ex * sn + ey * c
  }

  /**
   * Tentacle `i` as a cubic Bezier, 8 numbers into `out` at `o`: from the rim of the body (where
   * its root is: `turnRoot`) to the foot. `time` moves the two inner points a little (the
   * organic wobble); a long tentacle is taut: straighter and calmer.
   */
  legCurve(i: number, time: number, out: Float64Array, o: number): void {
    const bx = this.px.x
    const by = this.py.x
    const fx = at(this.footX, i)
    const fy = at(this.footY, i)
    const ex = at(this.rootX, i)
    const ey = at(this.rootY, i)
    // Where the ray along e leaves the body's outline (the circle stretched by s).
    const det = this.s11 * this.s22 - this.s12 * this.s12
    const wx = (this.s22 * ex - this.s12 * ey) / det
    const wy = (this.s11 * ey - this.s12 * ex) / det
    const rim = BODY_R / Math.hypot(wx, wy)
    const rx = bx + ex * rim
    const ry = by + ey * rim
    let cx = fx - rx
    let cy = fy - ry
    const span = Math.hypot(cx, cy)
    if (span < 1e-6) {
      cx = ex
      cy = ey
    } else {
      cx /= span
      cy /= span
    }
    const taut = clamp((span - 110) / 130, 0, 1)
    const k = at(this.curl, i) * (1 - 0.6 * taut)
    const loose = 1 - 0.65 * taut
    const a = at(this.wobA, i)
    const b = at(this.wobB, i)
    const w = at(this.wobS, i)
    const w1 = loose * (0.05 * Math.sin(time * w + a) + 0.03 * Math.sin(time * w * 1.7 + b))
    const w2 = loose * 0.045 * Math.sin(time * w * 0.8 + b + 1.3)
    out[o] = rx
    out[o + 1] = ry
    out[o + 2] = rx + ex * span * 0.42 - cy * (k + w1) * span
    out[o + 3] = ry + ey * span * 0.42 + cx * (k + w1) * span
    out[o + 4] = fx - cx * span * 0.34 - cy * (w2 - 0.4 * k) * span
    out[o + 5] = fy - cy * span * 0.34 + cx * (w2 - 0.4 * k) * span
    out[o + 6] = fx
    out[o + 7] = fy
  }

  // ---------------------------------------------------------------- drawing

  draw(g: CanvasRenderingContext2D, camera: DrawContext): void {
    this.painter.paint(g, this, camera)
  }

  /** The box round the body, every foot with its ring, and every tentacle (its curve lies between its four points; room for the wobble is added). */
  bounds(out: Box): Box {
    const bx = this.px.x
    const by = this.py.x
    const body = BODY_R * 1.2
    let minX = bx - body
    let maxX = bx + body
    let minY = by - body
    let maxY = by + body
    const cv = this.cv
    for (let i = 0; i < LEGS; i++) {
      this.legCurve(i, 0, cv, 0)
      const span = Math.hypot(at(cv, 6) - at(cv, 0), at(cv, 7) - at(cv, 1))
      const room = 8 + 0.085 * span * (1 - 0.65 * clamp((span - 110) / 130, 0, 1))
      for (let j = 2; j < 8; j += 2) {
        const x = at(cv, j)
        const y = at(cv, j + 1)
        if (x - room < minX) minX = x - room
        if (x + room > maxX) maxX = x + room
        if (y - room < minY) minY = y - room
        if (y + room > maxY) maxY = y + room
      }
    }
    out.minX = minX
    out.maxX = maxX
    out.minY = minY
    out.maxY = maxY
    return out
  }

  /** Nothing moves any more but the slow turning of the globe and the wobble of the tentacles. */
  still(): boolean {
    if (this.mode !== IDLE || this.speed > 0.5 || this.flash > 0.02) return false
    for (let i = 0; i < LEGS; i++) {
      const st = this.state[i] as number
      if (st === FLY) return false
      if (st === FREE && Math.hypot(at(this.hvx, i), at(this.hvy, i)) > 1) return false
    }
    for (let k = 0; k < MAX_PULSES; k++) if ((this.pulseLeg[k] as number) >= 0) return false
    return true
  }
}

const at2 = (a: Uint32Array, i: number) => a[i] as number

/** `xs[i]` toward `goal` on a critically damped spring (the closed form of engine/camera.ts `damp`, on arrays). */
function springAt(xs: Float64Array, vs: Float64Array, i: number, goal: number, rate: number, dt: number): void {
  const e = Math.exp(-rate * dt)
  const c1 = (xs[i] as number) - goal
  const c2 = (vs[i] as number) + rate * c1
  xs[i] = goal + (c1 + c2 * dt) * e
  vs[i] = (c2 - rate * (c1 + c2 * dt)) * e
}
