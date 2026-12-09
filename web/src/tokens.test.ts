import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { THEMES, type ThemeDef } from './themes'

// Comments stripped so prose in them is never mistaken for rules.
const read = (file: string) =>
  readFileSync(join(process.cwd(), 'src', file), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
const indexCss = read('index.css')
const themesCss = read('themes.css')

/** Token map of the first rule whose selector list contains `selector`. */
function tokens(css: string, selector: string): Record<string, string> {
  for (const [, selectors, body] of css.matchAll(/([^{}]+)\{([^}]*)\}/g)) {
    // A rule may be preceded by `@import ...;` statements; the selector is what follows the last `;`.
    const list = selectors!.split(',').map((s) => s.slice(s.lastIndexOf(';') + 1).trim())
    if (list.includes(selector)) {
      return Object.fromEntries(
        [...body!.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6})/gi)].map((m) => [m[1]!, m[2]!]),
      )
    }
  }
  return {}
}

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  }) as [number, number, number]
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number]
  return (hi + 0.05) / (lo + 0.05)
}

/** `fg` at `alpha` over `bg` (both #rrggbb). */
function mix(fg: string, bg: string, alpha: number): string {
  const channel = (hex: string, i: number) => parseInt(hex.slice(i, i + 2), 16)
  return `#${[1, 3, 5]
    .map((i) => Math.round(channel(fg, i) * alpha + channel(bg, i) * (1 - alpha)).toString(16).padStart(2, '0'))
    .join('')}`
}

const light = tokens(indexCss, ':root')
const dark = { ...light, ...tokens(indexCss, '.dark') }

// [foreground, background, minimum ratio]
const pairs: [string, string, number][] = [
  ['fg', 'bg', 4.5],
  ['fg', 'surface', 4.5],
  ['fg-2', 'bg', 4.5],
  ['fg-2', 'surface', 4.5],
  ['fg-2', 'surface-2', 4.5],
  ['fg-3', 'bg', 4.5],
  ['fg-3', 'surface', 4.5],
  ['fg-3', 'surface-2', 4.5],
  ['accent-fg', 'accent', 4.5],
  ['accent-fg', 'accent-hover', 4.5],
  ['accent', 'bg', 4.5],
  ['accent', 'surface', 4.5],
  ['out', 'surface', 4.5],
  ['out', 'surface-2', 4.5],
  ['in', 'surface', 4.5],
  ['in', 'surface-2', 4.5],
  ['warn', 'surface', 4.5], // "needs attention" text
  ['warn', 'surface-2', 4.5],
  ['accent', 'surface-2', 3], // icons and focus rings only (non-text, 3:1)
]

describe.each([
  ['light', light],
  ['dark', dark],
])('%s theme contrast (WCAG 2.2 AA)', (_name, theme) => {
  it.each(pairs)('%s on %s is at least %s:1', (fg, bg, min) => {
    expect(theme[fg], `token ${fg}`).toBeDefined()
    expect(theme[bg], `token ${bg}`).toBeDefined()
    expect(contrast(theme[fg]!, theme[bg]!)).toBeGreaterThanOrEqual(min)
  })
})

it('uses the design.md accent and money colors', () => {
  expect(dark.accent).toBe('#3b82f6')
  expect(light.accent).toBe('#1d4ed8')
  expect([dark.out, light.out]).toEqual(['#f87171', '#b91c1c'])
  expect([dark.in, light.in]).toEqual(['#4ade80', '#15803d'])
  expect([dark.warn, light.warn]).toEqual(['#fbbf24', '#92400e'])
})

// Chart tokens: one light and one dark value, validated as a
// set for colour-blind separation, so every theme uses exactly the values of its base. Never text.
const viz = {
  light: {
    'viz-in': '#3358d4',
    'viz-out': '#cc4e00',
    'viz-invest': '#53b9ab',
    'viz-in-1': '#1f2d5c',
    'viz-in-2': '#3358d4',
    'viz-in-3': '#8da4ef',
  },
  dark: {
    'viz-in': '#3e63dd',
    'viz-out': '#f76b15',
    'viz-invest': '#0eb39e',
    'viz-in-1': '#9eb1ff',
    'viz-in-2': '#3e63dd',
    'viz-in-3': '#3a4f97',
  },
}

describe('every registry theme', () => {
  const required = pairs.flatMap(([a, b]) => [a, b]).filter((t, i, all) => all.indexOf(t) === i)

  it.each(THEMES)('$id ($base) defines every token and passes AA contrast', (def) => {
    // light/dark come from index.css; every other theme has its own complete block in themes.css.
    const t =
      def.id === 'light' ? light : def.id === 'dark' ? dark : tokens(themesCss, `[data-theme='${def.id}']`)
    for (const token of required) expect(t[token], `${def.id}: token ${token}`).toBeDefined()
    for (const [fg, bg, min] of pairs) {
      expect(contrast(t[fg]!, t[bg]!), `${def.id}: ${fg} on ${bg}`).toBeGreaterThanOrEqual(min)
    }
  })

  it.each(THEMES)('$id ($base) uses the chart tokens of its base', (def) => {
    const t =
      def.id === 'light' ? light : def.id === 'dark' ? dark : tokens(themesCss, `[data-theme='${def.id}']`)
    const expected = viz[def.base]
    for (const [token, value] of Object.entries(expected)) {
      expect(t[token]?.toLowerCase(), `${def.id}: token ${token}`).toBe(value)
    }
  })

  it('exposes every new token as a Tailwind color alias', () => {
    for (const token of ['warn', ...Object.keys(viz.light)]) {
      expect(indexCss).toContain(`--color-${token}: var(--${token});`)
    }
  })

  // The SDK Badge tone="warn" (web/sdk/src/ui/basic.tsx): --warn text on a 12 % --warn tint, on any
  // page or card background. Blended in sRGB, a close stand-in for Tailwind's color-mix.
  it.each(THEMES)('$id: the warn Badge text passes AA on its tint', (def) => {
    const t =
      def.id === 'light' ? light : def.id === 'dark' ? dark : tokens(themesCss, `[data-theme='${def.id}']`)
    for (const under of ['bg', 'surface', 'surface-2']) {
      const tint = mix(t.warn!, t[under]!, 0.12)
      expect(contrast(t.warn!, tint), `${def.id}: warn on its tint over ${under}`).toBeGreaterThanOrEqual(4.5)
    }
  })

  it.each(THEMES.filter((t) => t.id !== 'light' && t.id !== 'dark'))(
    '$id background luminance matches its $base base',
    (def) => {
      const bg = luminance(tokens(themesCss, `[data-theme='${def.id}']`).bg!)
      expect(bg > 0.5).toBe(def.base === 'light')
    },
  )

  // themes.css stays a pure palette file. Gradients, glass and glow live in index.css (visual system v3)
  // and are derived from these tokens with color-mix, so they follow every theme.
  it('themes.css has no gradients or blur outside the swatch preview', () => {
    const outsideSwatch = themesCss.split('.theme-swatch')[0]!
    expect(outsideSwatch).not.toMatch(/gradient|blur/)
  })
})

// ---------------------------------------------------------------------------------------------------
// Hub design v2. The derived colours are read out of
// index.css, so an edit of the CSS is what gets tested; the maths below is the browser's.
// ---------------------------------------------------------------------------------------------------

type Vec3 = [number, number, number]

const hexToRgb = (hex: string): Vec3 =>
  [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255) as Vec3
const rgbToHex = (rgb: Vec3): string =>
  `#${rgb
    .map((c) => Math.round(Math.min(1, Math.max(0, c)) * 255).toString(16).padStart(2, '0'))
    .join('')}`

// sRGB transfer curve (CSS Color 4).
const toLinear = (c: number) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)
const toGamma = (c: number) => (c <= 0.0031308 ? c * 12.92 : 1.055 * c ** (1 / 2.4) - 0.055)

const times = (m: [Vec3, Vec3, Vec3], v: Vec3): Vec3 =>
  m.map((row) => row[0] * v[0] + row[1] * v[1] + row[2] * v[2]) as Vec3

// OKLab (Björn Ottosson, 2020), from and to linear sRGB.
const LMS: [Vec3, Vec3, Vec3] = [
  [0.4122214708, 0.5363325363, 0.0514459929],
  [0.2119034982, 0.6806995451, 0.1073969566],
  [0.0883024619, 0.2817188376, 0.6299787005],
]
const LAB: [Vec3, Vec3, Vec3] = [
  [0.2104542553, 0.793617785, -0.0040720468],
  [1.9779984951, -2.428592205, 0.4505937099],
  [0.0259040371, 0.7827717662, -0.808675766],
]
const LMS_FROM_LAB: [Vec3, Vec3, Vec3] = [
  [1, 0.3963377774, 0.2158037573],
  [1, -0.1055613458, -0.0638541728],
  [1, -0.0894841775, -1.291485548],
]
const RGB_FROM_LMS: [Vec3, Vec3, Vec3] = [
  [4.0767416621, -3.3077115913, 0.2309699292],
  [-1.2684380046, 2.6097574011, -0.3413193965],
  [-0.0041960863, -0.7034186147, 1.707614701],
]

const linearToOklab = (rgb: Vec3): Vec3 => times(LAB, times(LMS, rgb).map(Math.cbrt) as Vec3)
const oklab = (hex: string): Vec3 => linearToOklab(hexToRgb(hex).map(toLinear) as Vec3)
const fromOklab = (lab: Vec3): string =>
  rgbToHex(times(RGB_FROM_LMS, times(LMS_FROM_LAB, lab).map((c) => c ** 3) as Vec3).map(toGamma) as Vec3)

/** `color-mix(in oklab, a p%, b)` for two opaque colours, as the 8-bit colour that gets painted. */
function mixOklab(a: string, p: number, b: string): string {
  const [la, lb] = [oklab(a), oklab(b)]
  return fromOklab(la.map((x, i) => x * p + lb[i]! * (1 - p)) as Vec3)
}

/** Euclidean distance in OKLab, x 100 (ΔE). */
const deltaE = (a: Vec3, b: Vec3) => 100 * Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2])

/** Every declaration of the first rule whose selector list contains `selector`, whitespace collapsed. */
function declarations(css: string, selector: string): Record<string, string> {
  for (const [, selectors, body] of css.matchAll(/([^{}]+)\{([^}]*)\}/g)) {
    const list = selectors!.split(',').map((s) => s.slice(s.lastIndexOf(';') + 1).trim())
    if (list.includes(selector)) {
      return Object.fromEntries(
        [...body!.matchAll(/--([\w-]+):\s*([^;]+);/g)].map((m) => [m[1]!, m[2]!.replace(/\s+/g, ' ').trim()]),
      )
    }
  }
  return {}
}

// Block "2. Derived colours" on `:root, [data-theme]`.
const derivedBlock = declarations(indexCss, '[data-theme]')

/** `--name: color-mix(in oklab, var(--from) N%, var(--to) | transparent)`; `to` null = transparent. */
type Formula = { from: string; share: number; to: string | null }
const formulas: Record<string, Formula> = {}
const aliases: Record<string, string> = {}
for (const [name, value] of Object.entries(derivedBlock)) {
  const m = value.match(/^color-mix\(in oklab, var\(--([\w-]+)\) ([\d.]+)%, (?:var\(--([\w-]+)\)|transparent)\)$/)
  if (m) formulas[name] = { from: m[1]!, share: Number(m[2]) / 100, to: m[3] ?? null }
  const alias = value.match(/^var\(--([\w-]+)\)$/)
  if (alias) aliases[name] = alias[1]!
}

// The backdrop's strongest accent share, per base: the largest of its `light-dark(... N%, ... M%)` washes.
const washes = [
  ...(derivedBlock.backdrop ?? '').matchAll(
    /light-dark\(color-mix\(in oklab, var\(--accent\) ([\d.]+)%, transparent\), color-mix\(in oklab, var\(--accent\) ([\d.]+)%, transparent\)\)/g,
  ),
]
const backdropPeak = {
  light: Math.max(...washes.map((m) => Number(m[1]) / 100)),
  dark: Math.max(...washes.map((m) => Number(m[2]) / 100)),
}

/** `--name: light-dark(#a, #b)` chart colours: [light value, dark value]. */
const lightDark: Record<string, [string, string]> = {}
for (const [name, value] of Object.entries(derivedBlock)) {
  const m = value.match(/^light-dark\((#[0-9a-f]{6}), (#[0-9a-f]{6})\)$/i)
  if (m) lightDark[name] = [m[1]!.toLowerCase(), m[2]!.toLowerCase()]
}

const themeTokens = (def: ThemeDef): Record<string, string> =>
  def.id === 'light' ? light : def.id === 'dark' ? dark : tokens(themesCss, `[data-theme='${def.id}']`)

/** One theme with its derived colours resolved. */
type V2 = {
  id: string
  base: ThemeDef['base']
  /** An opaque token (theme or derived) as #rrggbb. */
  c: (name: string) => string
  /** A see-through layer token (`hover`, `press`, `track`) composited over `under`. */
  over: (layer: string, under: string) => string
  /** `bg` under the backdrop at its strongest. */
  backdropBg: string
}

function v2(def: ThemeDef): V2 {
  const t = themeTokens(def)
  const c = (name: string): string => {
    const own = t[name]
    if (own) return own.toLowerCase()
    const alias = aliases[name]
    if (alias) return c(alias)
    const f = formulas[name]
    if (!f) throw new Error(`${def.id}: no value for --${name}`)
    if (f.to === null) throw new Error(`--${name} is see-through: use over()`)
    return mixOklab(c(f.from), f.share, c(f.to))
  }
  const over = (layer: string, under: string): string => {
    const f = formulas[layer]
    if (!f || f.to !== null) throw new Error(`--${layer} is not a see-through layer`)
    // Mixed with transparent, the colour keeps its own value at share alpha; browsers then composite
    // in gamma sRGB, a plain per-channel blend.
    return mix(c(f.from), under, f.share)
  }
  return { id: def.id, base: def.base, c, over, backdropBg: mix(c('accent'), c('bg'), backdropPeak[def.base]) }
}

const v2Themes = THEMES.map(v2)
const INKS = ['accent', 'in', 'out', 'warn'] as const

/** A pair to measure: [label, foreground, background]. */
type Pair = [string, string, string]
/** One line of the design system's contrast table. `parts` are its sub-columns ("3.48 / 3.24 / ..."), each with its own minimum. */
type Line = {
  pair: string
  needed: number | null
  parts: ((t: V2) => Pair[])[]
  /** The "Minimum" and "Worst theme" columns, one entry per part; null = not stated. */
  doc: { min: number; worst: string[] }[] | null
}

const on = (t: V2, fg: string, bgs: string[]): Pair[] => bgs.map((bg) => [`${fg} on ${bg}`, t.c(fg), t.c(bg)])

const LINES: Line[] = [
  {
    pair: 'fg, fg-2, fg-3 on bg, surface, surface-2',
    needed: 4.5,
    parts: [(t) => ['fg', 'fg-2', 'fg-3'].flatMap((fg) => on(t, fg, ['bg', 'surface', 'surface-2']))],
    doc: null, // "4.5 (pinned today)": no worst theme stated
  },
  {
    pair: 'fg-3 on a hovered row',
    needed: 4.5,
    parts: [(t) => [['fg-3 on hover over surface', t.c('fg-3'), t.over('hover', t.c('surface'))]]],
    doc: [{ min: 5.15, worst: ['dark'] }],
  },
  {
    pair: 'fg-3 on a pressed row',
    needed: 4.5,
    parts: [(t) => [['fg-3 on press over surface', t.c('fg-3'), t.over('press', t.c('surface'))]]],
    doc: [{ min: 4.56, worst: ['dark'] }],
  },
  ...(
    [
      ['accent', 5.5, 'dark'],
      ['in', 6.03, 'light'],
      ['out', 6.13, 'forest'],
      ['warn', 7.21, 'sage'],
    ] as const
  ).map(
    ([s, min, worst]): Line => ({
      pair: `${s}-ink on ${s}-soft`,
      needed: 4.5,
      parts: [(t) => on(t, `${s}-ink`, [`${s}-soft`])],
      doc: [{ min, worst: [worst] }],
    }),
  ),
  {
    pair: 'any -ink on surface, surface-2, bg',
    needed: 4.5,
    parts: [(t) => INKS.flatMap((s) => on(t, `${s}-ink`, ['surface', 'surface-2', 'bg']))],
    doc: [{ min: 5.78, worst: ['dark'] }],
  },
  {
    pair: 'any -ink on a hovered surface or hovered *-soft',
    needed: 4.5,
    parts: [
      (t) =>
        INKS.flatMap((s): Pair[] => [
          [`${s}-ink on hover over surface`, t.c(`${s}-ink`), t.over('hover', t.c('surface'))],
          [`${s}-ink on hover over ${s}-soft`, t.c(`${s}-ink`), t.over('hover', t.c(`${s}-soft`))],
        ]),
    ],
    doc: [{ min: 4.67, worst: ['dark'] }],
  },
  {
    pair: 'accent-fg on accent, accent-hover',
    needed: 4.5,
    parts: [(t) => on(t, 'accent-fg', ['accent', 'accent-hover'])],
    doc: [{ min: 5.14, worst: ['dark'] }],
  },
  {
    pair: 'out-fg on out',
    needed: 4.5,
    parts: [(t) => on(t, 'out-fg', ['out'])],
    doc: [{ min: 5.93, worst: ['forest'] }],
  },
  {
    pair: 'line-strong on surface / bg / surface-2 / hovered surface',
    needed: 3,
    parts: [
      (t) => on(t, 'line-strong', ['surface']),
      (t) => on(t, 'line-strong', ['bg']),
      (t) => on(t, 'line-strong', ['surface-2']),
      (t) => [['line-strong on hover over surface', t.c('line-strong'), t.over('hover', t.c('surface'))]],
    ],
    // "Light, Sage": the worst theme of each part is one of the two.
    doc: [3.48, 3.24, 3.12, 3.08].map((min) => ({ min, worst: ['light', 'sage'] })),
  },
  {
    pair: 'line-strong on bg under the backdrop at its strongest',
    needed: 3,
    parts: [(t) => [['line-strong on the backdrop', t.c('line-strong'), t.backdropBg]]],
    doc: [{ min: 3.01, worst: ['light'] }],
  },
  {
    pair: 'fg-3 / accent-ink on bg under the backdrop at its strongest',
    needed: 4.5,
    parts: [
      (t) => [['fg-3 on the backdrop', t.c('fg-3'), t.backdropBg]],
      (t) => [['accent-ink on the backdrop', t.c('accent-ink'), t.backdropBg]],
    ],
    doc: [
      { min: 5.47, worst: ['light'] },
      { min: 6.08, worst: ['dark'] },
    ],
  },
  {
    pair: 'ring on bg under the backdrop at its strongest',
    needed: 3,
    parts: [(t) => [['ring on the backdrop', t.c('ring'), t.backdropBg]]],
    doc: [{ min: 4.46, worst: ['dark'] }],
  },
  {
    pair: 'ring (accent) on bg / surface / surface-2',
    needed: 3,
    parts: [(t) => on(t, 'ring', ['bg']), (t) => on(t, 'ring', ['surface']), (t) => on(t, 'ring', ['surface-2'])],
    doc: [5.14, 4.73, 4.22].map((min) => ({ min, worst: ['dark'] })),
  },
  {
    pair: 'accent bar on accent-soft (selected marker)',
    needed: 3,
    parts: [(t) => on(t, 'accent', ['accent-soft'])],
    doc: [{ min: 4.02, worst: ['dark'] }],
  },
  {
    pair: 'line on surface',
    needed: null, // decoration only
    parts: [(t) => on(t, 'line', ['surface'])],
    doc: [{ min: 1.41, worst: ['dark'] }],
  },
]

describe('design v2: derived colours', () => {
  it('index.css declares every derived token of 2.2', () => {
    const names = ['line-strong', 'hover', 'press', 'track', 'out-fg', 'ring', 'scrim', 'backdrop']
    names.push(...INKS.flatMap((s) => [`${s}-soft`, `${s}-ink`]), 'elev-1', 'elev-2', 'elev-3')
    for (const name of names) expect(derivedBlock[name], `--${name}`).toBeDefined()
  })

  it('reads every color-mix and alias the 2.4 checks rely on', () => {
    for (const name of ['line-strong', ...INKS.flatMap((s) => [`${s}-soft`, `${s}-ink`])]) {
      expect(formulas[name]?.to, `--${name} mixes two opaque colours`).toEqual(expect.any(String))
    }
    for (const name of ['hover', 'press', 'track']) {
      expect(formulas[name]?.to, `--${name} mixes with transparent`).toBeNull()
    }
    expect(aliases).toMatchObject({ 'out-fg': 'surface', ring: 'accent' })
    expect(washes.length, 'backdrop washes').toBeGreaterThan(0)
  })

  it('mixes in OKLab like the browser', () => {
    expect(mixOklab('#123456', 1, '#abcdef')).toBe('#123456')
    expect(mixOklab('#123456', 0, '#abcdef')).toBe('#abcdef')
    expect(mixOklab('#000000', 0.5, '#ffffff')).toBe('#636363') // OKLab L 0.5
    expect(fromOklab(oklab('#3b82f6'))).toBe('#3b82f6')
  })
})

describe.each(LINES.filter((l) => l.needed !== null))('design v2 guarantee (2.4): $pair', (line) => {
  it.each(v2Themes)(`$id ($base) is at least ${line.needed}:1`, (t) => {
    for (const [label, fg, bg] of line.parts.flatMap((part) => part(t))) {
      expect(contrast(fg, bg), `${t.id}: ${label}`).toBeGreaterThanOrEqual(line.needed!)
    }
  })
})

describe('design v2 worst cases match the documented ones (2.4, 12)', () => {
  /** Minimum ratio of one part over all themes, and the theme where it happens. */
  const worst = (part: (t: V2) => Pair[]) =>
    v2Themes
      .map((t) => ({ id: t.id, ratio: Math.min(...part(t).map(([, fg, bg]) => contrast(fg, bg))) }))
      .reduce((a, b) => (b.ratio < a.ratio ? b : a))

  // Soft check: the document rounds to two decimals; ±0.05 absorbs rounding, not a broken guarantee.
  it.each(LINES.filter((l) => l.doc !== null))('$pair', (line) => {
    line.parts.forEach((part, i) => {
      const doc = line.doc![i]!
      const got = worst(part)
      expect.soft(Math.abs(got.ratio - doc.min), `part ${i + 1}: documented ${doc.min}, computed ${got.ratio.toFixed(3)} (${got.id})`).toBeLessThanOrEqual(0.05)
      expect.soft(doc.worst, `part ${i + 1}: worst theme`).toContain(got.id)
    })
  })
})

// Section 12, one row per theme: line-strong, accent-soft, accent-ink, then the ratios line-strong on
// surface, accent / in / out / warn ink on soft, out-fg on out, fg-3 on a hovered row.
const APPENDIX: Record<string, [string, string, string, number[]]> = {
  light: ['#838a96', '#dde8fc', '#1b41a4', [3.48, 7.28, 6.03, 7.15, 7.52, 6.47, 5.6]],
  sage: ['#7e8a82', '#deeae1', '#205f38', [3.52, 6.16, 7.24, 6.82, 7.21, 6.35, 5.73]],
  apricot: ['#8a847d', '#f3e3dc', '#843f15', [3.61, 6.23, 7.33, 6.87, 7.28, 6.32, 5.95]],
  lavender: ['#837d8a', '#e5e1f9', '#542d9c', [3.89, 7.38, 7.42, 6.97, 7.43, 6.31, 6.56]],
  sky: ['#7d858a', '#dde8f1', '#165580', [3.68, 6.38, 7.33, 6.88, 7.36, 6.35, 6.04]],
  rose: ['#8a7d80', '#f9e0e3', '#962346', [3.85, 6.4, 7.41, 6.96, 7.44, 6.32, 6.45]],
  sand: ['#8a867d', '#ede6dc', '#6d4c18', [3.57, 6.29, 7.28, 6.88, 7.27, 6.36, 5.79]],
  dark: ['#6a717d', '#1d283b', '#689ef6', [3.54, 5.5, 8.49, 6.54, 8.78, 6.29, 5.15]],
  ember: ['#817773', '#3c231b', '#f78564', [3.95, 5.86, 8.43, 6.44, 8.67, 6.23, 5.86]],
  ruby: ['#817375', '#3b2023', '#f2828f', [3.88, 5.9, 8.69, 6.56, 8.84, 6.35, 5.77]],
  forest: ['#73817a', '#1c3425', '#6cc684', [4.02, 6.41, 7.97, 6.13, 8.19, 5.93, 5.87]],
  midnight: ['#737781', '#1f273b', '#80a4f3', [3.92, 6.04, 8.61, 6.61, 8.83, 6.35, 5.84]],
  violet: ['#7a7381', '#2d223b', '#bb91f1', [3.87, 6.01, 8.75, 6.63, 8.87, 6.39, 5.77]],
  copper: ['#817973', '#39271b', '#e29463', [3.98, 5.84, 8.25, 6.34, 8.51, 6.14, 5.86]],
  slate: ['#747981', '#242a31', '#94a9bf', [3.94, 5.99, 8.49, 6.46, 8.7, 6.24, 5.83]],
  teal: ['#738081', '#1d3635', '#6cd7c8', [4.03, 7.47, 8.03, 6.14, 8.24, 5.96, 5.84]],
  amber: ['#817c73', '#382e1b', '#e0b15f', [4.0, 6.75, 8.16, 6.19, 8.25, 6.0, 5.89]],
  indigo: ['#737381', '#22233b', '#939df2', [3.84, 6.08, 8.89, 6.72, 9.11, 6.48, 5.74]],
  aurora: ['#727b82', '#1a3232', '#6cd2a6', [3.96, 7.38, 8.35, 6.38, 8.59, 6.17, 5.83]],
  nebula: ['#7b7283', '#371b37', '#f077c3', [3.89, 5.92, 8.85, 6.69, 9.05, 6.46, 5.87]],
}

describe('design v2 values per theme match the appendix (12)', () => {
  /** Largest per-channel difference of two #rrggbb colours, in 8-bit steps. */
  const channelGap = (a: string, b: string) =>
    Math.max(...hexToRgb(a).map((x, i) => Math.round(Math.abs(x - hexToRgb(b)[i]!) * 255)))

  it('lists every registry theme', () => {
    expect(Object.keys(APPENDIX).sort()).toEqual(THEMES.map((t) => t.id).sort())
  })

  // Soft check, like the worst cases above: hex within one 8-bit step, ratios within ±0.05.
  it.each(v2Themes)('$id', (t) => {
    const row = APPENDIX[t.id]
    expect(row, t.id).toBeDefined()
    const [lineStrong, accentSoft, accentInk, ratios] = row!
    for (const [name, documented] of [
      ['line-strong', lineStrong],
      ['accent-soft', accentSoft],
      ['accent-ink', accentInk],
    ] as const) {
      expect.soft(channelGap(t.c(name), documented), `${t.id}: --${name} ${t.c(name)}, documented ${documented}`).toBeLessThanOrEqual(1)
    }
    const computed: Pair[] = [
      ...on(t, 'line-strong', ['surface']),
      ...INKS.flatMap((s) => on(t, `${s}-ink`, [`${s}-soft`])),
      ...on(t, 'out-fg', ['out']),
      ['fg-3 on a hovered row', t.c('fg-3'), t.over('hover', t.c('surface'))],
    ]
    computed.forEach(([label, fg, bg], i) => {
      const got = contrast(fg, bg)
      expect.soft(Math.abs(got - ratios[i]!), `${t.id}: ${label} ${got.toFixed(3)}, documented ${ratios[i]}`).toBeLessThanOrEqual(0.05)
    })
  })
})

// ---- Chart colours ----

/** Colour-vision deficiency at full severity: Machado, Oliveira & Fernandes (2009), linear RGB. */
const CVD: Record<string, [Vec3, Vec3, Vec3]> = {
  protanopia: [
    [0.152286, 1.052583, -0.204868],
    [0.114503, 0.786281, 0.099216],
    [-0.003882, -0.048116, 1.051998],
  ],
  deuteranopia: [
    [0.367322, 0.860646, -0.227968],
    [0.280085, 0.672501, 0.047413],
    [-0.01182, 0.04294, 0.968881],
  ],
  tritanopia: [
    [1.255528, -0.076749, -0.178779],
    [-0.078411, 0.930809, 0.147602],
    [0.004733, 0.691367, 0.3039],
  ],
}

/** OKLab of `hex` as seen with `vision` ('normal' or a CVD key). */
function seen(hex: string, vision: string): Vec3 {
  const rgb = hexToRgb(hex).map(toLinear) as Vec3
  const m = CVD[vision]
  return linearToOklab(m ? (times(m, rgb).map((c) => Math.min(1, Math.max(0, c))) as Vec3) : rgb)
}

const VISIONS = ['normal', ...Object.keys(CVD)]
const SERIES = Array.from({ length: 8 }, (_, i) => `viz-${i + 1}`)
const RAMP = Array.from({ length: 5 }, (_, i) => `viz-seq-${i + 1}`)

/** A chart token in one theme: an alias of a theme token (viz-1..3) or the base's side of light-dark(). */
function vizColour(t: V2, name: string): string {
  const alias = aliases[name]
  if (alias) return t.c(alias)
  const pair = lightDark[name]
  if (!pair) throw new Error(`--${name} is neither var() nor light-dark(#, #)`)
  return pair[t.base === 'light' ? 0 : 1]
}

/** Neighbouring series pairs of one theme with their ΔE under `vision`. */
const neighbours = (t: V2, vision: string) =>
  SERIES.slice(1).map((name, i) => ({
    pair: `${SERIES[i]} / ${name}`,
    dE: deltaE(seen(vizColour(t, SERIES[i]!), vision), seen(vizColour(t, name), vision)),
  }))

// Series that may be under 3:1 against the sheet, per base (only with direct labels or a table twin).
const UNDER_3 = { light: ['viz-3', 'viz-5'], dark: [] as string[] }
// Weakest ramp step against the sheet, per base (7.2: "2.0:1 or more on light, 2.3:1 or more on dark").
const RAMP_FLOOR = { light: 2.0, dark: 2.3 }

describe('design v2 chart colours (7.2)', () => {
  it('index.css declares viz-1..8, the five-step ramp and viz-other', () => {
    expect(aliases).toMatchObject({ 'viz-1': 'viz-in', 'viz-2': 'viz-out', 'viz-3': 'viz-invest' })
    for (const name of [...SERIES.slice(3), ...RAMP]) expect(lightDark[name], `--${name}`).toBeDefined()
    expect(formulas['viz-other'], '--viz-other').toEqual({ from: 'fg-3', share: 0.45, to: 'surface' })
  })

  it('simulates colour-blind vision (grey stays grey, red and green collapse under deuteranopia)', () => {
    for (const vision of VISIONS) expect(deltaE(seen('#777777', vision), oklab('#777777'))).toBeLessThan(0.5)
    expect(deltaE(seen('#e53935', 'deuteranopia'), seen('#43a047', 'deuteranopia'))).toBeLessThan(
      deltaE(oklab('#e53935'), oklab('#43a047')) / 2,
    )
  })

  it.each(v2Themes)('$id ($base): every series is at least 3:1 on surface, or a documented exception', (t) => {
    for (const name of SERIES) {
      const ratio = contrast(vizColour(t, name), t.c('surface'))
      if (UNDER_3[t.base].includes(name)) continue
      expect(ratio, `${t.id}: --${name} on surface`).toBeGreaterThanOrEqual(3)
    }
  })

  it.each(v2Themes)('$id ($base): neighbouring series are ΔE 8+ apart colour-blind and 15+ in normal vision', (t) => {
    for (const vision of VISIONS) {
      for (const { pair, dE } of neighbours(t, vision)) {
        const floor = vision === 'normal' ? 15 : 8
        expect(dE, `${t.id}: ${pair} under ${vision}`).toBeGreaterThanOrEqual(floor)
      }
    }
  })

  it.each(v2Themes)('$id ($base): the ramp grows stronger step by step on surface', (t) => {
    const ratios = RAMP.map((name) => contrast(vizColour(t, name), t.c('surface')))
    expect(ratios[0], `${t.id}: --viz-seq-1 on surface`).toBeGreaterThanOrEqual(RAMP_FLOOR[t.base])
    ratios.slice(1).forEach((r, i) => {
      expect(r, `${t.id}: --${RAMP[i + 1]} vs --${RAMP[i]} on surface`).toBeGreaterThan(ratios[i]!)
    })
  })
})
