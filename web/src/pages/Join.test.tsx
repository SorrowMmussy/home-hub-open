import { TooltipProvider, getHubSession } from '@homehub/sdk'
import { QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { RouterProvider, createMemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AppRoutes, makeQueryClient } from '../App'
import { meKey } from '../auth'
import { ThemeProvider } from '../theme'
import { cacheDump, fakeHub, json, makeMe, renderApp, resetHub } from '../test-utils'

const TOKEN = 'tok_SyntheticJoinToken123'
const INVITE = `/api/auth/invites/${TOKEN}`
const ACCEPT = `${INVITE}/accept`
const signedOut = { 'GET /api/auth/me': json(401, { detail: 'not_authenticated' }) }

afterEach(() => {
  resetHub()
  vi.restoreAllMocks()
  localStorage.clear()
})

async function fillJoin(username: string, password = 'a long enough pass', repeat = password) {
  const user = userEvent.setup()
  await user.type(await screen.findByLabelText('Username'), username)
  await user.type(screen.getByLabelText('Password'), password)
  await user.type(screen.getByLabelText('Repeat password'), repeat)
  await user.click(screen.getByRole('button', { name: 'Join' }))
  return user
}

describe('Join page', () => {
  it('a dead link says so and points to sign in', async () => {
    fakeHub({ ...signedOut, [`GET ${INVITE}`]: json(404, { detail: 'invite_not_found' }) })
    renderApp(`/join/${TOKEN}`)
    const alert = await screen.findByRole('alert')
    expect(screen.getByRole('heading', { level: 1, name: 'This link no longer works' })).toBeInTheDocument()
    expect(alert).toHaveTextContent('Ask the person who sent it for a new one.')
    expect(screen.getByRole('link', { name: 'Go to sign in' })).toHaveAttribute('href', '/login')
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
  })

  it('shows the shape of the form while the link is checked', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) => (url === INVITE ? new Promise<Response>(() => {}) : Promise.resolve(json(401, {})))),
    )
    renderApp(`/join/${TOKEN}`)
    expect(await screen.findByRole('status', { name: 'Loading' })).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    expect(screen.getAllByRole('main')).toHaveLength(1)
  })

  it('when the Hub cannot be reached, it says so, takes focus, and Try again checks the link again', async () => {
    let answer = json(503, { detail: 'down' })
    fakeHub({ ...signedOut, [`GET ${INVITE}`]: () => answer })
    renderApp(`/join/${TOKEN}`)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Cannot reach the Hub')
    expect(alert).toHaveFocus()
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)

    answer = json(200, { kind: 'join', username: null })
    await userEvent.setup().click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'Join Home Hub' })).toBeInTheDocument()
  })

  it('join: shows the rules up front, makes the account, logs in and leaves the link out of history', async () => {
    const me = makeMe({ id: 2, username: 'ana', display_name: 'Ana', role: 'adult' })
    const calls = fakeHub({
      ...signedOut,
      [`GET ${INVITE}`]: json(200, { kind: 'join', username: null }),
      [`POST ${ACCEPT}`]: json(201, me),
      'GET /api/home/layout': json(200, { widgets: [] }),
    })
    const { client } = renderApp(`/join/${TOKEN}`)
    expect(await screen.findByRole('heading', { name: 'Join Home Hub' })).toBeInTheDocument()
    expect(screen.getByText('Lowercase letters, digits, dots and dashes.')).toBeInTheDocument()
    expect(screen.getByText('12 characters or more.')).toBeInTheDocument()
    expect(screen.getByText('The person who runs this Hub can technically reach its data.')).toBeInTheDocument()

    expect(screen.getByLabelText('Name')).toHaveAccessibleDescription(/Optional/)
    expect(screen.getByLabelText('Password')).toHaveAttribute('autocomplete', 'new-password')
    expect(screen.getByLabelText('Repeat password')).toHaveAttribute('autocomplete', 'new-password')

    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Name'), 'Ana')
    await fillJoin('ana')

    expect(await screen.findByRole('heading', { name: /Ana/ })).toBeInTheDocument() // Home greeting
    const accept = calls.find((c) => c.method === 'POST')!
    expect(accept.body).toEqual({ username: 'ana', password: 'a long enough pass', display_name: 'Ana' })
    expect(client.getQueryData(meKey)).toEqual(me)
    expect(getHubSession()?.userId).toBe(2)
    expect(cacheDump(client)).not.toContain(TOKEN)
  })

  it('takes a username typed with spaces around it, as the sign-in page does', async () => {
    const me = makeMe({ id: 2, username: 'ana', display_name: 'ana', role: 'adult' })
    const calls = fakeHub({
      ...signedOut,
      [`GET ${INVITE}`]: json(200, { kind: 'join', username: null }),
      [`POST ${ACCEPT}`]: json(201, me),
      'GET /api/home/layout': json(200, { widgets: [] }),
    })
    renderApp(`/join/${TOKEN}`)
    await fillJoin(' ana ')
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    expect(screen.queryByText(/Use 2 to 32 lowercase letters/)).not.toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ username: 'ana', password: 'a long enough pass' })
  })

  it('does not put focus in a field on a phone, so the keyboard does not jump up by itself', async () => {
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: /pointer: coarse|width < 48rem/.test(query),
      media: query,
      addEventListener: () => {},
      removeEventListener: () => {},
    }))
    fakeHub({ ...signedOut, [`GET ${INVITE}`]: json(200, { kind: 'join', username: null }) })
    renderApp(`/join/${TOKEN}`)
    expect(await screen.findByLabelText('Username')).not.toHaveFocus()
  })

  it('replaces the history entry on success, so Back never returns to the link', async () => {
    fakeHub({
      ...signedOut,
      [`GET ${INVITE}`]: json(200, { kind: 'join', username: null }),
      [`POST ${ACCEPT}`]: json(201, makeMe()),
      'GET /api/home/layout': json(200, { widgets: [] }),
    })
    const router = createMemoryRouter([{ path: '*', element: <AppRoutes modules={[]} /> }], {
      initialEntries: ['/before', `/join/${TOKEN}`],
      initialIndex: 1,
    })
    render(
      <ThemeProvider>
        <QueryClientProvider client={makeQueryClient()}>
          <TooltipProvider>
            <RouterProvider router={router} />
          </TooltipProvider>
        </QueryClientProvider>
      </ThemeProvider>,
    )
    await fillJoin('alice')
    await waitFor(() => expect(router.state.location.pathname).toBe('/'))
    await act(() => router.navigate(-1))
    expect(router.state.location.pathname).toBe('/before')
  })

  it('checks the password rule and the repeat before sending', async () => {
    const calls = fakeHub({ ...signedOut, [`GET ${INVITE}`]: json(200, { kind: 'join', username: null }) })
    renderApp(`/join/${TOKEN}`)
    await fillJoin('ana', 'short', 'short')
    expect(await screen.findByText('Use 12 characters or more.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('a refused press takes focus to the first field with an error', async () => {
    fakeHub({ ...signedOut, [`GET ${INVITE}`]: json(200, { kind: 'join', username: null }) })
    renderApp(`/join/${TOKEN}`)
    const user = await fillJoin('a', 'short', 'other')
    expect(screen.getByLabelText('Username')).toHaveFocus()
    expect(screen.getByLabelText('Username')).toHaveAccessibleDescription(/Use 2 to 32 lowercase letters/)

    await user.type(screen.getByLabelText('Username'), 'na')
    await user.click(screen.getByRole('button', { name: 'Join' }))
    expect(screen.getByLabelText('Password')).toHaveFocus()

    await user.clear(screen.getByLabelText('Password'))
    await user.type(screen.getByLabelText('Password'), 'a long enough pass')
    await user.click(screen.getByRole('button', { name: 'Join' }))
    expect(screen.getByLabelText('Repeat password')).toHaveFocus()
    expect(screen.getByText('The two passwords are not the same.')).toBeInTheDocument()
  })

  it('a taken username shows at the field and the form stays', async () => {
    fakeHub({
      ...signedOut,
      [`GET ${INVITE}`]: json(200, { kind: 'join', username: null }),
      [`POST ${ACCEPT}`]: json(409, { detail: 'username_taken' }),
    })
    renderApp(`/join/${TOKEN}`)
    await fillJoin('alice')
    const field = screen.getByLabelText('Username')
    expect(await screen.findByText('That username is taken. Pick another one.')).toBeInTheDocument()
    expect(field).toHaveAttribute('aria-invalid', 'true')
    expect(field).toHaveValue('alice')
    expect(field).toHaveFocus()
    expect(screen.getByLabelText('Password')).toHaveValue('a long enough pass')
  })

  it('too many tries says how long to wait', async () => {
    fakeHub({
      ...signedOut,
      [`GET ${INVITE}`]: json(200, { kind: 'join', username: null }),
      [`POST ${ACCEPT}`]: json(429, { detail: 'too_many' }, { 'Retry-After': '42' }),
    })
    renderApp(`/join/${TOKEN}`)
    await fillJoin('ana')
    expect(await screen.findByText('Too many tries. Wait 42 seconds.')).toBeInTheDocument()
  })

  it('a link used up while the form was open shows the dead-link state', async () => {
    fakeHub({
      ...signedOut,
      [`GET ${INVITE}`]: json(200, { kind: 'join', username: null }),
      [`POST ${ACCEPT}`]: json(404, { detail: 'invite_not_found' }),
    })
    renderApp(`/join/${TOKEN}`)
    await fillJoin('ana')
    expect(await screen.findByRole('heading', { level: 1, name: 'This link no longer works' })).toBeInTheDocument()
    expect(screen.queryByRole('form')).not.toBeInTheDocument()
  })

  it('reset: names the account, asks only for the password, and logs in', async () => {
    const me = makeMe({ id: 2, username: 'ana', display_name: 'Ana', role: 'adult' })
    const calls = fakeHub({
      ...signedOut,
      [`GET ${INVITE}`]: json(200, { kind: 'reset', username: 'ana' }),
      [`POST ${ACCEPT}`]: json(200, me),
      'GET /api/home/layout': json(200, { widgets: [] }),
    })
    const { client } = renderApp(`/join/${TOKEN}`)
    expect(await screen.findByRole('heading', { name: 'New password for ana' })).toBeInTheDocument()
    expect(screen.queryByLabelText('Username')).not.toBeInTheDocument()
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Password'), 'another long pass')
    await user.type(screen.getByLabelText('Repeat password'), 'another long pass')
    await user.click(screen.getByRole('button', { name: 'Save password' }))
    await waitFor(() => expect(client.getQueryData(meKey)).toEqual(me))
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ password: 'another long pass' })
  })

  it('reset: a mismatch is caught, and 429 and 404 show their messages', async () => {
    let answer = json(429, { detail: 'too_many' }, { 'Retry-After': '9' })
    fakeHub({
      ...signedOut,
      [`GET ${INVITE}`]: json(200, { kind: 'reset', username: 'ana' }),
      [`POST ${ACCEPT}`]: () => answer,
    })
    renderApp(`/join/${TOKEN}`)
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Password'), 'another long pass')
    await user.type(screen.getByLabelText('Repeat password'), 'another long pasS')
    await user.click(screen.getByRole('button', { name: 'Save password' }))
    expect(await screen.findByText('The two passwords are not the same.')).toBeInTheDocument()
    await user.clear(screen.getByLabelText('Repeat password'))
    await user.type(screen.getByLabelText('Repeat password'), 'another long pass')
    await user.click(screen.getByRole('button', { name: 'Save password' }))
    expect(await screen.findByText('Too many tries. Wait 9 seconds.')).toBeInTheDocument()
    answer = json(404, { detail: 'invite_not_found' })
    await user.click(screen.getByRole('button', { name: 'Save password' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'This link no longer works' })).toBeInTheDocument()
  })
})
