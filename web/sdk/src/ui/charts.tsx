import * as React from 'react'
import { usePresentMode } from '../present'
import { Button, focusRing } from './actions'
import { cn } from './cn'
import { HeadingLevelContext } from './context'
import { NoRevealContext, Private, ScreenReaderTable, Table, TBody, TD, TH, THead, TR } from './data'
import { ErrorState, Skeleton } from './feedback'
import { formatNumber } from './format'
import { useIsPhone } from './hooks'
import { Icon } from './icons'
import { Mask } from './spoiler'
import { MARK, useStateLook, type StateName, type Tone } from './states'

/*
 * Charts and numbers: hand-drawn SVG with the Hub's tokens, no chart library.
 * Ported from Budget's month chart: a role="img" plot named by its frame, hit areas the full height of
 * the plot, a tooltip on hover and on keyboard focus, and a table twin in the frame.
 * - The plot is measured and drawn at 1:1 in CSS pixels (its viewBox is its own width), so text stays
 *   12px at every width; tick labels thin out instead of colliding.
 * - Marks (7.3): columns and bars at most 24px, 4px rounded at the data end and square at the baseline,
 *   2px of surface between neighbours; lines 2px; points 8px with a 2px surface ring.
 * - Nothing moves on load and nothing moves by itself.
 */

/* ---------- Colours ---------- */

const VIZ_NAMES = [
  'viz-1',
  'viz-2',
  'viz-3',
  'viz-4',
  'viz-5',
  'viz-6',
  'viz-7',
  'viz-8',
  'viz-other',
  'viz-seq-1',
  'viz-seq-2',
  'viz-seq-3',
  'viz-seq-4',
  'viz-seq-5',
  'viz-in-1',
  'viz-in-2',
  'viz-in-3',
] as const

/**
 * A chart colour token by name: `viz-1` to `viz-8` in their fixed order, `viz-other`
 * for the rest, `viz-seq-1` to `viz-seq-5` for ordered steps, `viz-in-1` to `viz-in-3` for Budget's
 * income sources. A series keeps its name when a filter hides another one.
 */
export type VizName = (typeof VIZ_NAMES)[number]

/** A colour made by `vizColor()`: a token, or a token dimmed over the sheet. */
export type VizColor = string & { readonly __vizColor: true }

/** What a series, a part or a row takes as its colour. */
export type ChartColor = VizName | VizColor

const isVizName = (color: string): color is VizName => (VIZ_NAMES as readonly string[]).includes(color)

/** The strength of the columns that are not chosen (7.3). */
const DIM = 0.45

function mix(css: string, strength: number): string {
  const share = Math.round(Math.min(Math.max(strength, 0), 1) * 100)
  return `color-mix(in oklab, ${css} ${share}%, var(--surface))`
}

/**
 * The one helper that dims a series colour: `vizColor('viz-2', { strength: 0.45 })` is
 * the same colour at 45% over `surface`. At full strength it is the token alone. `'other'` is `viz-other`.
 * A module never mixes a chart colour itself.
 */
export function vizColor(name: VizName | 'other', { strength = 1 }: { strength?: number } = {}): VizColor {
  const token = `var(--${name === 'other' ? 'viz-other' : name})`
  return (strength >= 1 ? token : mix(token, strength)) as VizColor
}

function paint(color: ChartColor | undefined): string {
  if (!color) return 'var(--viz-1)'
  return isVizName(color) ? `var(--${color})` : color
}

/** A state or a tone drawn as a mark (a part of a stacked bar, a rank bar). */
const TONE_FILL: Record<Tone, string> = {
  neutral: 'var(--fg-3)',
  accent: 'var(--accent)',
  in: 'var(--in)',
  warn: 'var(--warn)',
  out: 'var(--out)',
}

/* ---------- Marks: how a module puts its hooks on the drawn elements ---------- */

/** Which element is being drawn. */
export type MarkKind = 'column' | 'bar' | 'row' | 'segment' | 'point' | 'line' | 'reference' | 'label' | 'tick' | 'legend' | 'tooltip' | 'readout'

export type Mark<D = unknown> = {
  kind: MarkKind
  /** The series key; for a part, a row or a legend entry its `id`. */
  series?: string
  /** The datum, point, row, part or reference the element shows. */
  datum?: D
  index?: number
  /** For a `tick`: its axis. */
  axis?: 'x' | 'y'
  /** For a `tick`: the number on the value axis, the text on the other one. */
  value?: number | string
}

/** The attributes `markProps` may add: an `id`, `data-*` and `aria-*`. */
export type MarkAttributes = { id?: string } & { [key: `data-${string}`]: string | number | boolean | undefined } & {
  [key: `aria-${string}`]: string | number | boolean | undefined
}

/** `markProps={(mark) => attributes}`: the attributes land on the element `mark` describes. */
export type MarkProps<D = unknown> = (mark: Mark<D>) => MarkAttributes | null | undefined

type Hooks = { id?: string } & { [key: `data-${string}`]: string | number | boolean | undefined } & React.AriaAttributes

function marks<D>(markProps: MarkProps<D> | undefined): (mark: Mark<D>) => MarkAttributes {
  return (mark) => markProps?.(mark) ?? {}
}

/* ---------- Present mode and names ---------- */

const MASK = '••••'

type FrameInfo = { private: boolean; titleId: string; captionId?: string }

/** What `ChartFrame` tells the chart inside it: its title, its caption, and whether its numbers are private. */
const ChartFrameContext = React.createContext<FrameInfo | null>(null)

/** A chart's own `private` wins; otherwise its frame's. While Present mode is on, private values hide. */
function useChartText(own: boolean | undefined) {
  const frame = React.useContext(ChartFrameContext)
  const present = usePresentMode()
  const isPrivate = own ?? frame?.private ?? false
  const hidden = isPrivate && present.on
  return {
    frame,
    hidden,
    /** A value inside a string (a name, an SVG label, a tooltip line). */
    text: (value: string) => (hidden ? MASK : value),
    /** A value on a line of HTML that nobody can press (a tooltip): the mask with its dots, or the value. */
    shown: (value: string): React.ReactNode => (hidden ? <Mask /> : value),
    /** A value drawn as HTML text. */
    node: (value: string): React.ReactNode => (isPrivate ? <Private>{value}</Private> : value),
  }
}

/** The plot's name: its own `aria-label`, else its frame's title, else the series it draws. The frame's caption describes it. */
function plotName(frame: FrameInfo | null, label: string | undefined, fallback: string) {
  const describedBy = frame?.captionId
  if (label) return { 'aria-label': label, 'aria-describedby': describedBy }
  if (frame) return { 'aria-labelledby': frame.titleId, 'aria-describedby': describedBy }
  return { 'aria-label': fallback }
}

/** How a value reads when the module gives no `formatValue`. */
function plainValue(value: number): string {
  const decimals = Number.isInteger(value) ? 0 : Math.min(2, (String(value).split('.')[1] ?? '').length)
  return formatNumber(value, { digits: decimals })
}

/** `formatLabel(key, 'short')` is an axis label ("Dec", "12 mo"); `'long'` is for the tooltip, readout and names ("December 2026"). */
export type LabelForm = 'short' | 'long'

/* ---------- Geometry ---------- */

/** Room above the plot for the top tick label. */
const PAD = 8
/** The band under the plot for the axis labels. */
const AXIS = 24
/** The surface gap between neighbouring marks. */
const GAP = 2
/** A 12px figure is about 7px wide. */
const CHAR = 7
const textWidth = (text: string) => text.length * CHAR

/** 200px tall from `md` up, 140px on a phone (7.4), unless the chart is given its own height. */
function usePlotHeight(own: number | undefined): number {
  const phone = useIsPhone()
  return own ?? (phone ? 140 : 200)
}

/**
 * The width of a plot, measured, so it is drawn at 1:1. Until the first measure (and in a unit test,
 * which has no ResizeObserver) it is `fallback`, and the viewBox scales to the box.
 */
function useWidth(fallback: number): [(node: HTMLDivElement | null) => void, number] {
  const [node, setNode] = React.useState<HTMLDivElement | null>(null)
  const [width, setWidth] = React.useState(0)
  React.useEffect(() => {
    if (!node || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver((entries) => {
      const measured = entries[0]?.contentRect.width ?? 0
      if (measured > 0) setWidth(measured)
    })
    observer.observe(node)
    return () => observer.disconnect()
  }, [node])
  return [setNode, width > 0 ? width : fallback]
}

/** Three or four round gridline values (7.3). With `zero` they include 0, as columns and bars always do. */
function niceTicks(min: number, max: number, zero: boolean): number[] {
  let lo = zero ? Math.min(0, min) : min
  let hi = zero ? Math.max(0, max) : max
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return [0]
  if (hi === lo) {
    if (zero) return [lo]
    const pad = Math.abs(lo) * 0.05 || 1
    lo -= pad
    hi += pad
  }
  const raw = (hi - lo) / 3
  const magnitude = 10 ** Math.floor(Math.log10(raw))
  const step = ([1, 2, 2.5, 5, 10].find((m) => m * magnitude >= raw * (1 - 1e-9)) ?? 10) * magnitude
  const ticks: number[] = []
  for (let k = Math.floor(lo / step + 1e-9); k <= Math.ceil(hi / step - 1e-9); k++) ticks.push(Number((k * step).toPrecision(12)))
  return ticks
}

type Candidate = { index: number; x: number; text: string }
type Placed = Candidate & { cx: number; from: number; to: number }

/**
 * Which axis labels fit: each is kept inside the plot's box, and a label that would come closer than
 * 6px to one already kept is left out. The chosen one goes first, then from the right (the newest).
 */
function fitLabels(labels: Candidate[], width: number, chosen?: number): Placed[] {
  const placed = labels.map((label) => {
    const w = textWidth(label.text)
    const cx = Math.min(Math.max(label.x, w / 2), Math.max(w / 2, width - w / 2))
    return { ...label, cx, from: cx - w / 2, to: cx + w / 2 }
  })
  const order = [...placed].sort((a, b) => Number(b.index === chosen) - Number(a.index === chosen) || b.x - a.x)
  const kept: Placed[] = []
  for (const p of order) if (kept.every((k) => p.to + 6 <= k.from || p.from >= k.to + 6)) kept.push(p)
  return kept.sort((a, b) => a.x - b.x)
}

/** Direct labels at least `gap` apart, in their order from the top; a stack pushed past the bottom moves up. */
function spreadLabels(ys: number[], gap: number, top: number, bottom: number): number[] {
  const order = ys.map((y, i) => ({ y, i })).sort((a, b) => a.y - b.y)
  const out = ys.slice()
  let last = -Infinity
  for (const o of order) {
    const y = Math.max(o.y, last + gap, top)
    out[o.i] = y
    last = y
  }
  const over = Math.max(0, last - bottom)
  return over > 0 ? out.map((y) => y - over) : out
}

const round = (n: number) => Math.round(n * 100) / 100

/** A column with a 4px rounded data end and a square foot on the baseline, up or down. */
function columnPath(x: number, base: number, end: number, w: number, rounded = true): string {
  const h = Math.abs(base - end)
  if (h < 0.5 || w <= 0) return ''
  const r = rounded ? Math.min(4, h, w / 2) : 0
  const [x0, x1, b, e] = [round(x), round(x + w), round(base), round(end)]
  if (end < base) return `M${x0},${b}V${round(end + r)}Q${x0},${e} ${round(x + r)},${e}H${round(x + w - r)}Q${x1},${e} ${x1},${round(end + r)}V${b}Z`
  return `M${x0},${b}V${round(end - r)}Q${x0},${e} ${round(x + r)},${e}H${round(x + w - r)}Q${x1},${e} ${x1},${round(end - r)}V${b}Z`
}

/* ---------- The hover and focus layer ---------- */

/**
 * One tab stop for a chart's marks: the arrow keys move along them and skip the ones that cannot be
 * used, Home and End go to the ends. Tabbing back in lands on the mark used last.
 */
function useRoving(count: number, usable: (index: number) => boolean, preferred: number) {
  const items = React.useRef<(HTMLElement | null)[]>([])
  const [cursor, setCursor] = React.useState<number | null>(null)
  const ok = (i: number) => i >= 0 && i < count && usable(i)
  const next = (from: number, step: 1 | -1): number | null => {
    for (let i = from + step; i >= 0 && i < count; i += step) if (ok(i)) return i
    return null
  }
  const lastUsable = next(count, -1)
  const stop = cursor !== null && ok(cursor) ? cursor : ok(preferred) ? preferred : (lastUsable ?? -1)
  const move = (event: React.KeyboardEvent<HTMLElement>, from: number) => {
    const key = event.key
    const to =
      key === 'ArrowRight' || key === 'ArrowDown'
        ? next(from, 1)
        : key === 'ArrowLeft' || key === 'ArrowUp'
          ? next(from, -1)
          : key === 'Home'
            ? next(-1, 1)
            : key === 'End'
              ? next(count, -1)
              : undefined
    if (to === undefined) return
    event.preventDefault()
    if (to === null) return
    setCursor(to)
    items.current[to]?.focus()
  }
  const hitRef = (i: number) => (el: HTMLElement | null) => {
    items.current[i] = el
  }
  return { stop, move, hitRef, setCursor }
}

type HitProps = Omit<React.HTMLAttributes<HTMLElement>, 'role'> &
  MarkAttributes & {
    /** A button that picks (with `aria-pressed`); otherwise a focusable picture with a name. */
    selectable: boolean
    pressed?: boolean
    disabled?: boolean
    hitRef: (el: HTMLElement | null) => void
  }

/** The hit area of one mark: bigger than the mark, named with its label and values. */
function Hit({ selectable, pressed, disabled, hitRef, ...props }: HitProps) {
  return selectable ? (
    <button ref={hitRef} type="button" aria-pressed={pressed} aria-disabled={disabled || undefined} {...props} />
  ) : (
    <div ref={hitRef} role="img" {...props} />
  )
}

type TipRow = { key: string; label: string; value: string; color?: string }

/** The tooltip: the label, then each value before its series. It repeats the mark's name, so screen readers skip it. */
function ChartTip({ left, top, title, rows, hooks }: { left: number; top?: number; title: string; rows: TipRow[]; hooks: MarkAttributes }) {
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute z-10 w-48 animate-fade-in rounded-md bg-surface px-2 py-1.5 text-meta text-fg shadow-elev-2"
      style={{ left, top: top ?? 0 }}
      {...hooks}
    >
      <p className="text-fg-2">{title}</p>
      {rows.map((row) => (
        <p key={row.key} className="flex items-center gap-1.5">
          {row.color ? <span className="h-0.5 w-3 shrink-0 rounded-full" style={{ background: row.color }} /> : null}
          <span className="font-semibold whitespace-nowrap tabular-nums">{row.value === MASK ? <Mask /> : row.value}</span>
          {row.label ? <span className="min-w-0 truncate text-fg-2">{row.label}</span> : null}
        </p>
      ))}
    </div>
  )
}

const tipLeft = (x: number, width: number) => Math.min(Math.max(0, x - 96), Math.max(0, width - 192))

/* ---------- Legend ---------- */

export type LegendItem = {
  /** The series or part it names; `markProps` gets it as `series`. */
  id?: string
  label: React.ReactNode
  color?: ChartColor
  /** A part that is a state: the state's icon in its colour. */
  state?: StateName
  tone?: 'accent' | 'neutral'
  /** Planned or held back: an outline in `fg-3`. */
  outline?: boolean
  /** A reference line: a short dashed line. */
  dash?: boolean
  /** How the key mirrors the mark: a box for columns, bars and parts (the default), a line, or a dot for points. */
  shape?: 'box' | 'line' | 'dot'
  /** Printed before the label ("50% Done"), as `StackedBar` does. */
  value?: React.ReactNode
}

export type LegendProps = Hooks & {
  items: LegendItem[]
  markProps?: MarkProps<LegendItem>
  className?: string
}

function LegendKey({ item }: { item: LegendItem }) {
  const look = useStateLook()
  if (item.state) {
    const drawn = look.state(item.state)
    return (
      <span className={cn('shrink-0', MARK[drawn.tone])}>
        <Icon name={drawn.icon} size={16} />
      </span>
    )
  }
  const css = item.tone ? TONE_FILL[look.tone(item.tone)] : paint(item.color)
  if (item.dash) {
    return (
      <svg aria-hidden="true" width={16} height={2} className="shrink-0">
        <line x1={0} x2={16} y1={1} y2={1} stroke={item.color ? css : 'var(--fg-3)'} strokeWidth={2} strokeDasharray="4 3" />
      </svg>
    )
  }
  if (item.outline) return <span aria-hidden="true" className="size-2.5 shrink-0 rounded-sm border border-fg-3" />
  if (item.shape === 'line') return <span aria-hidden="true" className="h-0.5 w-4 shrink-0 rounded-full" style={{ background: css }} />
  if (item.shape === 'dot') return <span aria-hidden="true" className="size-2 shrink-0 rounded-full" style={{ background: css }} />
  return <span aria-hidden="true" className="size-2.5 shrink-0 rounded-sm" style={{ background: css }} />
}

/**
 * Names the series of a chart with a key that mirrors each mark, so identity is never colour alone.
 * The charts draw their own: above the plot for two or more series, none for one, under a `StackedBar`.
 * Use it alone only for a list that is drawn beside a chart and names the same series.
 */
export const Legend = React.forwardRef<HTMLUListElement, LegendProps>(function Legend({ items, markProps, className, ...hooks }, ref) {
  const mark = marks(markProps)
  return (
    <ul ref={ref} aria-label="Legend" className={cn('flex flex-wrap gap-x-4 gap-y-1 text-meta text-fg-2', className)} {...hooks}>
      {items.map((item, i) => (
        <li key={item.id ?? i} className="inline-flex items-center gap-1.5" {...mark({ kind: 'legend', series: item.id, datum: item, index: i })}>
          <LegendKey item={item} />
          {item.value !== undefined ? <span className="font-medium tabular-nums text-fg">{item.value}</span> : null}
          <span>{item.label}</span>
        </li>
      ))}
    </ul>
  )
})

/* ---------- ColumnChart ---------- */

/** One column slot: its `key` (a month "2026-12", a year) and a value per series key; `null` draws nothing. */
export type ColumnDatum = { key: string; values: Record<string, number | null | undefined> }

export type ColumnSeries = {
  key: string
  label: string
  /** The token of the thing it shows, never an index: a filter that hides a series must not repaint the rest. */
  color: ChartColor
}

export type ColumnChartProps<D extends ColumnDatum = ColumnDatum> = Hooks & {
  data: D[]
  /** At most eight; fold the rest into an "Other" series in `viz-other`, last. */
  series: ColumnSeries[]
  /** With two or more series: side by side 2px apart (the default) or stacked with 2px of surface between parts. */
  layout?: 'grouped' | 'stacked'
  /** The chosen column's key: it is drawn at full strength, the others at 45%. None: all at full strength. */
  selected?: string | null
  /** Makes each column a button; click, Enter or Space picks it. */
  onSelect?: (key: string, datum: D) => void
  /** A column that cannot be picked (a month that has not started): skipped by the arrow keys, `aria-disabled`. */
  disabled?: (datum: D) => boolean
  /** How a value reads on the axis, in the tooltip and in the readout. */
  formatValue?: (value: number) => string
  /** How a key reads on the axis (`short`) and in the tooltip, readout and names (`long`). */
  formatLabel?: (key: string, form: LabelForm) => string
  /** A line under the plot with the values of the column in focus or under the pointer (else the chosen or the last one). */
  readout?: boolean
  /** The plot's height in px, without the axis labels. 200, or 140 on a phone. */
  height?: number
  /** Present mode hides the values. Inside a `ChartFrame` the frame's `private` is used. */
  private?: boolean
  markProps?: MarkProps<D>
  className?: string
}

function ColumnChartView<D extends ColumnDatum>(
  {
    data,
    series,
    layout,
    selected,
    onSelect,
    disabled,
    formatValue = plainValue,
    formatLabel = (key: string) => key,
    readout,
    height,
    private: own,
    markProps,
    className,
    'aria-label': ariaLabel,
    ...hooks
  }: ColumnChartProps<D>,
  ref: React.ForwardedRef<HTMLDivElement>,
) {
  const look = useChartText(own)
  const mark = marks(markProps)
  const plotH = usePlotHeight(height)
  const [measure, width] = useWidth(640)
  const [hover, setHover] = React.useState<number | null>(null)
  const [focused, setFocused] = React.useState<number | null>(null)

  const stacked = layout === 'stacked' && series.length > 1
  const groups = stacked ? 1 : Math.max(1, series.length)
  const n = data.length
  const valueOf = (d: D, s: ColumnSeries): number | null => {
    const v = d.values[s.key]
    return typeof v === 'number' && Number.isFinite(v) ? v : null
  }

  let lo = 0
  let hi = 0
  for (const d of data) {
    let up = 0
    let down = 0
    for (const s of series) {
      const v = valueOf(d, s)
      if (v === null) continue
      if (stacked) {
        if (v > 0) up += v
        else down += v
      } else {
        up = Math.max(up, v)
        down = Math.min(down, v)
      }
    }
    hi = Math.max(hi, up)
    lo = Math.min(lo, down)
  }
  const ticks = niceTicks(lo, hi, true)
  const top = ticks[ticks.length - 1] ?? 0
  const bottom = ticks[0] ?? 0
  const y = (v: number) => (top === bottom ? PAD + plotH : PAD + ((top - v) / (top - bottom)) * plotH)
  const zero = y(0)
  const tickTexts = ticks.map((t) => formatValue(t))
  const gutter = Math.max(0, ...tickTexts.map(textWidth)) + 8
  const slot = (Math.max(1, width - gutter) / Math.max(1, n))
  const center = (i: number) => gutter + slot * (i + 0.5)
  // Never fill the slot: the air between groups keeps neighbouring months apart.
  const barW = Math.max(2, Math.min(24, groups > 1 ? (slot * 0.7 - GAP * (groups - 1)) / groups : slot * 0.6))
  const groupW = barW * groups + GAP * (groups - 1)
  const svgH = PAD + plotH + AXIS
  const pct = (px: number) => `${(px / width) * 100}%`

  const selectedIndex = selected === null || selected === undefined ? -1 : data.findIndex((d) => d.key === selected)
  const usable = (i: number) => {
    const d = data[i]
    return d !== undefined && !disabled?.(d)
  }
  let latest = -1
  data.forEach((d, i) => {
    if (series.some((s) => valueOf(d, s) !== null)) latest = i
  })
  const roving = useRoving(n, usable, selectedIndex >= 0 ? selectedIndex : latest)
  const active = hover ?? focused

  const multi = series.length > 1
  const values = (d: D): TipRow[] =>
    series.flatMap((s) => {
      const v = valueOf(d, s)
      return v === null ? [] : [{ key: s.key, label: multi ? s.label : '', value: look.text(formatValue(v)), color: multi ? paint(s.color) : undefined }]
    })
  const describe = (d: D) => {
    const parts = values(d).map((row) => (row.label ? `${row.label} ${row.value}` : row.value))
    const long = formatLabel(d.key, 'long')
    return parts.length > 0 ? `${long}: ${parts.join(', ')}` : long
  }

  const labels = fitLabels(
    data.map((d, i) => ({ index: i, x: center(i), text: formatLabel(d.key, 'short') })),
    width,
    selectedIndex >= 0 ? selectedIndex : undefined,
  )
  const shown = active ?? (selectedIndex >= 0 ? selectedIndex : latest)
  const shownDatum = shown >= 0 ? data[shown] : undefined
  const activeDatum = active !== null ? data[active] : undefined

  return (
    <div ref={ref} data-chart="column" className={cn('flex min-w-0 flex-col gap-3', className)} {...hooks}>
      {series.length >= 2 ? (
        <Legend
          items={series.map((s) => ({ id: s.key, label: s.label, color: s.color }))}
          markProps={(m) => mark({ kind: 'legend', series: m.series, index: m.index })}
        />
      ) : null}
      <div ref={measure} className="relative" onPointerLeave={() => setHover(null)}>
        <svg
          role="img"
          {...plotName(look.frame, ariaLabel, series.map((s) => s.label).join(', '))}
          focusable="false"
          viewBox={`0 0 ${round(width)} ${svgH}`}
          width="100%"
          height={svgH}
          preserveAspectRatio="none"
          className="block"
        >
          {active !== null ? <rect x={round(gutter + slot * active)} y={PAD} width={round(slot)} height={plotH} className="fill-hover" /> : null}
          {ticks.map((t) =>
            t === 0 ? null : (
              <line key={t} x1={gutter} x2={width} y1={round(y(t))} y2={round(y(t))} className="stroke-line" strokeWidth={1} shapeRendering="crispEdges" />
            ),
          )}
          {look.hidden
            ? null
            : ticks.map((t, k) => (
                <text
                  key={t}
                  x={gutter - 8}
                  y={round(y(t) + 4)}
                  textAnchor="end"
                  className="fill-fg-3 text-micro tabular-nums"
                  {...mark({ kind: 'tick', axis: 'y', value: t, index: k })}
                >
                  {tickTexts[k]}
                </text>
              ))}
          {data.map((d, i) => {
            const dimmed = selectedIndex >= 0 && i !== selectedIndex
            const fill = (s: ColumnSeries) => (dimmed ? mix(paint(s.color), DIM) : paint(s.color))
            const x0 = center(i) - groupW / 2
            if (stacked) return <Stack key={d.key} datum={d} index={i} series={series} valueOf={valueOf} x={x0} w={barW} zero={zero} y={y} fill={fill} mark={mark} />
            return series.map((s, j) => {
              const v = valueOf(d, s)
              if (v === null || v === 0) return null
              // A value too small to see still gets 2px, so it is not read as nothing.
              const end = v > 0 ? Math.min(y(v), zero - 2) : Math.max(y(v), zero + 2)
              return (
                <path
                  key={`${d.key}-${s.key}`}
                  d={columnPath(x0 + j * (barW + GAP), zero, end, barW)}
                  fill={fill(s)}
                  {...mark({ kind: 'bar', series: s.key, datum: d, index: i })}
                />
              )
            })
          })}
          <line x1={gutter} x2={width} y1={round(zero)} y2={round(zero)} className="stroke-line-strong" strokeWidth={1} shapeRendering="crispEdges" data-baseline="" />
          {labels.map((l) => {
            const d = data[l.index]
            return (
              <text
                key={l.index}
                x={round(l.cx)}
                y={PAD + plotH + 17}
                textAnchor="middle"
                className={cn('text-micro', l.index === selectedIndex ? 'fill-fg font-semibold' : 'fill-fg-3')}
                {...mark({ kind: 'tick', axis: 'x', value: l.text, datum: d, index: l.index })}
              >
                {l.text}
              </text>
            )
          })}
        </svg>
        <div className="absolute inset-0">
          {data.map((d, i) => (
            <Hit
              key={d.key}
              selectable={Boolean(onSelect)}
              pressed={i === selectedIndex}
              disabled={!usable(i)}
              hitRef={roving.hitRef(i)}
              tabIndex={i === roving.stop ? 0 : -1}
              aria-label={describe(d)}
              onPointerEnter={() => setHover(i)}
              onFocus={() => {
                setFocused(i)
                roving.setCursor(i)
              }}
              onBlur={() => setFocused(null)}
              onKeyDown={(e) => roving.move(e, i)}
              onClick={() => {
                if (usable(i)) onSelect?.(d.key, d)
              }}
              className={cn('absolute inset-y-0 rounded-md', focusRing, onSelect && usable(i) ? 'cursor-pointer' : 'cursor-default')}
              style={{ left: pct(gutter + slot * i), width: pct(slot) }}
              {...mark({ kind: 'column', datum: d, index: i })}
            />
          ))}
        </div>
        {active !== null && activeDatum ? (
          <ChartTip
            left={tipLeft(center(active), width)}
            title={formatLabel(activeDatum.key, 'long')}
            rows={values(activeDatum)}
            hooks={mark({ kind: 'tooltip', datum: activeDatum, index: active })}
          />
        ) : null}
      </div>
      {readout ? (
        <p className="min-h-4.5 text-meta tabular-nums text-fg-2" {...mark({ kind: 'readout', datum: shownDatum, index: shown })}>
          {shownDatum ? describe(shownDatum) : null}
        </p>
      ) : null}
    </div>
  )
}

/** The parts of one stacked column: above zero upwards, below zero downwards, 2px of surface between them. */
function Stack<D extends ColumnDatum>({
  datum,
  index,
  series,
  valueOf,
  x,
  w,
  zero,
  y,
  fill,
  mark,
}: {
  datum: D
  index: number
  series: ColumnSeries[]
  valueOf: (d: D, s: ColumnSeries) => number | null
  x: number
  w: number
  zero: number
  y: (v: number) => number
  fill: (s: ColumnSeries) => string
  mark: (mark: Mark<D>) => MarkAttributes
}) {
  const parts = series.map((s) => ({ s, v: valueOf(datum, s) ?? 0 }))
  const drawSide = (side: typeof parts, up: boolean) => {
    let base = zero
    let sum = 0
    return side.map((p, j) => {
      sum += p.v
      const from = j === 0 ? base : up ? base - GAP : base + GAP
      const to = up ? Math.min(y(sum), from - 2) : Math.max(y(sum), from + 2)
      base = to
      return (
        <path
          key={p.s.key}
          d={columnPath(x, from, to, w, j === side.length - 1)}
          fill={fill(p.s)}
          {...mark({ kind: 'segment', series: p.s.key, datum, index })}
        />
      )
    })
  }
  return (
    <>
      {drawSide(
        parts.filter((p) => p.v > 0),
        true,
      )}
      {drawSide(
        parts.filter((p) => p.v < 0),
        false,
      )}
    </>
  )
}

/**
 * A measure over time, up to about 24 points: one series, two or three side by side
 * (`layout="grouped"`), or the parts of a total (`layout="stacked"`). Negative values go below the
 * zero baseline. One tab stop; the arrow keys move along the columns and skip disabled ones, Home and
 * End go to the ends, and Enter or Space picks with `onSelect`. For many points use `LineChart`; for a
 * ranking use `RankBars`.
 */
export const ColumnChart = React.forwardRef(ColumnChartView) as <D extends ColumnDatum = ColumnDatum>(
  props: ColumnChartProps<D> & React.RefAttributes<HTMLDivElement>,
) => React.ReactNode

/* ---------- LineChart ---------- */

/** One datum of a line: `x` is its place on the axis (a time in ms, a day number), `y` its value or `null` for a gap. */
export type LinePoint = { x: number; y: number | null }

export type LineSeries<P extends LinePoint = LinePoint> = {
  key: string
  label: string
  /** The token of the thing it shows. A `dash` line is drawn in `fg-3` and needs none. */
  color?: ChartColor
  data: P[]
  /** `points` draws each reading (weigh-ins) and no line; a trend through them is a series of its own. */
  marks?: 'line' | 'points'
  /** `step` holds a value until it changes (a sell point, a limit), to the end of the chart. */
  curve?: 'linear' | 'step'
  /** A reference, not data (a goal pace, a conservative value): 1px dashed `fg-3`, labelled directly, not in the legend. */
  dash?: boolean
  /** A registry key drawn before the series' direct label (`flag` on "Sell point"). */
  icon?: string
  /** Puts a `dash` series in the legend after all (or keeps any series out of it). */
  legend?: boolean
}

/** A dashed line across the chart at one value: a goal, a limit. Labelled directly with its value. */
export type LineReference = { value: number; label: string; icon?: string }

export type LineChartProps<P extends LinePoint = LinePoint> = Hooks & {
  series: LineSeries<P>[]
  references?: LineReference[]
  /** The line is a level (body weight, a price): the axis starts near the data instead of at zero (7.3). */
  level?: boolean
  /** The chosen `x`: its points are marked and its values are the readout at rest. */
  selected?: number | null
  /** Makes each `x` a button; click, Enter or Space picks it. */
  onSelect?: (x: number) => void
  formatValue?: (value: number) => string
  /** How an `x` reads on the axis (`short`) and in the tooltip, readout and names (`long`). */
  formatLabel?: (x: number, form: LabelForm) => string
  /** The plot's height in px, without the axis labels. 200, or 140 on a phone. */
  height?: number
  private?: boolean
  markProps?: MarkProps<P | LineReference>
  className?: string
}

type Labelled = { key: string; series?: string; reference?: LineReference; index: number; name: string; value: string; icon?: string; at: number }

function LineChartView<P extends LinePoint>(
  {
    series,
    references = [],
    level,
    selected,
    onSelect,
    formatValue = plainValue,
    formatLabel = (x: number) => plainValue(x),
    height,
    private: own,
    markProps,
    className,
    'aria-label': ariaLabel,
    ...hooks
  }: LineChartProps<P>,
  ref: React.ForwardedRef<HTMLDivElement>,
) {
  const look = useChartText(own)
  const mark = marks(markProps)
  const plotH = usePlotHeight(height)
  const [measure, width] = useWidth(640)
  const [hover, setHover] = React.useState<number | null>(null)
  const [focused, setFocused] = React.useState<number | null>(null)

  const sorted = series.map((s) => s.data.filter((p) => Number.isFinite(p.x)).sort((a, b) => a.x - b.x))
  const xs = [...new Set(sorted.flat().map((p) => p.x))].sort((a, b) => a - b)
  const xMin = xs[0] ?? 0
  const xMax = xs[xs.length - 1] ?? 0
  const ys = [...sorted.flat().flatMap((p) => (p.y === null || !Number.isFinite(p.y) ? [] : [p.y])), ...references.map((r) => r.value)]
  const ticks = ys.length > 0 ? niceTicks(Math.min(...ys), Math.max(...ys), !level) : [0]
  const top = ticks[ticks.length - 1] ?? 0
  const bottom = ticks[0] ?? 0
  const y = (v: number) => (top === bottom ? PAD + plotH : PAD + ((top - v) / (top - bottom)) * plotH)
  const tickTexts = ticks.map((t) => formatValue(t))
  const left = Math.max(0, ...tickTexts.map(textWidth)) + 8

  const valueAt = (k: number, x: number): number | null => {
    const s = series[k]
    const points = sorted[k] ?? []
    if (!s) return null
    if (s.curve === 'step') {
      let held: number | null = null
      for (const p of points) {
        if (p.x > x) break
        held = p.y
      }
      return held
    }
    const exact = points.find((p) => p.x === x)
    if (exact) return exact.y
    if (s.marks === 'points') return null
    // Between two points of a line, the value is on the line.
    let before: P | undefined
    let after: P | undefined
    for (const p of points) {
      if (p.x < x) before = p
      else if (p.x > x) {
        after = p
        break
      }
    }
    if (!before || !after || before.y === null || after.y === null) return null
    return before.y + ((after.y - before.y) * (x - before.x)) / (after.x - before.x)
  }

  // Direct labels: every series when there are two to four (7.3), and always the dashed ones and the references.
  const direct = series.length >= 2 && series.length <= 4
  const labelled: Labelled[] = [
    ...series.flatMap((s, k): Labelled[] => {
      if (!direct && !s.dash) return []
      const last = [...(sorted[k] ?? [])].reverse().find((p) => p.y !== null)
      if (!last || last.y === null) return []
      return [{ key: `s-${s.key}`, series: s.key, index: k, name: s.label, value: look.text(formatValue(last.y)), icon: s.icon, at: last.y }]
    }),
    ...references.map((r, k): Labelled => ({ key: `r-${k}`, reference: r, index: k, name: r.label, value: look.text(formatValue(r.value)), icon: r.icon, at: r.value })),
  ]
  const iconW = (l: Labelled) => (l.icon ? 20 : 0)
  const oneLine = Math.max(0, ...labelled.map((l) => textWidth(`${l.name} ${l.value}`) + iconW(l))) + 12
  // On a narrow chart a long label breaks after its name, so the plot keeps most of the width.
  const twoLines = labelled.length > 0 && oneLine > width * 0.4
  const right =
    labelled.length === 0
      ? 8
      : twoLines
        ? Math.min(Math.max(...labelled.map((l) => Math.max(textWidth(l.name), textWidth(l.value)) + iconW(l))) + 12, width * 0.45)
        : oneLine
  const plotR = Math.max(left + 1, width - right)
  const x = (v: number) => (xMax === xMin ? (left + plotR) / 2 : left + ((v - xMin) / (xMax - xMin)) * (plotR - left))
  const svgH = PAD + plotH + AXIS
  const pct = (px: number) => `${(px / width) * 100}%`

  const selectedIndex = selected === null || selected === undefined ? -1 : xs.indexOf(selected)
  const roving = useRoving(xs.length, () => true, selectedIndex >= 0 ? selectedIndex : xs.length - 1)
  const active = hover ?? focused
  const shown = active ?? (selectedIndex >= 0 ? selectedIndex : xs.length - 1)
  const shownX = shown >= 0 ? xs[shown] : undefined
  const activeX = active !== null ? xs[active] : undefined

  const rowsAt = (at: number): TipRow[] =>
    series.flatMap((s, k) => {
      const v = valueAt(k, at)
      if (v === null) return []
      const multi = series.length > 1
      return [{ key: s.key, label: multi ? s.label : '', value: look.text(formatValue(v)), color: multi ? (s.dash ? 'var(--fg-3)' : paint(s.color)) : undefined }]
    })
  const describe = (at: number) => {
    const parts = rowsAt(at).map((row) => (row.label ? `${row.label} ${row.value}` : row.value))
    const long = formatLabel(at, 'long')
    return parts.length > 0 ? `${long}: ${parts.join(', ')}` : long
  }

  const path = (k: number): string => {
    const s = series[k]
    const points = sorted[k] ?? []
    let d = ''
    let open = false
    for (const p of points) {
      if (p.y === null || !Number.isFinite(p.y)) {
        if (open && s?.curve === 'step') d += `H${round(x(p.x))}`
        open = false
        continue
      }
      const px = round(x(p.x))
      const py = round(y(p.y))
      if (!open) d += `M${px},${py}`
      else d += s?.curve === 'step' ? `H${px}V${py}` : `L${px},${py}`
      open = true
    }
    if (open && s?.curve === 'step') d += `H${round(x(xMax))}`
    return d
  }

  const xLabels = fitLabels(
    xs
      .map((v, i) => ({ index: i, x: x(v), text: formatLabel(v, 'short') }))
      .filter((l, i, all) => i === 0 || l.text !== all[i - 1]?.text),
    width,
    selectedIndex >= 0 ? selectedIndex : undefined,
  )
  const gap = twoLines ? 28 : 14
  const labelYs = spreadLabels(
    labelled.map((l) => y(l.at) + 4),
    gap,
    PAD + 8,
    PAD + plotH + (twoLines ? -10 : 4),
  )
  const legendItems = series.flatMap((s): LegendItem[] =>
    (s.legend ?? !s.dash) ? [{ id: s.key, label: s.label, color: s.dash ? undefined : s.color, dash: s.dash, shape: s.marks === 'points' ? 'dot' : 'line' }] : [],
  )

  return (
    <div ref={ref} data-chart="line" className={cn('flex min-w-0 flex-col gap-3', className)} {...hooks}>
      {legendItems.length >= 2 ? <Legend items={legendItems} markProps={(m) => mark({ kind: 'legend', series: m.series, index: m.index })} /> : null}
      <div ref={measure} className="relative" onPointerLeave={() => setHover(null)}>
        <svg
          role="img"
          {...plotName(look.frame, ariaLabel, series.map((s) => s.label).join(', '))}
          focusable="false"
          viewBox={`0 0 ${round(width)} ${svgH}`}
          width="100%"
          height={svgH}
          preserveAspectRatio="none"
          className="block"
        >
          {ticks.map((t) => (
            <line
              key={t}
              x1={left}
              x2={plotR}
              y1={round(y(t))}
              y2={round(y(t))}
              className={t === 0 ? 'stroke-line-strong' : 'stroke-line'}
              strokeWidth={1}
              shapeRendering="crispEdges"
              data-baseline={t === 0 ? '' : undefined}
            />
          ))}
          {look.hidden
            ? null
            : ticks.map((t, k) => (
                <text key={t} x={left - 8} y={round(y(t) + 4)} textAnchor="end" className="fill-fg-3 text-micro tabular-nums" {...mark({ kind: 'tick', axis: 'y', value: t, index: k })}>
                  {tickTexts[k]}
                </text>
              ))}
          {xLabels.map((l) => (
            <text
              key={l.index}
              x={round(l.cx)}
              y={PAD + plotH + 17}
              textAnchor="middle"
              className={cn('text-micro', l.index === selectedIndex ? 'fill-fg font-semibold' : 'fill-fg-3')}
              {...mark({ kind: 'tick', axis: 'x', value: l.text, index: l.index })}
            >
              {l.text}
            </text>
          ))}
          {references.map((r, k) => (
            <line
              key={`ref-${k}`}
              x1={left}
              x2={plotR}
              y1={round(y(r.value))}
              y2={round(y(r.value))}
              className="stroke-fg-3"
              strokeWidth={1}
              strokeDasharray="4 4"
              shapeRendering="crispEdges"
              {...mark({ kind: 'reference', datum: r, index: k })}
            />
          ))}
          {activeX !== undefined ? <line x1={round(x(activeX))} x2={round(x(activeX))} y1={PAD} y2={PAD + plotH} className="stroke-line-strong" strokeWidth={1} /> : null}
          {series.map((s, k) =>
            s.marks === 'points' ? null : (
              <path
                key={s.key}
                d={path(k)}
                fill="none"
                stroke={s.dash ? 'var(--fg-3)' : paint(s.color)}
                strokeWidth={s.dash ? 1 : 2}
                strokeDasharray={s.dash ? '4 4' : undefined}
                strokeLinejoin="round"
                strokeLinecap="round"
                {...mark({ kind: 'line', series: s.key, index: k })}
              />
            ),
          )}
          {series.map((s, k) => {
            const points = sorted[k] ?? []
            const lone = points.filter((p) => p.y !== null).length === 1
            const color = s.dash ? 'var(--fg-3)' : paint(s.color)
            return points.map((p, i) => {
              const at = xs.indexOf(p.x)
              const drawn = p.y !== null && (s.marks === 'points' || lone || p.x === shownX)
              return (
                <circle
                  key={`${s.key}-${i}`}
                  cx={round(x(p.x))}
                  cy={p.y === null ? PAD + plotH : round(y(p.y))}
                  r={4}
                  fill={drawn ? color : 'none'}
                  className={drawn ? 'stroke-surface' : undefined}
                  strokeWidth={drawn ? 4 : 0}
                  paintOrder="stroke"
                  visibility={p.y === null ? 'hidden' : undefined}
                  onPointerEnter={() => setHover(at)}
                  {...mark({ kind: 'point', series: s.key, datum: p, index: i })}
                />
              )
            })
          })}
          {labelled.map((l, k) => {
            const ly = labelYs[k] ?? 0
            const lineY = y(l.at)
            const tx = plotR + 8
            const moved = Math.abs(ly - 4 - lineY) > 3
            return (
              <g key={l.key} {...mark({ kind: 'label', series: l.series, datum: l.reference, index: l.index })}>
                {moved ? <line x1={round(plotR + 1)} x2={round(tx - 2)} y1={round(lineY)} y2={round(ly - 4)} className="stroke-fg-3" strokeWidth={1} /> : null}
                {l.icon ? (
                  <g transform={`translate(${round(tx)},${round(ly - 12)})`} className="text-fg-2">
                    <Icon name={l.icon} size={16} />
                  </g>
                ) : null}
                <text x={round(tx + iconW(l))} y={round(ly)} className="text-micro tabular-nums">
                  <tspan className="fill-fg-2">{l.name}</tspan>
                  {twoLines ? (
                    <tspan x={round(tx + iconW(l))} dy={14} className="fill-fg font-medium">
                      {l.value}
                    </tspan>
                  ) : (
                    <>
                      {' '}
                      <tspan className="fill-fg font-medium">{l.value}</tspan>
                    </>
                  )}
                </text>
              </g>
            )
          })}
        </svg>
        <div className="absolute inset-0">
          {xs.map((v, i) => {
            // Each hit area runs halfway to its neighbours, over the full height: the pointer finds the nearest x.
            const from = i === 0 ? left : (x(xs[i - 1] ?? v) + x(v)) / 2
            const to = i === xs.length - 1 ? plotR : (x(v) + x(xs[i + 1] ?? v)) / 2
            return (
              <Hit
                key={v}
                selectable={Boolean(onSelect)}
                pressed={i === selectedIndex}
                hitRef={roving.hitRef(i)}
                tabIndex={i === roving.stop ? 0 : -1}
                aria-label={describe(v)}
                onPointerEnter={() => setHover(i)}
                onFocus={() => {
                  setFocused(i)
                  roving.setCursor(i)
                }}
                onBlur={() => setFocused(null)}
                onKeyDown={(e) => roving.move(e, i)}
                onClick={() => onSelect?.(v)}
                className={cn('absolute inset-y-0 rounded-md', focusRing, onSelect ? 'cursor-pointer' : 'cursor-default')}
                style={{ left: pct(from), width: pct(Math.max(1, to - from)) }}
              />
            )
          })}
        </div>
        {active !== null && activeX !== undefined ? (
          <ChartTip
            left={tipLeft(x(activeX), width)}
            title={formatLabel(activeX, 'long')}
            rows={rowsAt(activeX)}
            hooks={mark({ kind: 'tooltip', index: active })}
          />
        ) : null}
      </div>
      <p className="min-h-4.5 text-meta tabular-nums text-fg-2" {...mark({ kind: 'readout', index: shown })}>
        {shownX !== undefined ? describe(shownX) : null}
      </p>
    </div>
  )
}

/**
 * A trend over time with many points. A series may be readings drawn as points
 * (`marks: 'points'`), a value that holds until it changes (`curve: 'step'`) or a dashed reference
 * (`dash`); `references` draw a dashed line at one value. Two to four series are labelled directly at
 * their end. One tab stop: the arrow keys move a readout under the chart along the points, Home and End
 * go to the ends. One value axis only: two measures of different size are two charts.
 */
export const LineChart = React.forwardRef(LineChartView) as <P extends LinePoint = LinePoint>(
  props: LineChartProps<P> & React.RefAttributes<HTMLDivElement>,
) => React.ReactNode

/* ---------- Sparkline ---------- */

export type SparklineProps = Hooks & {
  values: number[]
  color?: ChartColor
  /** Its words for screen readers; the sentence beside it says the same. */
  label: string
  markProps?: MarkProps<number>
  className?: string
}

const SPARK_H = 32
/** Room for the end point and its ring. */
const SPARK_PAD = 6

/**
 * A hint of direction beside a figure (a Home widget's `Stat`): a 2px line with a point at its end, no
 * axes, no hover. The words beside it carry the numbers; for values a person reads, use `LineChart`.
 */
export const Sparkline = React.forwardRef<HTMLDivElement, SparklineProps>(function Sparkline(
  { values, color = 'viz-1', label, markProps, className, ...hooks },
  ref,
) {
  const mark = marks(markProps)
  const [measure, width] = useWidth(96)
  const finite = values.filter((v) => Number.isFinite(v))
  const lo = Math.min(...finite)
  const hi = Math.max(...finite)
  const x = (i: number) => (values.length <= 1 ? width - SPARK_PAD : SPARK_PAD + (i / (values.length - 1)) * (width - 2 * SPARK_PAD))
  const y = (v: number) => (hi === lo ? SPARK_H / 2 : SPARK_PAD + ((hi - v) / (hi - lo)) * (SPARK_H - 2 * SPARK_PAD))
  const d = values
    .map((v, i) => (Number.isFinite(v) ? `${i === 0 || !Number.isFinite(values[i - 1] ?? NaN) ? 'M' : 'L'}${round(x(i))},${round(y(v))}` : ''))
    .join('')
  const lastIndex = values.length - 1
  const last = values[lastIndex]
  return (
    <div ref={ref} data-chart="sparkline" className={cn('min-w-0', className)} {...hooks}>
      <div ref={measure} className="h-8 w-full">
        <svg role="img" aria-label={label} focusable="false" viewBox={`0 0 ${round(width)} ${SPARK_H}`} width="100%" height={SPARK_H} preserveAspectRatio="none" className="block">
          {finite.length > 1 ? (
            <path
              d={d}
              fill="none"
              stroke={paint(color)}
              strokeWidth={2}
              strokeLinejoin="round"
              strokeLinecap="round"
              vectorEffect="non-scaling-stroke"
              {...mark({ kind: 'line', index: 0 })}
            />
          ) : null}
          {last !== undefined && Number.isFinite(last) ? (
            <circle
              cx={round(x(lastIndex))}
              cy={round(y(last))}
              r={4}
              fill={paint(color)}
              className="stroke-surface"
              strokeWidth={4}
              paintOrder="stroke"
              {...mark({ kind: 'point', datum: last, index: lastIndex })}
            />
          ) : null}
        </svg>
      </div>
    </div>
  )
})

/* ---------- RankBars ---------- */

export type RankRow = {
  id: string
  label: string
  value: number
  /** The row's words for the value ("4.5 of 10 to 20, below your range"); `formatValue(value)` otherwise. */
  valueText?: string
  /** The part still to do, drawn as an outline after the solid part. */
  planned?: number
  /** The person's own range, drawn as two ticks; write it in `valueText` too. */
  range?: [number, number]
  /** The row's bar takes the state's colour and its value the state's icon. */
  state?: StateName
  /** This row's own colour (`viz-other` for the "Other" row); the chart's `color` otherwise. */
  color?: ChartColor
}

export type RankBarsProps<R extends RankRow = RankRow> = Hooks & {
  /** Drawn in the order given: sort them largest first, with "Other" last. */
  rows: R[]
  color?: ChartColor
  /** The chosen row's id: drawn at full strength, the others at 45%. */
  selected?: string | null
  /** Makes each bar a button; a click on the row, Enter or Space picks it. */
  onSelect?: (id: string, row: R) => void
  formatValue?: (value: number) => string
  /** How a row's label reads. */
  formatLabel?: (label: string) => string
  private?: boolean
  markProps?: MarkProps<R>
  className?: string
}

function RankBarsView<R extends RankRow>(
  {
    rows,
    color = 'viz-1',
    selected,
    onSelect,
    formatValue = plainValue,
    formatLabel = (label: string) => label,
    private: own,
    markProps,
    className,
    'aria-label': ariaLabel,
    ...hooks
  }: RankBarsProps<R>,
  ref: React.ForwardedRef<HTMLDivElement>,
) {
  const look = useChartText(own)
  const states = useStateLook()
  const mark = marks(markProps)
  const [hover, setHover] = React.useState<number | null>(null)
  const [focused, setFocused] = React.useState<number | null>(null)
  const [tipTop, setTipTop] = React.useState(0)
  const max = Math.max(0, ...rows.map((r) => Math.max(0, r.value) + Math.max(0, r.planned ?? 0)), ...rows.map((r) => r.range?.[1] ?? 0))
  const share = (v: number) => (max > 0 ? Math.min(Math.max(v / max, 0), 1) * 100 : 0)
  const selectedIndex = selected === null || selected === undefined ? -1 : rows.findIndex((r) => r.id === selected)
  const roving = useRoving(rows.length, () => true, selectedIndex >= 0 ? selectedIndex : 0)
  const active = hover ?? focused
  const activeRow = active !== null ? rows[active] : undefined
  const words = (r: R) => r.valueText ?? formatValue(r.value)
  // The tooltip sits under the row it is about.
  const under = (el: Element | null) => {
    const row = el?.closest('li')
    if (row) setTipTop(row.offsetTop + row.offsetHeight + 4)
  }
  const listName = ariaLabel ? { 'aria-label': ariaLabel } : look.frame ? { 'aria-labelledby': look.frame.titleId } : {}

  return (
    <div ref={ref} data-chart="rank" className={cn('@container relative min-w-0', className)} {...hooks}>
      <ul
        {...listName}
        className={cn(
          'grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-2 @md:grid-cols-[minmax(0,auto)_minmax(2rem,1fr)_auto]',
          // Rows that can be picked are 44 apart on touch, so their hit areas meet and never overlap; the
          // 10px above the first and below the last keep those two inside the chart, off the frame's buttons.
          onSelect && 'touch:gap-y-5 touch:py-2.5',
        )}
        onPointerLeave={() => setHover(null)}
      >
        {rows.map((r, i) => {
          const chosen = i === selectedIndex
          const dimmed = selectedIndex >= 0 && !chosen
          const drawn = r.state ? states.state(r.state) : null
          const base = drawn ? TONE_FILL[drawn.tone] : paint(r.color ?? color)
          const solid = share(r.value)
          const planned = share(r.planned ?? 0)
          return (
            <li
              key={r.id}
              className={cn('relative col-span-full grid grid-cols-subgrid items-center', onSelect && 'cursor-pointer')}
              onPointerEnter={(e) => {
                setHover(i)
                under(e.currentTarget)
              }}
              onClick={() => onSelect?.(r.id, r)}
              {...mark({ kind: 'row', series: r.id, datum: r, index: i })}
            >
              <span aria-hidden="true" className={cn('col-start-1 row-start-1 min-w-0 truncate text-meta', chosen ? 'font-semibold text-fg' : 'text-fg-2')}>
                {formatLabel(r.label)}
              </span>
              <Hit
                selectable={Boolean(onSelect)}
                pressed={chosen}
                hitRef={roving.hitRef(i)}
                tabIndex={i === roving.stop ? 0 : -1}
                aria-label={`${formatLabel(r.label)}: ${look.text(words(r))}`}
                onFocus={(e) => {
                  setFocused(i)
                  roving.setCursor(i)
                  under(e.currentTarget)
                }}
                onBlur={() => setFocused(null)}
                onKeyDown={(e) => roving.move(e, i)}
                // The bar is 24 high; on touch the hit area is the whole row and 10px of the gap on each side.
                data-hit-area={onSelect ? '' : undefined}
                className={cn(
                  'col-span-2 row-start-2 block h-6 min-w-8 rounded-sm @md:col-span-1 @md:col-start-2 @md:row-start-1',
                  onSelect && "touch:after:absolute touch:after:inset-x-0 touch:after:-inset-y-2.5 touch:after:content-['']",
                  focusRing,
                )}
                {...mark({ kind: 'bar', series: r.id, datum: r, index: i })}
              >
                <span className="relative block h-full">
                  {r.value > 0 ? (
                    <span
                      className="absolute inset-y-2 left-0 rounded-r-sm"
                      style={{ width: `max(2px, ${solid}%)`, background: dimmed ? mix(base, DIM) : base }}
                    />
                  ) : null}
                  {planned > 0 ? (
                    <span
                      data-planned=""
                      className="absolute inset-y-2 rounded-r-sm border border-fg-3"
                      style={{ left: `calc(${solid}% + ${r.value > 0 ? GAP : 0}px)`, width: `max(4px, calc(${planned}% - ${r.value > 0 ? GAP : 0}px))` }}
                    />
                  ) : null}
                  {r.range
                    ? r.range.map((v, k) => (
                        <span key={k} data-range="" className="absolute inset-y-1 w-0.5 bg-fg-2" style={{ left: `calc(${share(v)}% - 1px)` }} />
                      ))
                    : null}
                </span>
              </Hit>
              <span
                aria-hidden="true"
                className="col-start-2 row-start-1 inline-flex items-center justify-end gap-1 text-meta font-medium whitespace-nowrap tabular-nums text-fg @md:col-start-3"
              >
                {drawn ? (
                  <span className={MARK[drawn.tone]}>
                    <Icon name={drawn.icon} size={16} />
                  </span>
                ) : null}
                {look.node(words(r))}
              </span>
            </li>
          )
        })}
      </ul>
      {active !== null && activeRow ? (
        <div
          aria-hidden="true"
          className="pointer-events-none absolute left-0 z-10 w-56 animate-fade-in rounded-md bg-surface px-2 py-1.5 text-meta text-fg shadow-elev-2"
          style={{ top: tipTop }}
          {...mark({ kind: 'tooltip', series: activeRow.id, datum: activeRow, index: active })}
        >
          <p className="text-fg-2">{formatLabel(activeRow.label)}</p>
          <p className="font-semibold tabular-nums">{look.shown(words(activeRow))}</p>
          {activeRow.planned ? <p className="text-fg-2">{look.shown(formatValue(activeRow.planned))} planned</p> : null}
          {activeRow.range ? (
            <p className="text-fg-2">
              Range {look.shown(formatValue(activeRow.range[0]))} to {look.shown(formatValue(activeRow.range[1]))}
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

/**
 * A ranking, "where did it go": one row per thing with its label, a bar from zero and
 * its value at the end. A row may show what is still `planned` (an outline after the solid part) and
 * the person's `range` (two ticks). On a narrow box the bar drops under the label. One tab stop; the
 * arrow keys move along the rows with a tooltip. For a measure over time use `ColumnChart`.
 */
export const RankBars = React.forwardRef(RankBarsView) as <R extends RankRow = RankRow>(
  props: RankBarsProps<R> & React.RefAttributes<HTMLDivElement>,
) => React.ReactNode

/* ---------- StackedBar ---------- */

export type StackedPart = {
  id: string
  label: string
  value: number
  /** The words for the value in the legend and the name ("50%", "20:00"); `formatValue(value)` otherwise. */
  valueText?: string
  /** A series colour; or `state` for a part that is a state (done, blocked); or a plain `tone`. */
  color?: ChartColor
  state?: StateName
  tone?: 'accent' | 'neutral'
  /** Planned or held back: an outline in `fg-3`, no fill. */
  outline?: boolean
}

export type StackedBarProps = Hooks & {
  /** What the whole is: "Items". It starts the bar's name. */
  label: string
  /** In drawing order. A part at zero draws nothing and keeps its legend entry. */
  parts: StackedPart[]
  formatValue?: (value: number) => string
  private?: boolean
  markProps?: MarkProps<StackedPart>
  className?: string
}

/**
 * One whole split into 2 to 5 parts: an 8px bar with 2px of surface between parts and
 * its legend under it, which gives each part's value and label ("50% Done"), so the shares read without
 * the table. The bar is one picture named the same way ("Items: 50% Done, 33% Blocked"). To compare the
 * parts with each other, use `RankBars`.
 */
export const StackedBar = React.forwardRef<HTMLDivElement, StackedBarProps>(function StackedBar(
  { label, parts, formatValue = plainValue, private: own, markProps, className, ...hooks },
  ref,
) {
  const look = useChartText(own)
  const states = useStateLook()
  const mark = marks(markProps)
  const total = parts.reduce((sum, p) => sum + Math.max(0, p.value), 0)
  const drawn = parts.filter((p) => p.value > 0 && total > 0)
  const gaps = Math.max(0, drawn.length - 1) * GAP
  const words = (p: StackedPart) => p.valueText ?? formatValue(p.value)
  const fill = (p: StackedPart) => (p.state ? TONE_FILL[states.state(p.state).tone] : p.tone ? TONE_FILL[p.tone] : paint(p.color))
  const name = `${label}: ${parts.map((p) => `${look.text(words(p))} ${p.label}`).join(', ')}`
  return (
    <div ref={ref} data-chart="stacked" className={cn('flex min-w-0 flex-col gap-2', className)} {...hooks}>
      <div role="img" aria-label={name} className={cn('flex h-2 w-full', total === 0 && 'rounded-full bg-track')}>
        {parts.map((p, i) => {
          const on = p.value > 0 && total > 0
          const first = on && drawn[0] === p
          const last = on && drawn[drawn.length - 1] === p
          return (
            <span
              key={p.id}
              data-segment={p.id}
              className={cn('block h-full shrink-0', first && 'rounded-l-full', last && 'rounded-r-full', on && p.outline && 'border border-fg-3')}
              style={
                on
                  ? { width: `calc((100% - ${gaps}px) * ${p.value / total})`, marginLeft: first ? undefined : GAP, background: p.outline ? undefined : fill(p) }
                  : { width: 0 }
              }
              {...mark({ kind: 'segment', series: p.id, datum: p, index: i })}
            />
          )
        })}
      </div>
      {/* The name above says all of it; the legend is for the eye. */}
      <Legend
        aria-hidden="true"
        items={parts.map((p) => ({ id: p.id, label: p.label, value: look.node(words(p)), color: p.color, state: p.state, tone: p.tone, outline: p.outline }))}
        markProps={(m) => {
          const part = m.index === undefined ? undefined : parts[m.index]
          return mark({ kind: 'legend', series: m.series, datum: part, index: m.index })
        }}
      />
    </div>
  )
})

/* ---------- ChartFrame ---------- */

/** A column of a table twin: its header, and whether it holds numbers (right-aligned; every column after the first by default). */
export type ChartTableColumn = string | { label: string; numeric?: boolean }

/** The table twin of a chart: the first cell of each row is its row header. Cells may be `Money`. */
export type ChartTable = { caption: string; columns: ChartTableColumn[]; rows: React.ReactNode[][] }

export type ChartFrameProps = Hooks & {
  title: React.ReactNode
  /** Quiet text on the right of the title: "2026". */
  aside?: React.ReactNode
  /**
   * The finding in words, under the chart. A chart never stands alone. In a `private` frame a caption
   * given as a string is hidden whole while Present mode is on; a node is drawn as it is, so its amounts
   * must be a `Money`, a `Private` or `usePrivateText()`.
   */
  caption?: React.ReactNode
  /** Required: what screen readers get, and what "Show as table" shows. A list when the chart holds two kinds of rows. */
  table: ChartTable | ChartTable[]
  /**
   * Amounts: Present mode leaves out the value axis labels and the values in tooltips, readouts and names,
   * hides a string caption, and hides the plain text and numbers in the table's number columns (a `Money`
   * cell hides itself), also when the table is shown.
   */
  private?: boolean
  /** The first load draws a skeleton; a refetch keeps the old chart at 60% while it runs. A background refresh passes nothing. */
  loading?: boolean
  error?: { title: string; body?: string; onRetry?: () => void }
  /** The sentence for no data ("No spending recorded in 2025"), drawn over empty axes. */
  empty?: React.ReactNode
  className?: string
  children: React.ReactNode
}

const HEADINGS = { 2: 'h2', 3: 'h3', 4: 'h4', 5: 'h5', 6: 'h6' } as const

function columnIsNumeric(column: ChartTableColumn | undefined, j: number): boolean {
  return typeof column === 'object' ? (column.numeric ?? j > 0) : j > 0
}

/** A cell of a private chart's number column: plain text and numbers hide in Present mode; a `Money` or a `Private` hides itself. */
function privateCell(cell: React.ReactNode): React.ReactNode {
  return typeof cell === 'string' || typeof cell === 'number' ? <Private>{cell}</Private> : cell
}

function ChartTableView({ table, hidden, isPrivate }: { table: ChartTable; hidden: boolean; isPrivate: boolean }) {
  // While the chart shows, the table is for screen readers only: no scroll box, which would be a tab stop.
  const Frame = hidden ? ScreenReaderTable : Table
  return (
    <Frame>
      <caption className="pb-2 text-left text-meta font-medium text-fg-2">{table.caption}</caption>
      <THead>
        <TR>
          {table.columns.map((column, j) => (
            <TH key={j} numeric={columnIsNumeric(column, j)}>
              {typeof column === 'string' ? column : column.label}
            </TH>
          ))}
        </TR>
      </THead>
      <TBody>
        {table.rows.map((row, i) => (
          <TR key={i}>
            {row.map((cell, j) =>
              j === 0 ? (
                <TH key={j} scope="row" className="text-body font-normal text-fg">
                  {cell}
                </TH>
              ) : (
                <TD key={j} numeric={columnIsNumeric(table.columns[j], j)}>
                  {isPrivate && columnIsNumeric(table.columns[j], j) ? privateCell(cell) : cell}
                </TD>
              ),
            )}
          </TR>
        ))}
      </TBody>
    </Frame>
  )
}

/** No data: hairline axes with the sentence over them, in the space the chart takes. */
function EmptyPlot({ height, children }: { height: number; children: React.ReactNode }) {
  return (
    <div data-chart-empty="" className="relative flex items-center justify-center" style={{ height }}>
      <div aria-hidden="true" className="absolute inset-x-0 top-2 bottom-6 flex flex-col justify-between">
        <span className="border-t border-line" />
        <span className="border-t border-line" />
        <span className="border-t border-line" />
        <span className="border-t border-line-strong" />
      </div>
      <p className="relative bg-surface px-2 text-body text-fg-2">{children}</p>
    </div>
  )
}

/**
 * Everything around a chart: the title, the chart, the caption that says the finding,
 * and the table twin, which screen readers get and "Show as table" shows to everyone. It draws the
 * loading, error and empty states in the chart's space, and with `private` hides the chart's values in
 * Present mode. Filters go in the sheet's `Toolbar`, above all charts they affect.
 */
export const ChartFrame = React.forwardRef<HTMLDivElement, ChartFrameProps>(function ChartFrame(
  { title, aside, caption, table, private: isPrivate = false, loading = false, error, empty, className, children, ...hooks },
  ref,
) {
  const level = React.useContext(HeadingLevelContext)
  const Heading = HEADINGS[level]
  const titleId = React.useId()
  const captionId = React.useId()
  const phone = useIsPhone()
  const [asTable, setAsTable] = React.useState(false)
  // Once the chart has been drawn, a load keeps it in place, dimmed, instead of a skeleton.
  const [drawnOnce, setDrawnOnce] = React.useState(!loading && !error)
  if (!drawnOnce && !loading && !error) setDrawnOnce(true)
  const firstLoad = loading && !drawnOnce
  const isEmpty = empty !== undefined && empty !== null && empty !== false
  const ready = !error && !firstLoad && !isEmpty
  const stale = ready && loading
  const hasCaption = caption !== undefined && caption !== null && caption !== false
  const info = React.useMemo<FrameInfo>(() => ({ private: isPrivate, titleId, captionId: hasCaption ? captionId : undefined }), [isPrivate, titleId, captionId, hasCaption])
  const space = (phone ? 140 : 200) + PAD + AXIS

  return (
    <div ref={ref} data-chart-frame="" aria-busy={loading || undefined} className={cn('flex min-w-0 flex-col', className)} {...hooks}>
      <div className="mb-3 flex min-h-6 flex-wrap items-center gap-x-2 gap-y-1">
        <Heading id={titleId} className="min-w-0 text-body font-semibold text-fg">
          {title}
        </Heading>
        {aside ? <span className="ml-auto shrink-0 text-meta text-fg-3">{aside}</span> : null}
        {ready ? (
          <Button variant="ghost" size="sm" className={cn(!aside && 'ml-auto')} onClick={() => setAsTable(!asTable)}>
            {asTable ? 'Show as chart' : 'Show as table'}
          </Button>
        ) : null}
      </div>
      {error ? (
        <ErrorState title={error.title} body={error.body} onRetry={error.onRetry} />
      ) : firstLoad ? (
        <Skeleton style={{ height: space }} />
      ) : isEmpty ? (
        <EmptyPlot height={space}>{empty}</EmptyPlot>
      ) : (
        <>
          <ChartFrameContext.Provider value={info}>
            <div hidden={asTable} className={cn(stale && 'opacity-60')}>
              {children}
            </div>
          </ChartFrameContext.Provider>
          {hasCaption ? (
            <p id={captionId} className="mt-3 text-meta text-fg-2">
              {/* A caption given as words is hidden whole in Present mode, as `usePrivateText()` would. */}
              {isPrivate && typeof caption === 'string' ? <Private>{caption}</Private> : caption}
            </p>
          ) : null}
          {/* sr-only on a wrapper: on a table itself the box ignores the clip and widens the page. */}
          <div className={asTable ? 'mt-3 flex flex-col gap-6' : 'sr-only'}>
            <NoRevealContext.Provider value={!asTable}>
              {(Array.isArray(table) ? table : [table]).map((t, i) => (
                <ChartTableView key={i} table={t} hidden={!asTable} isPrivate={isPrivate} />
              ))}
            </NoRevealContext.Provider>
          </div>
        </>
      )}
    </div>
  )
})
