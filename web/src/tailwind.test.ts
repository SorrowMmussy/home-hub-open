// @vitest-environment node
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { dirname, join, resolve } from 'node:path'
import { compile } from 'tailwindcss'
import { beforeAll, describe, expect, it } from 'vitest'

/**
 * Proves, with the installed Tailwind, that the names the design system promises really come out of
 * `src/index.css`: the type roles as whole roles, the `touch` variant, and the token utilities.
 * A Tailwind upgrade that changes how `@theme` or `@custom-variant` is read fails here, not in a browser.
 */
const require = createRequire(import.meta.url)
const tailwindRoot = dirname(require.resolve('tailwindcss/package.json'))
const src = join(process.cwd(), 'src')

let build: (candidates: string[]) => string

beforeAll(async () => {
  const compiler = await compile(readFileSync(join(src, 'index.css'), 'utf8'), {
    base: src,
    loadStylesheet: async (id, base) => {
      const path = id === 'tailwindcss' ? join(tailwindRoot, 'index.css') : resolve(base, id)
      return { path, base: dirname(path), content: readFileSync(path, 'utf8') }
    },
  })
  build = (candidates) => compiler.build(candidates)
})

/** The declarations of every rule for `.name`, joined (a role is two rules: the scale and its add-on). */
function rule(css: string, name: string): string {
  const escaped = name.replace(/[:/.()[\]]/g, '\\\\$&')
  const found = [...css.matchAll(new RegExp(`\\.${escaped}\\s*\\{([^}]*)\\}`, 'g'))].map((m) => m[1])
  return found.join('\n')
}

describe('type roles', () => {
  const roles: [string, { weight?: boolean; tracking?: boolean; extra?: string }][] = [
    ['micro', {}],
    ['meta', {}],
    ['body', {}],
    ['field', {}],
    ['lead', {}],
    ['heading', { weight: true, tracking: true, extra: 'word-spacing: 0.08em' }],
    ['title', { weight: true, tracking: true, extra: 'word-spacing: 0.08em' }],
    ['figure', { weight: true, tracking: true, extra: 'font-variant-numeric: proportional-nums' }],
    ['display', { weight: true, tracking: true, extra: 'font-variant-numeric: proportional-nums' }],
  ]

  it.each(roles)('text-%s is the whole role', (role, { weight, tracking, extra }) => {
    const body = rule(build([`text-${role}`]), `text-${role}`)
    expect(body).toContain(`font-size: var(--text-${role})`)
    expect(body).toContain(`var(--text-${role}--line-height)`)
    if (weight) expect(body).toContain(`var(--text-${role}--font-weight)`)
    else expect(body).not.toContain('font-weight')
    if (tracking) expect(body).toContain(`var(--text-${role}--letter-spacing)`)
    else expect(body).not.toContain('letter-spacing')
    if (extra) expect(body).toContain(extra)
  })

  it('a weight class still wins over the role (font-medium on text-title)', () => {
    // The role reads --tw-font-weight first, so the order of the two classes does not matter.
    expect(rule(build(['text-title']), 'text-title')).toMatch(/font-weight: var\(--tw-font-weight, var\(--text-title--font-weight\)\)/)
  })

  it('the role values are those of the design system, with the two phone sizes', () => {
    const css = build(['text-micro', 'text-meta', 'text-body', 'text-field', 'text-lead', 'text-heading', 'text-title', 'text-figure', 'text-display'])
    const value = (name: string) => css.match(new RegExp(`--${name}: ([^;]+);`))?.[1]
    expect(
      ['micro', 'meta', 'body', 'field', 'lead', 'heading', 'title', 'figure', 'display'].map((r) => [
        value(`text-${r}`),
        value(`text-${r}--line-height`),
      ]),
    ).toEqual([
      ['0.75rem', '1rem'],
      ['0.8125rem', '1.125rem'],
      ['0.9375rem', '1.375rem'],
      ['1rem', '1.5rem'],
      ['1.0625rem', '1.625rem'],
      ['1.125rem', '1.5rem'],
      ['1.5rem', '1.875rem'],
      ['1.75rem', '2rem'],
      ['3rem', '3.25rem'],
    ])
    expect(value('text-heading--font-weight')).toBe('600')
    expect(value('text-title--letter-spacing')).toBe('-0.015em')
    const phone = css.slice(css.indexOf('--text-title: 1.375rem'))
    expect(phone).toContain('--text-title--line-height: 1.75rem')
    expect(phone).toContain('--text-display: 2.5rem')
    expect(phone).toContain('--text-display--line-height: 2.75rem')
  })

  it("keeps Tailwind's own sizes working for modules that have not moved yet", () => {
    expect(rule(build(['text-sm']), 'text-sm')).toContain('font-size')
  })
})

describe('the touch variant', () => {
  it('means a coarse pointer at any width, or the phone layout', () => {
    const css = build(['touch:h-11'])
    const at = css.indexOf('@media (pointer: coarse), (width < 48rem)')
    expect(at).toBeGreaterThan(-1)
    expect(css.slice(at)).toMatch(/\.touch\\:h-11\s*\{[^}]*height/)
  })

  it('carries a role with its add-on (touch:text-field, md:text-title)', () => {
    const css = build(['touch:text-field', 'md:text-title'])
    expect(rule(css, 'touch:text-field')).toContain('font-size: var(--text-field)')
    expect(rule(css, 'md:text-title')).toContain('word-spacing: 0.08em')
  })
})

describe('token utilities', () => {
  const names: [string, string][] = [
    ['border-line-strong', 'var(--line-strong)'],
    ['bg-hover', 'var(--hover)'],
    ['bg-press', 'var(--press)'],
    ['bg-accent-soft', 'var(--accent-soft)'],
    ['text-accent-ink', 'var(--accent-ink)'],
    ['bg-in-soft', 'var(--in-soft)'],
    ['text-in-ink', 'var(--in-ink)'],
    ['bg-out-soft', 'var(--out-soft)'],
    ['text-out-ink', 'var(--out-ink)'],
    ['bg-warn-soft', 'var(--warn-soft)'],
    ['text-warn-ink', 'var(--warn-ink)'],
    ['text-out-fg', 'var(--out-fg)'],
    ['outline-ring', 'var(--ring)'],
    ['bg-track', 'var(--track)'],
    ['bg-scrim', 'var(--scrim)'],
    ['shadow-elev-1', 'var(--elev-1)'],
    ['shadow-elev-2', 'var(--elev-2)'],
    ['shadow-elev-3', 'var(--elev-3)'],
    ...[1, 2, 3, 4, 5, 6, 7, 8].map((n): [string, string] => [`bg-viz-${n}`, `var(--viz-${n})`]),
    ...[1, 2, 3, 4, 5].map((n): [string, string] => [`fill-viz-seq-${n}`, `var(--viz-seq-${n})`]),
    ['bg-viz-other', 'var(--viz-other)'],
  ]

  it.each(names)('%s reads %s', (name, value) => {
    expect(rule(build([name]), name)).toContain(value)
  })

  it('the motion names use the v2 curves and the kit animations exist', () => {
    const css = build(['ease-out', 'ease-in', 'animate-dialog-in', 'animate-sheet-in', 'animate-menu-in', 'animate-fade-in', 'animate-pulse'])
    expect(css).toContain('cubic-bezier(0.2, 0, 0, 1)')
    expect(css).toContain('cubic-bezier(0.3, 0, 1, 1)')
    for (const frames of ['hh-rise-in', 'hh-sheet-in', 'hh-menu-in', 'hh-fade-in', 'hh-pulse']) {
      expect(css).toContain(`@keyframes ${frames}`)
    }
  })
})
