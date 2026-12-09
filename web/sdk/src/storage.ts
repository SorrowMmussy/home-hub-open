// Browser storage that belongs to one person. Every key carries the signed-in person's id (and,
// with `perSpace`, the module's active space), so two people on one device never read each other's
// values, and nothing is readable without a session. This file is the one place (with the device
// settings: theme, Present mode) that may touch localStorage; `web/src/storage-scan.test.ts` checks.
import { getHubSession } from './session'
import { getActiveSpace } from './spaces'

export type UserStorage = {
  /** The stored value, or null (also without a session, or when storage is blocked). */
  get(name: string): string | null
  /** Saves the value. Does nothing without a session or when storage is blocked or full. */
  set(name: string, value: string): void
  remove(name: string): void
  /** The full localStorage key (to match `storage` events from other tabs); null without a session. */
  key(name: string): string | null
}

function local(): Storage | null {
  try {
    return window.localStorage
  } catch {
    return null
  }
}

/**
 * Storage for one module and the signed-in person. Keys are `hub:u<userId>:<moduleId>:<name>`;
 * with `perSpace` they are `hub:u<userId>:<moduleId>:s<spaceId or 'p'>:<name>`, using the
 * module's active space at the time of each call. Old keys without the prefix are not read.
 */
export function userStorage(moduleId: string, options: { perSpace?: boolean } = {}): UserStorage {
  const key = (name: string): string | null => {
    const session = getHubSession()
    if (!session) return null
    const base = `hub:u${session.userId}:${moduleId}:`
    if (!options.perSpace) return base + name
    return `${base}s${getActiveSpace(moduleId) ?? 'p'}:${name}`
  }
  return {
    key,
    get(name) {
      const k = key(name)
      if (k === null) return null
      try {
        return local()?.getItem(k) ?? null
      } catch {
        return null
      }
    },
    set(name, value) {
      const k = key(name)
      if (k === null) return
      try {
        local()?.setItem(k, value)
      } catch {
        // private mode or storage full: the value is simply not kept
      }
    },
    remove(name) {
      const k = key(name)
      if (k === null) return
      try {
        local()?.removeItem(k)
      } catch {
        // as above
      }
    },
  }
}
