import { describe, expect, it, vi } from 'vitest'
import { ApiError, createApiClient } from './api'

function json(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })
}

describe('api client', () => {
  it('sends credentials and JSON, and parses the response', async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(200, { id: 1 }))
    const client = createApiClient({ fetch: fetchMock })
    await expect(client.post('/api/x', { a: 1 }, { query: { q: 'b c', skip: undefined } })).resolves.toEqual({
      id: 1,
    })
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/x?q=b+c')
    expect(init.credentials).toBe('include')
    expect(init.method).toBe('POST')
    expect(init.body).toBe('{"a":1}')
    expect((init.headers as Record<string, string>)['Content-Type']).toBe('application/json')
  })

  it('returns undefined for 204', async () => {
    const client = createApiClient({ fetch: vi.fn().mockResolvedValue(new Response(null, { status: 204 })) })
    await expect(client.post('/api/auth/logout')).resolves.toBeUndefined()
  })

  it('calls the unauthorized callback once on 401 and still throws a typed error', async () => {
    const onUnauthorized = vi.fn()
    const client = createApiClient({
      onUnauthorized,
      fetch: vi.fn().mockResolvedValue(json(401, { detail: 'Not authenticated' })),
    })
    const error = await client.get('/api/auth/me').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 401, message: 'Not authenticated' })
    expect(onUnauthorized).toHaveBeenCalledTimes(1)
  })

  it('does not call the callback when handleUnauthorized is false (login)', async () => {
    const onUnauthorized = vi.fn()
    const client = createApiClient({
      onUnauthorized,
      fetch: vi.fn().mockResolvedValue(json(401, { detail: 'Invalid credentials' })),
    })
    await expect(client.post('/api/auth/login', {}, { handleUnauthorized: false })).rejects.toMatchObject({
      status: 401,
    })
    expect(onUnauthorized).not.toHaveBeenCalled()
  })

  it('uses a replaced handler', async () => {
    const first = vi.fn()
    const second = vi.fn()
    const client = createApiClient({ onUnauthorized: first, fetch: vi.fn().mockResolvedValue(json(401, {})) })
    client.setUnauthorizedHandler(second)
    await client.get('/api/x').catch(() => undefined)
    expect(first).not.toHaveBeenCalled()
    expect(second).toHaveBeenCalledTimes(1)
  })

  it('does not call the callback for other errors and reads Retry-After', async () => {
    const onUnauthorized = vi.fn()
    const client = createApiClient({
      onUnauthorized,
      fetch: vi.fn().mockResolvedValue(json(429, { detail: 'Too many login attempts' }, { 'Retry-After': '42' })),
    })
    await expect(client.get('/api/x')).rejects.toMatchObject({ status: 429, retryAfter: 42 })
    expect(onUnauthorized).not.toHaveBeenCalled()
  })

  it('joins FastAPI validation messages', async () => {
    const client = createApiClient({
      fetch: vi.fn().mockResolvedValue(json(422, { detail: [{ msg: 'too short' }, { msg: 'required' }] })),
    })
    await expect(client.get('/api/x')).rejects.toMatchObject({ status: 422, message: 'too short; required' })
  })

  it('maps network failures to status 0', async () => {
    const client = createApiClient({ fetch: vi.fn().mockRejectedValue(new TypeError('failed')) })
    await expect(client.get('/api/x')).rejects.toMatchObject({ name: 'ApiError', status: 0 })
  })
})
