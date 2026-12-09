import { formatAgo, useApi } from '@homehub/sdk'

export type TaskStatus = 'queued' | 'doing' | 'done' | 'failed'

/** One item of `GET /api/agent/tasks`. Timestamps are UTC; the server may omit the offset. */
export type Task = {
  id: number
  title: string
  status: TaskStatus
  source: string
  detail: string | null
  created_at: string
  updated_at: string
}

export const TASKS_PATH = '/api/agent/tasks'
export const HISTORY_LIMIT = 10

/** The one query both the page and the Home panel use (same key, so one cache entry). */
export function useTasks() {
  return useApi<Task[]>(TASKS_PATH)
}

/** All `doing` tasks first, then the latest finished ones, keeping the server's newest-first order. */
export function orderTasks(tasks: readonly Task[]): Task[] {
  const doing = tasks.filter((t) => t.status === 'doing')
  const rest = tasks.filter((t) => t.status !== 'doing').slice(0, HISTORY_LIMIT)
  return [...doing, ...rest]
}

export const STATUS_LABEL: Record<TaskStatus, string> = {
  queued: 'Queued',
  doing: 'Running',
  done: 'Done',
  failed: 'Failed',
}

/** Server timestamps are UTC and may come without an offset. */
export function parseUtc(value: string): Date {
  return new Date(/(Z|[+-]\d\d:?\d\d)$/.test(value) ? value : `${value}Z`)
}

/** "5 min ago", "yesterday", then the date; anything under a minute reads "just now". */
export function relativeTime(value: string, now: number = Date.now()): string {
  return formatAgo(parseUtc(value), { now })
}
