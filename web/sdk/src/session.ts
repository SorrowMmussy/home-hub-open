// What the shell knows about the signed-in person, readable outside React (request helpers,
// storage keys). The shell calls `setHubSession` whenever `/api/auth/me` changes, and with `null`
// on logout and when the session ends. Modules only read it.
import { useSyncExternalStore } from 'react'

export type HubSpaceMember = {
  user_id: number
  display_name: string
  role: string
  status: 'invited' | 'active'
}

/** A space as `/api/auth/me` and `/api/spaces` describe it. */
export type HubSpace = {
  id: number
  kind: 'personal' | 'shared'
  name: string
  role: 'manager' | 'editor' | 'viewer'
  can_write: boolean
  members: HubSpaceMember[]
}

/** How a module stores data: not per person (`none`), per person, or also in shared spaces. */
export type HubModuleSpaces = 'none' | 'personal' | 'shared'

/** A module this person may open. */
export type HubModule = { name: string; spaces: HubModuleSpaces }

export type HubSession = {
  userId: number
  role: 'owner' | 'adult'
  displayName: string
  /** The private space first, then the shared ones the person has joined. */
  spaces: HubSpace[]
  modules: HubModule[]
} | null

let current: HubSession = null
const listeners = new Set<() => void>()

/** The shell calls this whenever `me` changes (and with `null` when the session ends). */
export function setHubSession(session: HubSession): void {
  if (session === current) return
  current = session
  for (const listener of [...listeners]) listener()
}

export function getHubSession(): HubSession {
  return current
}

/** Called after every change of the session. Returns the unsubscribe function. */
export function subscribeHubSession(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

/** The signed-in person, or null. Re-renders when the shell records a change. */
export function useHubSession(): HubSession {
  return useSyncExternalStore(subscribeHubSession, getHubSession, getHubSession)
}
