import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { Suspense } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import tasksModule from './index'
import { TASKS_PATH, orderTasks, relativeTime, type Task } from './tasks'

const NOW = Date.parse('2026-11-23T12:00:00Z')

function task(id: number, status: Task['status'], minutesAgo: number, extra: Partial<Task> = {}): Task {
  const at = new Date(NOW - minutesAgo * 60_000).toISOString().replace('Z', '')
  return {
    id,
    title: `Task ${id}`,
    status,
    source: 'agent',
    detail: null,
    created_at: at,
    updated_at: at,
    ...extra,
  }
}

/** The task list answers `body`; the chats, questions and roadmaps answer empty lists. */
function mockFetch(body: Task[] | (() => Response)) {
  const fn = vi.fn((input: RequestInfo | URL) =>
    Promise.resolve(
      String(input) !== TASKS_PATH
        ? new Response('[]', { status: 200, headers: { 'Content-Type': 'application/json' } })
        : typeof body === 'function'
          ? body()
          : new Response(JSON.stringify(body), {
              status: 200,
              headers: { 'Content-Type': 'application/json' },
            }),
    ),
  )
  vi.stubGlobal('fetch', fn)
  return fn
}

function renderUi(ui: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => vi.useFakeTimers({ toFake: ['Date'], now: NOW }))
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('module', () => {
  it('declares the contract', () => {
    expect(tasksModule.id).toBe('tasks')
    expect(tasksModule.name).toBe('Agent tasks')
    // The menu item also carries the Needs you count (`useCount`).
    expect(tasksModule.nav).toEqual([expect.objectContaining({ label: 'Tasks', path: '/tasks', icon: 'list' })])
    expect(typeof tasksModule.nav?.[0]?.useCount).toBe('function')
    expect(tasksModule.routes.map((r) => r.path)).toEqual(['/tasks/*'])
    // The widget is "Needs you" now and opens the tab; its id stays for saved layouts.
    expect(tasksModule.panels?.[0]).toEqual(expect.objectContaining({ id: 'tasks-summary', title: 'Needs you', order: 1, href: '/tasks', size: 'wide' }))
    expect(tasksModule.panels?.[0]?.description).toBeTruthy()
  })

  it('loads the Home panel lazily', async () => {
    mockFetch([])
    const Panel = tasksModule.panels![0]!.component
    renderUi(
      <Suspense fallback={null}>
        <Panel />
      </Suspense>,
    )
    expect(await screen.findByText('Nothing needs you.')).toBeInTheDocument()
  })
})

describe('orderTasks', () => {
  it('puts doing tasks first and keeps at most 10 finished ones', () => {
    const tasks = [task(1, 'done', 1), task(2, 'doing', 5), ...Array.from({ length: 12 }, (_, i) => task(i + 10, 'failed', i + 10))]
    const ordered = orderTasks(tasks)
    expect(ordered[0]?.id).toBe(2)
    expect(ordered[1]?.id).toBe(1)
    expect(ordered).toHaveLength(11)
  })
})

describe('relativeTime', () => {
  it('treats timestamps without an offset as UTC', () => {
    expect(relativeTime('2026-11-23T11:55:00', NOW)).toBe('5 min ago')
    expect(relativeTime('2026-11-23T11:55:00Z', NOW)).toBe('5 min ago')
    expect(relativeTime('2026-11-23T11:59:50', NOW)).toBe('just now')
    expect(relativeTime('2026-11-22T12:00:00', NOW)).toBe('yesterday')
  })
})
