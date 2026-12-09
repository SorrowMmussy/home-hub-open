// UI test: the page lists notes and adds one. The server is faked by spying on the SDK's `api`.
import { api } from '@homehub/sdk'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Suspense, type ComponentType } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import feature from './index'

function show(Component: ComponentType) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <Suspense fallback={null}>
          <Component />
        </Suspense>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => vi.restoreAllMocks())

describe('hello', () => {
  it('declares its id, menu item, page and Home widget', () => {
    expect(feature.id).toBe('hello')
    expect(feature.nav[0]).toMatchObject({ label: 'Hello', path: '/hello' })
    expect(feature.routes[0]!.path).toBe('/hello')
    expect(feature.panels![0]).toMatchObject({ id: 'notes', href: '/hello' })
  })

  it('lists the notes and adds one', async () => {
    const get = vi.spyOn(api, 'get').mockResolvedValue([{ id: 1, text: 'buy milk' }])
    const post = vi.spyOn(api, 'request').mockResolvedValue({ id: 2, text: 'call mum' })
    show(feature.routes[0]!.component)
    expect(await screen.findByText('buy milk')).toBeInTheDocument()

    await userEvent.type(screen.getByLabelText('New note'), 'call mum')
    await userEvent.click(screen.getByRole('button', { name: 'Add' }))

    expect(post).toHaveBeenCalledWith('/api/hello', expect.objectContaining({ method: 'POST', body: { text: 'call mum' } }))
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2)) // the list was loaded again
    expect(screen.getByLabelText('New note')).toHaveValue('')
  })

  it('shows the newest notes on Home', async () => {
    vi.spyOn(api, 'get').mockResolvedValue([{ id: 2, text: 'call mum' }])
    show(feature.panels![0]!.component)
    expect(await screen.findByText('call mum')).toBeInTheDocument()
  })
})
