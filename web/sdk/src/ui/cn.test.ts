import { describe, expect, it } from 'vitest'
import { cn } from './cn'

describe('cn', () => {
  it('keeps a type role next to a text colour (a role is a size, not a colour)', () => {
    expect(cn('text-meta', 'text-fg-2')).toBe('text-meta text-fg-2')
    expect(cn('text-fg-2', 'text-title')).toBe('text-fg-2 text-title')
  })

  it('lets a later role replace an earlier one, also against a Tailwind size', () => {
    expect(cn('text-body', 'text-meta')).toBe('text-meta')
    expect(cn('text-sm', 'text-body')).toBe('text-body')
    expect(cn('text-body', 'touch:text-field')).toBe('text-body touch:text-field')
  })

  it('keeps an elevation next to nothing else and lets a later one win', () => {
    expect(cn('shadow-elev-1', 'shadow-elev-3')).toBe('shadow-elev-3')
  })

  it('merges the usual conflicts and drops falsy values', () => {
    expect(cn('px-3.5', false, undefined, 'px-2.5')).toBe('px-2.5')
    expect(cn('h-(--control-h)', 'h-7')).toBe('h-7')
    expect(cn('bg-surface', 'bg-accent-soft')).toBe('bg-accent-soft')
  })
})
