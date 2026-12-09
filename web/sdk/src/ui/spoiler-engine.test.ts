// The dots of Present mode: the loop has no seam and no beat, the picture is a
// well-formed animated PNG of exactly the dots, and the engine is one picture and one style rule:
// nothing per frame, nothing per mask, and nothing left when the last mask has gone.
import { inflateSync } from 'node:zlib'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  BREATH_MS,
  DOTS,
  DUST,
  DotLoop,
  FPS,
  FRAMES,
  GRACE_MS,
  IDLE_MS,
  LOOP_S,
  LoopFile,
  SLICE_MS,
  START_MS,
  TILE_H,
  TILE_W,
  adler32,
  crc32,
  rule,
} from './spoiler-engine'

/** A repeatable random source (mulberry32). */
function seeded(seed: number): () => number {
  let a = seed
  return () => {
    a = (a + 0x6d2b79f5) | 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

/** A random source that hands out `values` in turn: one dot, placed by hand. */
function scripted(...values: number[]): () => number {
  let i = 0
  return () => values[i++] ?? 0
}

function picture(loop: DotLoop, t: number, scale = 1): Uint8Array {
  const out = new Uint8Array(loop.w * scale * loop.h * scale)
  loop.draw(t, out, loop.w * scale, loop.h * scale, scale)
  return out
}

const sum = (bytes: Uint8Array) => bytes.reduce((a, b) => a + b, 0)

/** How much one picture differs from another: the opacity that changed, over all pixels. */
function change(a: Uint8Array, b: Uint8Array): number {
  let total = 0
  for (let i = 0; i < a.length; i += 1) total += Math.abs(a[i]! - b[i]!)
  return total
}

describe('the loop of dots', () => {
  it('has no seam: the picture after one loop is the first picture again', () => {
    const loop = new DotLoop(DOTS, TILE_W, TILE_H, LOOP_S, seeded(1))
    expect(picture(loop, LOOP_S)).toEqual(picture(loop, 0))
    expect(picture(loop, LOOP_S + 1.7, 2)).toEqual(picture(loop, 1.7, 2))
    // And it is a loop of that length, not of a shorter one.
    expect(picture(loop, LOOP_S / 2)).not.toEqual(picture(loop, 0))
  })

  it('moves evenly: every picture differs from the one before by about the same, the last to the first too', () => {
    const loop = new DotLoop(DOTS, TILE_W, TILE_H, LOOP_S, seeded(2))
    const frames = Array.from({ length: FRAMES }, (_, i) => picture(loop, i / FPS))
    const steps = frames.map((frame, i) => change(frame, frames[(i + 1) % FRAMES]!))
    const mean = steps.reduce((a, b) => a + b, 0) / FRAMES
    // No picture stands still, none jumps: every step is within a fifth of the mean.
    expect(Math.min(...steps)).toBeGreaterThan(mean * 0.8)
    expect(Math.max(...steps)).toBeLessThan(mean * 1.2)
    // The step over the seam is one of them.
    const seam = steps[FRAMES - 1]!
    expect(seam).toBeGreaterThan(mean * 0.8)
    expect(seam).toBeLessThan(mean * 1.2)
  })

  it('has no beat: the brightness of the whole field stays in a narrow band', () => {
    const loop = new DotLoop(DOTS, TILE_W, TILE_H, LOOP_S, seeded(3))
    const totals = Array.from({ length: FRAMES }, (_, i) => sum(picture(loop, i / FPS)))
    const mean = totals.reduce((a, b) => a + b, 0) / FRAMES
    expect(Math.min(...totals)).toBeGreaterThan(mean * 0.93)
    expect(Math.max(...totals)).toBeLessThan(mean * 1.07)
    // About one dot per 8 px², a part of them faint at any moment: the field is neither bare nor solid.
    const cover = mean / (255 * TILE_W * TILE_H)
    expect(cover).toBeGreaterThan(0.04)
    expect(cover).toBeLessThan(0.15)
  })

  it('fades a dot in and out, and starts its next life somewhere else', () => {
    // One dot with two lives of 2 s: it starts at 0 s; the first life is at (10, 10) and moves
    // right at 3 px/s, the second is at (100, 30). Size 1, the brightest a dot gets is 0.8.
    const loop = new DotLoop(
      1,
      TILE_W,
      TILE_H,
      LOOP_S,
      scripted(0.5, 0, /* life 1 */ 0, 0, 10 / TILE_W, 10 / TILE_H, 0, 0.5, /* life 2 */ 0, 0, 100 / TILE_W, 30 / TILE_H, 0, 0.5),
    )
    const full = 0.8 * 255
    expect(sum(picture(loop, 0))).toBe(0)
    // Half-way through the fade-in (30 % of the life) it has half of its opacity.
    expect(sum(picture(loop, 0.3))).toBeCloseTo(full / 2, -1)
    expect(sum(picture(loop, 1))).toBeCloseTo(full, -1)
    // Half-way through the fade-out (the last 40 %).
    expect(sum(picture(loop, 1.6))).toBeCloseTo(full / 2, -1)
    // 1 s into the first life it is 3 px to the right of its start.
    const at = picture(loop, 1)
    expect(at[10 * TILE_W + 13]).toBeGreaterThan(200)
    // 1 s into the second life it is at the other place.
    const next = picture(loop, 3)
    expect(next[10 * TILE_W + 13]).toBe(0)
    expect(next[30 * TILE_W + 103]).toBeGreaterThan(200)
  })

  it('shares a dot between the pixels it lies on, and carries it over the edge', () => {
    // One dot that lives the whole loop, at rest 2 s in at x = w - 0.5 (half over the right edge).
    const loop = new DotLoop(1, TILE_W, TILE_H, LOOP_S, scripted(0, 0, 0, 0, (TILE_W - 6.5) / TILE_W, 20 / TILE_H, 0, 0.5))
    const at = picture(loop, 2)
    const full = Math.round(0.8 * 255)
    expect(at[20 * TILE_W + TILE_W - 1]).toBeCloseTo(full / 2, -1)
    expect(at[20 * TILE_W]).toBeCloseTo(full / 2, -1)
    expect(sum(at)).toBeCloseTo(full, -1)
    // At two device pixels per CSS px the same dot covers four times the pixels.
    expect(sum(picture(loop, 2, 2))).toBeCloseTo(full * 4, -1)
  })

  it('draws into a part of a larger buffer (a row of the file has a byte before its pixels)', () => {
    const loop = new DotLoop(64, 16, 8, LOOP_S, seeded(4))
    const plain = picture(loop, 1.2)
    const out = new Uint8Array(5 + 17 * 8)
    loop.draw(1.2, out, 16, 8, 1, 5 + 1, 17)
    for (let y = 0; y < 8; y += 1) {
      expect(out[5 + y * 17]).toBe(0)
      expect(out.subarray(5 + y * 17 + 1, 5 + y * 17 + 17)).toEqual(plain.subarray(y * 16, y * 16 + 16))
    }
  })
})

const ascii = (text: string) => Uint8Array.from(text, (c) => c.charCodeAt(0))

describe('the checksums', () => {
  it('crc32 is the PNG one', () => {
    expect(crc32(ascii('123456789'), 0, 9)).toBe(0xcbf43926)
    expect(crc32(ascii('xIENDx'), 1, 5)).toBe(0xae426082)
  })

  it('adler32 is the zlib one, over long data too', () => {
    expect(adler32(ascii('Wikipedia'), 0, 9)).toBe(0x11e60398)
    // 100,000 bytes of 255: the sums are taken apart before they overflow.
    const long = new Uint8Array(100000).fill(255)
    let a = 1
    let b = 0
    for (let i = 0; i < long.length; i += 1) {
      a = (a + 255) % 65521
      b = (b + a) % 65521
    }
    expect(adler32(long, 0, long.length)).toBe(((b << 16) | a) >>> 0)
  })
})

type Chunk = { type: string; body: Uint8Array }

/** Reads a PNG file into its chunks, checking the signature and every chunk's CRC on the way. */
function chunks(bytes: Uint8Array): Chunk[] {
  expect([...bytes.subarray(0, 8)]).toEqual([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  const out: Chunk[] = []
  let at = 8
  while (at < bytes.length) {
    const length = view.getUint32(at)
    const type = String.fromCharCode(...bytes.subarray(at + 4, at + 8))
    expect(view.getUint32(at + 8 + length), `the CRC of ${type} at ${at}`).toBe(crc32(bytes, at + 4, at + 8 + length))
    out.push({ type, body: bytes.subarray(at + 8, at + 8 + length) })
    at += 12 + length
  }
  // The file is exactly as long as its chunks: no byte is left over.
  expect(at).toBe(bytes.length)
  return out
}

const u32 = (bytes: Uint8Array, at: number) => new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint32(at)
const u16 = (bytes: Uint8Array, at: number) => new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint16(at)

/** The pixels of a frame as the file holds them: zlib, then a filter byte of 0 before every row. */
function pixels(data: Uint8Array, pw: number, ph: number): Uint8Array {
  const raw = inflateSync(data)
  expect(raw.length).toBe((pw + 1) * ph)
  const out = new Uint8Array(pw * ph)
  for (let y = 0; y < ph; y += 1) {
    expect(raw[y * (pw + 1)]).toBe(0)
    out.set(raw.subarray(y * (pw + 1) + 1, (y + 1) * (pw + 1)), y * pw)
  }
  return out
}

function finished(file: LoopFile): Uint8Array {
  while (file.step());
  return file.bytes
}

describe('the picture file', () => {
  it('is an animated PNG of opacity only: white at every index, as see-through as the index says', () => {
    const loop = new DotLoop(200, 32, 16, 1, seeded(5))
    const all = chunks(finished(new LoopFile(loop, 64, 32, 2, 6, 30)))
    expect(all.map((c) => c.type)).toEqual(['IHDR', 'PLTE', 'tRNS', 'acTL', 'fcTL', 'IDAT', ...Array.from({ length: 5 }, () => ['fcTL', 'fdAT']).flat(), 'IEND'])
    const [head, palette, alpha, anim] = all as [Chunk, Chunk, Chunk, Chunk]
    expect(u32(head.body, 0)).toBe(64)
    expect(u32(head.body, 4)).toBe(32)
    // 8 bits a pixel, indexed colour, no interlace.
    expect([...head.body.subarray(8)]).toEqual([8, 3, 0, 0, 0])
    expect(palette.body).toHaveLength(768)
    expect(palette.body.every((b) => b === 255)).toBe(true)
    expect([...alpha.body]).toEqual(Array.from({ length: 256 }, (_, i) => i))
    // 6 frames, played for ever.
    expect(u32(anim.body, 0)).toBe(6)
    expect(u32(anim.body, 4)).toBe(0)
  })

  it('holds every picture of the loop in order, each for 1/fps s, exactly as the dots are drawn', () => {
    const loop = new DotLoop(200, 32, 16, 1, seeded(6))
    const all = chunks(finished(new LoopFile(loop, 64, 32, 2, 6, 30)))
    let sequence = 0
    let frame = 0
    for (const chunk of all) {
      if (chunk.type === 'fcTL') {
        expect(u32(chunk.body, 0)).toBe(sequence++)
        // The whole picture, at no offset.
        expect([u32(chunk.body, 4), u32(chunk.body, 8), u32(chunk.body, 12), u32(chunk.body, 16)]).toEqual([64, 32, 0, 0])
        // 1/30 s; the frame replaces the one before (no dispose, no blend).
        expect([u16(chunk.body, 20), u16(chunk.body, 22), chunk.body[24], chunk.body[25]]).toEqual([1, 30, 0, 0])
      } else if (chunk.type === 'IDAT' || chunk.type === 'fdAT') {
        let data = chunk.body
        if (chunk.type === 'fdAT') {
          expect(u32(data, 0)).toBe(sequence++)
          data = data.subarray(4)
        }
        const drawn = new Uint8Array(64 * 32)
        loop.draw(frame / 30, drawn, 64, 32, 2)
        expect(pixels(data, 64, 32), `frame ${frame}`).toEqual(drawn)
        frame += 1
      }
    }
    expect(frame).toBe(6)
    expect(sequence).toBe(11)
  })

  it('is written a frame at a time, and is done after the last', () => {
    const file = new LoopFile(new DotLoop(50, 16, 8, 1, seeded(7)), 16, 8, 1, 3, 30)
    expect(file.done).toBe(false)
    expect(file.step()).toBe(true)
    expect(file.step()).toBe(true)
    expect(file.step()).toBe(false)
    expect(file.done).toBe(true)
    const before = file.bytes.slice()
    expect(file.step()).toBe(false)
    expect(file.bytes).toEqual(before)
    expect(file.blob().type).toBe('image/png')
    expect(file.blob().size).toBe(file.bytes.length)
  })

  it('with one frame is a plain PNG (reduced motion): no animation chunks at all', () => {
    const loop = new DotLoop(50, 16, 8, 1, seeded(8))
    const all = chunks(finished(new LoopFile(loop, 16, 8, 1, 1, 30)))
    expect(all.map((c) => c.type)).toEqual(['IHDR', 'PLTE', 'tRNS', 'IDAT', 'IEND'])
    expect(pixels(all[3]!.body, 16, 8)).toEqual(picture(loop, 0))
  })

  it('holds the real loop at 1× and at 2×', () => {
    for (const dpr of [1, 2]) {
      const file = new LoopFile(new DotLoop(DOTS, TILE_W, TILE_H, LOOP_S, seeded(9)), TILE_W * dpr, TILE_H * dpr, dpr, FRAMES, FPS)
      const all = chunks(finished(file))
      expect(all.filter((c) => c.type === 'fcTL')).toHaveLength(FRAMES)
      expect(all.filter((c) => c.type === 'IDAT' || c.type === 'fdAT')).toHaveLength(FRAMES)
    }
    // A frame is one stored block: a tile too large for one is refused, not written wrong.
    expect(() => new LoopFile(new DotLoop(1, 8, 8, 1), 1024, 128, 1, 1, 30)).toThrow(RangeError)
  })
})

describe('the style rule', () => {
  it('dresses every mask with one rule: see-through dots, a patch of the text colour, the picture as its mask', () => {
    const css = rule('blob:hub/1')
    expect(css.startsWith('@media screen{[data-spoiler]{')).toBe(true)
    expect(css).toContain('-webkit-text-fill-color:transparent')
    expect(css).toContain('linear-gradient(currentColor,currentColor)')
    expect(css).toContain('mask-image:url("blob:hub/1")')
    expect(css).toContain('-webkit-mask-image:url("blob:hub/1")')
    expect(css).toContain(`mask-size:${TILE_W}px ${TILE_H}px`)
    // Nothing in it runs: no animation, no transition.
    expect(css).not.toMatch(/animation|transition|@keyframes/)
  })

  it('leaves the four dots alone on paper and where the system forces its colours', () => {
    const css = rule('blob:hub/1')
    // Two blocks, both for the masks only: the dressing on a screen, and its undoing.
    expect(css.match(/@media/g)).toHaveLength(2)
    expect(css.match(/\[data-spoiler\]\{/g)).toHaveLength(2)
    const undo = css.slice(css.indexOf('@media (forced-colors:active)'))
    expect(undo).toContain('-webkit-text-fill-color:currentColor')
    expect(undo).toContain('background:none')
    expect(undo).toContain('mask-image:none')
    expect(undo).not.toContain('blob:')
  })
})

/* ------------------------------------------------------------------ the engine in a page */

type Listener = () => void

/** The page the engine runs in: what jsdom lacks, and what the tests steer. */
const page = {
  /** Idle moments asked for and not yet given. */
  idle: new Map<number, (deadline?: IdleDeadline) => void>(),
  nextIdle: 0,
  /** What the engine asked for with each wait for an idle moment (its timeout). */
  idleWaits: [] as number[],
  /** Slices that follow the last after a breath (a timer of BREATH_MS), not yet run. */
  breaths: new Map<number, () => void>(),
  nextBreath: 0,
  slices: 0,
  /** Pictures handed to the browser: their bytes by URL. */
  made: new Map<string, Uint8Array>(),
  revoked: [] as string[],
  /** Decodes asked for and not yet settled. */
  decodes: [] as { src: string; settle: (ok: boolean) => void }[],
  autoDecode: true,
  reduced: false,
  motionListeners: new Set<Listener>(),
  rules: [] as string[],
  frames: 0,
}

class FakeBlob {
  readonly bytes: Uint8Array
  readonly type: string
  constructor(parts: ArrayBuffer[], options: { type: string }) {
    this.bytes = new Uint8Array(parts[0]!)
    this.type = options.type
  }
}

class FakeImage {
  src = ''
  decode(): Promise<void> {
    if (page.autoDecode) return Promise.resolve()
    return new Promise((resolve, reject) => {
      page.decodes.push({
        src: this.src,
        settle: (ok) => (ok ? resolve() : reject(new Error('cannot read the picture'))),
      })
    })
  }
}

/**
 * Runs the engine's slices until it asks for no more; counts them. A slice comes at an idle moment
 * the browser hands out (it carries `deadline`, as `requestIdleCallback` gives one; with none, the
 * wait for an idle moment ran out) or after a breath (a timer).
 */
function idle(most = Infinity, deadline?: IdleDeadline): number {
  let given = 0
  while (given < most) {
    if (page.idle.size > 0) {
      const [handle, task] = page.idle.entries().next().value as [number, (deadline?: IdleDeadline) => void]
      page.idle.delete(handle)
      task(deadline ?? { didTimeout: true, timeRemaining: () => 0 })
    } else if (page.breaths.size > 0) {
      const [handle, task] = page.breaths.entries().next().value as [number, () => void]
      page.breaths.delete(handle)
      task()
    } else break
    given += 1
  }
  page.slices += given
  return given
}

/** Nothing of the engine is waiting to run. */
const waiting = () => page.idle.size + page.breaths.size

/** Lets the settled decodes reach the engine. */
async function settle() {
  await Promise.resolve()
  await Promise.resolve()
}

/** Every mask the test handed over: counted out after the test, so its engine goes away. */
const stops: (() => void)[] = []

/** The engine as a page loads it: a fresh module, no mask yet. */
async function engine() {
  const chunk = await import('./spoiler-engine')
  // A mask is in the page when it is counted in; the engine is not handed it (the rule finds it).
  const watchSpoiler = (el: HTMLElement) => {
    expect(el.isConnected).toBe(true)
    const stop = chunk.watchSpoiler()
    stops.push(stop)
    return stop
  }
  return { watchSpoiler }
}

function host(): HTMLElement {
  const el = document.createElement('span')
  el.setAttribute('data-spoiler', '')
  document.body.append(el)
  return el
}

const shownRule = () => page.rules.at(-1) ?? ''
const shownUrl = () => /mask-image:url\("([^"]+)"\)/.exec(shownRule())?.[1] ?? ''
const types = (url: string) => chunks(page.made.get(url)!).map((c) => c.type)

describe('in a page', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.resetModules()
    page.idle.clear()
    page.nextIdle = 0
    page.idleWaits = []
    page.breaths.clear()
    page.nextBreath = 0
    page.slices = 0
    page.made.clear()
    page.revoked = []
    page.decodes = []
    page.autoDecode = true
    page.reduced = false
    page.motionListeners.clear()
    page.rules = []
    page.frames = 0
    vi.stubGlobal('Blob', FakeBlob)
    vi.stubGlobal('Image', FakeImage)
    vi.stubGlobal('requestIdleCallback', (task: (deadline?: IdleDeadline) => void, options?: { timeout?: number }) => {
      page.nextIdle += 1
      page.idle.set(page.nextIdle, task)
      page.idleWaits.push(options?.timeout ?? 0)
      return page.nextIdle
    })
    // The breaths between slices are kept apart from the other timers, so a test runs them one by one.
    const setFake = globalThis.setTimeout
    const clearFake = globalThis.clearTimeout
    vi.stubGlobal('setTimeout', ((task: () => void, ms?: number) => {
      if (ms !== BREATH_MS) return setFake(task, ms)
      page.nextBreath -= 1
      page.breaths.set(page.nextBreath, task)
      return page.nextBreath
    }) as unknown as typeof setTimeout)
    vi.stubGlobal('clearTimeout', ((handle?: number) => {
      if (handle === undefined || !page.breaths.delete(handle)) clearFake(handle)
    }) as unknown as typeof clearTimeout)
    vi.stubGlobal('cancelIdleCallback', (handle: number) => page.idle.delete(handle))
    vi.stubGlobal('requestAnimationFrame', () => {
      page.frames += 1
      return page.frames
    })
    vi.stubGlobal('matchMedia', (query: string) => ({
      media: query,
      get matches() {
        return page.reduced
      },
      addEventListener: (_: string, listener: Listener) => page.motionListeners.add(listener),
      removeEventListener: (_: string, listener: Listener) => page.motionListeners.delete(listener),
    }))
    vi.stubGlobal('devicePixelRatio', 1)
    // A clock that moves 2 ms every time it is read: a slice of 6 ms is three frames.
    let clock = 0
    vi.spyOn(performance, 'now').mockImplementation(() => (clock += 2))
    vi.spyOn(CSS, 'supports').mockReturnValue(true)
    vi.spyOn(URL, 'createObjectURL').mockImplementation((blob) => {
      const url = `blob:hub/${page.made.size + 1}`
      page.made.set(url, (blob as unknown as FakeBlob).bytes)
      return url
    })
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation((url) => void page.revoked.push(url))
    vi.spyOn(CSSStyleSheet.prototype, 'replaceSync').mockImplementation((css) => void page.rules.push(css))
  })

  afterEach(() => {
    for (const stop of stops.splice(0)) stop()
    vi.advanceTimersByTime(GRACE_MS)
    document.adoptedStyleSheets = []
    document.head.querySelectorAll('style').forEach((style) => style.remove())
    document.documentElement.removeAttribute(DUST)
    document.body.replaceChildren()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    vi.useRealTimers()
  })

  describe('the engine', () => {
    it('makes the picture in short slices, the page in between, then shows it with one rule', async () => {
      const { watchSpoiler } = await engine()
      watchSpoiler(host())
      // Nothing yet: the work waits for an idle moment, START_MS at most.
      expect(page.idle.size).toBe(1)
      expect(page.idleWaits).toEqual([START_MS])
      expect(page.made.size).toBe(0)
      expect(document.documentElement.hasAttribute(DUST)).toBe(false)
      // No idle moment came (the wait ran out): one slice, three frames by this clock, never the
      // whole loop. The next slice follows after a breath, not after another long wait.
      idle(1)
      expect(page.made.size).toBe(0)
      expect(page.idle.size).toBe(0)
      expect(page.breaths.size).toBe(1)
      idle()
      expect(page.slices).toBe(Math.ceil(FRAMES / (SLICE_MS / 2)))
      expect(page.idleWaits).toHaveLength(1)
      expect(page.made.size).toBe(1)
      // Shown only once the browser has read it.
      expect(page.rules).toHaveLength(0)
      await settle()
      expect(page.rules).toHaveLength(1)
      expect(shownUrl()).toBe('blob:hub/1')
      expect(document.adoptedStyleSheets).toHaveLength(1)
      expect(document.documentElement.getAttribute(DUST)).toBe('moving')
      // The whole loop at this screen's pixel ratio.
      const file = chunks(page.made.get('blob:hub/1')!)
      expect(u32(file[0]!.body, 0)).toBe(TILE_W)
      expect(u32(file[0]!.body, 4)).toBe(TILE_H)
      expect(file.filter((c) => c.type === 'fcTL')).toHaveLength(FRAMES)
    })

    it('while the browser hands out idle moments, works in them, for longer at a time', async () => {
      const { watchSpoiler } = await engine()
      watchSpoiler(host())
      // 50 ms of idle time: a slice of IDLE_MS (the clock gives 2 ms a frame), the next at the next idle moment.
      expect(idle(Infinity, { didTimeout: false, timeRemaining: () => 50 })).toBe(Math.ceil(FRAMES / (IDLE_MS / 2)))
      expect(page.idleWaits).toHaveLength(Math.ceil(FRAMES / (IDLE_MS / 2)))
      await settle()
      expect(page.made.size).toBe(1)

      // An idle moment shorter than a slice is still one slice.
      page.reduced = true
      for (const listener of page.motionListeners) listener()
      page.reduced = false
      for (const listener of page.motionListeners) listener()
      expect(idle(Infinity, { didTimeout: false, timeRemaining: () => 2 })).toBe(Math.ceil(FRAMES / (SLICE_MS / 2)))
      // Breaths were never needed.
      expect(page.nextBreath).toBe(0)
    })

    it('runs nothing afterwards: no animation frame, no timer, no idle work, however many masks there are', async () => {
      const { watchSpoiler } = await engine()
      for (let i = 0; i < 200; i += 1) watchSpoiler(host())
      idle()
      await settle()
      expect(page.made.size).toBe(1)
      expect(page.rules).toHaveLength(1)
      expect(waiting()).toBe(0)
      expect(vi.getTimerCount()).toBe(0)
      await vi.advanceTimersByTimeAsync(60000)
      expect(page.frames).toBe(0)
      expect(waiting()).toBe(0)
      expect(page.made.size).toBe(1)
      expect(page.rules).toHaveLength(1)
    })

    it('touches no mask: the rule finds them', async () => {
      const { watchSpoiler } = await engine()
      const el = host()
      const before = el.outerHTML
      watchSpoiler(el)
      idle()
      await settle()
      expect(el.outerHTML).toBe(before)
    })

    it('with reduced motion shows one still picture, and follows the setting when it changes', async () => {
      page.reduced = true
      const { watchSpoiler } = await engine()
      watchSpoiler(host())
      expect(idle()).toBe(1)
      await settle()
      expect(document.documentElement.getAttribute(DUST)).toBe('still')
      expect(types(shownUrl())).toEqual(['IHDR', 'PLTE', 'tRNS', 'IDAT', 'IEND'])

      page.reduced = false
      for (const listener of page.motionListeners) listener()
      idle()
      await settle()
      expect(document.documentElement.getAttribute(DUST)).toBe('moving')
      expect(shownUrl()).toBe('blob:hub/2')
      expect(types('blob:hub/2')).toContain('acTL')
      // The same sheet with the new picture; the old picture is given back.
      expect(document.adoptedStyleSheets).toHaveLength(1)
      expect(page.revoked).toEqual(['blob:hub/1'])
    })

    it('makes the picture again when the pixel ratio changes, and only then', async () => {
      const { watchSpoiler } = await engine()
      watchSpoiler(host())
      idle()
      await settle()
      window.dispatchEvent(new Event('resize'))
      expect(waiting()).toBe(0)

      vi.stubGlobal('devicePixelRatio', 3)
      window.dispatchEvent(new Event('resize'))
      idle()
      await settle()
      // A 3× phone gets the 2× picture.
      const file = chunks(page.made.get(shownUrl())!)
      expect(u32(file[0]!.body, 0)).toBe(TILE_W * 2)
      expect(u32(file[0]!.body, 4)).toBe(TILE_H * 2)
      expect(page.revoked).toEqual(['blob:hub/1'])
    })

    it('drops a picture that a newer one has overtaken', async () => {
      page.autoDecode = false
      const { watchSpoiler } = await engine()
      watchSpoiler(host())
      idle()
      // The first picture is still being read when the setting changes.
      page.reduced = true
      for (const listener of page.motionListeners) listener()
      idle()
      expect(page.decodes.map((d) => d.src)).toEqual(['blob:hub/1', 'blob:hub/2'])
      page.decodes[1]!.settle(true)
      page.decodes[0]!.settle(true)
      await settle()
      expect(shownUrl()).toBe('blob:hub/2')
      expect(page.rules).toHaveLength(1)
      expect(page.revoked).toEqual(['blob:hub/1'])
      expect(document.documentElement.getAttribute(DUST)).toBe('still')
    })

    it('leaves the still dots alone when the browser cannot read the picture', async () => {
      page.autoDecode = false
      const { watchSpoiler } = await engine()
      watchSpoiler(host())
      idle()
      page.decodes[0]!.settle(false)
      await settle()
      expect(page.rules).toHaveLength(0)
      expect(document.adoptedStyleSheets).toHaveLength(0)
      expect(document.documentElement.hasAttribute(DUST)).toBe(false)
      expect(page.revoked).toEqual(['blob:hub/1'])
    })

    it('does nothing in a browser that cannot show a picture as a mask', async () => {
      vi.mocked(CSS.supports).mockReturnValue(false)
      const { watchSpoiler } = await engine()
      watchSpoiler(host())
      expect(waiting()).toBe(0)
      expect(page.made.size).toBe(0)
    })

    it('uses a style element where the browser has no sheets of its own', async () => {
      vi.stubGlobal('CSSStyleSheet', undefined)
      const { watchSpoiler } = await engine()
      const stop = watchSpoiler(host())
      idle()
      await settle()
      const style = document.head.querySelector('style')
      expect(style?.textContent).toBe(rule('blob:hub/1'))
      expect(document.documentElement.getAttribute(DUST)).toBe('moving')
      stop()
      await vi.advanceTimersByTimeAsync(GRACE_MS)
      expect(document.head.querySelector('style')).toBeNull()
    })
  })

  describe('the engine and its masks', () => {
    it('goes away a moment after the last mask: no rule, no picture, no listener', async () => {
      const removed = vi.spyOn(window, 'removeEventListener')
      const { watchSpoiler } = await engine()
      const first = watchSpoiler(host())
      const second = watchSpoiler(host())
      idle()
      await settle()
      first()
      await vi.advanceTimersByTimeAsync(GRACE_MS * 2)
      // One mask is left: everything stays.
      expect(document.documentElement.getAttribute(DUST)).toBe('moving')
      second()
      // Counted out once only.
      second()
      await vi.advanceTimersByTimeAsync(GRACE_MS - 1)
      expect(document.adoptedStyleSheets).toHaveLength(1)
      await vi.advanceTimersByTimeAsync(1)
      expect(document.adoptedStyleSheets).toHaveLength(0)
      expect(document.documentElement.hasAttribute(DUST)).toBe(false)
      expect(page.revoked).toEqual(['blob:hub/1'])
      expect(page.motionListeners.size).toBe(0)
      expect(removed.mock.calls.some(([type]) => type === 'resize')).toBe(true)
      expect(vi.getTimerCount()).toBe(0)
    })

    it('keeps the picture over a change of page or a revealed value: a mask within the grace finds it there', async () => {
      const { watchSpoiler } = await engine()
      const stop = watchSpoiler(host())
      idle()
      await settle()
      stop()
      await vi.advanceTimersByTimeAsync(3000)
      watchSpoiler(host())
      await vi.advanceTimersByTimeAsync(GRACE_MS * 2)
      expect(page.made.size).toBe(1)
      expect(page.revoked).toEqual([])
      expect(document.documentElement.getAttribute(DUST)).toBe('moving')
      expect(waiting()).toBe(0)
    })

    it('starts again from nothing after it went away', async () => {
      const { watchSpoiler } = await engine()
      const stop = watchSpoiler(host())
      idle()
      await settle()
      stop()
      await vi.advanceTimersByTimeAsync(GRACE_MS)
      watchSpoiler(host())
      idle()
      await settle()
      expect(shownUrl()).toBe('blob:hub/2')
      expect(document.adoptedStyleSheets).toHaveLength(1)
      expect(document.documentElement.getAttribute(DUST)).toBe('moving')
    })

    it('stops the work when the masks go before the picture is made, or before it is read', async () => {
      page.autoDecode = false
      const { watchSpoiler } = await engine()
      let stop = watchSpoiler(host())
      idle(2)
      stop()
      await vi.advanceTimersByTimeAsync(GRACE_MS)
      expect(waiting()).toBe(0)
      expect(page.made.size).toBe(0)

      stop = watchSpoiler(host())
      idle()
      expect(page.decodes).toHaveLength(1)
      stop()
      await vi.advanceTimersByTimeAsync(GRACE_MS)
      page.decodes[0]!.settle(true)
      await settle()
      expect(page.rules).toHaveLength(0)
      expect(page.revoked).toEqual(['blob:hub/1'])
      expect(document.documentElement.hasAttribute(DUST)).toBe(false)
    })
  })
})
