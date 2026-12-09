import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setHubSession } from '../session'
import { getActiveSpace, onActiveSpaceChange, setActiveSpace } from '../spaces'
import { privateSpace, session, space } from '../testing'
import { SharedWith, SpaceSwitcher, joinNames } from './spaces'

beforeEach(() => {
  localStorage.clear()
  setHubSession(session())
})
afterEach(() => {
  setHubSession(null)
  onActiveSpaceChange(undefined)
})

describe('SpaceSwitcher', () => {
  it('renders nothing for a module without shared spaces, without a shared space, or signed out', () => {
    const { container, rerender } = render(<SpaceSwitcher moduleId="tasks" />)
    expect(container).toBeEmptyDOMElement()
    act(() => setHubSession(session({ spaces: [privateSpace] })))
    rerender(<SpaceSwitcher moduleId="budget" />)
    expect(container).toBeEmptyDOMElement()
    act(() => setHubSession(null))
    expect(container).toBeEmptyDOMElement()
  })

  it('shows Private and each shared space as radios, at the control height (36 with a mouse, 44 on touch)', () => {
    setHubSession(session({ spaces: [privateSpace, space(20, 'Home'), space(21, 'Trip')] }))
    render(<SpaceSwitcher moduleId="budget" />)
    const group = screen.getByRole('radiogroup', { name: 'Space' })
    expect(group).toHaveAttribute('data-testid', 'hub-space-switcher')
    const radios = screen.getAllByRole('radio')
    expect(radios.map((r) => r.textContent)).toEqual(['Private', 'Home', 'Trip'])
    expect(radios[0]).toHaveAttribute('aria-checked', 'true')
    // The track is as high as every control: --control-h is 36, and 44 on touch (index.css).
    for (const radio of radios) expect(radio.className).toContain('h-[calc(var(--control-h)-6px)]')
    for (const radio of radios) expect(radio.className).toContain('min-w-11')
  })

  it('switches by click and with the arrow keys; the shell handler runs on each change', async () => {
    setHubSession(session({ spaces: [privateSpace, space(20, 'Home'), space(21, 'Trip')] }))
    const handler = vi.fn()
    onActiveSpaceChange(handler)
    render(<SpaceSwitcher moduleId="budget" />)
    const user = userEvent.setup()

    await user.click(screen.getByRole('radio', { name: 'Home' }))
    expect(getActiveSpace('budget')).toBe(20)
    expect(screen.getByRole('radio', { name: 'Home' })).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByRole('radio', { name: 'Home' })).toHaveFocus()

    await user.keyboard('{ArrowRight}')
    expect(getActiveSpace('budget')).toBe(21)
    expect(screen.getByRole('radio', { name: 'Trip' })).toHaveFocus()
    await user.keyboard('{ArrowRight}') // wraps
    expect(getActiveSpace('budget')).toBeNull()
    expect(screen.getByRole('radio', { name: 'Private' })).toHaveFocus()
    await user.keyboard('{ArrowLeft}')
    expect(getActiveSpace('budget')).toBe(21)
    expect(handler).toHaveBeenCalledTimes(4)
    // Only the checked radio is in the tab order.
    expect(screen.getAllByRole('radio').map((r) => r.tabIndex)).toEqual([-1, -1, 0])
  })

  it('with more than three shared spaces: Private and a list', () => {
    setHubSession(
      session({ spaces: [privateSpace, space(20, 'Home'), space(21, 'Trip'), space(22, 'Car'), space(23, 'Club')] }),
    )
    act(() => setActiveSpace('budget', 22))
    render(<SpaceSwitcher moduleId="budget" />)
    expect(screen.getAllByRole('radio').map((r) => r.textContent)).toEqual(['Private'])
    expect(screen.getByRole('combobox', { name: 'Shared space' })).toHaveTextContent('Car')
  })
})

// The v2 type scale: a size is a role class, never a typed pixel value.
function typed(root: HTMLElement): string[] {
  return [root, ...root.querySelectorAll<HTMLElement>('*')].flatMap((el) =>
    [...el.classList].filter((c) => /^(touch:)?text-\[|^leading-|^tracking-/.test(c)),
  )
}
const roles = (el: HTMLElement) => [...el.classList].filter((c) => /^text-(micro|meta|body|lead|heading|title|figure|display)$/.test(c))

describe('type scale', () => {
  it('the segments use the meta role, like every segmented control', () => {
    setHubSession(session({ spaces: [privateSpace, space(20, 'Home'), space(21, 'Trip')] }))
    render(<SpaceSwitcher moduleId="budget" />)
    for (const radio of screen.getAllByRole('radio')) expect(roles(radio)).toEqual(['text-meta'])
    expect(typed(screen.getByTestId('hub-space-switcher'))).toEqual([])
  })

  it('the list form and SharedWith stay on the scale', () => {
    setHubSession(
      session({ spaces: [privateSpace, space(20, 'Home'), space(21, 'Trip'), space(22, 'Car'), space(23, 'Club')] }),
    )
    act(() => setActiveSpace('budget', 20))
    render(
      <>
        <SpaceSwitcher moduleId="budget" />
        <SharedWith moduleId="budget" />
      </>,
    )
    expect(typed(screen.getByTestId('hub-space-switcher'))).toEqual([])
    expect(roles(screen.getByTestId('hub-shared-with'))).toEqual(['text-meta'])
  })
})

describe('SharedWith', () => {
  it('names the other active members in a shared space, nothing in private', () => {
    const home = space(20, 'Home', {
      members: [
        { user_id: 1, display_name: 'Alice', role: 'manager', status: 'active' },
        { user_id: 2, display_name: 'Ana', role: 'editor', status: 'active' },
        { user_id: 3, display_name: 'Ben', role: 'viewer', status: 'active' },
        { user_id: 4, display_name: 'Cleo', role: 'editor', status: 'invited' },
      ],
    })
    setHubSession(session({ spaces: [privateSpace, home] }))
    const { container } = render(<SharedWith moduleId="budget" />)
    expect(container).toBeEmptyDOMElement()
    act(() => setActiveSpace('budget', 20))
    expect(screen.getByText('Shared with Ana and Ben')).toBeInTheDocument()
  })

  it('tells a viewer they can only look', () => {
    setHubSession(session({ spaces: [privateSpace, space(20, 'Home', { role: 'viewer', can_write: false })] }))
    setActiveSpace('budget', 20)
    render(<SharedWith moduleId="budget" />)
    expect(screen.getByTestId('hub-shared-with')).toHaveTextContent('Shared with Ana. You can look, not change')
  })

  it('joins names in plain English', () => {
    expect(joinNames([])).toBe('')
    expect(joinNames(['Ana'])).toBe('Ana')
    expect(joinNames(['Ana', 'Ben', 'Cleo'])).toBe('Ana, Ben and Cleo')
  })
})
