import {
  useMutation,
  useQuery,
  type QueryKey,
  type UseMutationOptions,
  type UseQueryOptions,
} from '@tanstack/react-query'
import { api, type ApiError, type RequestOptions } from './api'
import { useResolvedSpace } from './spaces'

type QueryOpts<T> = Omit<UseQueryOptions<T, ApiError>, 'queryKey' | 'queryFn'>

/**
 * GET helper. The key is the path, the query and the space (`[path, query ?? null, spaceId]`), so
 * `useApi('/api/x')` is cached per URL and per space: an answer never shows in another space.
 * A caller's own `key` is used as given. `space` works as in `api.request` (Home widgets pass
 * `useWidgetSpace()`). No polling: data refreshes on mount when stale and on `refetch()`.
 */
export function useApi<T>(
  path: string,
  options: { query?: RequestOptions['query']; key?: QueryKey; space?: RequestOptions['space'] } & QueryOpts<T> = {},
) {
  const { query, key, space, ...rest } = options
  const spaceId = useResolvedSpace(path, space)
  return useQuery<T, ApiError>({
    queryKey: key ?? [path, query ?? null, spaceId],
    // The resolved id, not `space`: the header always matches the key the answer is cached under.
    queryFn: ({ signal }) => api.get<T>(path, { query, signal, space: spaceId ?? 'private' }),
    ...rest,
  })
}

/** Mutation helper for POST/PUT/PATCH/DELETE. `space` works as in `api.request`. */
export function useApiMutation<TData = unknown, TBody = void>(
  method: 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  path: string | ((body: TBody) => string),
  options: Omit<UseMutationOptions<TData, ApiError, TBody>, 'mutationFn'> & { space?: RequestOptions['space'] } = {},
) {
  const { space, ...rest } = options
  return useMutation<TData, ApiError, TBody>({
    mutationFn: (body) =>
      api.request<TData>(typeof path === 'function' ? path(body) : path, {
        method,
        body: body === undefined ? undefined : body,
        space,
      }),
    ...rest,
  })
}
