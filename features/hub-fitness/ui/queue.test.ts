// The offline queue: local first, idempotent PUTs, backoff, no rollback.
import { ApiError, userStorage } from '@homehub/sdk'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { BACKOFF_S, createQueue, type QueueItem } from './queue'

const item = (key: string, ts: number, checked = true): QueueItem => ({
  key: `shopping:2026-W48:${key}`,
  kind: 'shopping',
  scope: '2026-W48',
  path: `/api/fitness/shopping/2026-W48/items/${key}`,
  body: { checked, checked_amount: 1000, client_ts: ts },
})

beforeEach(() => {
  vi.useFakeTimers()
})
afterEach(() => {
  vi.useRealTimers()
})

describe('offline queue', () => {
  it('writes to localStorage first and removes the item once the server has it', async () => {
    const send = vi.fn().mockResolvedValue({})
    const q = createQueue({ storageKey: 'q1', send })
    q.enqueue(item('chicken', 1))
    expect(JSON.parse(userStorage('fitness').get('q1') ?? '[]')).toHaveLength(1)
    await vi.runAllTimersAsync()
    expect(send).toHaveBeenCalledTimes(1)
    expect(q.getState().items).toEqual([])
    expect(userStorage('fitness').get('q1')).toBeNull()
  })

  it('retries with backoff 2, 5, 15, 30, 60 s, then every 60 s, and never rolls back', async () => {
    const send = vi.fn().mockRejectedValue(new ApiError(0, 'offline'))
    const q = createQueue({ storageKey: 'q2', send })
    q.enqueue(item('chicken', 1))
    await vi.advanceTimersByTimeAsync(0)
    expect(send).toHaveBeenCalledTimes(1)
    expect(q.getState().failingSince).not.toBeNull()
    let calls = 1
    for (const s of [...BACKOFF_S, 60]) {
      await vi.advanceTimersByTimeAsync(s * 1000 - 1)
      expect(send).toHaveBeenCalledTimes(calls)
      await vi.advanceTimersByTimeAsync(1)
      calls += 1
      expect(send).toHaveBeenCalledTimes(calls)
    }
    // Still there: a failed tick is never dropped or rolled back.
    expect(q.getState().items).toHaveLength(1)
    send.mockResolvedValue({})
    await q.flush()
    expect(q.getState()).toEqual({ items: [], failingSince: null })
  })

  it('keeps one write per item, the newest, in the place of the first', async () => {
    const send = vi.fn().mockRejectedValue(new ApiError(0, 'offline'))
    const q = createQueue({ storageKey: 'q3', send })
    q.enqueue(item('chicken', 1))
    q.enqueue(item('rice', 2))
    q.enqueue(item('chicken', 3, false))
    q.enqueue(item('chicken', 2, true)) // older than what is queued: ignored
    expect(q.getState().items.map((i) => [i.key.split(':')[2], i.body.client_ts, i.body.checked])).toEqual([
      ['chicken', 3, false],
      ['rice', 2, true],
    ])
    await vi.advanceTimersByTimeAsync(0)
    send.mockResolvedValue({})
    await q.flush()
    // The first try (ts 1) failed; the retry sends the newest chicken write, then the rice.
    expect(send.mock.calls.map((c) => (c[0] as QueueItem).body.client_ts)).toEqual([1, 3, 2])
    expect(q.getState().items).toEqual([])
  })

  it('survives a reload: a new queue on the same storage sends what was left', async () => {
    const offline = createQueue({ storageKey: 'q4', send: vi.fn().mockRejectedValue(new ApiError(0, 'offline')) })
    offline.enqueue(item('chicken', 1))
    offline.enqueue(item('rice', 2))
    await vi.advanceTimersByTimeAsync(0)
    const send = vi.fn().mockResolvedValue({})
    const after = createQueue({ storageKey: 'q4', send })
    expect(after.getState().items).toHaveLength(2)
    await after.flush()
    expect(send.mock.calls.map((c) => (c[0] as QueueItem).key)).toEqual(['shopping:2026-W48:chicken', 'shopping:2026-W48:rice'])
  })

  it('drops an item the server refuses for good (4xx), and goes on with the rest', async () => {
    const send = vi.fn().mockRejectedValueOnce(new ApiError(409, 'session_finished')).mockResolvedValue({})
    const q = createQueue({ storageKey: 'q5', send })
    q.enqueue(item('chicken', 1))
    q.enqueue(item('rice', 2))
    await vi.runAllTimersAsync()
    expect(send).toHaveBeenCalledTimes(2)
    expect(q.getState().items).toEqual([])
  })

  it('a newer write that arrives while one is on the way stays queued', async () => {
    let release: (v: unknown) => void = () => {}
    const send = vi.fn().mockImplementationOnce(() => new Promise((r) => (release = r))).mockResolvedValue({})
    const q = createQueue({ storageKey: 'q6', send })
    q.enqueue(item('chicken', 1))
    await vi.advanceTimersByTimeAsync(0)
    q.enqueue(item('chicken', 2, false))
    release({})
    await vi.runAllTimersAsync()
    expect(send).toHaveBeenCalledTimes(2)
    expect((send.mock.calls[1]?.[0] as QueueItem).body.checked).toBe(false)
    expect(q.getState().items).toEqual([])
  })
})
