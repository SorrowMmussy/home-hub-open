// Two people on one browser: the offline queue, the rest
// timer, the setup draft and the group card's height are each person's own (`userStorage`); the
// queue's old per-browser key goes to the Hub owner once and is left alone for anyone else.
import { ApiError, api, setHubSession, userStorage, type HubSession } from '@homehub/sdk'
import { readFileSync, readdirSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { FAMILY_KEY, readMemory } from './group'
import { LEGACY_QUEUE_KEY, createQueue, queue, type Queue, type QueueItem } from './queue'
import { getRest, resetRestCache, skipRest, startRest } from './timer'

const OWNER: HubSession = { userId: 1, role: 'owner', displayName: 'Alice', spaces: [], modules: [] }
const ANN: HubSession = { userId: 2, role: 'adult', displayName: 'Ann', spaces: [], modules: [] }
const BEN: HubSession = { userId: 3, role: 'adult', displayName: 'Ben', spaces: [], modules: [] }

const tick = (ingredient: string, ts: number): QueueItem => ({
  key: `shopping:2026-W49:${ingredient}`,
  kind: 'shopping',
  scope: '2026-W49',
  path: `/api/fitness/shopping/2026-W49/items/${ingredient}`,
  body: { checked: true, client_ts: ts },
})
const keys = (items: QueueItem[]) => items.map((i) => i.key.split(':')[2])
const sentKeys = (send: ReturnType<typeof vi.fn>) => send.mock.calls.map((c) => (c[0] as QueueItem).key.split(':')[2])

let queues: Queue[] = []
function make(options: Partial<Parameters<typeof createQueue>[0]> & { send: (item: QueueItem) => Promise<unknown> }): Queue {
  const q = createQueue({ storageKey: 'people-queue', ...options })
  queues.push(q)
  return q
}

beforeEach(() => {
  vi.useFakeTimers()
})
afterEach(() => {
  for (const q of queues) q.close()
  queues = []
  vi.useRealTimers()
})

describe('the offline queue belongs to one person', () => {
  it('A queues offline and logs out; B on the same browser sees and sends none of it; A finds it again', async () => {
    setHubSession(ANN)
    let online = false
    const send = vi.fn((item: QueueItem) => (online ? Promise.resolve({ item }) : Promise.reject(new ApiError(0, 'offline'))))
    const q = make({ send })
    q.enqueue(tick('chicken', 1))
    q.enqueue(tick('rice', 2))
    await vi.advanceTimersByTimeAsync(0)
    expect(keys(q.getState().items)).toEqual(['chicken', 'rice'])
    const triedByAnn = send.mock.calls.length

    setHubSession(null) // Ann logs out
    expect(q.getState().items).toEqual([])
    setHubSession(BEN) // Ben logs in on the same browser
    online = true
    expect(q.getState().items).toEqual([])
    await vi.advanceTimersByTimeAsync(120_000) // every retry Ann's line had would be due by now
    expect(send).toHaveBeenCalledTimes(triedByAnn)
    q.enqueue(tick('oats', 3))
    await vi.runAllTimersAsync()
    expect(sentKeys(send).slice(triedByAnn)).toEqual(['oats'])
    expect(q.getState().items).toEqual([])
    expect(userStorage('fitness').get('people-queue')).toBeNull()

    setHubSession(ANN) // Ann is back: her items are there and go out now
    expect(keys(q.getState().items)).toEqual(['chicken', 'rice'])
    await vi.runAllTimersAsync()
    expect(sentKeys(send).slice(triedByAnn + 1)).toEqual(['chicken', 'rice'])
    expect(q.getState().items).toEqual([])
  })

  it('an item on the way when the person changes stays in its owner\'s list', async () => {
    setHubSession(ANN)
    let release: (v: unknown) => void = () => {}
    const send = vi.fn().mockImplementationOnce(() => new Promise((r) => (release = r))).mockResolvedValue({})
    const q = make({ send })
    q.enqueue(tick('chicken', 1))
    await vi.advanceTimersByTimeAsync(0)
    setHubSession(BEN)
    release({})
    await vi.runAllTimersAsync()
    expect(send).toHaveBeenCalledTimes(1)
    expect(q.getState().items).toEqual([])
    setHubSession(ANN)
    expect(keys(q.getState().items)).toEqual(['chicken']) // sent again: the PUT is idempotent
  })

  it('without a session nothing is read or written', async () => {
    setHubSession(ANN)
    const offline = vi.fn().mockRejectedValue(new ApiError(0, 'offline'))
    make({ send: offline }).enqueue(tick('chicken', 1))
    await vi.advanceTimersByTimeAsync(0)
    setHubSession(null)
    const send = vi.fn().mockResolvedValue({})
    const q = make({ send })
    expect(q.getState().items).toEqual([])
    expect(q.storageKey()).toBeNull()
    await q.flush()
    expect(send).not.toHaveBeenCalled()
  })
})

describe('the hand-over of the old per-browser queue', () => {
  const old = JSON.stringify([tick('chicken', 5), tick('rice', 6), { key: 'x', kind: 'set', path: '/api/budget/x', scope: '', body: { client_ts: 1 } }])

  it('anyone but the Hub owner: the old key is not read, not sent and not deleted', async () => {
    localStorage.setItem(LEGACY_QUEUE_KEY, old)
    setHubSession(ANN)
    const getItem = vi.spyOn(Storage.prototype, 'getItem')
    const send = vi.fn().mockResolvedValue({})
    const q = make({ send, legacyKey: LEGACY_QUEUE_KEY })
    setHubSession(BEN)
    await vi.runAllTimersAsync()
    expect(getItem.mock.calls.some(([k]) => k === LEGACY_QUEUE_KEY)).toBe(false)
    expect(send).not.toHaveBeenCalled()
    expect(q.getState().items).toEqual([])
    expect(localStorage.getItem(LEGACY_QUEUE_KEY)).toBe(old)
    getItem.mockRestore()
  })

  it('the Hub owner takes it over once: into their own list (newest write wins), then it is gone', async () => {
    // The app's own queue: it follows the shell's session like the screens do.
    const put = vi.spyOn(api, 'put').mockRejectedValue(new ApiError(0, 'offline'))
    localStorage.setItem(LEGACY_QUEUE_KEY, old)
    setHubSession(ANN)
    expect(queue.getState().items).toEqual([])
    setHubSession(OWNER)
    queue.enqueue(tick('rice', 9)) // a newer write for the same item wins over the old one
    expect(keys(queue.getState().items)).toEqual(['chicken', 'rice']) // a path outside Fitness is left out
    expect(queue.getState().items[1]?.body.client_ts).toBe(9)
    expect(localStorage.getItem(LEGACY_QUEUE_KEY)).toBeNull()
    expect(JSON.parse(userStorage('fitness').get('queue') ?? '[]')).toHaveLength(2)
    put.mockResolvedValue({})
    await vi.runAllTimersAsync() // the retry after the failed first try
    expect(put.mock.calls.map((c) => c[0])).toContain('/api/fitness/shopping/2026-W49/items/chicken')
    expect(queue.getState().items).toEqual([])
    // Once: the owner signing in again finds nothing more to take.
    setHubSession(BEN)
    setHubSession(OWNER)
    expect(queue.getState().items).toEqual([])
    put.mockRestore()
  })
})

describe('the timer, the setup draft and the card height are per person', () => {
  it('the rest timer of one person is not the other\'s', () => {
    setHubSession(ANN)
    resetRestCache()
    startRest(7, 120, Date.now())
    setHubSession(BEN)
    expect(getRest()).toBeNull()
    setHubSession(ANN)
    expect(getRest()?.workoutId).toBe(7)
    skipRest()
  })

  it('the group card remembers its height for one person only', () => {
    setHubSession(OWNER)
    userStorage('fitness').set(FAMILY_KEY, JSON.stringify({ family: 'owner', wide: 912 }))
    expect(readMemory()).toEqual({ family: 'owner', wide: 912, phone: undefined })
    setHubSession(ANN)
    expect(readMemory()).toEqual({ family: 'short' })
  })
})

describe('browser storage', () => {
  it('only the queue\'s one-time hand-over touches storage directly; the rest goes through userStorage', () => {
    const here = path.dirname(fileURLToPath(import.meta.url))
    const hits: string[] = []
    for (const name of readdirSync(here)) {
      if (!/\.(ts|tsx)$/.test(name) || /\.test\./.test(name) || name === 'vitest.setup.ts' || name === 'vitest.config.ts') continue
      readFileSync(path.join(here, name), 'utf8')
        .split('\n')
        .forEach((line, i) => {
          const code = line.trim()
          if (code.startsWith('//') || code.startsWith('*') || code.startsWith('/*')) return
          if (/\b(localStorage|sessionStorage|indexedDB)\b/.test(code)) hits.push(`${name}:${i + 1}`)
        })
    }
    expect(hits.map((h) => h.split(':')[0])).toEqual(['queue.ts', 'queue.ts'])
  })
})
