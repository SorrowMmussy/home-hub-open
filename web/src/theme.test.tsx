import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { THEME_KEY, ThemeProvider, readTheme, useTheme } from './theme'
import { DEFAULT_THEME_ID, GROUPS, THEMES, findTheme, normalizeThemeId } from './themes'

type Listener = (e: MediaQueryListEvent) => void

/** A controllable prefers-color-scheme: dark. */
function mockMatchMedia(initialDark: boolean) {
  let dark = initialDark
  const listeners = new Set<Listener>()
  vi.stubGlobal(
    'matchMedia',
    vi.fn((query: string) => ({
      get matches() {
        return query.includes('dark') ? dark : false
      },
      media: query,
      addEventListener: (_: string, l: Listener) => listeners.add(l),
      removeEventListener: (_: string, l: Listener) => listeners.delete(l),
    })),
  )
  return {
    set(next: boolean) {
      dark = next
      act(() => listeners.forEach((l) => l({ matches: next } as MediaQueryListEvent)))
    },
    listenerCount: () => listeners.size,
  }
}

function Probe() {
  const { theme, resolved, setTheme } = useTheme()
  return (
    <div>
      <p data-testid="state">{`${theme}>${resolved.id}`}</p>
      {['ember', 'sage', 'system', 'light', 'dark'].map((id) => (
        <button key={id} onClick={() => setTheme(id)}>
          {id}
        </button>
      ))}
    </div>
  )
}

const root = document.documentElement
const renderProbe = () =>
  render(
    <ThemeProvider>
      <Probe />
    </ThemeProvider>,
  )

beforeEach(() => {
  localStorage.clear()
  root.removeAttribute('data-theme')
  root.classList.remove('dark')
  mockMatchMedia(false)
})
afterEach(() => vi.unstubAllGlobals())

describe('registry', () => {
  it('has unique ids and names', () => {
    const ids = THEMES.map((t) => t.id)
    expect(new Set(ids).size).toBe(ids.length)
    const names = THEMES.map((t) => t.name)
    expect(new Set(names).size).toBe(names.length)
  })

  it('uses known groups and keeps the original light and dark themes', () => {
    expect(THEMES.every((t) => GROUPS.includes(t.group))).toBe(true)
    expect(findTheme('light')).toMatchObject({ base: 'light', group: 'Default' })
    expect(findTheme('dark')).toMatchObject({ base: 'dark', group: 'Default' })
  })

  it('contains the requested themes with the right base', () => {
    const light = ['sage', 'apricot', 'lavender', 'sky', 'rose', 'sand']
    const dark = ['ember', 'ruby', 'forest', 'midnight', 'violet', 'copper', 'slate', 'teal', 'amber', 'indigo']
    for (const id of light) expect(findTheme(id)).toMatchObject({ group: 'Light', base: 'light' })
    for (const id of dark) expect(findTheme(id)).toMatchObject({ group: 'Dark', base: 'dark' })
    for (const id of ['aurora', 'nebula']) expect(findTheme(id)).toMatchObject({ group: 'Extras', base: 'dark' })
  })
})

describe('persistence', () => {
  it('migrates the old light and dark values (they are theme ids)', () => {
    localStorage.setItem(THEME_KEY, 'light')
    expect(readTheme()).toBe('light')
    localStorage.setItem(THEME_KEY, 'dark')
    expect(readTheme()).toBe('dark')
  })

  it('falls back to the default for an unknown stored id', () => {
    localStorage.setItem(THEME_KEY, 'neon-pink')
    expect(readTheme()).toBe(DEFAULT_THEME_ID)
    expect(normalizeThemeId(null)).toBe(DEFAULT_THEME_ID)
    renderProbe()
    expect(screen.getByTestId('state')).toHaveTextContent('dark>dark')
    expect(root).toHaveClass('dark')
  })

  it('picking a theme sets the attribute, class and storage', async () => {
    renderProbe()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'sage' }))
    expect(root).toHaveAttribute('data-theme', 'sage')
    expect(root).not.toHaveClass('dark')
    expect(root.style.colorScheme).toBe('light')
    expect(localStorage.getItem(THEME_KEY)).toBe('sage')

    await user.click(screen.getByRole('button', { name: 'ember' }))
    expect(root).toHaveAttribute('data-theme', 'ember')
    expect(root).toHaveClass('dark')
    expect(root.style.colorScheme).toBe('dark')
    expect(localStorage.getItem(THEME_KEY)).toBe('ember')
  })
})

describe('system', () => {
  it('follows prefers-color-scheme and updates live', async () => {
    const mm = mockMatchMedia(true)
    renderProbe()
    await userEvent.setup().click(screen.getByRole('button', { name: 'system' }))
    expect(localStorage.getItem(THEME_KEY)).toBe('system')
    expect(screen.getByTestId('state')).toHaveTextContent('system>dark')
    expect(root).toHaveAttribute('data-theme', 'dark')
    expect(root).toHaveClass('dark')

    mm.set(false)
    expect(screen.getByTestId('state')).toHaveTextContent('system>light')
    expect(root).toHaveAttribute('data-theme', 'light')
    expect(root).not.toHaveClass('dark')

    mm.set(true)
    expect(root).toHaveAttribute('data-theme', 'dark')
  })

  it('stops listening to the OS once another theme is picked', async () => {
    const mm = mockMatchMedia(false)
    localStorage.setItem(THEME_KEY, 'system')
    renderProbe()
    expect(mm.listenerCount()).toBe(1)
    await userEvent.setup().click(screen.getByRole('button', { name: 'ember' }))
    expect(mm.listenerCount()).toBe(0)
    mm.set(false)
    expect(root).toHaveAttribute('data-theme', 'ember')
  })
})

describe('theme-init.js (runs before first paint)', () => {
  const script = readFileSync(join(process.cwd(), 'public', 'theme-init.js'), 'utf8')
  const run = () => new Function(script)()

  it('applies every registry theme exactly like the provider would', () => {
    for (const def of THEMES) {
      localStorage.setItem(THEME_KEY, def.id)
      root.classList.remove('dark')
      run()
      expect(root.getAttribute('data-theme'), def.id).toBe(def.id)
      expect(root.classList.contains('dark'), def.id).toBe(def.base === 'dark')
      expect(root.style.colorScheme, def.id).toBe(def.base)
    }
  })

  it('resolves system and unknown values', () => {
    mockMatchMedia(false)
    localStorage.setItem(THEME_KEY, 'system')
    run()
    expect(root).toHaveAttribute('data-theme', 'light')
    localStorage.setItem(THEME_KEY, 'bogus')
    run()
    expect(root).toHaveAttribute('data-theme', 'dark')
    expect(root).toHaveClass('dark')
  })
})
