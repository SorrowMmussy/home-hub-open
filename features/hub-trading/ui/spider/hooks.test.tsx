// The polling path: /crawl/live?after= as the hub really answers it (crawl_log.py), fed to a real scene.
import { api } from '@homehub/sdk'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { SpiderScene, liveCursor } from './engine/scene'
import { LIVE_FAST_MS, LIVE_IDLE_MS, useLiveFeed } from './hooks'
import { mockNextRun, mockRun, mockSources, mockSweep } from './mock'
import type { CrawlLive, CrawlRun } from './types'

const NOW = Date.parse('2026-11-24T20:30:00Z')
const run = mockRun(NOW)
const sweep = mockSweep(NOW, run)
const full = mockNextRun(NOW)
const sources = mockSources(NOW, run)
  .filter((s) => s.enabled)
  .map((s) => ({ name: s.name, kind: s.kind }))

/**
 * The hub during a crawl. While a source is being fetched the log holds only its source-start: the
 * request rows are written together with its source-end. `written` is how many events exist so far.
 */
function hub(written: number) {
  const state = { written }
  const answer = (after: number): CrawlLive => {
    const events = full.events.slice(0, state.written).filter((e) => e.id > after)
    const running = state.written > 0 && state.written < full.events.length
    return { run_id: state.written > 0 ? full.run_id : run.run_id, running, last_event_id: events.at(-1)?.id ?? after, events }
  }
  const get = vi.spyOn(api, 'get').mockImplementation(((path: string, options?: { query?: { after?: number } }) => {
    if (path !== '/api/trading/crawl/live') return Promise.reject(new Error(`unmocked GET ${path}`))
    return Promise.resolve(answer(options?.query?.after ?? 0))
  }) as never)
  const asked = () => get.mock.calls.map((call) => (call[1] as { query: { after: number } }).query.after)
  return { state, asked }
}

const startOf = (source: string) => full.events.findIndex((e) => e.kind === 'source-start' && e.source === source)

function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>
}

function newScene() {
  const scene = new SpiderScene([], { loop: true, width: 1114, height: 662 })
  scene.setSources(sources)
  return scene
}

beforeEach(() => {
  vi.useFakeTimers()
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('the live feed', () => {
  it('follows a running crawl from the end of the loaded run: nothing while a source is slow, then its fetch, then the end', async () => {
    // The page opened while bbc-business was being fetched.
    const cut = startOf('bbc-business') + 1
    const loaded: CrawlRun = { ...full, running: true, finished_at: null, events: full.events.slice(0, cut) }
    const server = hub(cut)
    const scene = newScene()
    scene.load(sweep, loaded, true)
    const waiting = scene.getSnapshot().waiting
    const ingest = vi.spyOn(scene, 'ingestLive')
    const { result } = renderHook(() => useLiveFeed(scene, true, liveCursor(sweep, loaded), loaded.running), { wrapper })
    // Before the first answer: what the loaded run said.
    expect(result.current).toEqual({ running: true, error: null })

    // The source is slow: poll after poll brings nothing, and the scene is left alone.
    await act(() => vi.advanceTimersByTimeAsync(LIVE_FAST_MS * 3))
    const cursor = full.events[cut - 1]!.id
    expect(server.asked()).toEqual([cursor, cursor, cursor])
    expect(ingest).not.toHaveBeenCalled()
    expect(result.current.running).toBe(true)

    // It answers: its requests and its end arrive in one poll and become one more fetch in the queue.
    server.state.written = cut + 3
    await act(() => vi.advanceTimersByTimeAsync(LIVE_FAST_MS))
    expect(ingest).toHaveBeenCalledTimes(1)
    expect(scene.getSnapshot()).toMatchObject({ mode: 'live', waiting: waiting + 1 })
    expect(scene.show.queue.at(-1)!.source).toBe('bbc-business')

    // The run ends: the next poll starts after the newest event seen, and the feed slows down.
    server.state.written = full.events.length
    await act(() => vi.advanceTimersByTimeAsync(LIVE_FAST_MS))
    expect(server.asked().at(-1)).toBe(full.events[cut + 2]!.id)
    expect(result.current.running).toBe(false)
    const polls = server.asked().length
    await act(() => vi.advanceTimersByTimeAsync(LIVE_IDLE_MS - 100))
    expect(server.asked().length).toBe(polls)
    await act(() => vi.advanceTimersByTimeAsync(200))
    expect(server.asked().at(-1)).toBe(full.events.at(-1)!.id)
  })

  it('notices a crawl that starts while the page is open and says it is running, even before it has fetched anything', async () => {
    const server = hub(0)
    const scene = newScene()
    scene.load(sweep, run, false)
    const { result } = renderHook(() => useLiveFeed(scene, true, liveCursor(sweep, run), false), { wrapper })
    await act(() => vi.advanceTimersByTimeAsync(LIVE_IDLE_MS))
    expect(result.current.running).toBe(false)
    // Run-start, nine "not due" skips, fed-press started.
    server.state.written = startOf('fed-press') + 1
    await act(() => vi.advanceTimersByTimeAsync(LIVE_IDLE_MS))
    expect(result.current.running).toBe(true)
    // Nothing to show yet: the scene is not "live" (it would wait at the hub); the loop goes on.
    expect(scene.getSnapshot().mode).toBe('idle')
    // From now on it polls fast.
    const polls = server.asked().length
    await act(() => vi.advanceTimersByTimeAsync(LIVE_FAST_MS))
    expect(server.asked().length).toBe(polls + 1)
  })
})
