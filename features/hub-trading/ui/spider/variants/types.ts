// The contract between the Spider page and a spider style ("variant"). A variant draws and animates
// the creature and nothing else: the galaxy, the bubbles, the tags, the camera, the data, the panels,
// the live / replay queue and the pace are shared, and reach the creature through `SpiderContext`
// (once, when it is made) and `ShowState` (every frame). README.md in this folder is the guide.

import type { Box } from '../engine/camera'
import type { Bubble, Cluster, Point, View, Viewport, World } from '../engine/layout'
import type { ShowPhase } from '../engine/show'

export type { Box } from '../engine/camera'
export type { Bubble, Cluster, Point, View, Viewport, World } from '../engine/layout'
export type { ShowPhase } from '../engine/show'

/** A place to put a foot: a dot of a cluster's cloud (`kind` 1, `cluster` its index), or open space (`kind` 0, `cluster` -1). */
export type Foothold = { x: number; y: number; kind: number; cluster: number }

/** One move between two clusters, along the threads of the neighbour graph. */
export type Move = {
  /**
   * Way-points, world px: where the creature is when the move begins, the middle of every cluster
   * it passes on the way, and where it must be when the move ends (the middle of the cluster it
   * goes to, unless `planMove` chose a better spot there).
   */
  path: Point[]
  /** The cluster of each way-point: `clusters[0]` is the one it leaves, the last the one it goes to. */
  clusters: Cluster[]
  /** The bubble of the first source it reads on arrival (null: nothing is known yet). */
  first: Bubble | null
  /** The time the move has, ms of show time. The stay begins when it is up, wherever the creature is. */
  ms: number
}

/** What happened in the show since the creature's last update, in order. */
export type ShowEvent =
  /** Be here at once, standing still (the start, a reset, a new layout). No animation. */
  | { kind: 'place'; x: number; y: number; cluster: Cluster | null }
  /** A move begins. */
  | { kind: 'depart'; move: Move }
  /** The move's time is up: the stay on `cluster` begins. */
  | { kind: 'arrive'; cluster: Cluster }
  /** Reach for this source's bubble now. `next`: the bubble that follows in this stay, if any. */
  | { kind: 'touch'; source: string; bubble: Bubble; cluster: Cluster; next: Bubble | null }
  /** The source's result is in: `items` items arrived (0 for a failure or "unchanged"). */
  | { kind: 'read'; source: string; items: number; ok: boolean }
  /** Let go of this source's bubble. */
  | { kind: 'release'; source: string }
  /** The show is over (or was skipped): rest where you are. */
  | { kind: 'rest' }

/** The show as the creature sees it in one frame. Read it, do not keep or change it. */
export type ShowState = {
  /**
   * rest: nothing to do. travel: on a move to a cluster. read: on a cluster, reading its sources one
   * after the other. linger: a last look at the cluster after the last source. home: the show is
   * ending (the camera pulls back; the creature stays where it is).
   */
  phase: ShowPhase
  /** Ms into the phase, and its length (show time). */
  t: number
  dur: number
  /** The show clock, ms: it runs with the speed control and stops when paused. */
  clock: number
  /** Real seconds of animation (for breathing and other idle motion that should not follow the speed control). */
  time: number
  /** The move under way (phase travel), else null. */
  move: Move | null
  /** The cluster the creature is on, or was on last (never null once there is a cluster). */
  cluster: Cluster | null
  /** The source being read right now and its bubble (null between two sources). */
  reading: { source: string; bubble: Bubble } | null
  /** The bubbles this stay reads, in order (empty outside a stay). */
  stay: Bubble[]
  /** What happened since the last update, oldest first. */
  events: ShowEvent[]
  world: World
}

/** What a creature gets once, when it is made. Everything here stays valid for its whole life. */
export type SpiderContext = {
  /** The galaxy as it is now (a new object after a new layout; a `place` event follows). */
  world(): World
  viewport(): Viewport
  /** The nearest place to put a foot near (x, y): fills and returns `out`. */
  ground(x: number, y: number, out: Foothold): Foothold
  /**
   * Tell the page that the creature has reached a source's bubble (a foot, a beam, whatever it reads
   * with): the bubble lights up at that moment. If the creature never says so, it lights 0.9 s after
   * the `touch` event anyway.
   */
  touched(source: string): void
  /** A seed for anything random, so the same show gives the same motion. */
  seed: number
  /** Where the creature should stand at the start: the middle of the first cluster of the sweep (a `place` event with the same spot follows). */
  start: Point
}

/** What a creature gets when it draws. */
export type DrawContext = {
  /** What the camera shows; `g` is already in world space (1 unit = 1 world px = `view.zoom` screen px). */
  view: View
  viewport: Viewport
  /** One screen px in world units (1 / zoom): for hairlines that should not get thinner than a pixel. */
  px: number
  /** Real seconds of animation, the same clock as `ShowState.time`. */
  time: number
  /** Reduced motion or a still frame: draw the creature at rest, nothing that pulses or breathes. */
  still: boolean
  /** An offscreen canvas for a sprite (cache it; never make one per frame). */
  makeCanvas(width: number, height: number): HTMLCanvasElement
}

/** The creature of one style. */
export interface Creature {
  /**
   * Advance by `dt` seconds of show time (already scaled by the speed control; 0 is possible).
   * Called once per frame, before `draw`; not called while the page is paused or motion is reduced.
   */
  update(dt: number, show: ShowState): void
  /**
   * Draw into `g`, which is in world space. Leave no state behind that you did not find (the page
   * wraps the call in save / restore, so transforms, alpha and blending are put back for you).
   */
  draw(g: CanvasRenderingContext2D, camera: DrawContext): void
  /** Where the body is as drawn, world px: the light, the "crawler" label and the tag chips follow it. */
  readonly x: number
  readonly y: number
  /** Radius of the body, world px: labels and chips keep this far from (x, y). */
  readonly size: number
  /** How far the creature reaches from (x, y) at most, world px: the camera leaves this much room round a cluster. */
  readonly reach: number
  /** The box round everything the creature draws, world px: on a move the camera keeps it on the stage. */
  bounds(out: Box): Box
  /**
   * Optional: look at a move before it begins. The creature may raise `move.ms` to the time it needs
   * (never lower it) and may move the last way-point to the spot in the target cluster it wants to
   * end on (inside the cluster).
   */
  planMove?(move: Move): void
  /** Optional: true when nothing moves but idle breathing (the page then draws at 30 fps). Default: true while the show rests. */
  still?(): boolean
}

/** One spider style: the default export of `variants/<id>/index.ts`. */
export type SpiderVariant = {
  /** The folder's name: lower case letters, digits and dashes. Used in `?style=<id>` and remembered per viewer. */
  id: string
  /** A short name for the switcher ("Jumping spider"). */
  name: string
  /** One sentence: what is special about it. */
  description: string
  /** Where it goes in the switcher (lower first; default 100, then by id). */
  order?: number
  createSpider(ctx: SpiderContext): Creature
}
