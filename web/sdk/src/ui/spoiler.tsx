import * as React from 'react'
import { cn } from './cn'

/*
 * Present mode's mask: four dots, and in a browser the moving dots of
 * `spoiler-engine.ts` over them. The engine is a chunk of its own, asked for by the first mask on a
 * page: while the mode is off nothing of it is downloaded or run.
 */

type Watch = (host: HTMLElement) => () => void

let watch: Watch | undefined
/** Masks mounted while the engine is on its way. */
let waiting: Set<HTMLElement> | undefined
const stops = new WeakMap<HTMLElement, () => void>()
const none = () => {}

function watchMask(host: HTMLElement): () => void {
  // The engine checks its picture with `Image.decode` before it shows it. Where that is missing
  // (a test page, a very old browser) the mask is its four still dots and nothing is loaded.
  if (typeof Image !== 'function' || typeof Image.prototype.decode !== 'function') return none
  if (watch) return watch(host)
  if (!waiting) {
    waiting = new Set()
    const load = () =>
      import('./spoiler-engine').then(
        (engine) => {
          watch = engine.watchSpoiler
          for (const el of waiting ?? []) stops.set(el, watch(el))
          waiting = undefined
        },
        // The chunk did not arrive (offline, a deploy in between): the dots stay still on this visit.
        () => {
          watch = () => none
          waiting = undefined
        },
      )
    // In an idle moment: a page that opens with the mode on renders its content first. Not for long:
    // right after a key press a browser may hand out no idle moment at all, and the chunk is small.
    if (typeof requestIdleCallback === 'function') requestIdleCallback(load, { timeout: 150 })
    else setTimeout(load, 1)
  }
  waiting.add(host)
  return () => {
    if (waiting?.delete(host)) return
    stops.get(host)?.()
    stops.delete(host)
  }
}

/** The engine's picture is a tile of this size in CSS px (`TILE_W`, `TILE_H` there). */
const TILE = [192, 48] as const
let born = 0

/**
 * The next mask's window of the picture. The steps are the R2 sequence, which spreads neighbours far
 * apart: two amounts next to each other never show the same dots. Whole pixels, so the dots stay sharp.
 */
function place(): string {
  born += 1
  const x = Math.round(((0.5 + born * 0.7548776662466927) % 1) * TILE[0])
  const y = Math.round(((0.5 + born * 0.5698402909980532) % 1) * TILE[1])
  return `-${x}px -${y}px`
}

/**
 * What a hidden value looks like: "••••", the same width for every value, so a balance does not hint
 * at its size. Once the engine has made its picture, one style rule turns the four dots of every
 * mask (`data-spoiler`) see-through and lays the moving dots over them, in the mask's own text
 * colour; the mask brings its window of the picture with it, so the engine touches no mask.
 * Kit-internal: modules use `Private`, `Money` and `private` fields.
 */
export function Mask({ className }: { className?: string }) {
  const ref = React.useRef<HTMLSpanElement>(null)
  const [at] = React.useState(place)
  React.useLayoutEffect(() => (ref.current ? watchMask(ref.current) : undefined), [])
  return (
    <span ref={ref} aria-hidden="true" data-spoiler="" className={cn('inline-block whitespace-nowrap', className)} style={{ maskPosition: at, WebkitMaskPosition: at }}>
      ••••
    </span>
  )
}
