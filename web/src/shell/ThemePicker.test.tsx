import { TooltipProvider } from '@homehub/sdk'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'
import { THEME_KEY, ThemeProvider } from '../theme'
import { THEMES } from '../themes'
import ThemePicker from './ThemePicker'

function setup() {
  render(
    <ThemeProvider>
      <TooltipProvider>
        <ThemePicker />
      </TooltipProvider>
    </ThemeProvider>,
  )
  return userEvent.setup()
}

const trigger = () => screen.getByRole('button', { name: 'Choose theme' })

beforeEach(() => {
  localStorage.clear()
  document.documentElement.removeAttribute('data-theme')
})

describe('theme picker', () => {
  it('opens a Theme dialog with the current theme, a close button and four sections', async () => {
    const user = setup()
    await user.click(trigger())
    const dialog = screen.getByRole('dialog', { name: 'Theme' })
    expect(dialog).toHaveAccessibleDescription('Default dark') // the subtitle; each theme now shows its name too
    expect(within(dialog).getByRole('button', { name: 'Close' })).toBeInTheDocument()
    for (const name of ['Default', 'Light', 'Dark', 'Extras']) {
      expect(within(dialog).getByRole('group', { name })).toBeInTheDocument()
    }
    expect(within(dialog).getByRole('button', { name: 'Follow system' })).toBeInTheDocument()
    // every registry theme has a swatch button
    for (const t of THEMES) expect(within(dialog).getByRole('button', { name: t.name })).toBeInTheDocument()
  })

  it('writes the name of every theme next to its swatch', async () => {
    const user = setup()
    await user.click(trigger())
    const dialog = screen.getByRole('dialog', { name: 'Theme' })
    for (const name of [...THEMES.map((t) => t.name), 'Follow system']) {
      expect(within(dialog).getByRole('button', { name })).toHaveTextContent(name)
    }
  })

  it('marks only the selected swatch as pressed', async () => {
    const user = setup()
    await user.click(trigger())
    const pressed = screen.getAllByRole('button', { pressed: true })
    expect(pressed.map((b) => b.getAttribute('aria-label'))).toEqual(['Default dark'])
  })

  it('selecting with the mouse applies and persists the theme', async () => {
    const user = setup()
    await user.click(trigger())
    await user.click(screen.getByRole('button', { name: 'Ember' }))
    expect(document.documentElement).toHaveAttribute('data-theme', 'ember')
    expect(localStorage.getItem(THEME_KEY)).toBe('ember')
    expect(screen.getByRole('button', { name: 'Ember' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('says it follows the system when that option is chosen', async () => {
    const user = setup()
    await user.click(trigger())
    await user.click(screen.getByRole('button', { name: 'Follow system' }))
    expect(localStorage.getItem(THEME_KEY)).toBe('system')
    expect(screen.getByText(/Follows the system/)).toBeInTheDocument()
  })

  it('is keyboard operable: arrows move focus, Enter and Space select', async () => {
    const user = setup()
    await user.click(trigger())
    // Dialog focuses the single tab stop: the selected swatch (Default dark).
    const dark = screen.getByRole('button', { name: 'Default dark' })
    expect(dark).toHaveFocus()

    await user.keyboard('{ArrowRight}') // -> Follow system (next in the Default section)
    expect(screen.getByRole('button', { name: 'Follow system' })).toHaveFocus()
    await user.keyboard('{ArrowRight}') // flows into the Light section
    expect(screen.getByRole('button', { name: 'Sage' })).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(localStorage.getItem(THEME_KEY)).toBe('sage')
    expect(document.documentElement).toHaveAttribute('data-theme', 'sage')

    await user.keyboard('{ArrowLeft}')
    expect(screen.getByRole('button', { name: 'Follow system' })).toHaveFocus()
    await user.keyboard(' ')
    expect(localStorage.getItem(THEME_KEY)).toBe('system')

    await user.keyboard('{ArrowDown}') // down one grid row
    expect(document.activeElement?.getAttribute('data-swatch')).not.toBe('system')
  })

  it('Escape closes the picker and focus returns to the trigger', async () => {
    const user = setup()
    await user.click(trigger())
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(trigger()).toHaveFocus()
  })

  it('the Close button closes it too', async () => {
    const user = setup()
    await user.click(trigger())
    await user.click(screen.getByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(trigger()).toHaveFocus()
  })
})
