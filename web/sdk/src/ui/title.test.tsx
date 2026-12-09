import { render } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { usePageTitle } from './title'

// Written as an escape: this file may not hold the separator itself (the design check's dot-join rule).
const SEP = ' \u00b7 '

function Title({ parts }: { parts: (string | undefined)[] }) {
  usePageTitle(...parts)
  return null
}

beforeEach(() => {
  document.title = 'Before'
})

describe('usePageTitle', () => {
  it('joins the parts from the most specific to the module, then Home Hub', () => {
    const { rerender } = render(<Title parts={['Payments', 'Budget']} />)
    expect(document.title).toBe(['Payments', 'Budget', 'Home Hub'].join(SEP))
    rerender(<Title parts={['Gifts']} />)
    expect(document.title).toBe(['Gifts', 'Home Hub'].join(SEP))
    rerender(<Title parts={['Week 48', 'Meals', 'Fitness']} />)
    expect(document.title).toBe(['Week 48', 'Meals', 'Fitness', 'Home Hub'].join(SEP))
  })

  it('gives "Home Hub" with no parts and skips empty or undefined ones', () => {
    const { rerender } = render(<Title parts={[]} />)
    expect(document.title).toBe('Home Hub')
    rerender(<Title parts={['', undefined, 'Budget']} />)
    expect(document.title).toBe(['Budget', 'Home Hub'].join(SEP))
  })

  it('puts the previous title back on unmount', () => {
    const { unmount } = render(<Title parts={['Payments', 'Budget']} />)
    unmount()
    expect(document.title).toBe('Before')
  })
})
