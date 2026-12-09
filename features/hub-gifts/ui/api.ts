// Types for `/api/gifts` (mirroring src/homehub_gifts/schemas.py) and the hooks the screens share.
// Nothing polls: data refreshes on mount, on window focus and after each action.
import { ApiError, api, useApi } from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useState } from 'react'

export const API = '/api/gifts'

export type GiftStatus = 'idea' | 'to_buy' | 'ordered' | 'arrived' | 'wrapped' | 'given'
export type Source = 'shop' | 'online'
export type Status = 'active' | 'archived'
export type PrepAction = 'plan' | 'buy' | 'wait' | 'wrap' | 'ready'

/** One gift, as short as the Today card and the Home widget need it. */
export type GiftLine = {
  day: number
  date: string
  gift_name: string | null
  /** First line of the notes: how to give it, where to hide it. */
  note: string | null
  status: GiftStatus
  shop: string | null
  link_url: string | null
  price_cents: number | null
  buy_by: string
  days_late: number
}

export type PrepLine = GiftLine & { action: PrepAction }

/** What the day asks for, worked out by the server in the calendar's time zone. */
export type TodayOut = {
  local_date: string
  phase: 'before' | 'running' | 'after'
  starts_in_days: number
  give: GiftLine | null
  buy_now: GiftLine[]
  prep: PrepLine | null
  unplanned: number[]
}

export type CalendarSummary = {
  planned_count: number
  given_count: number
  to_buy_count: number
  planned_cents: number
  spent_cents: number
  ends_on: string
}

export type CalendarOut = {
  id: number
  title: string
  recipient_name: string
  year: number
  start_date: string
  days: number
  timezone: string
  budget_cents: number | null
  currency: string
  status: Status
  created_at: string
  updated_at: string
  summary: CalendarSummary
  today: TodayOut
}

export type DoorOut = {
  day: number
  date: string
  gift_name: string | null
  notes: string | null
  shop: string | null
  link_url: string | null
  price_cents: number | null
  source: Source
  source_auto: boolean
  buy_by: string
  buy_by_auto: boolean
  status: GiftStatus
  photo_id: number | null
}

export type CalendarDetail = CalendarOut & { doors: DoorOut[] }

export type CalendarCreate = {
  title: string
  recipient_name?: string | null
  start_date?: string | null
  days?: number
  timezone?: string
  budget_cents?: number | null
  currency?: string
}

export type CalendarPatch = Partial<Omit<CalendarCreate, 'title'>> & { title?: string; status?: Status }

export type DoorPatch = Partial<{
  gift_name: string | null
  notes: string | null
  shop: string | null
  link_url: string | null
  price_cents: number | null
  source: Source | null
  buy_by: string | null
  status: GiftStatus
  photo_id: number | null
}>

export type Idea = {
  id: number
  text: string
  price_cents: number | null
  link_url: string | null
  used_day: number | null
  created_at: string
}

export type IdeaSeed = { text: string; group: string }

export type PhotoOut = { id: number; width: number; height: number; bytes: number; mime: string }

/* ---------------------------------------------------------------------------- birthdays */

export type Group = 'family' | 'friends' | 'other'

/** The birthday a row is about: the next one, or one that just passed with its gift still to buy. */
export type BirthdayOut = {
  date: string
  /** The key of the gift row: the year of this birthday. */
  year: number
  /** Days until it. 0 is today; negative means it passed that many days ago. */
  days: number
  /** Only when the birth year is known. */
  turns: number | null
  /** A 29 February birthday shown on 28 February. */
  moved: boolean
  gift: string | null
  bought: boolean
  /** Amber: a gift is wanted, not bought, and the day is within two weeks or has passed. */
  due: boolean
}

export type PersonOut = {
  id: number
  name: string
  group: Group
  birth_day: number
  birth_month: number
  birth_year: number | null
  starred: boolean
  /** The "Gift?" switch. Off: the birthday still shows, with nothing to tick. */
  gift_on: boolean
  ideas: string | null
  birthday: BirthdayOut
  /** "Last time: a scarf (2025)". */
  last: { year: number; gift: string } | null
  /** Inside the Home window (longer for a starred person) and in a group shown on Home. */
  on_home: boolean
}

export type BirthdaySettings = {
  window_days: number
  star_window_days: number
  home_groups: Group[]
  timezone: string
}

/** Everyone, nearest birthday first. The Birthdays tab and the Home widget read this one answer. */
export type BirthdaysOut = { today: string; settings: BirthdaySettings; people: PersonOut[] }

export type PersonBody = {
  name: string
  group: Group
  birth_day: number
  birth_month: number
  birth_year: number | null
  starred: boolean
  gift_on: boolean
  ideas: string | null
}

export type PersonYearPatch = Partial<{ gift: string | null; bought: boolean }>

/* -------------------------------------------------------------------------------- hooks */

export const keys = {
  all: ['gifts'] as const,
  calendars: ['gifts', 'calendars'] as const,
  calendar: (id: number) => ['gifts', 'calendar', id] as const,
  ideas: (id: number) => ['gifts', 'ideas', id] as const,
  seeds: ['gifts', 'idea-seeds'] as const,
  birthdays: ['gifts', 'birthdays'] as const,
}

export function useCalendars() {
  return useApi<CalendarOut[]>(`${API}/calendars`, { key: keys.calendars, refetchOnWindowFocus: true })
}

export function useCalendar(id: number) {
  return useApi<CalendarDetail>(`${API}/calendars/${id}`, { key: keys.calendar(id), refetchOnWindowFocus: true })
}

export function useIdeas(id: number) {
  return useApi<Idea[]>(`${API}/calendars/${id}/ideas`, { key: keys.ideas(id) })
}

/** The built-in suggestions never change while the page is open. */
export function useIdeaSeeds() {
  return useApi<IdeaSeed[]>(`${API}/idea-seeds`, { key: keys.seeds, staleTime: Infinity })
}

/** The Birthdays list with the giver's settings and "today". The tab and the Home widget share it. */
export function useBirthdays() {
  return useApi<BirthdaysOut>(`${API}/birthdays`, { key: keys.birthdays, refetchOnWindowFocus: true })
}

/** Refreshes every gifts query (cards, planner, ideas, birthdays, the Home widgets). */
export function useRefresh() {
  const qc = useQueryClient()
  return useCallback(() => qc.invalidateQueries({ queryKey: keys.all }), [qc])
}

/** A write failed: plain words, never the server's own text. */
export const SAVE_ERROR = "Couldn't save. Check the connection and try again."

/* ---------------------------------------------------------------------------- requests */

const cal = (id: number) => `${API}/calendars/${id}`

export const photoUrl = (calendarId: number, photoId: number) => `${cal(calendarId)}/photos/${photoId}`

export const MAX_PHOTO_BYTES = 8 * 1024 * 1024
export const PHOTO_TYPES = ['image/jpeg', 'image/png', 'image/webp']

/** Why an upload was refused, in our own words (the server's text is for logs). JPG, not JPEG: a short word. */
export const UPLOAD_ERRORS: Record<number, string> = {
  413: 'The photo is larger than 8 MB.',
  422: 'Use a JPG, PNG or WebP photo.',
  409: 'This calendar has reached its photo limit.',
}

/** The upload sends the picture itself as the body (not multipart), and puts it on the day. */
async function uploadPhoto(calendarId: number, day: number, file: File): Promise<PhotoOut> {
  let response: Response
  try {
    response = await fetch(`${cal(calendarId)}/photos?day=${day}`, {
      method: 'POST',
      body: file,
      headers: { 'Content-Type': file.type || 'application/octet-stream' },
      credentials: 'include',
    })
  } catch {
    throw new ApiError(0, 'Could not reach the server.')
  }
  if (response.ok) return (await response.json()) as PhotoOut
  let detail: unknown
  try {
    const data: unknown = await response.json()
    detail = typeof data === 'object' && data !== null && 'detail' in data ? data.detail : undefined
  } catch {
    detail = undefined
  }
  const message =
    typeof detail === 'string' && detail ? detail : (UPLOAD_ERRORS[response.status] ?? 'The photo could not be uploaded.')
  throw new ApiError(response.status, message, detail)
}

export const giftsApi = {
  createCalendar: (body: CalendarCreate) => api.post<CalendarDetail>(`${API}/calendars`, body),
  patchCalendar: (id: number, body: CalendarPatch) => api.patch<CalendarDetail>(cal(id), body),
  deleteCalendar: (id: number) => api.delete<void>(cal(id)),
  patchDoor: (id: number, day: number, body: DoorPatch) => api.patch<DoorOut>(`${cal(id)}/doors/${day}`, body),
  /** One tick forward: bought (or ordered), arrived, wrapped, given. */
  advanceDoor: (id: number, day: number) => api.post<DoorOut>(`${cal(id)}/doors/${day}/advance`),
  /** Two days trade everything but their number and date. The same call again undoes it. */
  swapDays: (id: number, a: number, b: number) => api.post<CalendarDetail>(`${cal(id)}/days/swap`, { a, b }),
  uploadPhoto,
  deletePhoto: (id: number, photoId: number) => api.delete<void>(photoUrl(id, photoId)),
  addIdea: (id: number, text: string) => api.post<Idea>(`${cal(id)}/ideas`, { text }),
  applyIdea: (id: number, ideaId: number, day: number) => api.post<Idea>(`${cal(id)}/ideas/${ideaId}/use`, { day }),
  deleteIdea: (id: number, ideaId: number) => api.delete<void>(`${cal(id)}/ideas/${ideaId}`),
  createPerson: (body: PersonBody) => api.post<PersonOut>(`${API}/people`, body),
  patchPerson: (id: number, body: Partial<PersonBody>) => api.patch<PersonOut>(`${API}/people/${id}`, body),
  deletePerson: (id: number) => api.delete<void>(`${API}/people/${id}`),
  /** The gift and the tick of one birthday. `year` is `birthday.year` of the row. */
  setPersonYear: (id: number, year: number, body: PersonYearPatch) =>
    api.patch<PersonOut>(`${API}/people/${id}/years/${year}`, body),
  patchBirthdaySettings: (body: Partial<BirthdaySettings>) =>
    api.patch<BirthdaySettings>(`${API}/birthdays/settings`, body),
}

/**
 * Runs a write and refreshes every gifts query after it. `busy` is the key of the write in
 * flight (so one row can show it), `error` the last failure in plain words (SAVE_ERROR).
 */
export function useAction() {
  const refresh = useRefresh()
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const run = useCallback(
    async (key: string, write: () => Promise<unknown>) => {
      setBusy(key)
      setError(null)
      try {
        await write()
        await refresh()
        return true
      } catch {
        setError(SAVE_ERROR)
        return false
      } finally {
        setBusy(null)
      }
    },
    [refresh],
  )
  return { run, busy, error }
}
