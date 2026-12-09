// Motion policy: when the stage animates, when it draws one still frame, and when it does nothing.

export const REDUCED_QUERY = '(prefers-reduced-motion: reduce)'

/** True when the user asked the system for less motion (false when matchMedia is missing, e.g. tests). */
export function prefersReducedMotion(win: { matchMedia?: (q: string) => MediaQueryList } | undefined = globalThis.window): boolean {
  return typeof win?.matchMedia === 'function' ? win.matchMedia(REDUCED_QUERY).matches : false
}

export type FramePlan =
  /** requestAnimationFrame loop, ~60 fps. */
  | 'animate'
  /** One still frame per change (reduced motion, or paused by the user). */
  | 'still'
  /** Nothing: the tab is hidden or the stage is scrolled away. */
  | 'sleep'

export function framePlan(o: { reduced: boolean; paused: boolean; visible: boolean; onScreen: boolean }): FramePlan {
  if (!o.visible || !o.onScreen) return 'sleep'
  if (o.reduced || o.paused) return 'still'
  return 'animate'
}

/** Device pixel ratio for the canvas: crisp on HiDPI, capped so phones keep 60 fps. */
export function canvasDpr(devicePixelRatio: number | undefined): number {
  const d = Number.isFinite(devicePixelRatio) && (devicePixelRatio ?? 0) > 0 ? (devicePixelRatio as number) : 1
  return Math.min(2, Math.max(1, d))
}

/**
 * Adaptive quality: the canvas pixel ratio follows what the device manages. Slow frames for a second
 * and a half: one step down, to half the device's ratio at most and never below 0.75 (a slightly soft
 * picture that moves beats a sharp one that stutters; with a GPU this never happens). Fast frames for
 * a good while: one step back up, and each time it had to come down it waits twice as long before
 * trying again, so it settles instead of flickering between two sizes.
 */
export type Pacer = {
  /** The device's ratio, capped (canvasDpr). */
  cap: number
  dpr: number
  /** Smoothed frame time, ms. */
  avg: number
  slowFor: number
  fastFor: number
  /** How long frames must have been fast before a step up, ms. */
  patience: number
}

export const PACER = { slowMs: 22, fastMs: 17.6, dropAfter: 1500, raiseAfter: 8000, raiseMax: 120_000, step: 0.25, floor: 0.75 } as const

export function newPacer(cap: number): Pacer {
  return { cap, dpr: cap, avg: 16.7, slowFor: 0, fastFor: 0, patience: PACER.raiseAfter }
}

/** The lowest pixel ratio the pacer goes to for a device ratio of `cap`. */
export const pacerFloor = (cap: number) => Math.max(PACER.floor, cap / 2)

/** Take in one frame's time (ms since the frame before). Returns true when the pixel ratio changed. */
export function pace(p: Pacer, frameMs: number): boolean {
  // A pause (tab switch, breakpoint) is not a slow frame.
  if (!(frameMs > 0) || frameMs > 250) return false
  p.avg += (frameMs - p.avg) * Math.min(1, frameMs / 400)
  if (p.avg > PACER.slowMs) {
    p.slowFor += frameMs
    p.fastFor = 0
    const floor = pacerFloor(p.cap)
    if (p.slowFor >= PACER.dropAfter && p.dpr > floor) {
      // Very slow: two steps at once.
      p.dpr = Math.max(floor, p.dpr - PACER.step * (p.avg > 30 ? 2 : 1))
      p.slowFor = 0
      p.patience = Math.min(PACER.raiseMax, p.patience * 2)
      return true
    }
  } else if (p.avg < PACER.fastMs) {
    p.fastFor += frameMs
    p.slowFor = 0
    if (p.fastFor >= p.patience && p.dpr < p.cap) {
      p.dpr = Math.min(p.cap, p.dpr + PACER.step)
      p.fastFor = 0
      return true
    }
  } else {
    p.slowFor = 0
    p.fastFor = 0
  }
  return false
}
