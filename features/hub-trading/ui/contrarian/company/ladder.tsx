// The value ladder: a module composite, the first sheet of the company page. A
// horizontal price scale from below the stop to above the 5-year high with every level marked and
// labelled; the price a dot with its own label; the buy zone and the stretch from the near target to the
// sell point as `surface-2` bands. It states no good or bad: no state or chart colour. Labels never
// overlap: each goes to the first of four lanes (near above, near below, far above, far below) with
// room, measured in the page's font. Under 768 it is the vertical list of the levels, sorted by price.
import { Button, Icon, Sheet, SheetSection, Skeleton, cn, useIsPhone } from '@homehub/sdk'
import { useEffect, useLayoutEffect, useReducer, useRef, useState, type RefObject } from 'react'
import { price } from '../format'
import type { CompanyDetail } from '../types'
import { notValuedSentence, plain } from '../words'

export const LADDER_HEIGHT = 168

export type Mark = { key: string; label: string; value: number; strong?: boolean; now?: boolean }

/** The levels of the ladder, sorted by price (the current price among them). */
export function ladderMarks(d: CompanyDetail): Mark[] {
  const l = d.levels
  const valued = isValued(d)
  // not held: the stop a buy now would get (the same as "Plan a buy" shows)
  const stop = d.position?.plan?.stop ?? l.stop ?? d.plan_preview?.stop ?? null
  const raw: [string, string, number | null, boolean?][] = valued
    ? [
        ['stop', 'Stop', stop],
        ['buy', 'Buy price', l.buy_price],
        ['cons', 'Conservative value', l.fair_cons],
        ['near', 'Near target', l.near_target],
        ['sell', 'Sell point', l.sell_point, true],
        ['high', '5-year high', l.high_5y],
      ]
    : [['stop', 'Stop', stop]]
  const marks: Mark[] = raw.filter((r): r is [string, string, number, boolean?] => r[2] !== null).map(([key, label, value, strong]) => ({ key, label, value, strong }))
  if (d.price) marks.push({ key: 'now', label: 'Now', value: d.price.value, now: true })
  return marks.sort((a, b) => a.value - b.value)
}

export function isValued(d: CompanyDetail): boolean {
  return (d.valuation.status === 'valued' || d.valuation.status === 'manual') && d.levels.sell_point !== null
}

/** The sentence of the scale's `role="img"`: every level and the price. */
export function ladderSentence(d: CompanyDetail, marks: Mark[]): string {
  const cur = d.company.currency
  const parts = marks.filter((m) => !m.now).map((m) => `${m.label} ${price(m.value, cur)}`)
  const now = d.price ? `The price is ${price(d.price.value, cur)}` : 'No price yet'
  return `${now}. ${parts.length ? `Levels: ${parts.join(', ')}.` : ''}`.trim()
}

/* ------------------------------------------------------------ label widths */

const LANE_Y = [20, 0, 64, 84] // px from the top of the scale area: near above, far above, near below, far below
const TRACK_Y = 50
/** A 12px character of Inter was about 6.6px wide: the width where the font cannot be measured (tests). */
const CHAR = 6.6
/** The flag icon before "Sell point" and its gap. */
const FLAG = 20

/** The page's font family, read from the ladder once it is in the page; null until then. */
let font: string | null = null
const widths = new Map<string, number>()
let canvas: OffscreenCanvasRenderingContext2D | null | undefined

/** The width of `text` in 12px of the page's font (semibold for the strong labels), cached. */
function textWidth(text: string, strong: boolean): number | null {
  if (!font) return null
  if (canvas === undefined) canvas = typeof OffscreenCanvas === 'undefined' ? null : new OffscreenCanvas(1, 1).getContext('2d')
  if (!canvas) return null
  const key = `${strong ? 600 : 400}|${text}`
  let w = widths.get(key)
  if (w === undefined) {
    canvas.font = `${strong ? 600 : 400} 12px ${font}`
    w = canvas.measureText(text).width
    widths.set(key, w)
  }
  return w
}

/** Reads the page's font from `box` and measures again once the web fonts have loaded. */
function useLabelFont(box: RefObject<HTMLElement | null>) {
  const [, again] = useReducer((n: number) => n + 1, 0)
  useLayoutEffect(() => {
    const family = box.current ? getComputedStyle(box.current).fontFamily : ''
    if (family && family !== font) {
      font = family
      widths.clear()
      again()
    }
  }, [box])
  useEffect(() => {
    let live = true
    void document.fonts?.ready.then(() => {
      if (!live) return
      widths.clear()
      again()
    })
    return () => {
      live = false
    }
  }, [])
}

type Placed = Mark & { x: number; lane: number; left: number; w: number }

/** Lane per label so that no two overlap; `width` is the scale's width in px. */
export function placeLabels(marks: Mark[], lo: number, hi: number, width: number): Placed[] {
  const span = hi - lo || 1
  const ends = [-Infinity, -Infinity, -Infinity, -Infinity]
  return marks.map((m) => {
    const x = ((m.value - lo) / span) * width
    const words = m.now ? 'Now' : m.label
    const value = `$${m.value.toFixed(2)}`
    const strong = Boolean(m.now || m.strong)
    const a = textWidth(words, strong)
    const b = textWidth(value, strong)
    const measured = a === null || b === null ? `${words} ${value}`.length * CHAR : a + 4 + b
    const w = measured + (m.key === 'sell' ? FLAG : 0) + 8
    const left = Math.max(0, Math.min(width - w, x - w / 2))
    // the price prefers the near-below lane, the levels the near-above one
    const order = m.now ? [2, 0, 3, 1] : [0, 2, 1, 3]
    const lane = order.find((k) => (ends[k] ?? 0) + 4 <= left) ?? order.reduce((p, q) => ((ends[p] ?? 0) <= (ends[q] ?? 0) ? p : q))
    ends[lane] = left + w
    return { ...m, x, lane, left, w }
  })
}

/** The width of an element in px, kept up to date; `fallback` until it is measured (and in tests). */
function useWidth(ref: RefObject<HTMLElement | null>, fallback: number): number {
  const [width, setWidth] = useState(0)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    if (el.clientWidth > 0) setWidth(el.clientWidth)
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width ?? 0
      if (w > 0) setWidth(w)
    })
    observer.observe(el)
    return () => observer.disconnect()
  }, [ref])
  return width > 0 ? width : fallback
}

/* ------------------------------------------------------------------ parts */

function SellLabel() {
  return (
    <span className="inline-flex items-center gap-1">
      <Icon name="flag" size={16} />
      Sell point
    </span>
  )
}

/** The levels as a list: for screen readers on desktop, the visible ladder on a phone. */
function Levels({ marks, currency, visible }: { marks: Mark[]; currency: string; visible: boolean }) {
  if (!visible) {
    return (
      <ul className="sr-only" aria-label="Levels">
        {marks.map((m) => (
          <li key={m.key}>
            {m.now ? 'Current price' : m.label}: {price(m.value, currency)}
          </li>
        ))}
      </ul>
    )
  }
  const down = [...marks].reverse()
  return (
    <ul aria-label="Levels" className="flex flex-col divide-y divide-line" data-testid="ladder-list">
      {down.map((m) => {
        const strong = m.now || m.strong
        return (
          <li key={m.key} className={cn('flex min-h-11 items-center justify-between gap-3 text-body tabular-nums', m.now && '-mx-2 rounded-lg bg-surface-2 px-2')}>
            <span className={cn('inline-flex items-center gap-2', strong ? 'font-semibold text-fg' : 'text-fg-2')}>
              {m.now ? <span aria-hidden="true" className="size-2.5 rounded-full bg-fg" /> : null}
              {m.key === 'sell' ? <SellLabel /> : m.now ? 'Now' : m.label}
            </span>
            <span className={cn('text-fg', strong && 'font-semibold')}>{price(m.value, currency)}</span>
          </li>
        )
      })}
    </ul>
  )
}

function Scale({ d, marks }: { d: CompanyDetail; marks: Mark[] }) {
  const box = useRef<HTMLDivElement>(null)
  const width = useWidth(box, 800)
  useLabelFont(box)
  const cur = d.company.currency
  const values = marks.map((m) => m.value)
  const min = Math.min(...values)
  const max = Math.max(...values)
  const pad = (max - min || max || 1) * 0.06
  const lo = Math.max(0, min - pad)
  const hi = max + pad
  const at = (v: number) => ((v - lo) / (hi - lo || 1)) * 100
  const placed = placeLabels(marks, lo, hi, width)
  const l = d.levels
  const valued = isValued(d)
  return (
    <div ref={box} role="img" aria-label={ladderSentence(d, marks)} className="relative h-[100px] w-full shrink-0" data-testid="ladder-scale">
      {/* the two bands: the buy zone, and the near target to the sell point */}
      {valued && l.buy_price !== null && (
        <div aria-hidden="true" className="absolute h-3 rounded-l-full bg-surface-2" style={{ left: 0, width: `${at(l.buy_price)}%`, top: TRACK_Y - 6 }} />
      )}
      {valued && l.near_target !== null && l.sell_point !== null && (
        <div aria-hidden="true" className="absolute h-3 bg-surface-2" style={{ left: `${at(l.near_target)}%`, width: `${at(l.sell_point) - at(l.near_target)}%`, top: TRACK_Y - 6 }} />
      )}
      <div aria-hidden="true" className="absolute inset-x-0 h-0.5 rounded-full bg-line-strong" style={{ top: TRACK_Y - 1 }} />
      {placed.map((m) => {
        const above = m.lane <= 1
        const labelTop = LANE_Y[m.lane] ?? 0
        const strong = m.now || m.strong
        return (
          <div key={m.key} aria-hidden="true" data-mark={m.key}>
            {m.now ? (
              <div className="absolute size-[18px] -translate-x-1/2 rounded-full border-2 border-surface bg-fg" style={{ left: m.x, top: TRACK_Y - 9 }} />
            ) : (
              <div className={cn('absolute -translate-x-1/2', m.strong ? 'h-5 w-[3px] bg-fg' : 'h-3.5 w-0.5 bg-fg-2')} style={{ left: m.x, top: TRACK_Y - (m.strong ? 10 : 7) }} />
            )}
            {/* a thin leader from a far lane to its mark */}
            {(m.lane === 1 || m.lane === 3) && (
              <div className="absolute w-px bg-line" style={{ left: m.x, top: above ? labelTop + 16 : TRACK_Y + 10, height: above ? TRACK_Y - 10 - (labelTop + 16) : labelTop - TRACK_Y - 10 }} />
            )}
            <div
              className="absolute flex h-4 items-center justify-center gap-1 text-micro whitespace-nowrap tabular-nums"
              style={{ left: m.left, top: labelTop, width: m.w }}
              data-testid={`ladder-label-${m.key}`}
              data-lane={m.lane}
            >
              <span className={strong ? 'font-semibold text-fg' : 'text-fg-2'}>{m.key === 'sell' ? <SellLabel /> : m.now ? 'Now' : m.label}</span>
              <span className={cn('text-fg', strong && 'font-semibold')}>{price(m.value, cur)}</span>
            </div>
          </div>
        )
      })}
    </div>
  )
}

function NotValued({ d, onSetByHand }: { d: CompanyDetail; onSetByHand: () => void }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
      <p className="text-meta text-fg-2" data-testid="not-valued">
        {notValuedSentence(d.valuation.missing, d.valuation.status)}
      </p>
      <Button variant="secondary" size="sm" onClick={onSetByHand}>
        Set fair values by hand
      </Button>
    </div>
  )
}

/** The first sheet of the company page: the value ladder, 168px high from 768. */
export function Ladder({ d, onSetByHand }: { d: CompanyDetail; onSetByHand: () => void }) {
  const phone = useIsPhone()
  const marks = ladderMarks(d)
  const cur = d.company.currency
  const valued = isValued(d)
  return (
    <Sheet>
      <SheetSection title="Value ladder" data-block="">
        <div data-testid="ladder" className={cn('flex min-w-0 flex-col gap-3', !phone && 'h-[168px] justify-center')}>
          {marks.length === 0 ? (
            <p className="text-body text-fg-2">No price and no levels yet.</p>
          ) : phone ? (
            <Levels marks={marks} currency={cur} visible />
          ) : (
            <>
              <Scale d={d} marks={marks} />
              <Levels marks={marks} currency={cur} visible={false} />
            </>
          )}
          {valued ? (
            d.implied_sentence ? <p className="text-meta text-fg-2 md:truncate">{plain(d.implied_sentence)}</p> : null
          ) : (
            <NotValued d={d} onSetByHand={onSetByHand} />
          )}
        </div>
      </SheetSection>
    </Sheet>
  )
}

/** The ladder's place while the company loads: the same height, so nothing moves when it comes. */
export function LadderSkeleton() {
  const phone = useIsPhone()
  return (
    <Sheet>
      <SheetSection title="Value ladder" data-block="">
        <Skeleton data-first-load="" data-testid="ladder-skeleton" className={phone ? 'h-[300px]' : 'h-[168px]'} />
      </SheetSection>
    </Sheet>
  )
}
