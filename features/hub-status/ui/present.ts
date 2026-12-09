// Pure helpers that turn the collector's raw metric strings into glanceable values.
// Every parser returns null when it does not recognise the text; the UI then shows the text as is.
import type { Metric, StatusComponent } from './shared'

const UNIT_GIB: Record<string, number> = { K: 1 / 1024 ** 2, M: 1 / 1024, G: 1, T: 1024 }

function toGib(n: number, unit: string): number | null {
  const factor = UNIT_GIB[unit.charAt(0).toUpperCase()]
  return factor === undefined ? null : n * factor
}

function fmtSize(gib: number, asTb: boolean): string {
  const n = asTb ? gib / 1024 : gib
  return (n >= 100 ? n.toFixed(0) : n.toFixed(1)).replace(/\.0$/, '')
}

export type Usage = { pct: number; used: string; total: string; unit: 'GB' | 'TB' }

const NUM_UNIT = String.raw`(\d+(?:\.\d+)?)\s*([KMGT](?:i?B)?)?`
const RATIO = new RegExp(String.raw`^\s*${NUM_UNIT}\s*/\s*${NUM_UNIT}\s*(?:\((\d+(?:\.\d+)?)%\))?\s*$`, 'i')

/**
 * "2.5 / 12.4 GB", "1536/5120MiB", "1.0T / 4.0T", "30G/52G (60%)" -> share used, sizes in GB or TB.
 * A unit given only once applies to both sides. A percentage in brackets wins over the computed one.
 */
export function parseUsage(value: string): Usage | null {
  const m = RATIO.exec(value)
  if (!m) return null
  const [, a, ua, b, ub, given] = m
  const unitA = ua ?? ub
  const unitB = ub ?? ua
  if (!unitA || !unitB) return null
  const used = toGib(Number(a), unitA)
  const total = toGib(Number(b), unitB)
  if (used === null || total === null || total <= 0) return null
  const asTb = total >= 1024
  const pct = given !== undefined ? Number(given) : (100 * used) / total
  return {
    pct: Math.min(100, Math.max(0, Math.round(pct))),
    used: fmtSize(used, asTb),
    total: fmtSize(total, asTb),
    unit: asTb ? 'TB' : 'GB',
  }
}

export type Percent = { pct: number; note: string | null }

/** "43% · resets Mon 09:00" -> 43 and "resets Mon 09:00". */
export function parsePercent(value: string): Percent | null {
  const m = /^\s*(\d+(?:\.\d+)?)\s*%\s*(?:·\s*(.+?))?\s*$/.exec(value)
  if (!m) return null
  return { pct: Math.min(100, Math.max(0, Math.round(Number(m[1])))), note: m[2] ?? null }
}

export type Arrays = { total: number; bad: string[]; list: { name: string; ok: boolean }[] }

/** "md0:[UU] md1:[U_]" (mdstat members, "_" = missing disk) -> per-array health. */
export function parseArrays(value: string): Arrays | null {
  const parts = value.trim().split(/\s+/)
  const list: { name: string; ok: boolean }[] = []
  for (const p of parts) {
    const m = /^([\w-]+):\[([U_]+)\]$/.exec(p)
    if (!m) return null
    list.push({ name: m[1]!, ok: !m[2]!.includes('_') })
  }
  if (list.length === 0) return null
  return { total: list.length, bad: list.filter((a) => !a.ok).map((a) => a.name), list }
}

const UNIT_STATES = new Set(['active', 'inactive', 'failed', 'activating', 'deactivating', 'reloading'])

/** A metric as the page shows it: a short value for the tile, the full one for details. */
export type Shown = { label: string; value: string; detail?: string; bad?: boolean }

/**
 * Humanises a component's metrics: sizes to GB/TB ("2.5 of 8 GB"), RAID lists to a count, and
 * three or more systemd unit states ("active", "failed", ...) folded into one "Active n of m" line.
 * A percentage with a note keeps the note once, as its detail ("43%", then "resets Mon 09:00").
 */
export function humanize(metrics: Metric[]): Shown[] {
  const units = metrics.filter((m) => UNIT_STATES.has(m.value.trim().toLowerCase()))
  const fold = units.length >= 3
  const out: Shown[] = []
  let folded = false
  for (const m of metrics) {
    if (fold && units.includes(m)) {
      if (folded) continue
      folded = true
      const inactive = units.filter((u) => u.value.trim().toLowerCase() !== 'active')
      out.push({
        label: 'Active',
        value: `${units.length - inactive.length} of ${units.length}`,
        detail: units.map((u) => `${u.label}: ${u.value}`).join('\n'),
        bad: inactive.length > 0,
      })
      continue
    }
    const arrays = parseArrays(m.value)
    if (arrays) {
      out.push({
        label: m.label,
        value: arrays.bad.length
          ? `${arrays.bad.length} of ${arrays.total} degraded`
          : `${arrays.total} healthy`,
        detail: arrays.list.map((a) => `${a.name}: ${a.ok ? 'healthy' : 'degraded'}`).join('\n'),
        bad: arrays.bad.length > 0,
      })
      continue
    }
    const usage = parseUsage(m.value)
    if (usage) {
      out.push({
        label: m.label,
        value: `${usage.used} of ${usage.total} ${usage.unit}`,
        detail: `${usage.pct}% used`,
      })
      continue
    }
    const pct = parsePercent(m.value)
    if (pct?.note) {
      out.push({ label: m.label, value: `${pct.pct}%`, detail: pct.note })
      continue
    }
    out.push({ label: m.label, value: m.value })
  }
  return out
}

const squash = (s: string) => s.toLowerCase().replace(/\s+/g, '')

// About what fits on one tile line at phone width (13 px text); a second metric past it is dropped.
const FACE_CHARS = 40

/**
 * Up to two metrics for the tile face, skipping ones the summary already says; the second only
 * when both fit on one line. Everything stays in the details.
 */
export function keyMetrics(c: StatusComponent, shown: Shown[] = humanize(c.metrics)): Shown[] {
  const summary = squash(c.summary)
  const raw = new Map(c.metrics.map((m) => [m.label, m.value]))
  const [first, second] = shown.filter((s) => {
    const v = squash(raw.get(s.label) ?? s.value)
    return !(v && summary.includes(v)) && !summary.includes(squash(s.value))
  })
  if (!first) return []
  const size = (s: Shown) => s.label.length + s.value.length
  return second && size(first) + size(second) <= FACE_CHARS ? [first, second] : [first]
}

// ---- Key gauges -------------------------------------------------------------------------------

export type Meter = { label: string; pct: number | null; value: string; caption: string | null }
export type Gauge = { id: string; title: string; componentId: string; meters: Meter[] }

type MeterSpec = { label: string; metric: RegExp }
type GaugeSpec = { id: string; title: string; componentId: string; meters: MeterSpec[] }

// Which components and metric labels feed the gauges (labels as the collector sends them).
// The README lists them; change them here to match your own collector.
const GAUGES: GaugeSpec[] = [
  { id: 'server-ram', title: 'Server memory', componentId: 'server', meters: [{ label: 'RAM', metric: /^ram/i }] },
  {
    id: 'server-disk',
    title: 'Server disk',
    componentId: 'storage',
    meters: [{ label: 'Disk', metric: /^disk/i }],
  },
  {
    id: 'vm',
    title: 'Virtual machine',
    componentId: 'vm',
    meters: [
      { label: 'Disk', metric: /^disk/i },
      { label: 'RAM', metric: /^ram/i },
    ],
  },
  {
    id: 'quota',
    title: 'Weekly quota',
    componentId: 'quota',
    meters: [
      { label: 'All', metric: /^all$/i },
      { label: 'Premium', metric: /^premium$/i },
    ],
  },
]

function meter(spec: MeterSpec, metrics: Metric[]): Meter | null {
  const m = metrics.find((x) => spec.metric.test(x.label.trim()))
  if (!m) return null
  const usage = parseUsage(m.value)
  if (usage)
    return { label: spec.label, pct: usage.pct, value: `${usage.pct}%`, caption: `${usage.used} of ${usage.total} ${usage.unit}` }
  const pct = parsePercent(m.value)
  if (pct) return { label: spec.label, pct: pct.pct, value: `${pct.pct}%`, caption: pct.note }
  return { label: spec.label, pct: null, value: m.value, caption: null }
}

/** The key gauges that have data; a gauge whose component or metrics are missing is left out. */
export function gauges(components: StatusComponent[]): Gauge[] {
  const out: Gauge[] = []
  for (const g of GAUGES) {
    const c = components.find((x) => x.id === g.componentId)
    if (!c) continue
    const meters = g.meters.map((s) => meter(s, c.metrics)).filter((m): m is Meter => m !== null)
    if (meters.length) out.push({ id: g.id, title: g.title, componentId: c.id, meters })
  }
  return out
}

export type Level = 'ok' | 'high' | 'critical'

/** 80 % is where the collector starts warning about quotas; 95 % is nearly full. */
export function level(pct: number): Level {
  return pct >= 95 ? 'critical' : pct >= 80 ? 'high' : 'ok'
}
