import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { meKey } from '../auth'
import { ThemeProvider } from '../theme'
import LoginPage from './Login'

function Where() {
  return <p data-testid="where">{useLocation().pathname}</p>
}

function renderLogin(from?: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(meKey, null)
  render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[{ pathname: '/login', state: from ? { from } : null }]}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="*" element={<Where />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </ThemeProvider>,
  )
  return client
}

function reply(status: number, body: unknown) {
  return vi.fn().mockResolvedValue(
    new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }),
  )
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('login form', () => {
  it('has labelled fields and submits with the keyboard (Enter)', async () => {
    const fetchMock = reply(200, { id: 1, username: 'alice' })
    vi.stubGlobal('fetch', fetchMock)
    const client = renderLogin()
    const user = userEvent.setup()

    expect(screen.getByLabelText('Username')).toHaveFocus()
    await user.type(screen.getByLabelText('Username'), 'alice')
    await user.type(screen.getByLabelText('Password'), 'correct horse battery{Enter}')

    await waitFor(() => expect(client.getQueryData(meKey)).toEqual({ id: 1, username: 'alice' }))
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/auth/login')
    expect(JSON.parse(init.body as string)).toEqual({ username: 'alice', password: 'correct horse battery' })
  })

  it('shows an accessible error on wrong credentials and keeps the fields', async () => {
    vi.stubGlobal('fetch', reply(401, { detail: 'Invalid credentials' }))
    renderLogin()
    const user = userEvent.setup()

    await user.type(screen.getByLabelText('Username'), 'alice')
    await user.type(screen.getByLabelText('Password'), 'nope')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Wrong username or password.')
    expect(screen.getByLabelText('Username')).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByLabelText('Password')).toHaveAccessibleDescription('Wrong username or password.')
    expect(screen.getByLabelText('Username')).toHaveValue('alice')
  })

  it('explains rate limiting in the words the other forms use', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: 'Too many login attempts' }), {
          status: 429,
          headers: { 'Content-Type': 'application/json', 'Retry-After': '30' },
        }),
      ),
    )
    renderLogin()
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Username'), 'a')
    await user.type(screen.getByLabelText('Password'), 'b{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent('Too many tries. Wait 30 seconds.')
  })

  it('says "Hub" with a capital when the Hub cannot be reached', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    renderLogin()
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Username'), 'a')
    await user.type(screen.getByLabelText('Password'), 'b{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent('Cannot reach the Hub. Check your connection and try again.')
  })

  it('does not put focus in a field on a phone, so the keyboard does not jump up by itself', () => {
    vi.stubGlobal('matchMedia', (query: string) => ({
      matches: /pointer: coarse|width < 48rem/.test(query),
      media: query,
      addEventListener: () => {},
      removeEventListener: () => {},
    }))
    renderLogin()
    expect(screen.getByLabelText('Username')).not.toHaveFocus()
    expect(document.body).toHaveFocus()
  })

  it('after a wrong password, focus goes to the password with its text selected, so typing replaces it', async () => {
    vi.stubGlobal('fetch', reply(401, { detail: 'Invalid credentials' }))
    renderLogin()
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Username'), 'alice')
    await user.type(screen.getByLabelText('Password'), 'nope')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    await screen.findByRole('alert')
    const password = screen.getByLabelText<HTMLInputElement>('Password')
    expect(password).toHaveFocus()
    expect([password.selectionStart, password.selectionEnd]).toEqual([0, 4])
  })

  it('the error sits above the button, and the button keeps its name while it waits', async () => {
    let answer: (value: Response) => void = () => {}
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>((resolve) => (answer = resolve))))
    renderLogin()
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Username'), 'alice')
    await user.type(screen.getByLabelText('Password'), 'nope{Enter}')

    const button = screen.getByRole('button', { name: 'Sign in' })
    await waitFor(() => expect(button).toHaveAttribute('aria-busy', 'true'))
    answer(new Response(JSON.stringify({ detail: 'x' }), { status: 401, headers: { 'Content-Type': 'application/json' } }))
    const alert = await screen.findByRole('alert')
    expect(button).not.toHaveAttribute('aria-busy')
    expect(alert.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('sends the person back to the page they came from', async () => {
    vi.stubGlobal('fetch', reply(200, { id: 1, username: 'alice' }))
    renderLogin('/budget/payments')
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Username'), 'alice')
    await user.type(screen.getByLabelText('Password'), 'correct horse battery{Enter}')
    expect(await screen.findByTestId('where')).toHaveTextContent('/budget/payments')
  })
})

describe('login page', () => {
  it('is titled "Sign in" without a second line, has a Show button, and tells an invited person what to do', () => {
    renderLogin()
    expect(screen.getByRole('heading', { level: 1, name: 'Sign in' })).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    expect(screen.queryByText('Sign in to continue.')).not.toBeInTheDocument()
    expect(screen.getAllByRole('main')).toHaveLength(1)
    // "Password" finds the box alone; the button beside it has a name of its own.
    expect(screen.getByLabelText('Password')).toHaveAttribute('autocomplete', 'current-password')
    expect(screen.getByLabelText('Username')).toHaveAttribute('autocomplete', 'username')
    expect(screen.getByRole('button', { name: 'Show password' })).toBeInTheDocument()
    expect(
      screen.getByText('Invited by someone in your family? Open the link in the invitation to make your account.'),
    ).toBeInTheDocument()
    expect(document.title).toBe('Sign in · Home Hub')
  })

  it('Show reveals the password until the form is sent', async () => {
    vi.stubGlobal('fetch', reply(401, { detail: 'Invalid credentials' }))
    renderLogin()
    const user = userEvent.setup()
    await user.type(screen.getByLabelText('Password'), 'secret')
    await user.click(screen.getByRole('button', { name: 'Show password' }))
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'text')
    await user.type(screen.getByLabelText('Username'), 'alice{Enter}')
    await screen.findByRole('alert')
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'password')
  })
})
