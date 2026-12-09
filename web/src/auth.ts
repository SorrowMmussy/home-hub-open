import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import {
  api,
  isApiError,
  setHubSession,
  useApiMutation,
  type HubModule,
  type HubSession,
  type HubSpace,
} from '@homehub/sdk'

export type SpaceInvite = { space_id: number; name: string; invited_by: string }

/** `GET /api/auth/me`, and the answer of login and of both invite accepts. */
export type Me = {
  id: number
  username: string
  display_name: string
  role: 'owner' | 'adult'
  modules: HubModule[]
  /** The private one first. */
  spaces: HubSpace[]
  space_invites: SpaceInvite[]
}

export const meKey = ['auth', 'me'] as const

/** The name to show: the display name, else the username. */
export function nameOf(me: Pick<Me, 'username' | 'display_name'>): string {
  return me.display_name?.trim() || me.username
}

let recorded: Me | null | undefined
/** Keeps the SDK's session store (read by requests and storage) in step with `me`. */
function record(me: Me | null | undefined) {
  if (me === undefined || me === recorded) return
  recorded = me
  const session: HubSession = me && {
    userId: me.id,
    role: me.role,
    displayName: nameOf(me),
    spaces: me.spaces ?? [],
    modules: me.modules ?? [],
  }
  setHubSession(session)
}

/** Current person, or null when signed out. A 401 here is an answer, not an error. */
export function useMe() {
  const query = useQuery<Me | null>({
    queryKey: meKey,
    queryFn: async () => {
      try {
        const me = await api.get<Me>('/api/auth/me', { handleUnauthorized: false })
        // Before any component sees it, so the first module request already has the session.
        record(me)
        return me
      } catch (error) {
        if (isApiError(error) && error.status === 401) {
          record(null)
          return null
        }
        throw error
      }
    },
    retry: false,
    staleTime: Infinity,
  })
  // Also when `me` was put in the cache some other way.
  useEffect(() => record(query.data), [query.data])
  return query
}

/** Records a fresh `Me` (from a rename or a space change) without dropping anything cached. */
export function setMe(qc: QueryClient, me: Me) {
  record(me)
  qc.setQueryData(meKey, me)
}

/** Refetches `me` after a change that alters it (grants, joining or leaving a space). */
export function refreshMe(qc: QueryClient) {
  return qc.invalidateQueries({ queryKey: meKey })
}

/** Forget everything cached for the previous session, then record who is signed in. */
export function resetSession(qc: QueryClient, me: Me | null) {
  record(me)
  qc.removeQueries({ predicate: (q) => q.queryKey[0] !== meKey[0] })
  qc.setQueryData(meKey, me)
}

export function useLogin() {
  const qc = useQueryClient()
  return useApiMutation<Me, { username: string; password: string }>('POST', '/api/auth/login', {
    onSuccess: (me) => resetSession(qc, me),
  })
}

export function useLogout() {
  const qc = useQueryClient()
  return useApiMutation<void, void>('POST', '/api/auth/logout', {
    // Even if the call fails (already expired), the user wants to be out: drop local state.
    onSettled: () => resetSession(qc, null),
  })
}
