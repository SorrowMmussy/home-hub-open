import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cacheDump, fakeHub, json, makeMe, renderApp, resetHub, type Call } from '../test-utils'

afterEach(() => {
  resetHub()
  localStorage.clear()
  Object.defineProperty(navigator, 'share', { value: undefined, configurable: true })
})

const people = () => [
  { id: 1, username: 'alice', display_name: 'Alice', role: 'owner', is_active: true },
  { id: 2, username: 'ana', display_name: 'Ana', role: 'adult', is_active: true },
  { id: 3, username: 'ben', display_name: 'Ben', role: 'adult', is_active: false },
]
const modules = () => [
  { name: 'budget', access: 'everyone', spaces: 'shared', grantable: false, granted_to: [] },
  { name: 'status', access: 'grant', spaces: 'none', grantable: true, granted_to: [2] },
  { name: 'tasks', access: 'grant', spaces: 'personal', grantable: true, granted_to: [] },
  { name: 'trading', access: 'grant', spaces: 'personal', grantable: false, granted_to: [] },
]
const FUTURE = new Date(Date.now() + 7 * 24 * 3600_000).toISOString()
const PAST = new Date(Date.now() - 24 * 3600_000).toISOString()
const INVITE_TOKEN = 'tok_SyntheticInvite_abc'
const RESET_TOKEN = 'tok_SyntheticReset_xyz'

const audit = (from: number, count: number) =>
  Array.from({ length: count }, (_, i) => ({
    id: from - i,
    at: '2026-11-20T10:00:00Z',
    action: i === 0 ? 'person_joined' : 'invite_made',
    actor: 'Alice',
    subject: i === 0 ? 'Ana' : null,
    space: null,
    detail: null,
  }))

function hub(extra: Record<string, Response | ((c: Call) => Response)> = {}) {
  const state = { people: people(), invites: [] as unknown[], modules: modules() }
  const calls = fakeHub({
    'GET /api/auth/me': json(200, makeMe()),
    'GET /api/household/people': () => json(200, state.people),
    'GET /api/household/modules': () => json(200, state.modules),
    'GET /api/household/invites': () => json(200, state.invites),
    'GET /api/household/audit?limit=50': json(200, audit(100, 50)),
    'GET /api/household/audit?limit=50&before_id=51': json(200, audit(50, 3)),
    ...extra,
  })
  return { state, calls }
}

const sent = (calls: Call[], method: string, url: string) => calls.filter((c) => c.method === method && c.url === url)

/** The switch that says whether `who` may open `module`: inside the group named "<who> can open". */
const access = (who: string, module: string) =>
  within(screen.getByRole('group', { name: `${who} can open` })).getByRole('switch', { name: module })

/** Opens the actions menu of one person, by its name. */
async function openActions(user: ReturnType<typeof userEvent.setup>, who: string) {
  await user.click(await screen.findByRole('button', { name: `Actions for ${who}` }))
  return screen.findByRole('menu')
}

/** A 390px phone for the kit's breakpoint hooks (jsdom has no `matchMedia`). */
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

describe('Household', () => {
  it('is closed to adults: the not-found state, and no household call is made', async () => {
    const calls = fakeHub({ 'GET /api/auth/me': json(200, makeMe({ id: 2, role: 'adult', display_name: 'Ana' })) })
    renderApp('/household')
    expect(await screen.findByRole('heading', { name: 'This page does not exist' })).toBeInTheDocument()
    expect(calls.filter((c) => c.url.startsWith('/api/household'))).toHaveLength(0)
  })

  it('has one h1, the tab title, a way back to Account, and the three parts in order', async () => {
    hub()
    renderApp('/household')
    expect(await screen.findByRole('heading', { level: 1, name: 'Household' })).toBeInTheDocument()
    await waitFor(() => expect(document.title).toBe('Household · Home Hub'))
    expect(screen.getByRole('link', { name: 'Back to Account' })).toHaveAttribute('href', '/account')
    const parts = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
    expect(parts).toEqual(['Invite someone', 'People', 'Activity'])
    // Each part is a region named by its heading.
    expect(screen.getByRole('region', { name: 'People' })).toBeInTheDocument()
  })

  it('lists people with names, roles and state as badges, and asks only for names, roles and ticks', async () => {
    const { calls } = hub()
    renderApp('/household', [{ id: 'status', name: 'Status', nav: [], routes: [] }])
    const rows = await screen.findAllByTestId('household-person')
    expect(rows).toHaveLength(3)
    expect(within(rows[0]!).getByRole('heading', { level: 3, name: 'Alice' })).toBeInTheDocument()
    expect(within(rows[0]!).getByText('Owner')).toBeInTheDocument()
    expect(rows[0]).toHaveTextContent('Signs in as alice')
    expect(rows[0]).toHaveTextContent('Can open everything.')
    // The owner has no actions: they cannot be turned off.
    expect(within(rows[0]!).queryByRole('button', { name: /Actions for/ })).not.toBeInTheDocument()
    expect(within(rows[1]!).getByText('Adult')).toBeInTheDocument()
    expect(rows[1]).toHaveTextContent('Signs in as ana')
    expect(within(rows[1]!).getByText('Active')).toBeInTheDocument()
    expect(within(rows[2]!).getByText('Deactivated')).toBeInTheDocument()
    // Only grant modules that may be granted, named from the installed features, in a group named for the person.
    expect(access('Ana', 'Status')).toBeChecked()
    expect(access('Ana', 'Tasks')).not.toBeChecked()
    expect(within(rows[1]!).queryByRole('switch', { name: /Budget|Trading/ })).not.toBeInTheDocument()
    // The rule is said once, for the whole section, and read with each person's group.
    expect(screen.getAllByText(/they can change things there too/)).toHaveLength(1)
    expect(screen.getByRole('group', { name: 'Ana can open' })).toHaveAccessibleDescription(
      "A switch gives full access: they can change things there too. Nobody's data is shown here.",
    )
    // A turned-off person shows no switches.
    expect(screen.queryByRole('group', { name: 'Ben can open' })).not.toBeInTheDocument()
    await screen.findAllByText('Invite link made')
    const urls = new Set(calls.map((c) => c.url.split('?')[0]))
    expect([...urls].sort()).toEqual([
      '/api/auth/me',
      '/api/household/audit',
      '/api/household/invites',
      '/api/household/modules',
      '/api/household/people',
    ])
  })

  it('leaves out "Signs in as" when the name is the username', async () => {
    hub({
      'GET /api/household/people': json(200, [{ id: 1, username: 'qa', display_name: 'qa', role: 'owner', is_active: true }]),
    })
    renderApp('/household')
    const [row] = await screen.findAllByTestId('household-person')
    expect(row).not.toHaveTextContent('Signs in as')
  })

  it('saves module access on change and says so', async () => {
    const { state, calls } = hub({
      'PUT /api/household/people/2/modules': (c) => {
        const names = (c.body as { modules: string[] }).modules
        state.modules = state.modules.map((m) => ({ ...m, granted_to: names.includes(m.name) ? [2] : [] }))
        return json(200, {})
      },
    })
    renderApp('/household')
    const user = userEvent.setup()
    await screen.findAllByTestId('household-person')
    await user.click(access('Ana', 'Tasks'))
    await waitFor(() =>
      expect(sent(calls, 'PUT', '/api/household/people/2/modules')[0]?.body).toEqual({ modules: ['status', 'tasks'] }),
    )
    expect(access('Ana', 'Tasks')).toBeChecked()
    expect(await screen.findByText('Ana can open Tasks')).toBeInTheDocument()
  })

  it('switches access from the keyboard', async () => {
    const { calls } = hub({ 'PUT /api/household/people/2/modules': json(200, {}) })
    renderApp('/household')
    const user = userEvent.setup()
    await screen.findAllByTestId('household-person')
    access('Ana', 'Status').focus()
    await user.keyboard(' ')
    await waitFor(() => expect(sent(calls, 'PUT', '/api/household/people/2/modules')[0]?.body).toEqual({ modules: [] }))
    expect(await screen.findByText('Ana can no longer open Status')).toBeInTheDocument()
  })

  it('undoes a switch the server refuses', async () => {
    hub({ 'PUT /api/household/people/2/modules': json(422, { detail: 'bad_module' }) })
    renderApp('/household')
    const user = userEvent.setup()
    await screen.findAllByTestId('household-person')
    await user.click(access('Ana', 'Status'))
    expect(await screen.findByText('Access for Ana could not be saved, so it was undone.')).toBeInTheDocument()
    expect(access('Ana', 'Status')).toBeChecked()
  })

  it('deactivates from the menu after a confirm, and activates', async () => {
    const { state, calls } = hub({
      'PATCH /api/household/people/2': (c) => {
        state.people = state.people.map((p) => (p.id === 2 ? { ...p, is_active: false } : p))
        return json(200, { ...people()[1], ...(c.body as object) })
      },
      'PATCH /api/household/people/3': (c) => {
        state.people = state.people.map((p) => (p.id === 3 ? { ...p, is_active: true } : p))
        return json(200, { ...people()[2], ...(c.body as object) })
      },
    })
    renderApp('/household')
    const user = userEvent.setup()
    const menu = await openActions(user, 'Ana')
    await user.click(within(menu).getByRole('menuitem', { name: 'Deactivate' }))
    const confirm = await screen.findByRole('alertdialog', { name: 'Deactivate Ana?' })
    expect(confirm).toHaveTextContent('Ana cannot sign in. Nothing is deleted.')
    await user.click(within(confirm).getByRole('button', { name: 'Deactivate' }))
    // The result has the action's own word (one verb per action, the same word in the result).
    await waitFor(() => expect(within(screen.getAllByTestId('household-person')[1]!).getByText('Deactivated')).toBeInTheDocument())
    expect(sent(calls, 'PATCH', '/api/household/people/2')[0]!.body).toEqual({ is_active: false })

    const ben = await openActions(user, 'Ben')
    expect(within(ben).queryByRole('menuitem', { name: 'Deactivate' })).not.toBeInTheDocument()
    await user.click(within(ben).getByRole('menuitem', { name: 'Activate' }))
    await waitFor(() => expect(sent(calls, 'PATCH', '/api/household/people/3')[0]?.body).toEqual({ is_active: true }))
  })

  it('opens the menu and the confirm (an alert dialog, read with its message) from the keyboard; Cancel and Esc change nothing', async () => {
    const { calls } = hub()
    renderApp('/household')
    const user = userEvent.setup()
    const trigger = await screen.findByRole('button', { name: 'Actions for Ana' })
    trigger.focus()
    await user.keyboard('{Enter}')
    expect(await screen.findByRole('menuitem', { name: 'Send a reset link' })).toHaveFocus()
    await user.keyboard('{ArrowDown}')
    expect(screen.getByRole('menuitem', { name: 'Deactivate' })).toHaveFocus()
    await user.keyboard('{Enter}')
    const confirm = await screen.findByRole('alertdialog', { name: 'Deactivate Ana?' })
    expect(confirm).toHaveAccessibleDescription('Ana cannot sign in. Nothing is deleted.')
    // First focus goes to the least harmful button of a confirm.
    await waitFor(() => expect(within(confirm).getByRole('button', { name: 'Cancel' })).toHaveFocus())
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await waitFor(() => expect(trigger).toHaveFocus())
    expect(sent(calls, 'PATCH', '/api/household/people/2')).toHaveLength(0)
  })

  it('tells why the owner cannot be turned off when the server refuses', async () => {
    hub({ 'PATCH /api/household/people/2': json(409, { detail: 'owner_stays' }) })
    renderApp('/household')
    const user = userEvent.setup()
    const menu = await openActions(user, 'Ana')
    await user.click(within(menu).getByRole('menuitem', { name: 'Deactivate' }))
    const confirm = await screen.findByRole('alertdialog', { name: 'Deactivate Ana?' })
    await user.click(within(confirm).getByRole('button', { name: 'Deactivate' }))
    expect(await within(confirm).findByRole('alert')).toHaveTextContent('The owner always stays active.')
  })

  it('shows an invite link once, with copy and share; Done drops it; it never reaches the cache', async () => {
    const share = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'share', { value: share, configurable: true })
    const { state } = hub({
      'POST /api/household/invites': () => {
        state.invites = [
          { id: 7, kind: 'join', username: null, created_at: '2026-11-29T10:00:00Z', expires_at: FUTURE, used_at: null, revoked_at: null },
        ]
        return json(201, { id: 7, token: INVITE_TOKEN, path: `/join/${INVITE_TOKEN}`, expires_at: FUTURE })
      },
    })
    const { client } = renderApp('/household')
    const user = userEvent.setup() // installs a fake clipboard
    await user.click(await screen.findByRole('button', { name: 'Make a link' }))
    const reveal = await screen.findByTestId('link-reveal')
    const url = `${window.location.origin}/join/${INVITE_TOKEN}`
    expect(within(reveal).getByLabelText('Link')).toHaveValue(url)
    // The new link takes focus, so it is read out and Copy is the next stop.
    expect(within(reveal).getByLabelText('Link')).toHaveFocus()
    expect(reveal).toHaveTextContent('Works once, for 7 days. You will not see it again.')
    await user.click(within(reveal).getByRole('button', { name: 'Copy' }))
    expect(await navigator.clipboard.readText()).toBe(url)
    // The kit's CopyField answers with the toast "Copied"; the button keeps its name.
    expect(await screen.findByText('Copied')).toBeInTheDocument()
    await user.click(within(reveal).getByRole('button', { name: 'Share' }))
    expect(share).toHaveBeenCalledWith({ title: 'Home Hub', url })

    const list = await screen.findByTestId('invite-list')
    expect(within(list).getByText('Open')).toBeInTheDocument()
    expect(cacheDump(client)).not.toContain(INVITE_TOKEN)

    await user.click(within(reveal).getByRole('button', { name: 'Done' }))
    expect(screen.queryByTestId('link-reveal')).not.toBeInTheDocument()
    expect(document.body.innerHTML).not.toContain(INVITE_TOKEN)
    // Done goes with the box, so focus goes back to the button that made the link.
    expect(screen.getByRole('button', { name: 'Make a link' })).toHaveFocus()
  })

  it('has no Share button where the browser has no share sheet', async () => {
    Object.defineProperty(navigator, 'share', { value: undefined, configurable: true })
    hub({ 'POST /api/household/invites': json(201, { id: 7, token: INVITE_TOKEN, path: `/join/${INVITE_TOKEN}`, expires_at: FUTURE }) })
    renderApp('/household')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Make a link' }))
    const reveal = await screen.findByTestId('link-reveal')
    expect(within(reveal).queryByRole('button', { name: 'Share' })).not.toBeInTheDocument()
  })

  it('says what went wrong when no link could be made', async () => {
    hub({ 'POST /api/household/invites': json(429, { detail: 'slow_down' }, { 'Retry-After': '30' }) })
    renderApp('/household')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Make a link' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/Too many tries/)
    expect(screen.queryByTestId('link-reveal')).not.toBeInTheDocument()
  })

  it('says each link state in words, and revokes an open link', async () => {
    const { state, calls } = hub({
      'DELETE /api/household/invites/7': () => {
        state.invites = [{ ...(state.invites[0] as object), revoked_at: '2026-11-29T11:00:00Z' }, ...state.invites.slice(1)]
        return new Response(null, { status: 204 })
      },
    })
    state.invites = [
      { id: 7, kind: 'join', username: null, created_at: '2026-11-29T10:00:00Z', expires_at: FUTURE, used_at: null, revoked_at: null },
      { id: 6, kind: 'reset', username: 'ana', created_at: '2026-11-28T10:00:00Z', expires_at: FUTURE, used_at: '2026-11-28T12:00:00Z', revoked_at: null },
      { id: 5, kind: 'join', username: null, created_at: '2026-11-20T10:00:00Z', expires_at: PAST, used_at: null, revoked_at: null },
    ]
    renderApp('/household')
    const user = userEvent.setup()
    const list = await screen.findByTestId('invite-list')
    expect(within(list).getByText('Password reset for ana')).toBeInTheDocument()
    expect(within(list).getByText('Open')).toBeInTheDocument()
    expect(within(list).getByText('Used')).toBeInTheDocument()
    expect(within(list).getByText('Expired')).toBeInTheDocument()
    // When it was made and until when it works, as times.
    expect(within(list).getAllByText((_, el) => el?.tagName === 'TIME')).toHaveLength(6)
    expect(within(list).getAllByRole('button', { name: /Revoke/ })).toHaveLength(1)
    await user.click(within(list).getByRole('button', { name: /Revoke/ }))
    await waitFor(() => expect(within(screen.getByTestId('invite-list')).getByText('Revoked')).toBeInTheDocument())
    expect(sent(calls, 'DELETE', '/api/household/invites/7')).toHaveLength(1)
    expect(within(screen.getByTestId('invite-list')).queryByRole('button', { name: /Revoke/ })).not.toBeInTheDocument()
  })

  it('shows a reset link the same way, once, in the person\'s group', async () => {
    const soon = new Date(Date.now() + 24 * 3600_000).toISOString()
    hub({ 'POST /api/household/people/2/reset-link': json(201, { id: 9, token: RESET_TOKEN, path: `/join/${RESET_TOKEN}`, expires_at: soon }) })
    const view = renderApp('/household')
    const user = userEvent.setup()
    const rows = await screen.findAllByTestId('household-person')

    // Turned off: the item stays in the menu, cannot be used, and says why.
    const ben = await openActions(user, 'Ben')
    const off = within(ben).getByRole('menuitem', { name: /Send a reset link/ })
    expect(off).toHaveAttribute('aria-disabled', 'true')
    expect(off).toHaveTextContent('Activate them first')
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('menu')).not.toBeInTheDocument())

    const ana = await openActions(user, 'Ana')
    await user.click(within(ana).getByRole('menuitem', { name: 'Send a reset link' }))
    const reveal = await within(rows[1]!).findByTestId('link-reveal')
    expect(reveal).toHaveTextContent('Password reset link for Ana')
    expect(within(reveal).getByLabelText('Link')).toHaveValue(`${window.location.origin}/join/${RESET_TOKEN}`)
    expect(reveal).toHaveTextContent('Works once, for 24 hours. You will not see it again.')
    expect(cacheDump(view.client)).not.toContain(RESET_TOKEN)
    await user.click(within(reveal).getByRole('button', { name: 'Done' }))
    expect(screen.getByRole('button', { name: 'Actions for Ana' })).toHaveFocus()
  })

  it('the activity is a table, newest first, and loads more', async () => {
    hub()
    renderApp('/household')
    const user = userEvent.setup()
    const log = await screen.findByTestId('household-log')
    await within(log).findByText('Joined the Hub')
    const table = within(log).getByRole('table', { name: 'Household activity' })
    expect(within(table).getAllByRole('columnheader').map((h) => h.textContent)).toEqual(['When', 'What', 'By'])
    const items = within(table).getAllByRole('row').slice(1)
    expect(items).toHaveLength(50)
    expect(items[0]).toHaveTextContent('Joined the Hub')
    expect(items[0]).toHaveTextContent('Ana')
    expect(items[0]).toHaveTextContent('Alice')
    expect(within(items[0]!).getByText('Joined the Hub').closest('tr')?.querySelector('time')).toHaveAttribute('datetime', '2026-11-20T10:00:00Z')
    await user.click(screen.getByRole('button', { name: 'Load more' }))
    await waitFor(() => expect(within(screen.getByTestId('household-log')).getAllByRole('row')).toHaveLength(54))
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
    // The button is gone with the last page: focus does not fall to the page's top, and the count is said.
    expect(screen.getByText('That is all of the activity.')).toHaveFocus()
    expect(screen.getByText('3 more lines loaded.')).toHaveAttribute('role', 'status')
  })

  it('writes module access and roles in the activity in plain words', async () => {
    hub({
      'GET /api/household/audit?limit=50': json(200, [
        { id: 3, at: '2026-11-20T10:00:00Z', action: 'modules_changed', actor: 'Alice', subject: 'Ana', space: null, detail: 'status,tasks' },
        { id: 2, at: '2026-11-20T09:00:00Z', action: 'modules_changed', actor: 'Alice', subject: 'Ana', space: null, detail: null },
        { id: 1, at: '2026-11-20T08:00:00Z', action: 'member_role', actor: 'Alice', subject: 'Ana', space: 'Home', detail: 'editor' },
      ]),
    })
    renderApp('/household', [{ id: 'status', name: 'Status', nav: [], routes: [] }])
    const log = await screen.findByTestId('household-log')
    await within(log).findByText('Can open Status, Tasks')
    const rows = within(log).getAllByRole('row').slice(1)
    expect(rows[0]).toHaveTextContent('Can open Status, Tasks')
    expect(rows[1]).toHaveTextContent('Can open no modules')
    expect(rows[2]).toHaveTextContent('in Home')
    expect(rows[2]).toHaveTextContent('Can change')
  })

  it('draws the activity as rows on a phone', async () => {
    stubPhone()
    hub()
    renderApp('/household')
    const log = await screen.findByTestId('household-log')
    const list = await within(log).findByRole('list', { name: 'Household activity' })
    // Each record is one row of the list (the facts inside a row are a list of their own).
    const items = [...list.querySelectorAll(':scope > li')]
    expect(items).toHaveLength(50)
    expect(items[0]).toHaveTextContent('Joined the Hub')
    expect(items[0]).toHaveTextContent('By Alice')
  })

  it('shows loading shapes while the parts load', async () => {
    const never = () => new Promise<Response>(() => {})
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => (url === '/api/auth/me' ? json(200, makeMe()) : never())),
    )
    renderApp('/household')
    expect(await screen.findByRole('status', { name: 'Loading people' })).toBeInTheDocument()
    expect(document.querySelectorAll('[data-skeleton]').length).toBeGreaterThan(0)
    expect(within(screen.getByTestId('household-log')).getByRole('table')).toHaveAttribute('aria-busy', 'true')
  })

  it('shows an empty state for links and activity', async () => {
    hub({ 'GET /api/household/audit?limit=50': json(200, []) })
    renderApp('/household')
    expect(await screen.findByText('No links yet')).toBeInTheDocument()
    expect(screen.queryByTestId('invite-list')).not.toBeInTheDocument()
    expect(await screen.findByText('Nothing here yet')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
  })

  it('shows an error with Try again for each part that could not load', async () => {
    let fail = true
    const answer = (body: unknown) => () => (fail ? json(500, { detail: 'boom' }) : json(200, body))
    const { calls } = hub({
      'GET /api/household/people': answer(people()),
      'GET /api/household/invites': answer([]),
      'GET /api/household/audit?limit=50': answer(audit(3, 3)),
    })
    renderApp('/household')
    const user = userEvent.setup()
    expect(await screen.findByText("Couldn't load the people")).toBeInTheDocument()
    expect(await screen.findByText("Couldn't load the links")).toBeInTheDocument()
    expect(await screen.findByText("Couldn't load the activity")).toBeInTheDocument()
    // Neutral words, no codes or server text.
    expect(document.body).not.toHaveTextContent('boom')
    fail = false
    const retries = screen.getAllByRole('button', { name: 'Try again' })
    expect(retries).toHaveLength(3)
    for (const retry of retries) await user.click(retry)
    expect(await screen.findAllByTestId('household-person')).toHaveLength(3)
    expect(await screen.findByText('No links yet')).toBeInTheDocument()
    await waitFor(() => expect(within(screen.getByTestId('household-log')).getAllByRole('row')).toHaveLength(4))
    expect(sent(calls, 'GET', '/api/household/people').length).toBeGreaterThan(1)
  })
})
