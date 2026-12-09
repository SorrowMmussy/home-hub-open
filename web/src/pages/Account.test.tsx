import { dismissToast, type HubSpace } from '@homehub/sdk'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeAll, describe, expect, it } from 'vitest'
import type { Me } from '../auth'
import { presentShortcut } from '../shell/present-shortcut'
import { fakeHub, json, makeMe, renderApp, resetHub, type Call } from '../test-utils'

afterEach(() => {
  dismissToast()
  resetHub()
  localStorage.clear()
})
beforeAll(() => {
  // Radix Select needs these; jsdom does not have them.
  Element.prototype.hasPointerCapture ??= () => false
  Element.prototype.releasePointerCapture ??= () => {}
  Element.prototype.scrollIntoView ??= () => {}
})

const home = (extra: Partial<HubSpace> = {}): HubSpace => ({
  id: 20,
  kind: 'shared',
  name: 'Home',
  role: 'manager',
  can_write: true,
  members: [
    { user_id: 1, display_name: 'Alice', role: 'manager', status: 'active' },
    { user_id: 2, display_name: 'Ana', role: 'editor', status: 'active' },
    { user_id: 3, display_name: 'Ben', role: 'viewer', status: 'invited' },
  ],
  ...extra,
})

const people = [
  { id: 1, username: 'alice', display_name: 'Alice', role: 'owner', is_active: true },
  { id: 2, username: 'ana', display_name: 'Ana', role: 'adult', is_active: true },
  { id: 3, username: 'ben', display_name: 'Ben', role: 'adult', is_active: true },
  { id: 4, username: 'cleo', display_name: 'Cleo', role: 'adult', is_active: true },
]

/** A hub whose `me` can change between calls, like the real one after an action. */
function hub(initial: Me, extra: Record<string, Response | ((c: Call) => Response)> = {}) {
  const state = { me: initial }
  const calls = fakeHub({
    'GET /api/auth/me': () => json(200, state.me),
    'GET /api/auth/security-log': json(200, [
      { at: '2026-11-20T09:30:00Z', action: 'password_changed', actor: 'Alice', detail: null },
      { at: '2026-11-19T08:00:00Z', action: 'brand_new_code', actor: 'system', detail: null },
    ]),
    'GET /api/household/people': json(200, people),
    ...extra,
  })
  return { state, calls }
}

const sent = (calls: Call[], method: string, url: string) => calls.filter((c) => c.method === method && c.url === url)

describe('Account', () => {
  it('shows the four sections; only the owner gets the Household link', async () => {
    hub(makeMe())
    const first = renderApp('/account')
    expect(await screen.findByRole('heading', { name: 'Account', level: 1 })).toBeInTheDocument()
    for (const name of ['You', 'Password', 'Shared spaces', 'Security log']) {
      expect(screen.getByRole('heading', { name, level: 2 })).toBeInTheDocument()
    }
    expect(screen.getByRole('link', { name: 'Household' })).toHaveAttribute('href', '/household')
    first.unmount()
    resetHub()

    hub(makeMe({ id: 2, username: 'ana', display_name: 'Ana', role: 'adult' }))
    renderApp('/account')
    expect(await screen.findByRole('heading', { name: 'Account', level: 1 })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Household' })).not.toBeInTheDocument()
    expect(screen.getByText('Adult')).toBeInTheDocument()
  })

  it('renames me; the shell shows the new name', async () => {
    const { calls } = hub(makeMe(), {
      'PATCH /api/auth/profile': (c) => json(200, makeMe({ display_name: (c.body as { display_name: string }).display_name })),
    })
    renderApp('/account')
    const user = userEvent.setup()
    const field = await screen.findByLabelText('Name')
    expect(field).toHaveValue('Alice')
    await user.clear(field)
    await user.type(field, 'Kira')
    await user.click(screen.getByRole('button', { name: 'Save name' }))
    expect(await screen.findByText('Name saved')).toBeInTheDocument()
    expect(sent(calls, 'PATCH', '/api/auth/profile')[0]!.body).toEqual({ display_name: 'Kira' })
    expect(screen.getByTestId('user-name')).toHaveTextContent('Kira')
    expect(screen.getByRole('link', { name: 'Account, Kira' })).toHaveTextContent('K')
  })

  it('an empty name is not an error while typing; Save says so at the field and puts focus there', async () => {
    const { calls } = hub(makeMe())
    renderApp('/account')
    const user = userEvent.setup()
    const field = await screen.findByLabelText('Name')
    await user.clear(field)
    expect(field).not.toHaveAttribute('aria-invalid')
    expect(screen.queryByText('A name cannot be empty.')).not.toBeInTheDocument()
    const save = screen.getByRole('button', { name: 'Save name' })
    expect(save).toBeEnabled()
    save.focus()
    await user.keyboard('{Enter}')
    expect(field).toHaveAccessibleDescription(/A name cannot be empty\./)
    expect(field).toHaveFocus()
    expect(sent(calls, 'PATCH', '/api/auth/profile')).toHaveLength(0)
  })

  it('password: the wrong current one shows at that field; then it changes', async () => {
    let answer = json(403, { detail: 'bad_password' })
    const { calls } = hub(makeMe(), { 'POST /api/auth/password': () => answer })
    renderApp('/account')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Current password'), 'not it')
    await user.type(screen.getByLabelText('New password'), 'a brand new password')
    await user.type(screen.getByLabelText('Repeat new password'), 'a brand new password')
    await user.click(screen.getByRole('button', { name: 'Change password' }))
    expect(await screen.findByText('That is not your current password.')).toBeInTheDocument()
    expect(screen.getByLabelText('Current password')).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByLabelText('Current password')).toHaveAccessibleDescription('That is not your current password.')

    answer = new Response(null, { status: 204 })
    await user.click(screen.getByRole('button', { name: 'Change password' }))
    const said = await screen.findByText('Your other devices are signed out.')
    expect(said.closest('[data-toast]')).toHaveTextContent('Password changed')
    expect(sent(calls, 'POST', '/api/auth/password').at(-1)!.body).toEqual({
      current_password: 'not it',
      new_password: 'a brand new password',
    })
    expect(screen.getByLabelText('New password')).toHaveValue('')
  })

  it('password: a short new one is caught before sending', async () => {
    const { calls } = hub(makeMe())
    renderApp('/account')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Current password'), 'old one')
    await user.type(screen.getByLabelText('New password'), 'short')
    await user.click(screen.getByRole('button', { name: 'Change password' }))
    expect(await screen.findByText('Use 12 characters or more.')).toBeInTheDocument()
    expect(sent(calls, 'POST', '/api/auth/password')).toHaveLength(0)
  })

  it('security log: plain words per action, unknown codes as they are', async () => {
    hub(makeMe())
    renderApp('/account')
    const log = await screen.findByTestId('security-log')
    expect(await within(log).findByText('Password changed')).toBeInTheDocument()
    expect(within(log).getByText('brand_new_code')).toBeInTheDocument()
    expect(within(log).getByRole('columnheader', { name: 'By' })).toBeInTheDocument()
    expect(within(log).getByRole('cell', { name: 'system' })).toBeInTheDocument()
  })
})

describe('Account: sharing', () => {
  it('makes a shared space with ticked people, then shows it', async () => {
    const { state, calls } = hub(makeMe(), {
      'POST /api/spaces': () => {
        state.me = makeMe({ spaces: [...makeMe().spaces, home()] })
        return json(201, home())
      },
    })
    renderApp('/account')
    const user = userEvent.setup()
    expect(await screen.findByText('No shared spaces yet')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'New shared space' }))
    const dialog = await screen.findByRole('dialog', { name: 'New shared space' })
    expect(within(dialog).getByText('They get an invitation and see nothing until they join.')).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText('Name'), 'Home')
    await user.click(await within(dialog).findByLabelText('Ana'))
    await user.click(within(dialog).getByLabelText('Ben'))
    expect(within(dialog).queryByLabelText('Alice')).not.toBeInTheDocument() // not myself
    await user.click(within(dialog).getByRole('button', { name: 'Create' }))

    const row = await screen.findByTestId('shared-space')
    expect(row).toHaveTextContent('Home')
    expect(row).toHaveTextContent('Shared with Ana, 1 invited')
    expect(within(row).getByText('Manager')).toBeInTheDocument()
    expect(sent(calls, 'POST', '/api/spaces')[0]!.body).toEqual({ name: 'Home', member_ids: [2, 3] })
    expect(sent(calls, 'GET', '/api/auth/me').length).toBeGreaterThan(1) // me was refetched
  })

  it('new shared space: Create with no name says so and puts focus on the name', async () => {
    const { calls } = hub(makeMe())
    renderApp('/account')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'New shared space' }))
    const dialog = await screen.findByRole('dialog', { name: 'New shared space' })
    await user.click(within(dialog).getByRole('button', { name: 'Create' }))
    const name = within(dialog).getByLabelText('Name')
    expect(name).toHaveAccessibleDescription(/Give the space a name\./)
    expect(name).toHaveFocus()
    expect(sent(calls, 'POST', '/api/spaces')).toHaveLength(0)
  })

  it('rename: Save stays pressable; an empty name says so at the field and sends nothing', async () => {
    const { calls } = hub(makeMe({ spaces: [...makeMe().spaces, home()] }))
    renderApp('/account')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'More for Home' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Rename…' }))
    const rename = await screen.findByRole('dialog', { name: 'Rename Home' })
    const name = within(rename).getByLabelText('Name')
    await user.clear(name)
    const save = within(rename).getByRole('button', { name: 'Save' })
    expect(save).toBeEnabled()
    await user.click(save)
    expect(name).toHaveAccessibleDescription(/Give the space a name\./)
    expect(name).toHaveFocus()
    expect(sent(calls, 'PATCH', '/api/spaces/20')).toHaveLength(0)
  })

  it('joins and declines invitations', async () => {
    const trip = { space_id: 30, name: 'Trip', invited_by: 'Ana' }
    const club = { space_id: 31, name: 'Club', invited_by: 'Ben' }
    const { state, calls } = hub(makeMe({ space_invites: [trip, club] }), {
      'POST /api/spaces/30/accept': () => {
        state.me = makeMe({ space_invites: [club], spaces: [...makeMe().spaces, home({ id: 30, name: 'Trip', role: 'editor' })] })
        return json(200, home({ id: 30, name: 'Trip' }))
      },
      'POST /api/spaces/31/decline': () => {
        state.me = { ...state.me, space_invites: [] }
        return new Response(null, { status: 204 })
      },
    })
    renderApp('/account')
    const user = userEvent.setup()
    expect(await screen.findByText('Invited by Ana')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Join Trip' }))
    expect(await screen.findByTestId('shared-space')).toHaveTextContent('Trip')
    await user.click(screen.getByRole('button', { name: 'Decline Club' }))
    await waitFor(() => expect(screen.queryByText('Invitations')).not.toBeInTheDocument())
    expect(sent(calls, 'POST', '/api/spaces/31/decline')).toHaveLength(1)
  })

  it('a manager adds a member, changes a role and removes someone', async () => {
    const { calls } = hub(makeMe({ spaces: [...makeMe().spaces, home()] }), {
      'POST /api/spaces/20/members': json(201, {}),
      'PATCH /api/spaces/20/members/2': json(200, {}),
      'DELETE /api/spaces/20/members/3': new Response(null, { status: 204 }),
    })
    renderApp('/account')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Members of Home' }))
    const dialog = await screen.findByRole('dialog', { name: 'Members of Home' })
    expect(within(dialog).getByText('Invited')).toBeInTheDocument()

    await user.click(within(dialog).getByRole('button', { name: 'Remove Ben' }))
    const confirmRemove = await screen.findByRole('alertdialog', { name: 'Remove Ben from Home?' })
    expect(sent(calls, 'DELETE', '/api/spaces/20/members/3')).toHaveLength(0)
    await user.click(within(confirmRemove).getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(sent(calls, 'DELETE', '/api/spaces/20/members/3')).toHaveLength(1))
    await waitFor(() => expect(screen.queryByRole('alertdialog', { name: 'Remove Ben from Home?' })).not.toBeInTheDocument())

    await user.click(within(dialog).getByRole('combobox', { name: 'Role of Ana' }))
    await user.click(await screen.findByRole('option', { name: 'Can look' }))
    await waitFor(() => expect(sent(calls, 'PATCH', '/api/spaces/20/members/2')[0]?.body).toEqual({ role: 'viewer' }))

    await user.click(within(dialog).getByRole('combobox', { name: 'Person' }))
    await user.click(await screen.findByRole('option', { name: 'Cleo' }))
    await user.click(within(dialog).getByRole('button', { name: 'Invite' }))
    await waitFor(() =>
      expect(sent(calls, 'POST', '/api/spaces/20/members')[0]?.body).toEqual({ user_id: 4, role: 'editor' }),
    )
  })

  it('a member sees the list and can leave', async () => {
    const editorView = home({ role: 'editor' })
    const { state, calls } = hub(makeMe({ spaces: [...makeMe().spaces, editorView] }), {
      'DELETE /api/spaces/20/members/1': () => {
        state.me = makeMe()
        return new Response(null, { status: 204 })
      },
    })
    renderApp('/account')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'More for Home' }))
    expect(await screen.findByRole('menuitem', { name: 'Leave' })).toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: 'Rename…' })).not.toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: 'Delete' })).not.toBeInTheDocument()
    await user.keyboard('{Escape}')
    await user.click(screen.getByRole('button', { name: 'Members of Home' }))
    const dialog = await screen.findByRole('dialog', { name: 'Members of Home' })
    expect(within(dialog).queryByRole('button', { name: /Remove/ })).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Leave' }))
    const confirm = await screen.findByRole('alertdialog', { name: 'Leave Home?' })
    await user.click(within(confirm).getByRole('button', { name: 'Leave' }))
    expect(await screen.findByText('No shared spaces yet')).toBeInTheDocument()
    expect(sent(calls, 'DELETE', '/api/spaces/20/members/1')).toHaveLength(1)
  })

  it('a manager renames and deletes after a confirm', async () => {
    const { state, calls } = hub(makeMe({ spaces: [...makeMe().spaces, home()] }), {
      'PATCH /api/spaces/20': (c) => {
        const renamed = home({ name: (c.body as { name: string }).name })
        state.me = makeMe({ spaces: [...makeMe().spaces, renamed] })
        return json(200, renamed)
      },
      'DELETE /api/spaces/20': () => {
        state.me = makeMe()
        return new Response(null, { status: 204 })
      },
    })
    renderApp('/account')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'More for Home' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Rename…' }))
    const rename = await screen.findByRole('dialog', { name: 'Rename Home' })
    await user.clear(within(rename).getByLabelText('Name'))
    await user.type(within(rename).getByLabelText('Name'), 'Flat')
    await user.click(within(rename).getByRole('button', { name: 'Save' }))
    expect(await screen.findByTestId('shared-space')).toHaveTextContent('Flat')

    await user.click(screen.getByRole('button', { name: 'More for Flat' }))
    const del = await screen.findByRole('menuitem', { name: 'Delete' })
    expect(del).not.toHaveAttribute('data-variant') // the item that opens the confirm is not red
    await user.click(del)
    const confirm = await screen.findByRole('alertdialog', { name: 'Delete Flat?' })
    expect(confirm).toHaveTextContent('Everyone loses this space now. Its data is kept for 30 days.')
    expect(within(confirm).getByRole('button', { name: 'Delete space' })).toHaveAttribute('data-variant', 'danger')
    await user.click(within(confirm).getByRole('button', { name: 'Delete space' }))
    expect(await screen.findByText('No shared spaces yet')).toBeInTheDocument()
    expect(sent(calls, 'DELETE', '/api/spaces/20')).toHaveLength(1)
  })
})

describe('Account: design v2', () => {
  const SWITCH = 'Shift+P turns Present mode on and off'
  const tick = () => new Promise((r) => setTimeout(r, 0))
  const presentOn = () => localStorage.getItem('budget.present') === '1'

  it('shows the role as a quiet badge and the username as a fact', async () => {
    hub(makeMe())
    renderApp('/account')
    const you = (await screen.findByRole('heading', { name: 'You', level: 2 })).closest('section')!
    expect(within(you).getByText('Owner')).toBeInTheDocument()
    expect(within(you).queryByText(/runs this Hub/)).not.toBeInTheDocument()
    expect(within(you).getByText('Username').nextElementSibling).toHaveTextContent('alice')
    expect(screen.getByRole('link', { name: 'Household' })).toHaveAttribute('data-variant', 'secondary')
    expect(document.title).toBe('Account · Home Hub')
  })

  it('the Shift+P switch is on by default, writes the per-device setting, and survives a re-render', async () => {
    hub(makeMe())
    const first = renderApp('/account')
    const user = userEvent.setup()
    const toggle = await screen.findByRole('switch', { name: SWITCH })
    expect(toggle).toBeChecked()
    expect(toggle).toHaveAccessibleDescription('Present mode hides amounts while others can see your screen. Kept on this device.')

    // The keyboard flips it like any switch.
    toggle.focus()
    await user.keyboard(' ')
    expect(toggle).not.toBeChecked()
    expect(presentShortcut.on()).toBe(false)

    // The shell reads the same setting: Shift+P outside a field now does nothing.
    toggle.blur()
    await user.keyboard('{Shift>}P{/Shift}')
    await tick()
    expect(presentOn()).toBe(false)

    first.unmount()
    renderApp('/account')
    const again = await screen.findByRole('switch', { name: SWITCH })
    expect(again).not.toBeChecked()
    await user.click(again)
    expect(again).toBeChecked()
    expect(presentShortcut.on()).toBe(true)
    again.blur()
    await user.keyboard('{Shift>}P{/Shift}')
    await waitFor(() => expect(presentOn()).toBe(true))
  })

  it('password: a refused send puts focus on the first box that needs a change', async () => {
    const { calls } = hub(makeMe())
    renderApp('/account')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('New password'), 'a brand new password')
    await user.click(screen.getByRole('button', { name: 'Change password' }))
    expect(await screen.findByText('Type your current password.')).toBeInTheDocument()
    expect(screen.getByLabelText('Current password')).toHaveFocus()

    await user.type(screen.getByLabelText('Current password'), 'old one')
    await user.type(screen.getByLabelText('Repeat new password'), 'something else entirely')
    await user.click(screen.getByRole('button', { name: 'Change password' }))
    expect(await screen.findByText('The two passwords are not the same.')).toBeInTheDocument()
    expect(screen.getByLabelText('Repeat new password')).toHaveFocus()
    expect(sent(calls, 'POST', '/api/auth/password')).toHaveLength(0)
    // Each box keeps its password manager hint.
    expect(screen.getByLabelText('Current password')).toHaveAttribute('autocomplete', 'current-password')
    expect(screen.getByLabelText('New password')).toHaveAttribute('autocomplete', 'new-password')
    expect(screen.getByLabelText('New password')).toHaveAccessibleDescription('12 characters or more.')
  })

  it('password: a server failure that is not about a box is a notice', async () => {
    hub(makeMe(), { 'POST /api/auth/password': json(500, { detail: 'boom' }) })
    renderApp('/account')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Current password'), 'old one')
    await user.type(screen.getByLabelText('New password'), 'a brand new password')
    await user.type(screen.getByLabelText('Repeat new password'), 'a brand new password')
    await user.click(screen.getByRole('button', { name: 'Change password' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('That did not work. Try again.')
  })

  it('security log: loading, then rows with the When, What and By columns and a time element', async () => {
    let answer: (r: Response) => void = () => {}
    const waiting = new Promise<Response>((resolve) => {
      answer = resolve
    })
    hub(makeMe(), { 'GET /api/auth/security-log': (() => waiting) as unknown as () => Response })
    renderApp('/account')
    const log = await screen.findByTestId('security-log')
    expect(within(log).getByRole('table', { name: 'Security log' })).toHaveAttribute('aria-busy', 'true')
    answer(json(200, [{ at: '2026-11-20T09:30:00', action: 'person_renamed', actor: 'Alice', detail: 'Alice to Kira' }]))
    const cell = await within(log).findByText('Name changed')
    expect(within(log).getByRole('table')).not.toHaveAttribute('aria-busy')
    expect(within(log).getAllByRole('columnheader').map((h) => h.textContent)).toEqual(['When', 'What', 'By'])
    expect(cell.closest('td')).toHaveTextContent('Alice to Kira')
    // A time without an offset is the server's UTC.
    expect(log.querySelector('time')).toHaveAttribute('dateTime', '2026-11-20T09:30:00.000Z')
  })

  it('security log: empty and failed states, and Try again asks once more', async () => {
    const first = hub(makeMe(), { 'GET /api/auth/security-log': json(200, []) })
    const view = renderApp('/account')
    expect(await screen.findByText('Nothing in the log yet')).toBeInTheDocument()
    expect(first.calls.length).toBeGreaterThan(0)
    view.unmount()
    resetHub()

    let fail = true
    const { calls } = hub(makeMe(), {
      'GET /api/auth/security-log': () => (fail ? json(500, { detail: 'boom' }) : json(200, [{ at: '2026-11-20T09:30:00Z', action: 'user_created', actor: 'system', detail: null }])),
    })
    renderApp('/account')
    const user = userEvent.setup()
    const log = await screen.findByTestId('security-log')
    expect(await within(log).findByRole('alert')).toHaveTextContent("Couldn't load the security log")
    fail = false
    await user.click(within(log).getByRole('button', { name: 'Try again' }))
    expect(await within(log).findByText('Account made')).toBeInTheDocument()
    expect(sent(calls, 'GET', '/api/auth/security-log')).toHaveLength(2)
  })

  it('a member can leave from the row menu; the confirm names the space', async () => {
    const { state, calls } = hub(makeMe({ spaces: [...makeMe().spaces, home({ role: 'viewer' })] }), {
      'DELETE /api/spaces/20/members/1': () => {
        state.me = makeMe()
        return new Response(null, { status: 204 })
      },
    })
    renderApp('/account')
    const user = userEvent.setup()
    const row = await screen.findByTestId('shared-space')
    expect(within(row).getByText('Can look')).toBeInTheDocument()
    await user.click(within(row).getByRole('button', { name: 'More for Home' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Leave' }))
    const confirm = await screen.findByRole('alertdialog', { name: 'Leave Home?' })
    expect(confirm).toHaveTextContent('You lose access at once. What you added stays with the space.')
    await user.click(within(confirm).getByRole('button', { name: 'Leave' }))
    expect(await screen.findByText('No shared spaces yet')).toBeInTheDocument()
    expect(sent(calls, 'DELETE', '/api/spaces/20/members/1')).toHaveLength(1)
  })

  it('a cancelled delete sends nothing, keeps the row and gives focus back to the row menu', async () => {
    const { calls } = hub(makeMe({ spaces: [...makeMe().spaces, home()] }))
    renderApp('/account')
    const user = userEvent.setup()
    const more = await screen.findByRole('button', { name: 'More for Home' })
    await user.click(more)
    await user.click(await screen.findByRole('menuitem', { name: 'Delete' }))
    const confirm = await screen.findByRole('alertdialog', { name: 'Delete Home?' })
    // First focus goes to the least harmful button.
    await waitFor(() => expect(within(confirm).getByRole('button', { name: 'Cancel' })).toHaveFocus())
    await user.click(within(confirm).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('alertdialog', { name: 'Delete Home?' })).not.toBeInTheDocument())
    await waitFor(() => expect(more).toHaveFocus())
    expect(screen.getByTestId('shared-space')).toHaveTextContent('Home')
    expect(sent(calls, 'DELETE', '/api/spaces/20')).toHaveLength(0)
  })

  it('keyboard: the row menu opens with Enter; after a delete focus lands on New shared space', async () => {
    const { state, calls } = hub(makeMe({ spaces: [...makeMe().spaces, home()] }), {
      'DELETE /api/spaces/20': () => {
        state.me = makeMe()
        return new Response(null, { status: 204 })
      },
    })
    renderApp('/account')
    const user = userEvent.setup()
    ;(await screen.findByRole('button', { name: 'More for Home' })).focus()
    await user.keyboard('{Enter}')
    expect(await screen.findByRole('menuitem', { name: 'Rename…' })).toHaveFocus()
    await user.keyboard('{ArrowDown}{Enter}')
    const confirm = await screen.findByRole('alertdialog', { name: 'Delete Home?' })
    await user.click(within(confirm).getByRole('button', { name: 'Delete space' }))
    expect(await screen.findByText('No shared spaces yet')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('button', { name: 'New shared space' })).toHaveFocus())
    expect(sent(calls, 'DELETE', '/api/spaces/20')).toHaveLength(1)
  })

  it('invitations sit under their own heading, above the spaces', async () => {
    hub(makeMe({ spaces: [...makeMe().spaces, home()], space_invites: [{ space_id: 30, name: 'Trip', invited_by: 'Ana' }] }))
    renderApp('/account')
    const invites = await screen.findByRole('list', { name: 'Invitations' })
    expect(within(invites).getByRole('button', { name: 'Join Trip' })).toHaveAttribute('data-variant', 'secondary')
    expect(screen.getByRole('list', { name: 'Your spaces' })).toContainElement(screen.getByTestId('shared-space'))
  })
})
