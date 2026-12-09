// Types for `/api/morning` and the hooks every screen shares. One query per screen; every change
// refetches it. Nothing polls: data refreshes on mount, on window focus and after each action.
import { api, isApiError, useApi } from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useState } from 'react'

export const API = '/api/morning'

export type DidIt = 'yes' | 'partly' | 'no'

export type Settings = {
  timezone: string
  nudge_morning: string | null
  nudge_evening: string | null
}

export type Day = {
  date: string
  committed_at: string | null
  evening_done_at: string | null
  when: string | null
  did_it: DidIt | null
  win: string | null
}

export type Item = {
  id: number
  title: string
  state: 'inbox' | 'later' | 'planned' | 'done' | 'dropped'
  created_at: string
}

/** One thing on a day. Rank 1 is the one thing; the others are extras. (The API still says "mit".) */
export type Mit = {
  id: number
  item_id: number
  date: string
  rank: number
  title: string
  done: boolean
  done_at: string | null
}

export type Suggestion = { item_id: number; title: string; source: 'yesterday' | 'earlier' | 'inbox' }

export type ShowedUp = { month: number; total: number }

export type Today = {
  date: string
  local_date: string
  settings: Settings
  day: Day | null
  mits: Mit[]
  max_mits: number
  suggestions: Suggestion[]
  inbox: Item[]
  later: Item[]
  showed_up: ShowedUp
}

export type HistoryDay = {
  date: string
  title: string
  done: boolean
  did_it: DidIt | null
  extras_total: number
  extras_done: number
  win: string | null
}

export type History = { date: string; showed_up: ShowedUp; highlights_done: number; days: HistoryDay[] }

/** What the morning sends: an item from the backlog, a new title, or both (the item is renamed). */
export type Pick = { item_id?: number; title?: string }
export type Plan = { highlight: Pick; extras: Pick[]; when: string | null }

/** The owner's calendar date on this device, as YYYY-MM-DD. */
export function localDate(now: Date = new Date()): string {
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

/**
 * The day an evening belongs to: until 04:00 on the wall clock it is still the day before. Read
 * from the wall clock, not "now minus 4 h", which is off by an hour on DST nights.
 */
export function eveningDate(now: Date = new Date()): string {
  if (now.getHours() >= 4) return localDate(now)
  const noon = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1, 12)
  return localDate(noon)
}

/**
 * Today's date on this device, checked again whenever the app comes back to the front, so a tab
 * left open overnight shows the new day instead of yesterday. Nothing polls.
 */
export function useLocalDate(): string {
  const [date, setDate] = useState(() => localDate())
  useEffect(() => {
    const check = () => {
      if (document.visibilityState !== 'hidden') setDate(localDate())
    }
    window.addEventListener('focus', check)
    document.addEventListener('visibilitychange', check)
    return () => {
      window.removeEventListener('focus', check)
      document.removeEventListener('visibilitychange', check)
    }
  }, [])
  return date
}

export const todayKey = (date: string) => ['morning', 'today', date] as const

/** The day bundle: the one thing and its extras, one-tap picks, the backlog and the settings. */
export function useToday(date: string) {
  return useApi<Today>(`${API}/today`, {
    query: { date },
    key: todayKey(date),
    refetchOnWindowFocus: true,
  })
}

export function useHistory(date: string) {
  return useApi<History>(`${API}/history`, {
    query: { date },
    key: ['morning', 'history', date],
    refetchOnWindowFocus: true,
  })
}

/**
 * What a failed call says to the person: plain words, never the server's own text (which is short
 * and technical). A failure that is not the server's (an error thrown by the page itself) keeps its
 * message.
 */
export function plainError(e: unknown): string {
  if (!isApiError(e)) return e instanceof Error && e.message ? e.message : 'Something went wrong. Try again.'
  const text = typeof e.detail === 'string' ? e.detail : ''
  if (e.status === 0) return 'Couldn’t reach the Hub. Check the connection and try again.'
  if (/^Three is the max/.test(text)) return 'Three things is the most for one day. The rest stays in your inbox.'
  if (/already closed/.test(text)) return 'That day is closed, so its plan stays as it is.'
  if (/already done or planned/.test(text)) return 'That one is already planned or done.'
  if (/not found/.test(text) || e.status === 404) return 'That one is gone. The list now shows what is left.'
  return 'Couldn’t save that. Check the connection and try again.'
}

/**
 * Runs one API call, then refreshes every morning query. `busy` is true while it runs and
 * `error` holds the last failure, in plain words (cleared by the next call).
 */
export function useAction() {
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const run = useCallback(
    async <T,>(call: () => Promise<T>): Promise<T | undefined> => {
      setBusy(true)
      setError(null)
      try {
        return await call()
      } catch (e) {
        setError(plainError(e))
        return undefined
      } finally {
        setBusy(false)
        await qc.invalidateQueries({ queryKey: ['morning'] })
      }
    },
    [qc],
  )
  return { run, busy, error, setError }
}

export type Run = ReturnType<typeof useAction>['run']

export const morningApi = {
  savePlan: (date: string, plan: Plan) => api.put<Today>(`${API}/days/${date}/plan`, plan),
  closeEvening: (date: string, body: { did_it: DidIt | null; win: string | null }) => api.post<Day>(`${API}/days/${date}/evening`, body),
  addMit: (date: string, body: { item_id: number }) => api.post<Mit>(`${API}/days/${date}/mits`, body),
  setDone: (id: number, done: boolean) => api.patch<Mit>(`${API}/mits/${id}`, { done }),
  addItem: (title: string, state: 'inbox' | 'later' = 'inbox') => api.post<Item>(`${API}/items`, { title, state }),
  patchItem: (id: number, body: Partial<{ title: string; state: 'inbox' | 'later' | 'dropped' }>) => api.patch<Item>(`${API}/items/${id}`, body),
  patchSettings: (body: Partial<Settings>) => api.patch<Settings>(`${API}/settings`, body),
}
