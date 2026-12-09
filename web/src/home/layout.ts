import { api, useApi, type ApiError } from '@homehub/sdk'
import { useMutation, useQueryClient } from '@tanstack/react-query'

/**
 * One widget on Home. `space_id` pins a widget of a shared module to one shared space; without it
 * the widget shows the private space. The same widget may be on Home once per space.
 */
export type WidgetRef = { id: string; space_id?: number }

/** What makes an entry unique on Home: the widget and its space. The private entry's key is the id. */
export function refKey(ref: WidgetRef): string {
  return ref.space_id == null ? ref.id : `${ref.id}@s${ref.space_id}`
}

/** What `GET/PUT /api/home/layout` carries: the user's widgets, in order. */
export type Layout = { widgets: WidgetRef[] }

export const layoutKey = ['home', 'layout'] as const
const saveKey = ['home', 'layout', 'save'] as const

/** The signed-in user's Home layout. Cached like any other query; dropped on login and logout. */
export function useHomeLayout() {
  return useApi<Layout>('/api/home/layout', { key: layoutKey })
}

/**
 * Saves the whole layout. Home updates at once and the request follows; if it fails the change is
 * undone. Saves run one after another, so a slow earlier save can never overwrite a later one.
 */
export function useSaveHomeLayout() {
  const qc = useQueryClient()
  return useMutation<Layout, ApiError, Layout, { previous: Layout | undefined }>({
    mutationKey: saveKey,
    scope: { id: 'home-layout' },
    mutationFn: (layout) => api.request<Layout>('/api/home/layout', { method: 'PUT', body: layout }),
    onMutate: async (layout) => {
      await qc.cancelQueries({ queryKey: layoutKey })
      const previous = qc.getQueryData<Layout>(layoutKey)
      qc.setQueryData<Layout>(layoutKey, layout)
      return { previous }
    },
    onError: (_error, _layout, context) => {
      if (context?.previous) qc.setQueryData<Layout>(layoutKey, context.previous)
    },
    onSuccess: (saved) => {
      // The last save in a row wins: after it, show exactly what the server stored.
      if (qc.isMutating({ mutationKey: saveKey }) <= 1) qc.setQueryData<Layout>(layoutKey, saved)
    },
  })
}

/** `list` with the item at `from` moved to `to`. */
export function moveItem<T>(list: readonly T[], from: number, to: number): T[] {
  const next = [...list]
  next.splice(to, 0, ...next.splice(from, 1))
  return next
}

/**
 * Applies a new order of the widgets Home shows to the full saved list. Ids this build does not
 * know (their feature is not installed) keep their slots, so they are back in place when it returns.
 */
export function applyShownOrder(all: readonly string[], shown: readonly string[]): string[] {
  const moving = new Set(shown)
  let next = 0
  return all.map((id) => (moving.has(id) ? (shown[next++] ?? id) : id))
}
