// Every spider style of the page. A style is a folder here with an `index.ts` whose default export is
// a `SpiderVariant` (see types.ts and README.md); it is found by the glob below, so adding one means
// adding a folder and nothing else. This file is only for the page and the tests: the engine never
// imports it (it gets its variant handed in), so the engine also runs in plain node.

import { plainSpider } from './plain'
import type { SpiderVariant } from './types'

export const STYLE_PARAM = 'style'
export const STYLE_KEY = 'hub-trading:spider:style'

type Loaded = { default?: unknown } & Record<string, unknown>

const isVariant = (v: unknown): v is SpiderVariant =>
  typeof v === 'object' && v !== null && typeof (v as SpiderVariant).id === 'string' && typeof (v as SpiderVariant).name === 'string' && typeof (v as SpiderVariant).createSpider === 'function'

/** Order the styles for the switcher (`order`, then id) and drop what is not one, and doubles. */
export function collectVariants(modules: Record<string, unknown>): SpiderVariant[] {
  const out: SpiderVariant[] = []
  for (const mod of Object.values(modules)) {
    const m = mod as Loaded
    // `export default { id, name, description, createSpider }`, or the same four as named exports.
    const found = isVariant(m.default) ? m.default : isVariant(m.variant) ? m.variant : isVariant(m) ? (m as unknown as SpiderVariant) : null
    if (found && found.id !== plainSpider.id && !out.some((v) => v.id === found.id)) out.push(found)
  }
  return out.sort((a, b) => (a.order ?? 100) - (b.order ?? 100) || a.id.localeCompare(b.id))
}

/** The styles on offer, in switcher order. The first is the default. */
export const VARIANTS: SpiderVariant[] = collectVariants(import.meta.glob('./*/index.ts', { eager: true }))

/** The letter a style has in the switcher: A for the first, B for the second, ... */
export const styleLetter = (index: number) => String.fromCharCode(65 + (index % 26))

/**
 * The style to show: the one the address names (`?style=<id>`), else the one this viewer chose last,
 * else the first. `?style=none` is the plain dot (the perf baseline; not in the switcher).
 */
export function pickVariant(fromUrl: string | null, remembered: string | null, variants: SpiderVariant[] = VARIANTS): SpiderVariant {
  if (fromUrl === plainSpider.id) return plainSpider
  return variants.find((v) => v.id === fromUrl) ?? variants.find((v) => v.id === remembered) ?? variants[0] ?? plainSpider
}
