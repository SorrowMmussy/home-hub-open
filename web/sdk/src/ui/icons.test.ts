import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { Icon, iconNames } from './icons'

// Icon names of the Budget module's category groups.
const budgetIcons = [
  'wallet',
  'house',
  'smile',
  'book',
  'car',
  'sun',
  'bear',
  'piggy',
  'heart',
  'umbrella',
  'folder',
  'cart',
  'paw',
  'question',
  'fork',
  'cross',
]

// Shared UI icons.
const uiIcons = [
  'alert',
  'search',
  'chevron-left',
  'chevron-right',
  'chevron-down',
  'more',
  'upload',
  'pencil',
  'plus',
  'x',
]

// Icons of the Fitness module: no fallback dot on any of its screens.
const fitnessIcons = [
  'tick',
  'dumbbell',
  'timer',
  'scale',
  'lock',
  'unlock',
  'repeat',
  'shuffle',
  'minus',
  'external',
  'trending-up',
  'refresh',
]

const render = (name: string) => renderToStaticMarkup(createElement(Icon, { name }))

describe('icons', () => {
  it('registers every budget category icon', () => {
    for (const name of budgetIcons) {
      expect(iconNames).toContain(name)
    }
  })

  it('renders a real glyph, not the fallback, for every budget category icon', () => {
    const fallback = render('definitely-not-an-icon')
    for (const name of budgetIcons) {
      expect(render(name), name).not.toBe(fallback)
    }
  })

  it('registers every shared UI icon with its own real glyph', () => {
    const fallback = render('definitely-not-an-icon')
    const glyphs = uiIcons.map(render)
    for (const [i, name] of uiIcons.entries()) {
      expect(iconNames, name).toContain(name)
      expect(glyphs[i], name).not.toBe(fallback)
    }
    expect(new Set(glyphs).size).toBe(uiIcons.length)
  })

  it('registers the 12 fitness icons, each with its own glyph (tick is not the boxed check)', () => {
    const fallback = render('definitely-not-an-icon')
    const glyphs = [...fitnessIcons, 'check'].map(render)
    for (const [i, name] of fitnessIcons.entries()) {
      expect(iconNames, name).toContain(name)
      expect(glyphs[i], name).not.toBe(fallback)
    }
    expect(new Set(glyphs).size).toBe(fitnessIcons.length + 1)
  })

  it('keeps the registry keys alphabetical', () => {
    expect(iconNames).toEqual([...iconNames].sort())
  })
})
