// Which space a module shows: the person's private space (null) or one of their shared spaces.
// The choice is remembered per person and module. Requests read it (`resolveSpace`) to send
// `X-Hub-Space`; the shell clears cached answers when it changes, so data never crosses spaces.
import { createContext, useCallback, useContext, useSyncExternalStore } from 'react'
import { getHubSession, subscribeHubSession, useHubSession, type HubSpace } from './session'
import { userStorage } from './storage'

const listeners = new Set<() => void>()
let changeHandler: (() => void) | undefined

const storageName = (moduleId: string) => `space:${moduleId}`

/** The shared spaces of the current session (the private one is never "active": it is the default). */
function sharedSpaces(): HubSpace[] {
  return getHubSession()?.spaces.filter((s) => s.kind === 'shared') ?? []
}

/**
 * The module's active space id, or null for the private space. A stored id that is not one of the
 * session's shared spaces (left, deleted, another person's) counts as null.
 */
export function getActiveSpace(moduleId: string): number | null {
  const stored = userStorage('hub').get(storageName(moduleId))
  if (stored === null) return null
  const id = Number(stored)
  return sharedSpaces().some((s) => s.id === id) ? id : null
}

/** Switches the module to a shared space (or back to private with null), for this person. */
export function setActiveSpace(moduleId: string, spaceId: number | null): void {
  if (getActiveSpace(moduleId) === spaceId) return
  const store = userStorage('hub')
  if (spaceId === null) store.remove(storageName(moduleId))
  else store.set(storageName(moduleId), String(spaceId))
  for (const listener of [...listeners]) listener()
  changeHandler?.()
}

/** The shell registers one handler (it drops cached module answers). Pass undefined to clear it. */
export function onActiveSpaceChange(handler: (() => void) | undefined): void {
  changeHandler = handler
}

/** Notified after an active space or the session changes. */
function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  const unsubscribeSession = subscribeHubSession(listener)
  return () => {
    listeners.delete(listener)
    unsubscribeSession()
  }
}

/** Same as `getActiveSpace`, as a hook that re-renders when the space or the session changes. */
export function useActiveSpaceId(moduleId: string): number | null {
  const get = useCallback(() => getActiveSpace(moduleId), [moduleId])
  return useSyncExternalStore(subscribe, get, get)
}

/** The module segment of an API path: `/api/budget/x?y` -> `budget`. */
function moduleOf(path: string): string | null {
  const match = /^\/api\/([^/?#]+)/.exec(path)
  return match ? match[1]! : null
}

/**
 * The space a request to `path` goes to: an explicit number is used as given, `'private'` means
 * the private space (null). Otherwise, when the session says the module (the segment after
 * `/api/`) has shared spaces, its active space; else null. Null sends no `X-Hub-Space` header.
 */
export function resolveSpace(path: string, explicit?: number | 'private'): number | null {
  if (typeof explicit === 'number') return explicit
  if (explicit === 'private') return null
  const name = moduleOf(path)
  if (!name) return null
  const mod = getHubSession()?.modules.find((m) => m.name === name)
  return mod?.spaces === 'shared' ? getActiveSpace(name) : null
}

/** `resolveSpace` as a hook: re-renders (and so re-keys a query) when the answer changes. */
export function useResolvedSpace(path: string, explicit?: number | 'private'): number | null {
  const get = useCallback(() => resolveSpace(path, explicit), [path, explicit])
  return useSyncExternalStore(subscribe, get, get)
}

export type ModuleSpace = {
  /** The active shared space, or null in the private space. */
  active: HubSpace | null
  /** Every shared space the person has joined. */
  shared: HubSpace[]
  /** False only for a viewer of the active shared space. */
  canWrite: boolean
  setActive(spaceId: number | null): void
}

/** The module's active space and the choices, for a page header or a switcher. */
export function useModuleSpace(moduleId: string): ModuleSpace {
  const session = useHubSession()
  const activeId = useActiveSpaceId(moduleId)
  const shared = session?.spaces.filter((s) => s.kind === 'shared') ?? []
  const active = shared.find((s) => s.id === activeId) ?? null
  const setActive = useCallback((spaceId: number | null) => setActiveSpace(moduleId, spaceId), [moduleId])
  return { active, shared, canWrite: active ? active.can_write : true, setActive }
}

/**
 * The space of the Home card a widget is in: a space id, or `'private'`. Home sets it per card;
 * a widget passes it on as `space` to its requests, so a card pinned to "Home" shows Home's data.
 */
export const WidgetSpaceContext = createContext<number | 'private'>('private')

export function useWidgetSpace(): number | 'private' {
  return useContext(WidgetSpaceContext)
}
