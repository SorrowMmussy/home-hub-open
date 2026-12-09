import { resolveSpace } from './spaces'

/** Typed error for every failed request. `status` is 0 when the server could not be reached. */
export class ApiError extends Error {
  readonly status: number
  readonly detail: unknown
  /** Seconds from a Retry-After header, when present. */
  readonly retryAfter?: number

  constructor(status: number, message: string, detail?: unknown, retryAfter?: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
    this.retryAfter = retryAfter
  }
}

export function isApiError(value: unknown): value is ApiError {
  return value instanceof ApiError
}

export type RequestOptions = {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  query?: Record<string, string | number | boolean | undefined | null>
  signal?: AbortSignal
  /** Set false for calls where a 401 is an expected answer (login). Default true. */
  handleUnauthorized?: boolean
  /**
   * Which space the call is for: a space id, or `'private'`. Left out, a module with shared spaces
   * uses its active space (see `resolveSpace`). A number is sent as the `X-Hub-Space` header.
   */
  space?: number | 'private'
}

export type ApiClientConfig = {
  /** Called once per 401 response, for example to send the user to the login page. */
  onUnauthorized?: () => void
  fetch?: typeof fetch
}

function messageFromDetail(detail: unknown, fallback: string): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    const msgs = detail
      .map((d) => (typeof d === 'object' && d !== null && 'msg' in d ? String(d.msg) : ''))
      .filter(Boolean)
    if (msgs.length > 0) return msgs.join('; ')
  }
  return fallback
}

export function createApiClient(config: ApiClientConfig = {}) {
  let onUnauthorized = config.onUnauthorized

  async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
    const { method = 'GET', body, query, signal, handleUnauthorized = true, space } = options
    let url = path
    if (query) {
      const params = new URLSearchParams()
      for (const [key, value] of Object.entries(query)) {
        if (value !== undefined && value !== null) params.set(key, String(value))
      }
      const qs = params.toString()
      if (qs) url += (url.includes('?') ? '&' : '?') + qs
    }

    const headers: Record<string, string> = { Accept: 'application/json' }
    if (body !== undefined) headers['Content-Type'] = 'application/json'
    const spaceId = resolveSpace(path, space)
    if (spaceId !== null) headers['X-Hub-Space'] = String(spaceId)

    let response: Response
    try {
      response = await (config.fetch ?? fetch)(url, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        credentials: 'include',
        signal,
      })
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') throw error
      throw new ApiError(0, 'Could not reach the server.')
    }

    if (response.ok) {
      if (response.status === 204) return undefined as T
      const text = await response.text()
      return (text ? JSON.parse(text) : undefined) as T
    }

    let detail: unknown
    try {
      const data: unknown = await response.json()
      detail = typeof data === 'object' && data !== null && 'detail' in data ? data.detail : data
    } catch {
      detail = undefined
    }
    const retry = Number(response.headers.get('Retry-After'))
    const error = new ApiError(
      response.status,
      messageFromDetail(detail, response.statusText || `Request failed (${response.status})`),
      detail,
      Number.isFinite(retry) && retry > 0 ? retry : undefined,
    )
    if (response.status === 401 && handleUnauthorized) onUnauthorized?.()
    throw error
  }

  return {
    request,
    get: <T>(path: string, options?: Omit<RequestOptions, 'method' | 'body'>) =>
      request<T>(path, { ...options, method: 'GET' }),
    post: <T>(path: string, body?: unknown, options?: Omit<RequestOptions, 'method' | 'body'>) =>
      request<T>(path, { ...options, method: 'POST', body }),
    put: <T>(path: string, body?: unknown, options?: Omit<RequestOptions, 'method' | 'body'>) =>
      request<T>(path, { ...options, method: 'PUT', body }),
    patch: <T>(path: string, body?: unknown, options?: Omit<RequestOptions, 'method' | 'body'>) =>
      request<T>(path, { ...options, method: 'PATCH', body }),
    delete: <T>(path: string, options?: Omit<RequestOptions, 'method' | 'body'>) =>
      request<T>(path, { ...options, method: 'DELETE' }),
    /** Replace the 401 callback (the app shell sets this once). */
    setUnauthorizedHandler(handler: (() => void) | undefined) {
      onUnauthorized = handler
    },
  }
}

export type ApiClient = ReturnType<typeof createApiClient>

/** The shared client used by features. The shell wires its 401 callback at startup. */
export const api: ApiClient = createApiClient()
