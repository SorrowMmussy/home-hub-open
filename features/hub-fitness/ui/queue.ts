// The offline queue: shopping ticks and logged sets are written to the browser's
// storage first, then sent with idempotent PUTs keyed by the item (ingredient, or the set's client
// id). Failures retry with backoff (2, 5, 15, 30, 60 s, then every 60 s) and when the browser comes
// back online; they never roll back. On reload the pending items are merged over the server's
// data (newer client_ts wins per item), and sending resumes.
//
// The items belong to the signed-in person (`userStorage`: the key carries their id). When the
// person changes on this page (log out, someone else logs in), the queue forgets the previous
// person's items in memory without sending them; they wait in that person's own key and go out
// when they are back. A queue from before people had their own keys (one key per
// browser) is taken over once by the Hub owner (`legacyKey`).
import { api, getHubSession, isApiError, subscribeHubSession, userStorage } from '@homehub/sdk'
import { useSyncExternalStore } from 'react'

export type QueueKind = 'shopping' | 'set'

export type QueueItem = {
  /** One pending write per key: a newer write for the same key replaces the older one. */
  key: string
  kind: QueueKind
  path: string
  body: Record<string, unknown> & { client_ts: number }
  /** What the item belongs to, for overlaying it on cached data (the week, or the workout id). */
  scope: string
}

export type QueueState = {
  items: QueueItem[]
  /** When sending started to fail (ms), or null while it works. */
  failingSince: number | null
}

export const BACKOFF_S = [2, 5, 15, 30, 60] as const

type Timers = {
  setTimeout: (fn: () => void, ms: number) => unknown
  clearTimeout: (id: unknown) => void
}

export type QueueOptions = {
  /** The list's name in the person's storage (`userStorage('fitness')`). */
  storageKey: string
  /** An old key without a person in it, moved into the Hub owner's list once (see `handOver`). */
  legacyKey?: string
  send: (item: QueueItem) => Promise<unknown>
  now?: () => number
  timers?: Timers
  /** Called after an item reached the server (with its answer). */
  onSent?: (item: QueueItem, response: unknown) => void
}

/** A permanent refusal (4xx other than 408/429): the item can never succeed, so it is dropped. */
function permanent(error: unknown): boolean {
  return isApiError(error) && error.status >= 400 && error.status < 500 && error.status !== 408 && error.status !== 429
}

/** An item as the queue writes it (anything else found in storage is left out). */
function isItem(value: unknown): value is QueueItem {
  if (typeof value !== 'object' || value === null) return false
  const v = value as Record<string, unknown>
  const body = v.body as Record<string, unknown> | null | undefined
  return (
    typeof v.key === 'string' &&
    (v.kind === 'shopping' || v.kind === 'set') &&
    typeof v.path === 'string' &&
    v.path.startsWith('/api/fitness/') &&
    typeof v.scope === 'string' &&
    typeof body === 'object' &&
    body !== null &&
    typeof body.client_ts === 'number'
  )
}

function parse(raw: string | null): QueueItem[] {
  try {
    const parsed: unknown = raw ? JSON.parse(raw) : []
    return Array.isArray(parsed) ? parsed.filter(isItem) : []
  } catch {
    return []
  }
}

/** One write per key, the newest; a replaced write keeps its place in line. */
function merge(items: QueueItem[], item: QueueItem): QueueItem[] {
  const old = items.find((i) => i.key === item.key)
  if (old && old.body.client_ts > item.body.client_ts) return items
  return old ? items.map((i) => (i === old ? item : i)) : [...items, item]
}

const store = userStorage('fitness')

export function createQueue(options: QueueOptions) {
  const now = options.now ?? (() => Date.now())
  const timers: Timers = options.timers ?? {
    setTimeout: (fn, ms) => window.setTimeout(fn, ms),
    clearTimeout: (id) => window.clearTimeout(id as number),
  }
  const listeners = new Set<() => void>()
  /** Whose items are in memory (the signed-in person's user id; null: nobody's). */
  let owner = getHubSession()?.userId ?? null
  let state: QueueState = { items: read(), failingSince: null }
  let attempt = 0
  let timer: unknown = null
  let sending = false

  function read(): QueueItem[] {
    return parse(store.get(options.storageKey))
  }

  function write(items: QueueItem[]) {
    // Without a session nothing is written (the items live in memory for this page only).
    if (items.length) store.set(options.storageKey, JSON.stringify(items))
    else store.remove(options.storageKey)
  }

  function set(next: Partial<QueueState>) {
    state = { ...state, ...next }
    if ('items' in next) write(state.items)
    for (const l of listeners) l()
  }

  function schedule() {
    if (timer !== null) return
    const delay = (BACKOFF_S[Math.min(attempt, BACKOFF_S.length - 1)] ?? 60) * 1000
    timer = timers.setTimeout(() => {
      timer = null
      void flush()
    }, delay)
  }

  async function flush(): Promise<void> {
    if (sending || owner === null) return
    if (timer !== null) {
      timers.clearTimeout(timer)
      timer = null
    }
    sending = true
    const who = owner
    try {
      while (state.items.length) {
        const item = state.items[0] as QueueItem
        try {
          const response = await options.send(item)
          // The person changed while it was on the way: it stays in their own list (a PUT is
          // idempotent, so it may go again when they are back); the new person's line starts.
          if (owner !== who) return
          // A newer write for the same key may have arrived while this one was on the way.
          const current = state.items.find((i) => i.key === item.key)
          const items = current && current.body.client_ts === item.body.client_ts ? state.items.filter((i) => i !== current) : state.items
          attempt = 0
          set({ items, failingSince: null })
          options.onSent?.(item, response)
        } catch (error) {
          if (owner !== who) return
          if (permanent(error)) {
            set({ items: state.items.filter((i) => i.key !== item.key || i.body.client_ts !== item.body.client_ts) })
            continue
          }
          if (state.failingSince === null) set({ failingSince: now() })
          schedule()
          attempt += 1
          return
        }
      }
    } finally {
      sending = false
      if (owner !== who) void flush()
    }
  }

  function enqueue(item: QueueItem) {
    const items = merge(state.items, item)
    if (items === state.items) return
    // The replaced write keeps its place in line, so writes go out in the order they were made.
    set({ items })
    void flush()
  }

  /** Reload items another tab (or a previous page) left in storage. */
  function reload() {
    set({ items: read() })
  }

  /**
   * The one-time hand-over of the list kept before people had their own keys. Only the Hub owner
   * takes it: their list gets the old items (the newer write per item wins), then the old key is
   * deleted. For anyone else the old key is not read, not sent and not deleted.
   */
  function handOver() {
    const legacy = options.legacyKey
    if (!legacy || getHubSession()?.role !== 'owner') return
    let raw: string | null
    try {
      raw = localStorage.getItem(legacy)
    } catch {
      return
    }
    if (raw === null) return
    const items = parse(raw).reduce(merge, state.items)
    if (items !== state.items) set({ items })
    if (items.length && store.get(options.storageKey) === null) return // not saved: keep the old key
    try {
      localStorage.removeItem(legacy)
    } catch {
      // blocked: taken over again next time, which changes nothing
    }
  }

  /** Someone else signed in (or nobody is): their own items, never the previous person's. */
  function switchPerson() {
    const next = getHubSession()?.userId ?? null
    if (next === owner) return
    owner = next
    if (timer !== null) timers.clearTimeout(timer)
    timer = null
    attempt = 0
    state = { items: read(), failingSince: null }
    for (const l of listeners) l()
    handOver()
    void flush()
  }

  handOver()
  const unsubscribe = subscribeHubSession(switchPerson)

  return {
    enqueue,
    flush,
    reload,
    /** The full storage key of this person's list (to match `storage` events), or null. */
    storageKey: () => store.key(options.storageKey),
    getState: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    /** Pending items of one kind and scope (oldest first). */
    pending(kind: QueueKind, scope: string): QueueItem[] {
      return state.items.filter((i) => i.kind === kind && i.scope === scope)
    },
    /** For tests: forget timers and state. */
    reset() {
      if (timer !== null) timers.clearTimeout(timer)
      timer = null
      attempt = 0
      sending = false
      owner = getHubSession()?.userId ?? null
      state = { items: read(), failingSince: null }
    },
    /** For tests: stop following the session. */
    close: unsubscribe,
  }
}

export type Queue = ReturnType<typeof createQueue>

const sentListeners = new Set<(item: QueueItem, response: unknown) => void>()

/** Where the one list per browser lived before people had their own keys. */
export const LEGACY_QUEUE_KEY = 'hub-fitness-queue'

/** The app's queue: one line of writes per person, sent with `PUT`. */
export const queue: Queue = createQueue({
  storageKey: 'queue',
  legacyKey: LEGACY_QUEUE_KEY,
  send: (item) => api.put(item.path, item.body),
  onSent: (item, response) => {
    for (const l of sentListeners) l(item, response)
  },
})

/** Listen for items that reached the server (the screens refresh their caches). */
export function onQueueSent(listener: (item: QueueItem, response: unknown) => void) {
  sentListeners.add(listener)
  return () => {
    sentListeners.delete(listener)
  }
}

let wired = false

/** Starts sending what a previous page left behind, and again whenever the browser is back online. */
export function wireQueue(q: Queue = queue) {
  if (wired || typeof window === 'undefined') return
  wired = true
  window.addEventListener('online', () => void q.flush())
  window.addEventListener('storage', (e) => {
    if (e.key !== null && e.key === q.storageKey()) q.reload()
  })
  void q.flush()
}

export function useQueueState(q: Queue = queue): QueueState {
  return useSyncExternalStore(q.subscribe, q.getState, q.getState)
}

/** "Not synced yet" shows after 10 s of failing; the alert icon after 60 s. */
export const NOT_SYNCED_AFTER_MS = 10_000
export const NOT_SYNCED_ALERT_MS = 60_000

/** A client-made id for idempotent writes. */
export function clientId(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID()
  return `c-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}
