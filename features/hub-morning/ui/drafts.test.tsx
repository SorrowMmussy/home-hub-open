import { setHubSession } from '@homehub/sdk'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { resetLegacySweep, useDraft } from './blocks'
import { draftKey, signIn } from './testing'

function Draft({ name = 'win:2026-11-25' }: { name?: string }) {
  const [value, setValue] = useDraft(name, '')
  return <input aria-label="draft" value={value} onChange={(e) => setValue(e.target.value)} />
}

const box = () => screen.getByLabelText<HTMLInputElement>('draft')

beforeEach(() => {
  localStorage.clear()
  resetLegacySweep()
})
afterEach(() => setHubSession(null))

describe('useDraft', () => {
  it('keeps drafts per person: two people on one device never meet', () => {
    signIn(1)
    const first = render(<Draft />)
    fireEvent.change(box(), { target: { value: 'Owner text' } })
    expect(localStorage.getItem(draftKey('win:2026-11-25', 1))).toBe('Owner text')
    first.unmount()

    signIn(2)
    const second = render(<Draft />)
    expect(box()).toHaveValue('')
    fireEvent.change(box(), { target: { value: 'Second text' } })
    expect(localStorage.getItem(draftKey('win:2026-11-25', 2))).toBe('Second text')
    expect(localStorage.getItem(draftKey('win:2026-11-25', 1))).toBe('Owner text')

    // The person changes while the step is open: the screen shows that person's draft only.
    act(() => signIn(1))
    expect(box()).toHaveValue('Owner text')
    second.unmount()
    expect(Object.keys(localStorage).every((k) => k.startsWith('hub:u'))).toBe(true)
  })

  it('keeps nothing without a session', () => {
    render(<Draft />)
    fireEvent.change(box(), { target: { value: 'typed' } })
    expect(box()).toHaveValue('typed')
    expect(localStorage.length).toBe(0)
  })

  it('removes the old unowned hub-morning keys once, unread', () => {
    localStorage.setItem('hub-morning:win:2026-11-25', 'old owner text')
    localStorage.setItem('hub-morning:dump:2026-11-20', 'old dump')
    localStorage.setItem('hub-theme', 'dark')
    signIn(2)
    render(<Draft />)
    expect(box()).toHaveValue('')
    expect(localStorage.getItem('hub-morning:win:2026-11-25')).toBeNull()
    expect(localStorage.getItem('hub-morning:dump:2026-11-20')).toBeNull()
    expect(localStorage.getItem('hub-theme')).toBe('dark')
    expect(localStorage.getItem(draftKey('win:2026-11-25', 2))).toBeNull()
  })
})
