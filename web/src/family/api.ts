// Calls of the family API. Query keys never hold a link token: tokens only live in
// the state of the component that made or received them (see `useAction`).
import { api, isApiError, useApi, type HubSpace } from '@homehub/sdk'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { Me } from '../auth'

export type Person = { id: number; username: string; display_name: string; role: 'owner' | 'adult'; is_active: boolean }
export type HouseholdModule = {
  name: string
  access: string
  spaces: 'none' | 'personal' | 'shared'
  grantable: boolean
  granted_to: number[]
}
export type InviteLink = {
  id: number
  kind: 'join' | 'reset'
  username: string | null
  created_at: string
  expires_at: string
  used_at: string | null
  revoked_at: string | null
}
/** The answer that carries a token. Shown once, kept in component state only. */
export type MadeLink = { id: number; token: string; path: string; expires_at: string }
export type SecurityLine = { at: string; action: string; actor: string; detail: string | null }
export type AuditLine = {
  id: number
  at: string
  action: string
  actor: string | null
  subject: string | null
  space: string | null
  detail: string | null
}

export const peopleKey = ['household', 'people'] as const
export const householdModulesKey = ['household', 'modules'] as const
export const invitesKey = ['household', 'invites'] as const
export const auditKey = ['household', 'audit'] as const
export const securityLogKey = ['auth', 'security-log'] as const

export const usePeople = (enabled = true) => useApi<Person[]>('/api/household/people', { key: peopleKey, enabled })
export const useHouseholdModules = () => useApi<HouseholdModule[]>('/api/household/modules', { key: householdModulesKey })
export const useInvites = () => useApi<InviteLink[]>('/api/household/invites', { key: invitesKey })
export const useSecurityLog = () => useApi<SecurityLine[]>('/api/auth/security-log', { key: securityLogKey })

/** The error code of a failed call (`{"detail": "<code>"}`), or null. */
export function codeOf(error: unknown): string | null {
  return isApiError(error) && typeof error.detail === 'string' ? error.detail : null
}

/** "Too many tries. Wait 30 seconds." */
export function waitMessage(error: unknown): string {
  const seconds = isApiError(error) ? (error.retryAfter ?? 60) : 60
  return `Too many tries. Wait ${seconds} seconds.`
}

export function isStatus(error: unknown, status: number): boolean {
  return isApiError(error) && error.status === status
}

export type Result<R> = { ok: true; data: R } | { ok: false; error: unknown }

/**
 * One user action that calls the server: its pending flag and its last error, in this component
 * only. Nothing goes into the query or mutation cache, so a token in an answer stays in the state
 * of the component that asked for it. `run` never throws; it resolves to the answer or the error.
 */
export function useAction<A extends unknown[], R>(fn: (...args: A) => Promise<R>) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])
  const latest = useRef(fn)
  useEffect(() => {
    latest.current = fn
  })
  const run = useCallback(async (...args: A): Promise<Result<R>> => {
    setPending(true)
    setError(null)
    try {
      const data = await latest.current(...args)
      return { ok: true, data }
    } catch (e) {
      if (alive.current) setError(e)
      return { ok: false, error: e }
    } finally {
      if (alive.current) setPending(false)
    }
  }, [])
  const reset = useCallback(() => setError(null), [])
  return { run, pending, error, reset }
}

/* ---- calls ---- */

export const calls = {
  rename: (display_name: string) => api.patch<Me>('/api/auth/profile', { display_name }),
  changePassword: (current_password: string, new_password: string) =>
    api.post<void>('/api/auth/password', { current_password, new_password }),
  inspectInvite: (token: string) =>
    api.get<{ kind: 'join' | 'reset'; username: string | null }>(`/api/auth/invites/${encodeURIComponent(token)}`, {
      handleUnauthorized: false,
    }),
  acceptInvite: (token: string, body: { username?: string; password: string; display_name?: string }) =>
    api.post<Me>(`/api/auth/invites/${encodeURIComponent(token)}/accept`, body, { handleUnauthorized: false }),

  updatePerson: (id: number, body: { display_name?: string; is_active?: boolean }) =>
    api.patch<Person>(`/api/household/people/${id}`, body),
  resetLink: (id: number) => api.post<MadeLink>(`/api/household/people/${id}/reset-link`),
  setModules: (id: number, modules: string[]) => api.put<void>(`/api/household/people/${id}/modules`, { modules }),
  makeInvite: () => api.post<MadeLink>('/api/household/invites'),
  revokeInvite: (id: number) => api.delete<void>(`/api/household/invites/${id}`),
  audit: (limit: number, beforeId?: number) =>
    api.get<AuditLine[]>('/api/household/audit', { query: { limit, before_id: beforeId } }),

  createSpace: (name: string, member_ids: number[]) => api.post<HubSpace>('/api/spaces', { name, member_ids }),
  renameSpace: (id: number, name: string) => api.patch<HubSpace>(`/api/spaces/${id}`, { name }),
  deleteSpace: (id: number) => api.delete<void>(`/api/spaces/${id}`),
  addMember: (id: number, user_id: number, role: string) => api.post<void>(`/api/spaces/${id}/members`, { user_id, role }),
  setMemberRole: (id: number, user_id: number, role: string) =>
    api.patch<void>(`/api/spaces/${id}/members/${user_id}`, { role }),
  removeMember: (id: number, user_id: number) => api.delete<void>(`/api/spaces/${id}/members/${user_id}`),
  acceptSpace: (id: number) => api.post<HubSpace>(`/api/spaces/${id}/accept`),
  declineSpace: (id: number) => api.post<void>(`/api/spaces/${id}/decline`),
}

/** "for 7 days" / "for 24 hours", from an expiry time. */
export function lifetime(expiresAt: string, now = Date.now()): string {
  const hours = Math.max(1, Math.round((Date.parse(expiresAt) - now) / 3_600_000))
  if (hours >= 48 && hours % 24 === 0) return `for ${hours / 24} days`
  return hours === 1 ? 'for 1 hour' : `for ${hours} hours`
}
