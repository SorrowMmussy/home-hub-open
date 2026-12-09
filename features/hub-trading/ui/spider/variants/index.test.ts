import { describe, expect, it } from 'vitest'
import { VARIANTS, collectVariants, pickVariant, styleLetter } from './index'
import { plainSpider } from './plain'
import type { SpiderVariant } from './types'

const make = (id: string, order?: number): SpiderVariant => ({ id, name: `Style ${id}`, description: 'A test style.', order, createSpider: plainSpider.createSpider })

describe('the spider styles on offer', () => {
  it('finds the style folders by itself: one today, the globe crawler', () => {
    expect(VARIANTS.map((v) => v.id)).toEqual(['globe'])
    expect(new Set(VARIANTS.map((v) => v.id)).size).toBe(VARIANTS.length)
    // The plain dot is the baseline, not a style to pick.
    expect(VARIANTS).not.toContain(plainSpider)
  })

  it('takes a default export or the four named exports, orders them, and drops what is not a style', () => {
    const a = make('alpha')
    const b = make('beta', 5)
    const found = collectVariants({
      './alpha/index.ts': { default: a },
      './beta/index.ts': { ...b },
      './gamma/index.ts': { variant: make('gamma', 1) },
      './twin/index.ts': { default: make('alpha') },
      './broken/index.ts': { default: { id: 'broken' } },
      './empty/index.ts': {},
      './none/index.ts': { default: { ...make('none') } },
    })
    expect(found.map((v) => v.id)).toEqual(['gamma', 'beta', 'alpha'])
    expect(found[2]).toBe(a)
  })

  it('picks the style the address names, else the remembered one, else the first', () => {
    const list = [make('one'), make('two'), make('three')]
    expect(pickVariant('two', 'three', list).id).toBe('two')
    expect(pickVariant(null, 'three', list).id).toBe('three')
    expect(pickVariant('no-such', 'three', list).id).toBe('three')
    expect(pickVariant(null, null, list).id).toBe('one')
    expect(pickVariant('gone', 'gone-too', list).id).toBe('one')
    // The plain dot only by its address, and when there is nothing else.
    expect(pickVariant('none', 'two', list)).toBe(plainSpider)
    expect(pickVariant(null, 'none', list).id).toBe('one')
    expect(pickVariant(null, null, [])).toBe(plainSpider)
  })

  it('with the one style on offer, the id of a removed style in the address or in storage gives the globe', () => {
    for (const gone of ['v5', 'swinger', 'walker', 'no-such']) {
      expect(pickVariant(gone, null).id).toBe('globe')
      expect(pickVariant(null, gone).id).toBe('globe')
      expect(pickVariant(gone, gone).id).toBe('globe')
    }
    expect(pickVariant(null, null).id).toBe('globe')
  })

  it('letters the styles A, B, C ...', () => {
    expect([0, 1, 4].map(styleLetter)).toEqual(['A', 'B', 'E'])
  })
})
