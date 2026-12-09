// Shared fixtures and helpers for the UI tests (not a test file itself). Synthetic data only.
import { Toaster, TooltipProvider, api } from '@homehub/sdk'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { vi } from 'vitest'
import type { BirthdayOut, BirthdaysOut, CalendarDetail, CalendarOut, DoorOut, GiftLine, Idea, PersonOut, TodayOut } from './api'

/** 10:00 in Vilnius on Dec 3, 2026: day 3 is today's. */
export const NOW = new Date('2026-12-03T08:00:00Z')

const iso = (day: number) => `2026-12-${String(day).padStart(2, '0')}`

export function door(day: number, over: Partial<DoorOut> = {}): DoorOut {
  return {
    day,
    date: iso(day),
    gift_name: null,
    notes: null,
    shop: null,
    link_url: null,
    price_cents: null,
    source: 'shop',
    source_auto: true,
    buy_by: iso(Math.max(1, day - 2)),
    buy_by_auto: true,
    status: 'idea',
    photo_id: null,
    ...over,
  }
}

export function line(d: DoorOut, over: Partial<GiftLine> = {}): GiftLine {
  return {
    day: d.day,
    date: d.date,
    gift_name: d.gift_name,
    note: d.notes?.split('\n')[0] ?? null,
    status: d.status,
    shop: d.shop,
    link_url: d.link_url,
    price_cents: d.price_cents,
    buy_by: d.buy_by,
    days_late: 0,
    ...over,
  }
}

/**
 * Day 3 of 24: a scarf given today (a day is given by itself once it begins), a candle on its way
 * for tomorrow, two things to buy now.
 */
export function doors(): DoorOut[] {
  const all = Array.from({ length: 24 }, (_, i) => door(i + 1))
  all[0] = door(1, { gift_name: 'Warm socks', status: 'given', price_cents: 1250, shop: 'Market' })
  all[1] = door(2, { gift_name: 'Tea sampler', status: 'given', price_cents: 900 })
  all[2] = door(3, { gift_name: 'Scarf', notes: 'under the pillow\nblue paper', status: 'given', price_cents: 2100, shop: 'Market' })
  all[3] = door(4, { gift_name: 'Candle', status: 'ordered', source: 'online', link_url: 'https://shop.example/candle', buy_by: '2026-11-27' })
  all[4] = door(5, { gift_name: 'Chocolate', status: 'to_buy', shop: 'Market', price_cents: 450, buy_by: '2026-12-03' })
  all[5] = door(6, { gift_name: 'Book', status: 'idea', source: 'online', source_auto: true, link_url: 'https://books.example/1', shop: 'Bookshop', price_cents: 1500, buy_by: '2026-11-29' })
  all[7] = door(8, { gift_name: 'Mug', status: 'to_buy', buy_by: '2026-12-06' })
  return all
}

export function todayOut(all: DoorOut[] = doors(), over: Partial<TodayOut> = {}): TodayOut {
  return {
    local_date: '2026-12-03',
    phase: 'running',
    starts_in_days: 0,
    give: line(all[2]!),
    buy_now: [line(all[5]!, { days_late: 4 }), line(all[4]!)],
    prep: { ...line(all[3]!), action: 'wait' },
    unplanned: [],
    ...over,
  }
}

export function calendarOut(over: Partial<CalendarOut> = {}): CalendarOut {
  return {
    id: 7,
    title: 'Advent for Alex',
    recipient_name: 'Alex',
    year: 2026,
    start_date: '2026-12-01',
    days: 24,
    timezone: 'Europe/Vilnius',
    budget_cents: 20000,
    currency: 'EUR',
    status: 'active',
    created_at: '2026-11-29T10:00:00Z',
    updated_at: '2026-11-29T10:00:00Z',
    summary: {
      planned_count: 7,
      given_count: 2,
      to_buy_count: 3,
      planned_cents: 6200,
      spent_cents: 4250,
      ends_on: '2026-12-24',
    },
    today: todayOut(),
    ...over,
  }
}

export function calendarDetail(over: Partial<CalendarDetail> = {}): CalendarDetail {
  return { ...calendarOut(), doors: doors(), ...over }
}

export function idea(id: number, text: string, over: Partial<Idea> = {}): Idea {
  return { id, text, price_cents: null, link_url: null, used_day: null, created_at: '2026-11-29T10:00:00Z', ...over }
}

/** One person of the Birthdays list; by default their birthday is 20 December, in 17 days, nothing bought. */
export function person(
  id: number,
  name: string,
  over: Partial<Omit<PersonOut, 'birthday'>> & { birthday?: Partial<BirthdayOut> } = {},
): PersonOut {
  const { birthday, ...rest } = over
  return {
    id,
    name,
    group: 'family',
    birth_day: 20,
    birth_month: 12,
    birth_year: null,
    starred: false,
    gift_on: true,
    ideas: null,
    birthday: { date: '2026-12-20', year: 2026, days: 17, turns: null, moved: false, gift: null, bought: false, due: false, ...birthday },
    last: null,
    on_home: true,
    ...rest,
  }
}

/**
 * Five people as the server sorts them on 3 December 2026: one that passed with no gift bought, one
 * today, one bought, one with no gift planned (outside the Home window) and a 29 February birthday.
 */
export function people(): PersonOut[] {
  return [
    person(1, 'Robin', { birth_day: 1, birthday: { date: '2026-12-01', days: -2, due: true } }),
    person(2, 'Mila', {
      starred: true,
      birth_day: 3,
      birth_year: 2017,
      ideas: 'Likes dinosaurs',
      birthday: { date: '2026-12-03', days: 0, turns: 9, gift: 'Brick set', due: true },
      last: { year: 2025, gift: 'A kite' },
    }),
    person(3, 'Sam', { group: 'friends', birth_day: 15, birth_year: 1996, birthday: { date: '2026-12-15', days: 12, turns: 30, gift: 'A book', bought: true } }),
    person(4, 'Kim', { group: 'other', gift_on: false, birth_day: 10, birth_month: 1, birthday: { date: '2027-01-10', year: 2027, days: 38 }, on_home: false }),
    person(5, 'Grandpa Ted', {
      starred: true,
      birth_day: 29,
      birth_month: 2,
      birth_year: 1944,
      birthday: { date: '2027-02-28', year: 2027, days: 87, turns: 83, moved: true },
    }),
  ]
}

export function birthdaysOut(list: PersonOut[] = people(), over: Partial<BirthdaysOut> = {}): BirthdaysOut {
  return {
    today: '2026-12-03',
    settings: { window_days: 30, star_window_days: 180, home_groups: ['family', 'friends', 'other'], timezone: 'Europe/Vilnius' },
    people: list,
    ...over,
  }
}

/**
 * Fakes the API: GETs answer from `routes` (a function gets the query), every write resolves with
 * `{}` unless `writes` says otherwise. Returns the spies so tests can check what was sent.
 */
export function mockApi(
  routes: Record<string, unknown | ((q?: Record<string, unknown>) => unknown)>,
  writes: Partial<Record<'post' | 'patch' | 'delete', (path: string, body?: unknown) => unknown>> = {},
) {
  const get = vi.spyOn(api, 'get').mockImplementation((path: string, options?: { query?: unknown }) => {
    if (!(path in routes)) return Promise.reject(new Error(`unmocked GET ${path}`))
    const answer = routes[path]
    const value = typeof answer === 'function' ? (answer as (q?: unknown) => unknown)(options?.query) : answer
    return Promise.resolve(value as never)
  })
  const writer = (kind: 'post' | 'patch' | 'delete') =>
    vi.spyOn(api, kind).mockImplementation(((path: string, body?: unknown) => {
      try {
        return Promise.resolve((writes[kind]?.(path, body) ?? {}) as never)
      } catch (error) {
        return Promise.reject(error)
      }
    }) as never)
  return { get, post: writer('post'), patch: writer('patch'), del: writer('delete') }
}

function LocationProbe() {
  const location = useLocation()
  return (
    <output data-testid="location" hidden>
      {location.pathname}
      {location.search}
    </output>
  )
}

export function renderAt(path: string, routes: { path: string; element: ReactNode }[]) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            {routes.map((r) => (
              <Route key={r.path} path={r.path} element={r.element} />
            ))}
            <Route path="*" element={<p>elsewhere</p>} />
          </Routes>
          <LocationProbe />
        </MemoryRouter>
        <Toaster />
      </TooltipProvider>
    </QueryClientProvider>,
  )
}

export function currentPath(): string {
  return document.querySelector('[data-testid="location"]')?.textContent ?? ''
}
