// The moving dots of Present mode.
// This file is its own chunk: `spoiler.tsx` loads it when the first mask is on a page, so a Hub
// with the mode off never downloads or runs it.
//
// One field of dots is simulated once, for one loop of `LOOP_S` seconds, and written out as an
// animated picture (an APNG, one frame per picture of the dots). Every mask on the page then shows
// its own window of that picture as a CSS mask over a patch of its text colour: one style rule
// for all of them. From there on the browser plays the loop by itself, off the page's main thread,
// and only where a mask is on the screen. So with the mode on the page runs no script, asks for no
// animation frame, watches nothing and holds no canvas; a scroll changes nothing in the page; a
// hover or a theme change recolours the dots at once (the patch is `currentColor`); a hidden tab
// stops them (the browser's own rule for animated pictures).
//
// Why it looks even: every dot has its own lifetime (it fades in, drifts, fades out, and is born
// again somewhere else), the lifetimes and their starts differ, so dots never change together;
// a dot between two pixels is shared by them; and the last picture of the loop leads into the
// first, so the loop has no seam.
//
// This replaces a canvas for every mask (Budget's first engine, and the first port of it to the
// kit): in Chrome each canvas is a layer of its own, a picture cost a commit of the page 30 times
// a second, and putting canvases in and taking them out during a scroll made the browser lay out
// and paint the page again.

/** The picture in CSS px (`Mask` places its window by these). A mask wider or taller than it repeats it. */
export const TILE_W = 192
export const TILE_H = 48
/** About one dot per 8 px², like Telegram's spoiler. */
export const DOTS = Math.round((TILE_W * TILE_H) / 8)
/** Pictures a second, and the length of the loop: `FRAMES` pictures in all. */
export const FPS = 30
export const LOOP_S = 4
export const FRAMES = FPS * LOOP_S
/** Device pixels per CSS px are followed up to this (a phone's 3× draws at 2×). */
const MAX_DPR = 2
/**
 * The longest stretch of work in one go while the picture is made, so the page stays free: a slice
 * of `SLICE_MS`, or up to `IDLE_MS` when the browser says it has nothing to do for that long. The
 * work starts at an idle moment, `START_MS` later at most; where the browser hands out no idle
 * moments (it holds them back for a while after a key press), a slice follows the last after a
 * breath of `BREATH_MS`, in which the page's own work, input and frames go first.
 */
export const SLICE_MS = 6
export const IDLE_MS = 24
export const START_MS = 100
export const BREATH_MS = 4
/** On the root element while the dots are shown: "moving", or "still" with reduced motion. */
export const DUST = 'data-spoiler-dust'
/** The masks the rule dresses (`Mask` sets the attribute). */
const TARGET = '[data-spoiler]'

/* ------------------------------------------------------------------ the dots */

const FADE_IN = 0.3
const FADE_OUT = 0.4

/**
 * The simulation: `n` dots on a `w` × `h` torus (CSS px) that repeats after `period` seconds. A
 * dot lives 1, 2 or 3 lives in one period (so the period ends where it began): in each it fades in
 * over the first 30 %, drifts 3 to 9 px a second in its own direction, fades out over the last
 * 40 %, and its next life starts at another place. Every dot starts its lives at its own moment.
 */
export class DotLoop {
  readonly n: number
  readonly w: number
  readonly h: number
  readonly period: number
  /** Per dot: how many lives it has in a period, when the first starts, where its lives are kept. */
  private readonly lives: Uint8Array
  private readonly start: Float32Array
  private readonly first: Uint32Array
  /** Per life: where it starts, how it moves, how large and how bright it is. */
  private readonly x0: Float32Array
  private readonly y0: Float32Array
  private readonly vx: Float32Array
  private readonly vy: Float32Array
  private readonly size: Float32Array
  private readonly peak: Float32Array

  constructor(n: number, w: number, h: number, period: number, random: () => number = Math.random) {
    this.n = n
    this.w = w
    this.h = h
    this.period = period
    this.lives = new Uint8Array(n)
    this.start = new Float32Array(n)
    this.first = new Uint32Array(n)
    let total = 0
    for (let i = 0; i < n; i += 1) {
      const pick = random()
      // In a loop of 4 s: a life of 4 s, 2 s or 1.33 s, about 2.4 s on average.
      const k = pick < 0.3 ? 1 : pick < 0.75 ? 2 : 3
      this.lives[i] = k
      this.start[i] = random() * period
      this.first[i] = total
      total += k
    }
    this.x0 = new Float32Array(total)
    this.y0 = new Float32Array(total)
    this.vx = new Float32Array(total)
    this.vy = new Float32Array(total)
    this.size = new Float32Array(total)
    this.peak = new Float32Array(total)
    for (let j = 0; j < total; j += 1) {
      const angle = random() * Math.PI * 2
      const speed = 3 + random() * 6
      this.x0[j] = random() * w
      this.y0[j] = random() * h
      this.vx[j] = Math.cos(angle) * speed
      this.vy[j] = Math.sin(angle) * speed
      this.size[j] = random() < 0.7 ? 1 : 1.5
      this.peak[j] = 0.6 + random() * 0.4
    }
  }

  /**
   * Draws the field as it is `t` seconds into the loop: one byte of opacity per pixel, into a
   * picture of `pw` × `ph` device px (`scale` device px per CSS px) that starts at `offset` in `out`
   * and has `stride` bytes per row. A dot is a small square spread over the pixels it touches by
   * how much of each it covers, so slow movement is even; a dot over an edge continues on the
   * other side (the picture repeats). The pixels must be 0 before.
   */
  draw(t: number, out: Uint8Array, pw: number, ph: number, scale: number, offset = 0, stride = pw): void {
    const { n, w, h, period, lives, start, first, x0, y0, vx, vy, size, peak } = this
    for (let i = 0; i < n; i += 1) {
      const k = lives[i]!
      const length = period / k
      const at = (((t + start[i]!) % period) + period) % period
      const turn = Math.min(Math.floor(at / length), k - 1)
      const age = at - turn * length
      const u = age / length
      let fade = 1
      if (u < FADE_IN) fade = u / FADE_IN
      else if (u > 1 - FADE_OUT) fade = (1 - u) / FADE_OUT
      const j = first[i]! + turn
      const a = peak[j]! * fade * fade * (3 - 2 * fade) * 255
      if (a < 0.5) continue
      // Back onto the tile, however far it has drifted.
      let x = x0[j]! + vx[j]! * age
      let y = y0[j]! + vy[j]! * age
      x -= Math.floor(x / w) * w
      y -= Math.floor(y / h) * h
      const left = x * scale
      const top = y * scale
      const right = left + size[j]! * scale
      const bottom = top + size[j]! * scale
      for (let py = Math.floor(top); py < bottom; py += 1) {
        const row = offset + (py >= ph ? py - ph : py) * stride
        const ay = a * (Math.min(py + 1, bottom) - Math.max(py, top))
        for (let px = Math.floor(left); px < right; px += 1) {
          const cell = row + (px >= pw ? px - pw : px)
          const sum = out[cell]! + ay * (Math.min(px + 1, right) - Math.max(px, left))
          out[cell] = sum > 255 ? 255 : sum
        }
      }
    }
  }
}

/* --------------------------------------------------------------- the picture */

const CRC = new Uint32Array(256)
for (let n = 0; n < 256; n += 1) {
  let c = n
  for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
  CRC[n] = c >>> 0
}

/** The CRC-32 of `bytes[from..to)`, as PNG wants it for every chunk. */
export function crc32(bytes: Uint8Array, from: number, to: number): number {
  let c = 0xffffffff
  for (let i = from; i < to; i += 1) c = CRC[(c ^ bytes[i]!) & 0xff]! ^ (c >>> 8)
  return (c ^ 0xffffffff) >>> 0
}

/** The Adler-32 of `bytes[from..to)`, as zlib wants it after the data. */
export function adler32(bytes: Uint8Array, from: number, to: number): number {
  let a = 1
  let b = 0
  let i = from
  while (i < to) {
    // The sums stay exact for 5,552 bytes at a time.
    const end = Math.min(to, i + 5552)
    for (; i < end; i += 1) {
      a += bytes[i]!
      b += a
    }
    a %= 65521
    b %= 65521
  }
  return ((b << 16) | a) >>> 0
}

/**
 * The loop as an animated PNG, written a frame at a time so the work can be cut into slices.
 *
 * The picture holds opacity only: 8-bit indexed colour whose palette is white at every index and
 * whose transparency table gives index `a` the opacity `a`. So a pixel is one byte, and every
 * browser reads it as "white at that opacity", which is what a CSS mask takes. The frames are
 * stored, not compressed: the file never travels (it is made here and read from memory), storing
 * costs no time, and unpacking it is a plain copy for the browser.
 */
export class LoopFile {
  readonly bytes: Uint8Array
  readonly frames: number
  private readonly view: DataView
  private readonly loop: DotLoop
  private readonly pw: number
  private readonly ph: number
  private readonly scale: number
  private readonly fps: number
  /** Bytes of one frame before zlib wraps them: a filter byte and the pixels, row by row. */
  private readonly raw: number
  private at = 8
  private chunk = 0
  private sequence = 0
  private written = 0

  constructor(loop: DotLoop, pw: number, ph: number, scale: number, frames: number, fps: number) {
    this.loop = loop
    this.pw = pw
    this.ph = ph
    this.scale = scale
    this.frames = frames
    this.fps = fps
    this.raw = (pw + 1) * ph
    // One stored block holds 65,535 bytes at most: the tile at 2× is 36,960.
    if (this.raw > 0xffff) throw new RangeError('the tile is too large for one stored block')
    const animated = frames > 1
    // zlib around a frame: 2 bytes of header, 5 of block header, the bytes, 4 of Adler-32.
    const data = 2 + 5 + this.raw + 4
    const head = 8 + (12 + 13) + (12 + 768) + (12 + 256) + (animated ? 12 + 8 : 0)
    const body = 12 + data + (frames - 1) * (12 + 4 + data) + (animated ? frames * (12 + 26) : 0)
    this.bytes = new Uint8Array(head + body + 12)
    this.view = new DataView(this.bytes.buffer)
    this.bytes.set([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])
    let to = this.open('IHDR', 13)
    this.view.setUint32(to, pw)
    this.view.setUint32(to + 4, ph)
    this.bytes.set([8, 3, 0, 0, 0], to + 8) // 8 bits, indexed colour, not interlaced
    this.close()
    to = this.open('PLTE', 768)
    this.bytes.fill(255, to, to + 768)
    this.close()
    to = this.open('tRNS', 256)
    for (let i = 0; i < 256; i += 1) this.bytes[to + i] = i
    this.close()
    if (animated) {
      to = this.open('acTL', 8)
      this.view.setUint32(to, frames)
      this.view.setUint32(to + 4, 0) // played for ever
      this.close()
    }
  }

  get done(): boolean {
    return this.written === this.frames
  }

  /** Writes the next frame (and the end of the file after the last); false when all are written. */
  step(): boolean {
    if (this.done) return false
    const { pw, ph, raw, view, bytes } = this
    const index = this.written
    if (this.frames > 1) {
      const to = this.open('fcTL', 26)
      view.setUint32(to, this.sequence)
      this.sequence += 1
      view.setUint32(to + 4, pw)
      view.setUint32(to + 8, ph)
      // No offset (8 bytes of 0). A frame stays 1/fps s, replaces the one before and is not blended.
      view.setUint16(to + 20, 1)
      view.setUint16(to + 22, this.fps)
      this.close()
    }
    let to: number
    if (index === 0) to = this.open('IDAT', 2 + 5 + raw + 4)
    else {
      to = this.open('fdAT', 4 + 2 + 5 + raw + 4)
      view.setUint32(to, this.sequence)
      this.sequence += 1
      to += 4
    }
    bytes[to] = 0x78 // zlib, 32 K window
    bytes[to + 1] = 0x01 // no compression
    bytes[to + 2] = 0x01 // the last block, stored
    view.setUint16(to + 3, raw, true)
    view.setUint16(to + 5, ~raw & 0xffff, true)
    const pixels = to + 7
    // The buffer is new: the pixels and the filter byte of every row (0, "none") are 0 already.
    this.loop.draw(index / this.fps, bytes, pw, ph, this.scale, pixels + 1, pw + 1)
    view.setUint32(pixels + raw, adler32(bytes, pixels, pixels + raw))
    this.close()
    this.written += 1
    if (this.done) {
      this.open('IEND', 0)
      this.close()
    }
    return !this.done
  }

  blob(): Blob {
    return new Blob([this.bytes.buffer as ArrayBuffer], { type: 'image/png' })
  }

  /** Starts a chunk of `length` bytes; the place of its body. */
  private open(type: string, length: number): number {
    this.view.setUint32(this.at, length)
    this.chunk = this.at + 4
    for (let i = 0; i < 4; i += 1) this.bytes[this.chunk + i] = type.charCodeAt(i)
    this.at = this.chunk + 4 + length
    return this.chunk + 4
  }

  /** Ends the chunk with the CRC of its type and body. */
  private close(): void {
    this.view.setUint32(this.at, crc32(this.bytes, this.chunk, this.at))
    this.at += 4
  }
}

/* ------------------------------------------------------------------ the page */

/** Runs `task` when the main thread has nothing to do, `START_MS` later at most; returns how to call it off. */
function whenIdle(task: (deadline?: IdleDeadline) => void): () => void {
  if (typeof requestIdleCallback !== 'function') return afterBreath(task)
  const handle = requestIdleCallback(task, { timeout: START_MS })
  return () => cancelIdleCallback(handle)
}

/** Runs `task` after a breath for the page; returns how to call it off. */
function afterBreath(task: () => void): () => void {
  const handle = setTimeout(task, BREATH_MS)
  return () => clearTimeout(handle)
}

/**
 * The style that dresses every mask: its four dots turn see-through, and over them lies a patch of
 * its text colour with the picture as its mask. The patch is the glyph box (about 1.2em) centred
 * on the line and exactly as wide as the "••••", so the dots keep the word space the still mask
 * has ("net ••••", "•••• out").
 *
 * On a screen only: on paper a browser leaves backgrounds out, and the patch with them. And not
 * where the system forces its own colours (Windows' contrast themes drop the patch too): there the
 * mask is its four dots again.
 */
export function rule(url: string): string {
  const size = `${TILE_W}px ${TILE_H}px`
  const dressed = `-webkit-text-fill-color:transparent;background:linear-gradient(currentColor,currentColor) center/100% 1.2em no-repeat;-webkit-mask-image:url("${url}");mask-image:url("${url}");-webkit-mask-size:${size};mask-size:${size}`
  const plain = '-webkit-text-fill-color:currentColor;background:none;-webkit-mask-image:none;mask-image:none'
  return `@media screen{${TARGET}{${dressed}}}@media (forced-colors:active){${TARGET}{${plain}}}`
}

/** Can this browser hold a picture that was made here, read it, and show it as a CSS mask? */
function able(): boolean {
  if (typeof Blob === 'undefined' || typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') return false
  if (typeof Image !== 'function' || typeof Image.prototype.decode !== 'function') return false
  if (typeof CSS === 'undefined' || typeof CSS.supports !== 'function') return false
  return CSS.supports('mask-image', 'none') || CSS.supports('-webkit-mask-image', 'none')
}

/**
 * The dots of one page: makes the picture, puts the rule in, and follows the two things that
 * change the picture (reduced motion, the pixel ratio of the screen). Nothing here runs per frame.
 */
export class SpoilerEngine {
  private readonly motion = typeof window.matchMedia === 'function' ? window.matchMedia('(prefers-reduced-motion: reduce)') : null
  private dpr = 0
  /** The picture being made, how to call off its next slice, and which picture it is. */
  private file: LoopFile | null = null
  private callOff: (() => void) | null = null
  private turn = 0
  /** What is shown now. */
  private url = ''
  private sheet: CSSStyleSheet | null = null
  private style: HTMLStyleElement | null = null
  private stopped = false

  constructor() {
    this.motion?.addEventListener?.('change', this.make)
    window.addEventListener('resize', this.onResize, { passive: true })
    this.make()
  }

  /** Stops everything and takes the rule and the picture away; the engine is not used again. */
  dispose(): void {
    this.stopped = true
    this.callOff?.()
    this.callOff = null
    this.file = null
    this.motion?.removeEventListener?.('change', this.make)
    window.removeEventListener('resize', this.onResize)
    if (this.sheet) document.adoptedStyleSheets = document.adoptedStyleSheets.filter((sheet) => sheet !== this.sheet)
    this.sheet = null
    this.style?.remove()
    this.style = null
    document.documentElement.removeAttribute(DUST)
    if (this.url) URL.revokeObjectURL(this.url)
    this.url = ''
  }

  /** A zoom or another screen changes the pixel ratio: the picture is made again at the new one. */
  private readonly onResize = () => {
    if (Math.min(MAX_DPR, window.devicePixelRatio || 1) !== this.dpr) this.make()
  }

  /** Starts a picture for the screen and the motion setting as they are now; one on its way is dropped. */
  private readonly make = () => {
    if (this.stopped || !able()) return
    this.callOff?.()
    this.turn += 1
    this.dpr = Math.min(MAX_DPR, window.devicePixelRatio || 1)
    const pw = Math.round(TILE_W * this.dpr)
    const ph = Math.round(TILE_H * this.dpr)
    // With reduced motion the picture is one frame: the dots are there and stand still.
    const frames = this.motion?.matches ? 1 : FRAMES
    this.file = new LoopFile(new DotLoop(DOTS, TILE_W, TILE_H, LOOP_S), pw, ph, this.dpr, frames, FPS)
    this.callOff = whenIdle(this.work)
  }

  /**
   * A slice of the picture; the page has the thread back between two slices. While the browser
   * hands out idle moments (a deadline that did not run out) the slice may be longer and the next
   * one waits for the next idle moment; otherwise the slice is short and the next follows a breath.
   */
  private readonly work = (deadline?: IdleDeadline) => {
    this.callOff = null
    const { file } = this
    if (!file) return
    const idle = deadline !== undefined && !deadline.didTimeout
    const free = idle ? deadline.timeRemaining() - 1 : 0
    const until = performance.now() + Math.min(IDLE_MS, Math.max(SLICE_MS, free))
    while (file.step() && performance.now() < until);
    if (!file.done) {
      this.callOff = idle ? whenIdle(this.work) : afterBreath(this.work)
      return
    }
    this.file = null
    const { turn } = this
    const url = URL.createObjectURL(file.blob())
    const still = file.frames === 1
    // Shown only once the browser has read it: a picture it cannot read would leave see-through
    // text with nothing over it. A picture that a newer one has overtaken is dropped.
    const probe = new Image()
    probe.src = url
    probe.decode().then(
      () => (turn === this.turn ? this.show(url, still) : URL.revokeObjectURL(url)),
      () => URL.revokeObjectURL(url),
    )
  }

  private show(url: string, still: boolean): void {
    if (this.stopped) {
      URL.revokeObjectURL(url)
      return
    }
    const css = rule(url)
    // A sheet made here where the browser has them, a style element where it has not.
    if (this.sheet) this.sheet.replaceSync(css)
    else if (this.style) this.style.textContent = css
    else if (typeof CSSStyleSheet === 'function' && 'replaceSync' in CSSStyleSheet.prototype && 'adoptedStyleSheets' in document) {
      this.sheet = new CSSStyleSheet()
      this.sheet.replaceSync(css)
      document.adoptedStyleSheets = [...document.adoptedStyleSheets, this.sheet]
    } else {
      this.style = document.createElement('style')
      this.style.textContent = css
      document.head.append(this.style)
    }
    if (this.url) URL.revokeObjectURL(this.url)
    this.url = url
    document.documentElement.setAttribute(DUST, still ? 'still' : 'moving')
  }
}

/* ------------------------------------------------------------------- shared */

/** How long the picture is kept after the last mask has gone (a change of page, a revealed value). */
export const GRACE_MS = 5000

let shared: SpoilerEngine | null = null
let masks = 0
let leaving: ReturnType<typeof setTimeout> | undefined

/**
 * Counts a `Mask` in while it is mounted; returns the function that counts it out. The engine starts
 * with the first mask and goes away a moment after the last one: with the mode off there is no rule,
 * no picture and no listener. The mask itself is not touched: the rule finds it, and it brought its
 * window of the picture with it.
 */
export function watchSpoiler(): () => void {
  clearTimeout(leaving)
  leaving = undefined
  shared ??= new SpoilerEngine()
  masks += 1
  let counted = true
  return () => {
    if (!counted) return
    counted = false
    masks -= 1
    if (masks > 0) return
    // Not at once: the next page's masks, or this value hidden again after its 3 s, find the
    // picture still there.
    leaving = setTimeout(() => {
      leaving = undefined
      shared?.dispose()
      shared = null
    }, GRACE_MS)
  }
}
