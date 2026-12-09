// The Fitness frame: the one
// wrapper around the routes. It holds what every screen shares (the week, the busy state, scroll
// memory, the queue, the next week's prefetch, the "Showing Week 49" announcement) and draws no
// heading, tabs or bar of its own: each screen renders its own kit `Page` (a tab screen with
// `FitnessTabs`, a sub-page with `back`). Nothing sticks here. Without a profile every /fitness URL
// redirects (replace) to /fitness/setup?next=….
import { Button, EmptyState, Page, TabNav, usePageTitle, type TabNavItem } from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ComponentType, type ReactNode } from 'react'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { BusyContext } from './blocks'
import { prefetch, useProfile, useToday, usePlan } from './hooks'
import { wireQueue } from './queue'
import type { PlanOut } from './types'
import { WeekContext, type WeekState } from './weekbar'
import { plural } from './units'
import { fallbackBounds, readWeek, shiftWeek, todayIso, weekShort, type WeekBounds } from './weeks'

/* ------------------------------------------------------------------------ tabs */

export type TabId = 'today' | 'meals' | 'shopping' | 'workouts' | 'progress' | 'profile'

export type Tab = { id: TabId; label: string; path: string; week: boolean }

export const TABS: readonly Tab[] = [
  { id: 'today', label: 'Today', path: '/fitness', week: false },
  { id: 'meals', label: 'Meals', path: '/fitness/meals', week: true },
  { id: 'shopping', label: 'Shopping', path: '/fitness/shopping', week: true },
  { id: 'workouts', label: 'Workouts', path: '/fitness/workouts', week: false },
  { id: 'progress', label: 'Progress', path: '/fitness/progress', week: false },
  { id: 'profile', label: 'Profile', path: '/fitness/profile', week: false },
]

function clean(pathname: string): string {
  return pathname.replace(/\/+$/, '') || '/'
}

/** The tab a path belongs to, or null for an unknown Fitness path. */
export function tabFor(pathname: string): Tab | null {
  const path = clean(pathname)
  if (path === '/fitness') return TABS[0] ?? null
  return TABS.find((t) => t.path !== '/fitness' && (path === t.path || path.startsWith(`${t.path}/`))) ?? null
}

/** True on the two screens that show the WeekBar (not the recipe pages under Meals). */
export function hasWeekBar(pathname: string): boolean {
  const path = clean(pathname)
  return path === '/fitness/meals' || path === '/fitness/shopping'
}

/* --------------------------------------------------------------- scroll memory */

const scrollPositions = new Map<string, number>()

export function resetScrollMemory() {
  scrollPositions.clear()
}

/**
 * Each screen remembers its scroll position for the session; coming back restores it once
 * the page is tall enough. Week, filter and mode changes do nothing here: only a change of path.
 */
function useScrollMemory(pathname: string) {
  const current = useRef(pathname)
  const restoring = useRef(false)

  useLayoutEffect(() => {
    current.current = pathname
    const target = scrollPositions.get(pathname)
    if (target === undefined || target === 0) {
      restoring.current = false
      window.scrollTo(0, 0)
      return
    }
    restoring.current = true
    const until = performance.now() + 4000
    let frame = 0
    const tick = () => {
      const room = document.documentElement.scrollHeight - window.innerHeight
      if (room >= target - 1 || performance.now() > until) {
        window.scrollTo(0, Math.min(target, Math.max(0, room)))
        restoring.current = false
        return
      }
      frame = requestAnimationFrame(tick)
    }
    tick()
    return () => {
      cancelAnimationFrame(frame)
      restoring.current = false
    }
  }, [pathname])

  useEffect(() => {
    const onScroll = () => {
      if (!restoring.current) scrollPositions.set(current.current, window.scrollY)
    }
    const previous = window.history.scrollRestoration
    window.history.scrollRestoration = 'manual'
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => {
      window.removeEventListener('scroll', onScroll)
      window.history.scrollRestoration = previous
    }
  }, [])
}

/* ------------------------------------------------------------------ the tabs */

type FrameState = { linkFor: (tab: Tab) => string; badges: { progress: number; workouts: number } }

const FrameContext = createContext<FrameState>({ linkFor: (tab) => tab.path, badges: { progress: 0, workouts: 0 } })

/**
 * The six tabs (the kit's `TabNav`), for each tab screen's `Page tabs`. Meals and Shopping keep the
 * last week; Workouts and Progress carry their suggestion count.
 */
export function FitnessTabs() {
  const { linkFor, badges } = useContext(FrameContext)
  const box = useRef<HTMLDivElement | null>(null)
  // The kit's row scrolls the current tab into view once, as it mounts; the suggestion counts arrive
  // later and widen the row. So the current tab is kept in view whenever the row grows
  // 24 px clear of the fade at the edge.
  useEffect(() => {
    const row = box.current?.querySelector('nav')?.firstElementChild
    const inner = row?.firstElementChild
    if (!(row instanceof HTMLElement) || !inner || typeof ResizeObserver === 'undefined') return
    const keep = () => {
      const item = row.querySelector('[aria-current="page"]')
      if (!item) return
      const edge = row.getBoundingClientRect()
      const tab = item.getBoundingClientRect()
      if (tab.right > edge.right) row.scrollLeft += tab.right - edge.right + 24
      else if (tab.left < edge.left) row.scrollLeft -= edge.left - tab.left + 24
    }
    const observer = new ResizeObserver(keep)
    observer.observe(inner)
    return () => observer.disconnect()
  }, [])
  const items: TabNavItem[] = TABS.map((tab) => {
    const n = tab.id === 'progress' ? badges.progress : tab.id === 'workouts' ? badges.workouts : 0
    return {
      to: linkFor(tab),
      // At least 44 across, so "Today" and "Meals" are full touch targets on a phone.
      label: <span className="inline-block min-w-11 text-center">{tab.label}</span>,
      end: tab.id === 'today',
      'data-tab': tab.id,
      ...(n > 0
        ? { count: n, countLabel: `${plural(n, 'suggestion')} to review`, countTone: 'accent' as const, countProps: { 'data-testid': `badge-${tab.id}` } }
        : null),
    }
  })
  return (
    <div ref={box}>
      <TabNav label="Fitness" items={items} />
    </div>
  )
}

/** A tab screen: the "Fitness" heading, the tabs, then the screen's sheets. */
export function TabPage({ children, ...hooks }: { children?: ReactNode } & { [key: `data-${string}`]: string | undefined }) {
  return (
    <Page title="Fitness" tabs={<FitnessTabs />} {...hooks}>
      {children}
    </Page>
  )
}

/* ---------------------------------------------------------------- the frame */

export type Screens = {
  today: ComponentType
  meals: ComponentType
  recipes: ComponentType
  recipe: ComponentType
  shopping: ComponentType
  workouts: ComponentType
  logger: ComponentType
  exercise: ComponentType
  progress: ComponentType
  profile: ComponentType
  setup: ComponentType
}

function NotFound() {
  usePageTitle('Not found', 'Fitness')
  return (
    <TabPage>
      <EmptyState
        size="page"
        title="That Fitness page does not exist."
        body="Use the tabs above."
        action={
          <Button variant="primary" to="/fitness">
            Go to Today
          </Button>
        }
      />
    </TabPage>
  )
}

/** The setup screen stands alone (no tab row: there is nothing behind the tabs yet). */
function SetupGate({ Setup }: { Setup: ComponentType }) {
  const location = useLocation()
  const profile = useProfile()
  const params = new URLSearchParams(location.search)
  const edit = params.get('mode') === 'edit'
  if (profile.data?.profile && !edit) {
    const next = params.get('next')
    return <Navigate to={next && next.startsWith('/fitness') && !next.startsWith('/fitness/setup') ? next : '/fitness'} replace />
  }
  return <Setup />
}

/** Everything under /fitness. */
export function FitnessFrame({ screens }: { screens: Screens }) {
  const location = useLocation()
  if (clean(location.pathname) === '/fitness/setup') return <SetupGate Setup={screens.setup} />
  return <TabbedFrame screens={screens} />
}

function TabbedFrame({ screens }: { screens: Screens }) {
  const location = useLocation()
  const navigate = useNavigate()
  const client = useQueryClient()
  const profile = useProfile()
  const todayQuery = useToday()
  const [today] = useState(() => todayIso())
  const tab = tabFor(location.pathname)
  const weekScreen = hasWeekBar(location.pathname)

  useEffect(() => wireQueue(), [])

  // The plannable range comes with any plan; this week's is cached and shared with Meals.
  // Only once a profile is known: before setup every plan request would answer 409 no_profile.
  const hasProfile = !!profile.data?.profile
  const thisWeekPlan = usePlan(readWeek(null, today, null).week, !!tab?.week && hasProfile)
  const bounds: WeekBounds = (thisWeekPlan.data as PlanOut | undefined)?.weeks ?? fallbackBounds(today)
  const boundsKnown = !!(thisWeekPlan.data as PlanOut | undefined)?.weeks

  const params = useMemo(() => new URLSearchParams(location.search), [location.search])
  const read = tab?.week ? readWeek(params.get('week'), today, boundsKnown ? bounds : null) : null
  const week = read?.week ?? null

  // The week last shown on Meals or Shopping: their tab links carry it.
  const [lastWeek, setLastWeek] = useState<string | null>(week)
  if (week && week !== lastWeek) setLastWeek(week)

  // An invalid or out-of-range week is corrected with replace, so the URL matches the screen.
  const fixed = read?.fixed ?? null
  useEffect(() => {
    if (fixed === null) return
    const next = new URLSearchParams(location.search)
    next.set('week', fixed)
    navigate({ pathname: location.pathname, search: `?${next.toString()}` }, { replace: true })
  }, [fixed, navigate, location.pathname, location.search])

  const setWeek = useCallback(
    (next: string) => {
      const q = new URLSearchParams(location.search)
      q.set('week', next)
      // Days chosen for one week mean nothing for another.
      q.delete('days')
      q.delete('day')
      navigate({ pathname: location.pathname, search: `?${q.toString()}` }, { replace: true })
    },
    [navigate, location.pathname, location.search],
  )

  const linkFor = useCallback((t: Tab) => (t.week && lastWeek ? `${t.path}?week=${lastWeek}` : t.path), [lastWeek])

  // M5: after a week loads, the next week's plan is prefetched.
  useEffect(() => {
    if (!week || !weekScreen || !hasProfile) return
    const next = shiftWeek(week, 1)
    if (next !== week && bounds.last >= next) void prefetch(client, `plans/${next}`)
  }, [week, weekScreen, client, bounds.last, hasProfile])

  /* busy state from the blocks: progress line and live region */
  const [busyIds, setBusyIds] = useState<ReadonlySet<string>>(new Set())
  const busyNow = useRef(new Set<string>())
  const report = useCallback((id: string, busy: boolean) => {
    if (busyNow.current.has(id) === busy) return
    if (busy) busyNow.current.add(id)
    else busyNow.current.delete(id)
    setBusyIds(new Set(busyNow.current))
  }, [])
  const anyBusy = busyIds.size > 0

  // "Showing Week 49" once the new week's data is on screen (polite, never on first load).
  const label = week ? weekShort(week) : ''
  const [announcement, setAnnouncement] = useState('')
  const announced = useRef(label)
  useEffect(() => {
    if (!label || label === announced.current) return
    const timer = setTimeout(() => {
      if (busyNow.current.size === 0) {
        announced.current = label
        setAnnouncement(`Showing ${label}`)
      }
    }, 50)
    return () => clearTimeout(timer)
  }, [label, anyBusy])

  useScrollMemory(location.pathname)

  const weekState: WeekState | null = useMemo(() => (week ? { week, today, bounds, setWeek, busy: anyBusy } : null), [week, today, bounds, setWeek, anyBusy])
  const counts = todayQuery.data?.profile ? todayQuery.data.badges : null
  const progressCount = counts?.progress ?? 0
  const workoutsCount = counts?.workouts ?? 0
  const frame = useMemo<FrameState>(() => ({ linkFor, badges: { progress: progressCount, workouts: workoutsCount } }), [linkFor, progressCount, workoutsCount])

  if (profile.data && profile.data.profile === null) {
    const next = `${location.pathname}${location.search}`
    return <Navigate to={`/fitness/setup?next=${encodeURIComponent(next)}`} replace />
  }

  const S = screens

  return (
    <BusyContext.Provider value={report}>
      <WeekContext.Provider value={weekState}>
        <FrameContext.Provider value={frame}>
        <div className="flex flex-col text-body text-fg" data-testid="fitness-frame">
            <Routes>
              <Route index element={<S.today />} />
              <Route path="meals" element={<S.meals />} />
              <Route path="meals/recipes" element={<S.recipes />} />
              <Route path="meals/recipes/:id" element={<S.recipe />} />
              <Route path="shopping" element={<S.shopping />} />
              <Route path="workouts" element={<S.workouts />} />
              <Route path="workouts/session/:id" element={<S.logger />} />
              <Route path="workouts/exercises/:id" element={<S.exercise />} />
              <Route path="progress" element={<S.progress />} />
              <Route path="profile" element={<S.profile />} />
              <Route path="*" element={<NotFound />} />
            </Routes>
          <p aria-live="polite" className="sr-only" data-testid="week-live">
            {announcement}
          </p>
        </div>
        </FrameContext.Provider>
      </WeekContext.Provider>
    </BusyContext.Provider>
  )
}
