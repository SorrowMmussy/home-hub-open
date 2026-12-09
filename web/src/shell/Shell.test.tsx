import type { FeatureModule, FeatureNavCount } from '@homehub/sdk'
import { PRESENT_MODE_KEY, TooltipProvider, setHubSession, setPresentMode } from '@homehub/sdk'
import { QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AppRoutes, makeQueryClient } from '../App'
import { ThemeProvider } from '../theme'
import { presentShortcut } from './present-shortcut'

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

function mockFetch() {
  const handlers: Record<string, () => Response> = {
    'GET /api/auth/me': () => json(200, { id: 1, username: 'alice', display_name: 'Alice' }),
    'GET /api/home/layout': () => json(200, { widgets: [] }),
  }
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string, init?: RequestInit) =>
      Promise.resolve(handlers[`${init?.method ?? 'GET'} ${url}`]?.() ?? new Response('{}', { status: 404 })),
    ),
  )
}

/** A window of the given width for the kit's breakpoint hooks (jsdom has no `matchMedia`). */
function stubWidth(px: number) {
  const rem = px / 16
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.split(',').some((part) => {
      const under = /width < (\d+)rem/.exec(part)
      const from = /width >= (\d+)rem/.exec(part)
      return under ? rem < Number(under[1]) : from ? rem >= Number(from[1]) : false
    }),
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
  }))
}

const mod = (name: string, useCount?: () => FeatureNavCount | null): FeatureModule => ({
  id: name.toLowerCase(),
  name,
  nav: [{ label: name, path: `/${name.toLowerCase()}`, icon: 'wallet', useCount }],
  routes: [{ path: `/${name.toLowerCase()}`, component: () => <p>{name} page</p> }],
  panels: [],
})

function renderApp(modules: FeatureModule[], path = '/') {
  render(
    <ThemeProvider>
      <QueryClientProvider client={makeQueryClient()}>
        <TooltipProvider>
          <MemoryRouter initialEntries={[path]}>
            <AppRoutes modules={modules} />
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  )
}

const tick = () => new Promise((resolve) => setTimeout(resolve, 20))
const presentOn = () => localStorage.getItem(PRESENT_MODE_KEY) === '1'

beforeEach(() => {
  localStorage.clear()
  mockFetch()
})
afterEach(() => {
  setPresentMode(false)
  setHubSession(null)
  vi.unstubAllGlobals()
})

describe('shell frame', () => {
  it('marks <html> while it is on screen, so the frame variables apply only then', async () => {
    renderApp([])
    await screen.findByRole('navigation', { name: 'Main' })
    expect(document.documentElement).toHaveAttribute('data-shell')
  })

  it('has one banner, the skip link and no visible top bar', async () => {
    renderApp([])
    await screen.findByRole('navigation', { name: 'Main' })
    expect(screen.getAllByRole('banner')).toHaveLength(1)
    expect(screen.getByRole('banner')).toHaveClass('sr-only')
    expect(screen.getByRole('link', { name: 'Skip to content' })).toHaveAttribute('href', '#main')
  })

  it('the sidebar holds Theme, the person and Sign out at its foot', async () => {
    renderApp([mod('Budget')])
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    expect(within(nav).getByRole('button', { name: 'Choose theme' })).toHaveTextContent('Theme')
    expect(within(nav).getByRole('link', { name: 'Account, Alice' })).toHaveTextContent('Alice')
    expect(within(nav).getByRole('button', { name: 'Sign out' })).toBeInTheDocument()
  })

  it('under 1280 the sidebar is an icon rail: the labels stay as names', async () => {
    stubWidth(1024)
    renderApp([mod('Budget')])
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    // The label is kept for screen readers (drawn only from 1280), so the link is still named by it.
    expect(within(nav).getByRole('link', { name: 'Budget' })).toHaveAttribute('href', '/budget')
  })

  it('in the icon rail an item keeps its size and the current one its mark', async () => {
    // The rail wraps each link in a tooltip, which merges class names as text: the link must still be drawn as an item.
    stubWidth(1024)
    renderApp([mod('Budget')])
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    const home = within(nav).getByRole('link', { name: 'Home' })
    const budget = within(nav).getByRole('link', { name: 'Budget' })
    expect(home).toHaveAttribute('aria-current', 'page')
    expect(home).toHaveClass('h-9', 'bg-accent-soft')
    expect(budget).toHaveClass('h-9')
    expect(budget).not.toHaveClass('bg-accent-soft')
  })
})

describe('counts in the menu', () => {
  it('shows what a module reports, named by its whole phrase', async () => {
    renderApp([mod('Tasks', () => ({ value: 3, label: '3 waiting for you' })), mod('Budget')])
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    const count = within(nav).getByRole('img', { name: '3 waiting for you' })
    expect(count).toHaveTextContent('3')
    expect(count).toHaveAttribute('data-tone', 'accent') // the tone when the module names none
    expect(within(nav).getByRole('link', { name: /^Tasks/ })).toContainElement(count)
    // A module without a count shows nothing: its link's text is its label alone.
    expect(within(nav).getByRole('link', { name: 'Budget' })).toHaveTextContent(/^Budget$/)
  })

  it('takes the tone a module names', async () => {
    renderApp([mod('Status', () => ({ value: 1, label: '1 thing is down', tone: 'out' }))])
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    expect(within(nav).getByRole('img', { name: '1 thing is down' })).toHaveAttribute('data-tone', 'out')
  })

  it('shows nothing for 0 and for no answer', async () => {
    renderApp([mod('Tasks', () => ({ value: 0, label: 'Nothing waits' })), mod('Status', () => null)])
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    expect(within(nav).queryByRole('img')).not.toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: 'Tasks' })).toHaveTextContent(/^Tasks$/)
  })

  it('a count hook that throws does not break the menu', async () => {
    const quiet = vi.spyOn(console, 'error').mockImplementation(() => {})
    renderApp([
      mod('Tasks', () => {
        throw new Error('module bug')
      }),
      mod('Budget'),
    ])
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    expect(within(nav).getByRole('link', { name: 'Tasks' })).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: 'Budget' })).toBeInTheDocument()
    quiet.mockRestore()
  })

  it('in the rail the count is a dot named by the phrase', async () => {
    stubWidth(1024)
    renderApp([mod('Tasks', () => ({ value: 3, label: '3 waiting for you' }))])
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    const dot = within(nav).getByRole('img', { name: '3 waiting for you' })
    expect(dot).toBeEmptyDOMElement()
  })

  it('on a phone a count under More still shows on the dock', async () => {
    stubWidth(390)
    renderApp([
      mod('Budget'),
      mod('Fitness'),
      mod('Tasks', () => ({ value: 2, label: '2 waiting for you' })),
      mod('Gifts', () => ({ value: 1, label: '1 gift to approve' })),
    ])
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    // Tasks is docked: its count sits on its icon.
    // Tasks is docked: its count sits on its icon, and the name reads the label first.
    const tasks = within(nav).getByRole('link', { name: 'Tasks 2 waiting for you' })
    expect(within(tasks).getByRole('img', { name: '2 waiting for you' })).toHaveTextContent('2')
    expect(within(nav).getByRole('link', { name: 'Budget' })).toBeInTheDocument()
    // Gifts is under More: the More button carries a dot with its phrase.
    const more = within(nav).getByRole('button', { name: 'More 1 gift to approve' })
    expect(within(more).getByRole('img', { name: '1 gift to approve' })).toBeEmptyDOMElement()
  })

  it('the More sheet starts with focus on its first place, not on Theme past the modules', async () => {
    stubWidth(390)
    renderApp([mod('Budget'), mod('Fitness'), mod('Tasks'), mod('Gifts')])
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    const user = userEvent.setup()
    within(nav).getByRole('button', { name: /^More/ }).focus()
    await user.keyboard('{Enter}')
    const sheet = await screen.findByRole('dialog', { name: 'More' })
    await waitFor(() => expect(within(sheet).getByRole('link', { name: 'Gifts' })).toHaveFocus())
  })
})

describe('Shift+P', () => {
  it('flips Present mode on any page: one press, one flip', async () => {
    renderApp([])
    await screen.findByRole('navigation', { name: 'Main' })
    const user = userEvent.setup()
    await user.keyboard('{Shift>}P{/Shift}')
    await waitFor(() => expect(presentOn()).toBe(true))
    await user.keyboard('{Shift>}P{/Shift}')
    await waitFor(() => expect(presentOn()).toBe(false))
  })

  it('leaves the key to a module that handles it itself, so the mode never flips twice', async () => {
    renderApp([])
    await screen.findByRole('navigation', { name: 'Main' })
    // What such a module does: flip, and prevent the default.
    const moduleListener = (e: KeyboardEvent) => {
      if (e.key !== 'P' || !e.shiftKey) return
      e.preventDefault()
      setPresentMode(!presentOn())
    }
    window.addEventListener('keydown', moduleListener)
    try {
      await userEvent.setup().keyboard('{Shift>}P{/Shift}')
      await tick()
      expect(presentOn()).toBe(true)
    } finally {
      window.removeEventListener('keydown', moduleListener)
    }
  })

  it('does nothing while the person types in a field', async () => {
    renderApp([])
    await screen.findByRole('navigation', { name: 'Main' })
    const field = document.createElement('input')
    document.body.append(field)
    try {
      field.focus()
      await userEvent.setup().keyboard('{Shift>}P{/Shift}')
      await tick()
      expect(presentOn()).toBe(false)
      expect(field).toHaveValue('P')
    } finally {
      field.remove()
    }
  })

  it('ignores a held key and other modifiers', async () => {
    renderApp([])
    await screen.findByRole('navigation', { name: 'Main' })
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'P', shiftKey: true, repeat: true, bubbles: true }))
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'P', shiftKey: true, ctrlKey: true, bubbles: true }))
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'p', bubbles: true }))
    await tick()
    expect(presentOn()).toBe(false)
  })

  it('does nothing once the person turned the shortcut off, and works again when it is back on', async () => {
    renderApp([])
    await screen.findByRole('navigation', { name: 'Main' })
    const user = userEvent.setup()
    presentShortcut.set(false)
    expect(presentShortcut.on()).toBe(false)
    await user.keyboard('{Shift>}P{/Shift}')
    await tick()
    expect(presentOn()).toBe(false)
    presentShortcut.set(true)
    await user.keyboard('{Shift>}P{/Shift}')
    await waitFor(() => expect(presentOn()).toBe(true))
  })
})
