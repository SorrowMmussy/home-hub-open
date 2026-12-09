import type { FeatureModule } from '@homehub/sdk'
import { SpaceSwitcher, TooltipProvider, getHubSession, setHubSession, useApi } from '@homehub/sdk'
import { QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AppRoutes, makeQueryClient } from './App'
import { meKey } from './auth'
import { THEME_KEY, ThemeProvider } from './theme'

const demo: FeatureModule = {
  id: 'demo',
  name: 'Demo',
  nav: [{ label: 'Demo', path: '/demo', icon: 'wallet' }],
  routes: [{ path: '/demo', component: () => <p>demo page</p> }],
  panels: [{ id: 'p', title: 'Demo panel', component: () => <p>panel body</p> }],
}

function mockFetch(handlers: Record<string, () => Response>) {
  const fn = vi.fn((url: string, init?: RequestInit) => {
    const key = `${init?.method ?? 'GET'} ${url}`
    const handler = handlers[key]
    return Promise.resolve(handler ? handler() : new Response('{}', { status: 404 }))
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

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

beforeEach(() => localStorage.clear())
afterEach(() => vi.unstubAllGlobals())

/** The module links of the menu. Its last link is the person's row, which opens Account. */
const menuLinks = (nav: HTMLElement) =>
  within(nav)
    .getAllByRole('link')
    .filter((l) => l.getAttribute('href') !== '/account')

/** A 390px phone. The shell asks the kit's breakpoint hooks, and they ask `matchMedia`, which jsdom lacks. */
function stubPhone() {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: /width < 48rem/.test(query),
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
  }))
}

describe('app shell', () => {
  it('sends signed-out visitors to the login page', async () => {
    mockFetch({ 'GET /api/auth/me': () => json(401, { detail: 'Not authenticated' }) })
    renderApp([demo], '/demo')
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument()
  })

  it('when the Hub cannot be reached, the page says so in its h1 and its tab title, and Try again asks again', async () => {
    let up = false
    mockFetch({ 'GET /api/auth/me': () => (up ? json(401, { detail: 'Not authenticated' }) : json(503, { detail: 'down' })) })
    renderApp([demo], '/demo')
    const heading = await screen.findByRole('heading', { level: 1, name: 'Cannot reach the Hub' })
    expect(screen.getAllByRole('heading', { level: 1 })).toEqual([heading])
    expect(screen.getByRole('alert')).toHaveTextContent('Check your connection and try again.')
    await waitFor(() => expect(document.title).toMatch(/^Cannot reach the Hub/))
    up = true
    await userEvent.setup().click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument()
  })

  it('shows landmarks, nav with Home first, the user\'s widgets and the user name', async () => {
    mockFetch({
      'GET /api/auth/me': () => json(200, { id: 1, username: 'alice' }),
      'GET /api/home/layout': () => json(200, { widgets: [{ id: 'demo:p' }] }),
    })
    renderApp([demo])

    const nav = await screen.findByRole('navigation', { name: 'Main' })
    expect(menuLinks(nav).map((l) => l.textContent)).toEqual(['Home', 'Demo'])
    // Design v2: the sidebar ends with the person's row, a link to Account.
    expect(within(nav).getAllByRole('link').at(-1)).toHaveAttribute('href', '/account')
    expect(within(nav).getByRole('link', { name: 'Home' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('main')).toBeInTheDocument()
    expect(screen.getByRole('banner')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Skip to content' })).toHaveAttribute('href', '#main')
    expect(await screen.findByRole('heading', { name: 'Demo panel' })).toBeInTheDocument()
    expect(screen.getByText('panel body')).toBeInTheDocument()
    expect(screen.getByTestId('user-name')).toHaveTextContent('alice')
  })

  it('shows an empty Home, not the feature panels, to a user who has added no widgets', async () => {
    mockFetch({
      'GET /api/auth/me': () => json(200, { id: 1, username: 'alice' }),
      'GET /api/home/layout': () => json(200, { widgets: [] }),
    })
    renderApp([demo])
    expect(await screen.findByRole('heading', { name: 'Your Home is empty' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add widget' })).toBeInTheDocument()
    expect(screen.queryByText('panel body')).not.toBeInTheDocument()
  })

  it('renders a feature route', async () => {
    mockFetch({ 'GET /api/auth/me': () => json(200, { id: 1, username: 'alice' }) })
    renderApp([demo], '/demo')
    expect(await screen.findByText('demo page')).toBeInTheDocument()
  })

  it('picks and remembers the theme from the shell picker', async () => {
    mockFetch({ 'GET /api/auth/me': () => json(200, { id: 1, username: 'alice' }) })
    renderApp([])
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Choose theme' }))
    await user.click(screen.getByRole('button', { name: 'Default light' }))
    expect(localStorage.getItem(THEME_KEY)).toBe('light')
    expect(document.documentElement).not.toHaveClass('dark')
    await user.click(screen.getByRole('button', { name: 'Default dark' }))
    expect(localStorage.getItem(THEME_KEY)).toBe('dark')
    expect(document.documentElement).toHaveClass('dark')
  })

  it('logs out and returns to the login page', async () => {
    const fetchMock = mockFetch({
      'GET /api/auth/me': () => json(200, { id: 1, username: 'alice' }),
      'POST /api/auth/logout': () => new Response(null, { status: 204 }),
    })
    renderApp([])
    await userEvent.setup().click(await screen.findByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledWith('/api/auth/logout', expect.objectContaining({ method: 'POST' }))
  })
})

describe('phone dock with many modules', () => {
  const many: FeatureModule[] = ['Budget', 'Tasks', 'Status', 'Accounting', 'Trading', 'Morning', 'Fitness'].map(
    (name) => ({
      id: name.toLowerCase(),
      name,
      nav: [{ label: name, path: `/${name.toLowerCase()}`, icon: 'wallet' }],
      routes: [{ path: `/${name.toLowerCase()}`, component: () => <p>{name} page</p> }],
      panels: [],
    }),
  )

  it('shows Home, Budget, Fitness, Tasks and a More sheet with the rest; picking one keeps it in the dock', async () => {
    stubPhone()
    mockFetch({ 'GET /api/auth/me': () => json(200, { id: 1, username: 'alice' }) })
    renderApp(many)
    const user = userEvent.setup()
    const nav = await screen.findByRole('navigation', { name: 'Main' })
    expect(within(nav).getAllByRole('link').map((l) => l.textContent)).toEqual(['Home', 'Budget', 'Fitness', 'Tasks'])
    expect(within(nav).getByRole('button', { name: 'More' })).toHaveAttribute('aria-haspopup', 'dialog')

    await user.click(within(nav).getByRole('button', { name: 'More' }))
    const sheet = await screen.findByRole('dialog', { name: 'More' })
    const modules = within(sheet).getByRole('navigation', { name: 'More modules' })
    expect(within(modules).getAllByRole('link').map((l) => l.textContent)).toEqual(['Status', 'Accounting', 'Trading', 'Morning'])
    // Design v2: the phone has no top bar, so the sheet also holds the person's row, Theme and Sign out.
    expect(within(sheet).getByRole('link', { name: 'Account, alice' })).toHaveAttribute('href', '/account')
    expect(within(sheet).getByRole('button', { name: 'Choose theme' })).toBeInTheDocument()
    expect(within(sheet).getByRole('button', { name: 'Sign out' })).toBeInTheDocument()
    expect(sheet).toContainElement(document.activeElement as HTMLElement)

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    await user.click(within(nav).getByRole('button', { name: 'More' }))
    await user.click(within(await screen.findByRole('dialog')).getByRole('link', { name: 'Morning' }))
    expect(await screen.findByText('Morning page')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    const docked = within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Morning' })
    expect(docked).toHaveAttribute('aria-current', 'page')
  })
})

describe('per-person menu, account link and spaces', () => {
  const other: FeatureModule = {
    id: 'other',
    name: 'Other',
    nav: [{ label: 'Other', path: '/other', icon: 'home' }],
    routes: [{ path: '/other', component: () => <p>other page</p> }],
    panels: [{ id: 'q', title: 'Other panel', component: () => <p>other body</p> }],
  }
  const me = (modules: { name: string; spaces: string }[], extra: object = {}) => ({
    id: 1,
    username: 'alice',
    display_name: 'Alice',
    role: 'owner',
    modules,
    spaces: [{ id: 10, kind: 'personal', name: '', role: 'manager', can_write: true, members: [] }],
    space_invites: [],
    ...extra,
  })
  afterEach(() => setHubSession(null))

  it('shows only the modules in me.modules: menu, routes and widget picker', async () => {
    mockFetch({
      'GET /api/auth/me': () => json(200, me([{ name: 'demo', spaces: 'none' }])),
      'GET /api/home/layout': () => json(200, { widgets: [] }),
    })
    renderApp([demo, other], '/other')
    expect(await screen.findByRole('heading', { name: 'This page does not exist', level: 1 })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go to Home' })).toHaveAttribute('href', '/')
    const nav = screen.getByRole('navigation', { name: 'Main' })
    expect(menuLinks(nav).map((l) => l.textContent)).toEqual(['Home', 'Demo'])
    const user = userEvent.setup()
    await user.click(within(nav).getByRole('link', { name: 'Home' }))
    await user.click(await screen.findByRole('button', { name: 'Add widget' }))
    expect(screen.getAllByTestId('picker-widget').map((w) => w.dataset.widgetId)).toEqual(['demo:p'])
  })

  it('the avatar is a link to Account with the display name\'s initial', async () => {
    mockFetch({
      'GET /api/auth/me': () => json(200, me([], { display_name: 'Kira' })),
      'GET /api/auth/security-log': () => json(200, []),
      'GET /api/home/layout': () => json(200, { widgets: [] }),
    })
    renderApp([demo])
    // The name says where the link goes and holds the name on screen (WCAG 2.5.3, label in name).
    const link = await screen.findByRole('link', { name: 'Account, Kira' })
    expect(link).toHaveAttribute('href', '/account')
    expect(link).toHaveTextContent('K')
    expect(screen.getByRole('heading', { name: /Kira/ })).toBeInTheDocument()
    const user = userEvent.setup()
    await user.click(link)
    expect(await screen.findByRole('heading', { name: 'Account', level: 1 })).toBeInTheDocument()
  })

  it('keeps the SDK session in step with me, and clears it on logout', async () => {
    mockFetch({
      'GET /api/auth/me': () => json(200, me([{ name: 'demo', spaces: 'shared' }])),
      'GET /api/home/layout': () => json(200, { widgets: [] }),
      'POST /api/auth/logout': () => new Response(null, { status: 204 }),
    })
    renderApp([demo])
    await waitFor(() => expect(getHubSession()).toMatchObject({ userId: 1, displayName: 'Alice', role: 'owner' }))
    expect(getHubSession()?.modules).toEqual([{ name: 'demo', spaces: 'shared' }])
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Sign out' }))
    await screen.findByRole('button', { name: 'Sign in' })
    expect(getHubSession()).toBeNull()
  })

  it('a space switch in a module drops every cached module answer, not me', async () => {
    const homeSpace = { id: 20, kind: 'shared', name: 'Home', role: 'editor', can_write: true, members: [] }
    const fetchMock = mockFetch({
      'GET /api/auth/me': () =>
        json(200, me([{ name: 'demo', spaces: 'shared' }], { spaces: [me([]).spaces[0], homeSpace] })),
      'GET /api/demo/items': () => json(200, ['x']),
    })
    function Page() {
      const items = useApi<string[]>('/api/demo/items')
      return (
        <div>
          <SpaceSwitcher moduleId="demo" />
          <p>{items.data ? `items ${items.data.length}` : 'loading'}</p>
        </div>
      )
    }
    const client = makeQueryClient()
    render(
      <ThemeProvider>
        <QueryClientProvider client={client}>
          <TooltipProvider>
            <MemoryRouter initialEntries={['/demo']}>
              <AppRoutes modules={[{ ...demo, routes: [{ path: '/demo', component: Page }] }]} />
            </MemoryRouter>
          </TooltipProvider>
        </QueryClientProvider>
      </ThemeProvider>,
    )
    expect(await screen.findByText('items 1')).toBeInTheDocument()
    client.setQueryData(['/api/demo/other', null, null], 'stale')
    const user = userEvent.setup()
    await user.click(screen.getByRole('radio', { name: 'Home' }))
    expect(client.getQueryData(['/api/demo/other', null, null])).toBeUndefined()
    expect(client.getQueryData(meKey)).toBeTruthy()
    await screen.findByText('items 1')
    const sent = fetchMock.mock.calls
      .filter(([url]) => url === '/api/demo/items')
      .map(([, init]) => (init?.headers as Record<string, string>)['X-Hub-Space'])
    expect(sent).toEqual([undefined, '20'])
  })
})
