// The camera, shared by every spider style. Two halves:
//   framing  where to look: the whole galaxy (overviewView), one cluster with its three nearest
//            (frameCluster), a move from one cluster to another (frameTravel);
//   easing   how to get there: a critically damped spring (damp, stepCamera), so the camera glides to
//            each new target and never overshoots or bounces. Zoom moves in log space (halving and
//            doubling feel the same).
// Pure maths; no DOM.

import { CLOUD_EXTENT, COMPACT_WIDTH, LABEL_ROOM, NEIGHBOURS, STAND_FIELD, type Cluster, type View, type Viewport, type World } from './layout'
import { clamp } from './rng'

// ------------------------------------------------------------------ easing

/** A value on a critically damped spring: where it is and how fast it moves. */
export type Damped = { x: number; v: number }

/**
 * Move `s` toward `goal` for `dt` seconds on a critically damped spring of rate `rate` (rad/s; it has
 * all but arrived after about 6 / rate seconds). The closed form, so it is exact for any step size:
 * the same motion at 30 and at 144 frames a second, and it cannot overshoot or blow up.
 */
export function damp(s: Damped, goal: number, rate: number, dt: number): Damped {
  if (dt <= 0) return s
  // x(t) = goal + (c1 + c2 t) e^(-wt)
  const e = Math.exp(-rate * dt)
  const c1 = s.x - goal
  const c2 = s.v + rate * c1
  s.x = goal + (c1 + c2 * dt) * e
  s.v = (c2 - rate * (c1 + c2 * dt)) * e
  return s
}

export type Camera = {
  x: number
  y: number
  /** Natural log of the zoom. */
  z: number
  vx: number
  vy: number
  vz: number
}

/** Spring rate, rad/s: the camera has all but arrived after about 6 / CAMERA_RATE seconds. */
export const CAMERA_RATE = 2.3

export function cameraAt(view: View): Camera {
  return { x: view.x, y: view.y, z: Math.log(view.zoom), vx: 0, vy: 0, vz: 0 }
}

export function snapCamera(cam: Camera, view: View): void {
  cam.x = view.x
  cam.y = view.y
  cam.z = Math.log(view.zoom)
  cam.vx = cam.vy = cam.vz = 0
}

export function cameraView(cam: Camera, out: View = { x: 0, y: 0, zoom: 1 }): View {
  out.x = cam.x
  out.y = cam.y
  out.zoom = Math.exp(cam.z)
  return out
}

const AXIS: Damped = { x: 0, v: 0 }

/** Move toward `target` for `dt` seconds. Exact for any step size (closed form), so it is frame-rate independent. */
export function stepCamera(cam: Camera, target: View, dt: number, rate = CAMERA_RATE): void {
  if (dt <= 0) return
  AXIS.x = cam.x
  AXIS.v = cam.vx
  damp(AXIS, target.x, rate, dt)
  cam.x = AXIS.x
  cam.vx = AXIS.v
  AXIS.x = cam.y
  AXIS.v = cam.vy
  damp(AXIS, target.y, rate, dt)
  cam.y = AXIS.x
  cam.vy = AXIS.v
  AXIS.x = cam.z
  AXIS.v = cam.vz
  damp(AXIS, Math.log(target.zoom), rate, dt)
  cam.z = AXIS.x
  cam.vz = AXIS.v
}

/** The camera has arrived (within half a pixel-ish and almost still). */
export function cameraSettled(cam: Camera, target: View): boolean {
  const zoom = Math.exp(cam.z)
  return (
    Math.abs(cam.x - target.x) * zoom < 0.5 &&
    Math.abs(cam.y - target.y) * zoom < 0.5 &&
    Math.abs(cam.z - Math.log(target.zoom)) < 0.002 &&
    Math.hypot(cam.vx, cam.vy) * zoom < 2 &&
    Math.abs(cam.vz) < 0.01
  )
}

// ------------------------------------------------------------------ framing

export type Box = { minX: number; minY: number; maxX: number; maxY: number }

/** The whole galaxy in view (the resting picture). */
export function overviewView(world: World, vp: Viewport, out: View = { x: 0, y: 0, zoom: 1 }): View {
  const b = world.bounds
  const w = Math.max(40, vp.width - vp.right - 28)
  const h = Math.max(40, vp.height - vp.top - LABEL_ROOM * 2)
  out.x = (b.minX + b.maxX) / 2
  out.y = (b.minY + b.maxY) / 2
  out.zoom = clamp(Math.min(w / (b.maxX - b.minX), h / (b.maxY - b.minY)), 0.05, 1)
  return out
}

/** Close up on one cluster (a look at it on request): it fills most of the stage's short side. */
export function clusterZoom(cluster: Cluster, vp: Viewport): number {
  const w = vp.width - vp.right
  const h = vp.height - vp.top
  const span = cluster.r * CLOUD_EXTENT * 2
  // A narrow stage (a phone) lets the loose outer strands run off its sides: the dense cloud matters.
  const across = w < COMPACT_WIDTH ? cluster.r * 2.25 : span
  return clamp(Math.min((w * 0.9) / across, (h * 0.78) / span), 0.45, 1.5)
}

/**
 * How wide the cluster in focus is on the stage (its cloud, 2 r, as a share of the free width): what
 * the reading view aims for, and the least it settles for when the neighbours need the room. Wide
 * stage and phone.
 */
export const FOCUS_SHARE = 0.33
export const FOCUS_SHARE_MIN = 0.2
export const FOCUS_SHARE_COMPACT = 0.5
export const FOCUS_SHARE_COMPACT_MIN = 0.3
/** Space kept between what is framed and the edge of the stage, screen px. */
const FRAME_PAD = 10

/**
 * The reading view of one cluster: `frameCluster(world, id, viewport)`.
 *
 * The cluster in focus is about a third of the stage wide (FOCUS_SHARE of the free width for a
 * cluster of mean size; a large one shows a little larger, a small one a little smaller, and the
 * zoom changes by the square root of that, so a jump between two clusters is mostly a pan). Its
 * three nearest neighbours are on the stage with it, whole clouds (on a phone: the nearest whole and
 * the near side of the second). If they do not fit at that zoom the camera moves out, down to
 * FOCUS_SHARE_MIN; only then may the furthest neighbour be cut. The camera sits between the cluster
 * and the middle of the group, so the cluster is a little off centre and whole, with its label and
 * with room for a creature standing at its edge (`reach`: how far its limbs go, world px).
 */
export function frameCluster(world: World, cluster: Cluster | string | number, vp: Viewport, reach = 0, out: View = { x: 0, y: 0, zoom: 1 }): View {
  const c = typeof cluster === 'number' ? world.clusters[cluster] : typeof cluster === 'string' ? world.clusters.find((k) => k.id === cluster) : cluster
  if (!c) return overviewView(world, vp, out)
  const w = Math.max(40, vp.width - vp.right)
  const h = Math.max(40, vp.height - vp.top)
  const compact = w < COMPACT_WIDTH
  const roomW = Math.max(20, w - FRAME_PAD * 2)
  const roomH = Math.max(20, h - FRAME_PAD * 2)
  const mean = world.mean
  const size = Math.sqrt(mean / c.r)
  const share = compact ? FOCUS_SHARE_COMPACT : FOCUS_SHARE
  const least = compact ? FOCUS_SHARE_COMPACT_MIN : FOCUS_SHARE_MIN
  // A very wide stage is short for its width: there the height sets the size.
  const across = Math.min(w, h * 1.25)
  const closest = Math.min(((share * across) / (2 * mean)) * size, (h * 0.6) / (2 * c.r))
  const widest = Math.min(closest, ((least * across) / (2 * mean)) * size)
  // The cluster in focus: its cloud, a creature at its edge with its limbs out, and its label.
  const side = Math.max(c.r * 1.12, c.r * STAND_FIELD + reach)
  const count = compact ? 2 : NEIGHBOURS
  let zoom = closest
  let top = side
  let bottom = side
  let minX = 0
  let maxX = 0
  let minY = 0
  let maxY = 0
  // The label's room is screen px, so the box depends on the zoom a little: twice round is enough.
  for (let pass = 0; pass < 2; pass++) {
    const label = c.r * 1.08 + (LABEL_ROOM + 8) / zoom
    top = Math.max(side, c.labelSide === 'above' ? label : 0)
    bottom = Math.max(side, c.labelSide === 'below' ? label : 0)
    minX = c.x - side
    maxX = c.x + side
    minY = c.y - top
    maxY = c.y + bottom
    for (let i = 0; i < count && i < c.near.length; i++) {
      const o = world.clusters[c.near[i] as number] as Cluster
      // How much of a neighbour must be in: its whole cloud, or (a phone's second) only its near side.
      const whole = !compact || i === 0
      const d = Math.hypot(c.x - o.x, c.y - o.y) || 1
      const px = whole ? o.x : o.x + ((c.x - o.x) / d) * 0.4 * o.r
      const py = whole ? o.y : o.y + ((c.y - o.y) / d) * 0.4 * o.r
      const r = whole ? o.r : 0
      minX = Math.min(minX, px - r)
      maxX = Math.max(maxX, px + r)
      minY = Math.min(minY, py - r)
      maxY = Math.max(maxY, py + r)
    }
    zoom = clamp(Math.min(roomW / (maxX - minX), roomH / (maxY - minY)), widest, closest)
  }
  // Centre on the group, but keep the cluster in focus whole and not too far off centre.
  const halfW = roomW / 2 / zoom
  const halfH = roomH / 2 / zoom
  const offX = (w * 0.24) / zoom
  const offY = (h * 0.24) / zoom
  out.x = clamp((minX + maxX) / 2, Math.max(c.x + side - halfW, c.x - offX), Math.min(c.x - side + halfW, c.x + offX))
  out.y = clamp((minY + maxY) / 2, Math.max(c.y + bottom - halfH, c.y - offY), Math.min(c.y - top + halfH, c.y + offY))
  out.zoom = zoom
  return out
}

/**
 * Change `view` as little as possible so that the world box (minX..maxX, minY..maxY) is on the free
 * part of the stage, `pad` screen px from its edges: zoom out if the box is too large for it, then
 * move. A continuous function of the box, so a camera that follows it does not jump.
 */
export function keepInView(view: View, vp: Viewport, minX: number, minY: number, maxX: number, maxY: number, pad: number): View {
  const roomW = Math.max(20, vp.width - vp.right - pad * 2)
  const roomH = Math.max(20, vp.height - vp.top - pad * 2)
  view.zoom = Math.min(view.zoom, roomW / Math.max(1, maxX - minX), roomH / Math.max(1, maxY - minY))
  const halfW = roomW / 2 / view.zoom
  const halfH = roomH / 2 / view.zoom
  view.x = clamp(view.x, maxX - halfW, minX + halfW)
  view.y = clamp(view.y, maxY - halfH, minY + halfH)
  return view
}

/** On a move the creature and the place it travels to stay this far inside the stage: a share of the stage's short side. */
const TRAVEL_PAD = 0.07

/**
 * The view for a move from one cluster to another: the reading view of the cluster it goes to (that
 * cluster and its neighbours), changed as little as it takes to hold as well
 *   - the middle of the cluster it leaves (`from`, if given), and
 *   - `keep`, a world box (the scene passes the creature as drawn together with the spot it will
 *     stand on): moved over if that is enough, further out if one view cannot hold both.
 * As the creature comes across, `keep` shrinks onto the target and the view closes in on the reading
 * view, so the move ends in the picture the stay begins with.
 */
export function frameTravel(world: World, from: Cluster | null, to: Cluster, vp: Viewport, reach = 0, keep: Box | null = null, out: View = { x: 0, y: 0, zoom: 1 }): View {
  frameCluster(world, to, vp, reach, out)
  const pad = clamp(Math.min(vp.width - vp.right, vp.height - vp.top) * TRAVEL_PAD, 16, 48)
  let minX = keep ? keep.minX : Infinity
  let minY = keep ? keep.minY : Infinity
  let maxX = keep ? keep.maxX : -Infinity
  let maxY = keep ? keep.maxY : -Infinity
  if (from) {
    const r = from.r * 0.5
    minX = Math.min(minX, from.x - r)
    minY = Math.min(minY, from.y - r)
    maxX = Math.max(maxX, from.x + r)
    maxY = Math.max(maxY, from.y + r)
  }
  if (minX > maxX) return out
  return keepInView(out, vp, minX, minY, maxX, maxY, pad)
}
