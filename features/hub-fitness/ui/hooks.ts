// Data access for the Fitness UI. Nothing polls: queries load on mount and after a user action.
//
// Motion rules:
// - M2: week-, shop-, day- and range-keyed queries keep the previous data while the next loads.
// - M5: data is fresh for 60 s; the next week's plan and today's session are prefetched.
// - M6: small edits change the cache first and roll back on error (`useOptimistic`).
// - M7: a save refreshes only the queries it can change (`REFRESH`), in the background.
// - F3: shopping ticks and logged sets go through the offline queue instead (queue.ts).
import { ApiError, api } from '@homehub/sdk'
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
  type Query,
  type QueryClient,
  type QueryKey,
} from '@tanstack/react-query'
import { useRef } from 'react'
import type {
  DeviceActivity,
  Alternative,
  Credits,
  EmailScreen,
  ExerciseAlternative,
  ExerciseDetail,
  ExerciseHistory,
  FinishSummary,
  GroupChat,
  GroupMe,
  GroupMember,
  GroupOut,
  Insights,
  LinkCode,
  Meta,
  Notify,
  NotifyEmail,
  NotifyIn,
  OwnPrice,
  Plan,
  PlanEntry,
  PlanOut,
  Preview,
  Profile,
  ProfileIn,
  ProgramOut,
  ProgressOut,
  RecipeDetail,
  RecipeList,
  RememberedSwap,
  ShoppingOut,
  Slot,
  Suggestions,
  TargetHistory,
  TargetsOut,
  TodayData,
  TodayOut,
  TomorrowPreview,
  Watch,
  Workout,
  WorkoutList,
  WorkoutPlan,
  WorkoutWeek,
  Weights,
} from './types'
import { hasPlan } from './types'

export const BASE = '/api/fitness'
export const FRESH = 60_000

type Q = Record<string, string | number | boolean | undefined> | undefined

const quiet = { refetchOnWindowFocus: false, refetchOnReconnect: false, retry: false } as const

/** The same key and fetcher as the SDK's `useApi`, so prefetches and hooks share one cache entry. */
export function apiQuery<T>(name: string, query?: Q) {
  const path = `${BASE}/${name}`
  const clean = query ? (Object.fromEntries(Object.entries(query).filter(([, v]) => v !== undefined && v !== '')) as Q) : undefined
  const q = clean && Object.keys(clean).length ? clean : undefined
  return {
    queryKey: [path, q ?? null] as QueryKey,
    queryFn: ({ signal }: { signal: AbortSignal }) => api.get<T>(path, { query: q, signal }),
  }
}

/** A week-, day-, shop-, filter- or range-keyed query: the previous data stays while the next loads. */
function useKeyedQuery<T>(name: string, query: Q, enabled = true) {
  return useQuery<T, ApiError>({ ...apiQuery<T>(name, query), enabled, placeholderData: keepPreviousData, staleTime: FRESH, ...quiet })
}

/** A query that follows no key (profile, targets, program …). */
export function useFixedQuery<T>(name: string, query?: Q, enabled = true, staleTime = FRESH) {
  return useQuery<T, ApiError>({ ...apiQuery<T>(name, query), enabled, staleTime, ...quiet })
}

export function prefetch<T>(client: QueryClient, name: string, query?: Q) {
  return client.prefetchQuery({ ...apiQuery<T>(name, query), staleTime: FRESH, retry: false })
}

/* ----------------------------------------------------------------------- reads */

export const useProfile = () => useFixedQuery<{ profile: Profile | null }>('profile')
export const useMeta = () => useFixedQuery<Meta>('catalog/meta', undefined, true, 10 * 60_000)
export const useTargets = () => useFixedQuery<TargetsOut>('targets')
export const useTargetHistory = (enabled = true) => useFixedQuery<TargetHistory>('targets/history', undefined, enabled)

/** Today (or a past day for late logging). Without a date the key is shared with the frame's badges. */
export const useToday = (date?: string) => useKeyedQuery<TodayOut>('today', date ? { date } : undefined)

export const usePlan = (week: string, enabled = true) => useKeyedQuery<PlanOut>(`plans/${week}`, undefined, enabled)

export const useAlternatives = (week: string, date: string, slot: Slot, enabled = true) =>
  useFixedQuery<{ items: Alternative[] }>(`plans/${week}/entries/${date}/${slot}/alternatives`, { limit: 8 }, enabled)

export const useRecipes = (query: Q) => useKeyedQuery<RecipeList>('recipes', query)
export const useRecipe = (id: string, query: Q) => useFixedQuery<RecipeDetail>(`recipes/${id}`, query)

export const useShopping = (week: string, query: Q) => useKeyedQuery<ShoppingOut>(`shopping/${week}`, query)
export const usePrices = (enabled = true) => useFixedQuery<{ items: OwnPrice[] }>('prices', undefined, enabled)

export const useProgram = () => useFixedQuery<ProgramOut>('program')
export const useWorkoutPlan = (date?: string, enabled = true) => useKeyedQuery<WorkoutPlan>('workouts/plan', date ? { date } : undefined, enabled)
export const useWorkoutWeek = (week?: string) => useKeyedQuery<WorkoutWeek>('workouts/week', week ? { week } : undefined)
export const useWorkouts = (from?: string, to?: string) => useFixedQuery<WorkoutList>('workouts', { from, to })
export const useWorkout = (id: number) => useFixedQuery<Workout>(`workouts/${id}`, undefined, id > 0, 0)
export const useExerciseAlternatives = (workoutId: number, weId: number, enabled: boolean) =>
  useFixedQuery<{ items: ExerciseAlternative[] }>(`workouts/${workoutId}/exercises/${weId}/alternatives`, undefined, enabled)
export const useExercise = (id: string) => useFixedQuery<ExerciseDetail>(`exercises/${id}`)
export const useExerciseHistory = (id: string, range: string, enabled = true) =>
  useKeyedQuery<ExerciseHistory>(`exercises/${id}/history`, { range }, enabled)

export const useProgress = (range: string) => useKeyedQuery<ProgressOut>('progress', { range })
export const useSuggestions = () => useFixedQuery<Suggestions>('suggestions')
export const useWeights = (enabled = true) => useFixedQuery<Weights>('weights', undefined, enabled)
/** Strength of the main lifts, sets per muscle over 8 weeks, weeks as planned, effort. */
export const useInsights = () => useFixedQuery<Insights>('progress/insights', { weeks: 8 })
/** The pictures' credits (CC BY-SA 4.0 rows); loaded only when the credits dialog opens. */
export const useCredits = (enabled: boolean) => useFixedQuery<Credits>('catalog/credits', undefined, enabled, 10 * 60_000)
/** Tomorrow's session as the evening preview shows it (the "Tomorrow" line, 3.8). */
export const useTomorrow = (enabled = true) => useFixedQuery<TomorrowPreview>('workouts/preview', undefined, enabled)
export const useNotify = () => useFixedQuery<Notify>('notify')
export const useNotifyEmail = (enabled = true) => useFixedQuery<NotifyEmail>('notify/email', undefined, enabled)
export const useSwaps = () => useFixedQuery<{ items: RememberedSwap[] }>('exercise-swaps')
export const useWatch = (enabled = true) => useFixedQuery<Watch>('devices/watch', undefined, enabled)

export const useIngredients = (q: string) =>
  useFixedQuery<{ items: { id: string; name_lt: string; name_en: string; groups: string[] }[] }>('catalog/ingredients', { q }, q.trim().length > 0)

/* --------------------------------------------------------- refresh and rollback */

/** What each kind of edit can change. Paths are prefixes under /api/fitness. */
export const REFRESH = {
  log: ['today', 'plans', 'progress'],
  weight: ['today', 'weights', 'progress', 'profile', 'suggestions'],
  plan: ['plans', 'shopping', 'today'],
  price: ['shopping', 'plans', 'prices', 'recipes'],
  pantry: ['shopping', 'plans'],
  shopPrefs: ['shopping', 'plans'], // the week's shop prices the Meals summary too
  profile: ['profile', 'targets', 'plans', 'today', 'progress', 'recipes', 'program', 'suggestions'],
  program: ['program', 'workouts', 'today', 'exercises', 'exercise-swaps'],
  session: ['workouts'],
  finish: ['workouts', 'today', 'progress', 'program', 'exercises', 'suggestions'],
  suggestion: ['suggestions', 'today', 'progress', 'targets', 'profile', 'plans', 'workouts', 'program'],
  exercisePrefs: ['exercises', 'workouts'],
  // The Telegram group card. `group$` is the owner's overview only, not `group/me`.
  member: ['group$'],
  chatPrefs: ['group$'],
  link: ['group', 'notify'], // the code dialog closed: a link done in Telegram shows at once
  // Profile › Notifications. `notify$` is the choices only; `notify` also the email.
  notify: ['notify$'],
  email: ['notify'],
  swap: ['exercise-swaps', 'program'],
  // A watch file or its match changes the session, the activity list and the effort minutes.
  watch: ['workouts', 'devices', 'progress/insights'],
  rpe: ['progress/insights'],
  emailRequest: ['group$'],
} as const

/** Paths under each name; a name ending in `$` matches only its own path, nothing below it. */
function under(names: readonly string[]) {
  const exact = names.filter((n) => n.endsWith('$')).map((n) => `${BASE}/${n.slice(0, -1)}`)
  const paths = names.filter((n) => !n.endsWith('$')).map((n) => `${BASE}/${n}`)
  return (q: Query) => {
    const key = q.queryKey[0]
    return typeof key === 'string' && (exact.includes(key) || paths.some((p) => key === p || key.startsWith(`${p}/`) || key.startsWith(`${p}?`)))
  }
}

/** Background refetch of the given paths; data stays on screen while it runs. */
export function refresh(client: QueryClient, names: readonly string[]) {
  return client.invalidateQueries({ predicate: under(names) })
}

type Snapshot = [QueryKey, unknown][]

/** Updates every cached query under `name`; `change` returns undefined to leave one alone. */
export function updateAll<T>(client: QueryClient, name: string, change: (data: T, key: QueryKey) => T | undefined) {
  for (const [key, data] of client.getQueriesData<T>({ predicate: under([name]) })) {
    if (data === undefined) continue
    const next = change(data, key)
    if (next !== undefined) client.setQueryData(key, next)
  }
}

/**
 * A mutation that changes the cache before the request. `touch` lists the paths whose cached
 * data `apply` may change: they are snapshotted, and restored exactly if the request fails.
 * After it settles, `refreshes` are refetched in the background.
 */
export function useOptimistic<TVars, TData = unknown>({
  mutationFn,
  touch,
  apply,
  refreshes,
  onSuccess,
}: {
  mutationFn: (vars: TVars) => Promise<TData>
  touch: readonly string[]
  apply: (client: QueryClient, vars: TVars) => void
  refreshes: readonly string[]
  onSuccess?: (client: QueryClient, data: TData, vars: TVars) => void
}) {
  const client = useQueryClient()
  return useMutation<TData, ApiError, TVars, Snapshot>({
    mutationFn,
    onMutate: async (vars) => {
      const filter = { predicate: under(touch) }
      await client.cancelQueries(filter)
      const snapshot = client.getQueriesData(filter)
      apply(client, vars)
      return snapshot
    },
    onError: (_error, _vars, snapshot) => {
      for (const [key, data] of snapshot ?? []) client.setQueryData(key, data)
    },
    onSuccess: (data, vars) => onSuccess?.(client, data, vars),
    onSettled: () => refresh(client, refreshes),
  })
}

/** A plain mutation that refreshes the given paths after success. */
export function useSave<TVars, TData = unknown>(mutationFn: (vars: TVars) => Promise<TData>, refreshes: readonly string[]) {
  const client = useQueryClient()
  return useMutation<TData, ApiError, TVars>({ mutationFn, onSuccess: () => refresh(client, refreshes) })
}

/* ------------------------------------------------------------------ meal logs */

export type LogChange =
  | { date: string; slot: Slot; status: 'eaten' | 'skipped'; kcal: number; protein_g: number }
  | { date: string; slot: Slot; status: 'other'; kcal: number; protein_g: number; label?: string }
  | { date: string; slot: Slot; status: 'planned' }

/** The day's eaten totals after a slot's log changes (the hero updates before the server answers). */
function withLog(today: TodayData, change: LogChange): TodayData {
  const meals = today.meals.map((m) => {
    if (m.slot !== change.slot) return m
    if (change.status === 'planned') return { ...m, status: 'planned' as const, log: null }
    if (change.status === 'skipped') return { ...m, status: 'skipped' as const, log: { kcal: 0, protein_g: 0, label: null } }
    if (change.status === 'other')
      return { ...m, status: 'other' as const, log: { kcal: change.kcal, protein_g: change.protein_g, label: change.label ?? null } }
    return { ...m, status: 'eaten' as const, log: { kcal: m.kcal, protein_g: m.protein_g, label: null } }
  })
  const before = today.meals.find((m) => m.slot === change.slot)
  const was = before?.log ? { kcal: before.log.kcal, protein: before.log.protein_g ?? 0 } : { kcal: 0, protein: 0 }
  const after = meals.find((m) => m.slot === change.slot)
  const now = after?.log ? { kcal: after.log.kcal, protein: after.log.protein_g ?? 0 } : { kcal: 0, protein: 0 }
  return {
    ...today,
    meals,
    eaten: {
      ...today.eaten,
      kcal: today.eaten.kcal - was.kcal + now.kcal,
      protein_g: today.eaten.protein_g - was.protein + now.protein,
    },
  }
}

function withPlanLog(plan: Plan, change: LogChange): Plan {
  let touched = false
  const days = plan.days.map((d) => {
    if (d.date !== change.date) return d
    let kcal = d.kcal
    let protein = d.protein_g
    const entries = d.entries.map((e) => {
      if (e.slot !== change.slot) return e
      touched = true
      const old = e.log ? { kcal: e.log.kcal, protein: e.log.protein_g ?? 0 } : { kcal: e.kcal, protein: e.protein_g }
      let log: PlanEntry['log'] = null
      if (change.status === 'eaten') log = { status: 'eaten', kcal: e.kcal, protein_g: e.protein_g }
      else if (change.status === 'skipped') log = { status: 'skipped', kcal: 0, protein_g: 0 }
      else if (change.status === 'other') log = { status: 'other', kcal: change.kcal, protein_g: change.protein_g }
      const neu = log ? { kcal: log.kcal, protein: log.protein_g ?? 0 } : { kcal: e.kcal, protein: e.protein_g }
      kcal += neu.kcal - old.kcal
      protein += neu.protein - old.protein
      return { ...e, log }
    })
    return { ...d, entries, kcal, protein_g: protein }
  })
  return touched ? { ...plan, days } : plan
}

/** Ate it / Skipped / Something else / back to planned (optimistic, rolls back on error). */
export function useLogMeal() {
  return useOptimistic<LogChange>({
    mutationFn: (c) =>
      c.status === 'planned'
        ? api.delete(`${BASE}/logs/${c.date}/${c.slot}`)
        : api.put(`${BASE}/logs/${c.date}/${c.slot}`, {
            status: c.status,
            ...(c.status === 'other' ? { kcal: c.kcal, protein_g: c.protein_g, label: c.label || null } : {}),
            client_id: `log-${c.date}-${c.slot}-${Date.now()}`,
            client_ts: Date.now(),
          }),
    touch: ['today', 'plans'],
    apply: (client, c) => {
      updateAll<TodayOut>(client, 'today', (t) => (t.profile && t.date === c.date ? withLog(t, c) : undefined))
      updateAll<PlanOut>(client, 'plans', (p) => (hasPlan(p) ? withPlanLog(p, c) : undefined))
    },
    refreshes: REFRESH.log,
  })
}

export function useAddExtra(date: string) {
  return useOptimistic<{ kcal: number; protein_g: number | null; label: string | null }>({
    mutationFn: (b) => api.post(`${BASE}/logs/${date}/extras`, { ...b, client_id: `extra-${Date.now()}`, client_ts: Date.now() }),
    touch: ['today'],
    apply: (client, b) =>
      updateAll<TodayOut>(client, 'today', (t) =>
        t.profile && t.date === date
          ? {
              ...t,
              extras: [
                ...t.extras,
                {
                  id: -Date.now(),
                  date,
                  slot: null,
                  slot_label: 'Extra',
                  status: 'extra',
                  recipe_id: null,
                  portion: null,
                  kcal: b.kcal,
                  protein_g: b.protein_g,
                  fat_g: null,
                  carbs_g: null,
                  label: b.label,
                  logged_at: '',
                },
              ],
              eaten: { ...t.eaten, kcal: t.eaten.kcal + b.kcal, protein_g: t.eaten.protein_g + (b.protein_g ?? 0) },
            }
          : undefined,
      ),
    refreshes: REFRESH.log,
  })
}

export function useDeleteExtra(date: string) {
  return useOptimistic<{ id: number; kcal: number; protein_g: number | null }>({
    mutationFn: ({ id }) => api.delete(`${BASE}/logs/${date}/extras/${id}`),
    touch: ['today'],
    apply: (client, x) =>
      updateAll<TodayOut>(client, 'today', (t) =>
        t.profile && t.date === date
          ? {
              ...t,
              extras: t.extras.filter((e) => e.id !== x.id),
              eaten: { ...t.eaten, kcal: t.eaten.kcal - x.kcal, protein_g: t.eaten.protein_g - (x.protein_g ?? 0) },
            }
          : undefined,
      ),
    refreshes: REFRESH.log,
  })
}

/* ---------------------------------------------------------------------- weight */

export function useSaveWeight() {
  return useOptimistic<{ date: string; kg: number }>({
    mutationFn: ({ date, kg }) => api.put(`${BASE}/weights/${date}`, { kg }),
    touch: ['today', 'weights'],
    apply: (client, { date, kg }) => {
      updateAll<TodayOut>(client, 'today', (t) =>
        t.profile && t.date === date ? { ...t, weight: { ...t.weight, today_kg: kg, last_kg: kg, last_date: date } } : undefined,
      )
      updateAll<Weights>(client, 'weights', (w) => {
        const items = w.items.some((i) => i.date === date)
          ? w.items.map((i) => (i.date === date ? { ...i, kg } : i))
          : [...w.items, { date, kg, trend_kg: kg }].sort((a, b) => a.date.localeCompare(b.date))
        return { ...w, items }
      })
    },
    refreshes: REFRESH.weight,
  })
}

export function useDeleteWeight() {
  return useOptimistic<string>({
    mutationFn: (date) => api.delete(`${BASE}/weights/${date}`),
    touch: ['weights'],
    apply: (client, date) => updateAll<Weights>(client, 'weights', (w) => ({ ...w, items: w.items.filter((i) => i.date !== date) })),
    refreshes: REFRESH.weight,
  })
}

/* ----------------------------------------------------------------------- plans */

/** Generate or regenerate a week (not optimistic: the old plan stays until the new one lands). */
export function useGenerate(week: string) {
  const client = useQueryClient()
  return useMutation<Plan, ApiError, { allow_repeats?: boolean } | void>({
    mutationFn: (body) => api.post<Plan>(`${BASE}/plans/${week}/generate`, body ?? {}),
    onSuccess: (plan) => {
      client.setQueryData(apiQuery(`plans/${week}`).queryKey, plan)
      void refresh(client, ['shopping', 'today', 'plans/' + week + '/entries'])
    },
  })
}

export function useUndoPlan(week: string) {
  const client = useQueryClient()
  return useMutation<Plan, ApiError, number>({
    mutationFn: (version) => api.post<Plan>(`${BASE}/plans/${week}/undo`, { plan_version: version }),
    onSuccess: (plan) => {
      client.setQueryData(apiQuery(`plans/${week}`).queryKey, plan)
      void refresh(client, ['shopping', 'today'])
    },
  })
}

export type EntryPatch = {
  date: string
  slot: Slot
  recipe_id?: string
  portion?: number
  locked?: boolean
  cook_fresh?: true
  /** Shown at once for a swap, before the server answers. */
  preview?: { short_en: string; kcal: number; protein_g: number }
}

/** The cached plan with one entry changed (swap, portion, lock), day totals moved by the difference. */
export function patchPlan(plan: Plan, p: EntryPatch): Plan {
  const days = plan.days.map((d) => {
    if (d.date !== p.date) return d
    let dk = 0
    let dp = 0
    const entries = d.entries.map((e) => {
      if (e.slot !== p.slot) return e
      const next: PlanEntry = { ...e }
      if (p.locked !== undefined) next.locked = p.locked
      if (p.portion !== undefined && p.recipe_id === undefined) {
        const f = e.portion > 0 ? p.portion / e.portion : 1
        next.portion = p.portion
        next.cook_portions = e.cook_portions - e.portion + p.portion
        next.kcal = Math.round(e.kcal * f)
        next.protein_g = Math.round(e.protein_g * f)
      }
      if (p.recipe_id !== undefined) {
        next.recipe_id = p.recipe_id
        if (p.portion !== undefined) next.portion = p.portion
        if (p.preview) {
          next.short_en = p.preview.short_en
          next.kcal = p.preview.kcal
          next.protein_g = p.preview.protein_g
        }
      }
      if (!e.log) {
        dk += next.kcal - e.kcal
        dp += next.protein_g - e.protein_g
      }
      return next
    })
    return { ...d, entries, kcal: d.kcal + dk, protein_g: d.protein_g + dp }
  })
  return { ...plan, days }
}

/**
 * Edits to one plan go out one at a time, in order. `plan_version` guards against a
 * regenerate in between: on 409 `plan_changed` the plan is fetched again and the edit retried once.
 */
export function usePatchEntry(week: string) {
  const chain = useRef<Promise<unknown>>(Promise.resolve())
  const client = useQueryClient()
  const key = apiQuery(`plans/${week}`).queryKey
  const send = async (p: EntryPatch, retried = false): Promise<Plan> => {
    const current = client.getQueryData<PlanOut>(key)
    const version = hasPlan(current) ? current.version : 0
    const body = {
      plan_version: version,
      ...(p.recipe_id !== undefined ? { recipe_id: p.recipe_id } : {}),
      ...(p.portion !== undefined ? { portion: p.portion } : {}),
      ...(p.locked !== undefined ? { locked: p.locked } : {}),
      ...(p.cook_fresh ? { cook_fresh: true } : {}),
    }
    try {
      return await api.patch<Plan>(`${BASE}/plans/${week}/entries/${p.date}/${p.slot}`, body)
    } catch (e) {
      const code = (e as ApiError).detail as { code?: string } | undefined
      if (!retried && (e as ApiError).status === 409 && code?.code === 'plan_changed') {
        await client.fetchQuery({ ...apiQuery<PlanOut>(`plans/${week}`), staleTime: 0 })
        return send(p, true)
      }
      throw e
    }
  }
  return useOptimistic<EntryPatch, Plan>({
    mutationFn: (p) => {
      const run = chain.current.then(
        () => send(p),
        () => send(p),
      )
      chain.current = run.catch(() => undefined)
      return run
    },
    touch: [`plans/${week}`, 'today'],
    apply: (c, p) => {
      c.setQueryData<PlanOut>(key, (plan) => (hasPlan(plan) ? patchPlan(plan, p) : plan))
      if (p.recipe_id !== undefined && p.preview) {
        const preview = p.preview
        updateAll<TodayOut>(c, 'today', (t) =>
          t.profile && t.date === p.date
            ? {
                ...t,
                meals: t.meals.map((m) =>
                  m.slot === p.slot ? { ...m, recipe_id: p.recipe_id as string, short_en: preview.short_en, kcal: preview.kcal, protein_g: preview.protein_g, portion: p.portion ?? m.portion } : m,
                ),
              }
            : undefined,
        )
      }
    },
    onSuccess: (c, plan) => c.setQueryData(key, plan),
    refreshes: ['shopping', 'today', `plans/${week}/entries`],
  })
}

/* --------------------------------------------------------- shopping and prices */

export function useShopPrefs(week: string) {
  return useSave<{ shop_id?: string; days?: number[] }>((b) => api.put(`${BASE}/shopping/${week}/prefs`, b), REFRESH.shopPrefs)
}

export function usePantry(week: string) {
  return useOptimistic<{ ingredient_id: string; at_home: boolean }>({
    mutationFn: (b) => api.put(`${BASE}/shopping/${week}/items/${b.ingredient_id}`, { at_home: b.at_home, client_ts: Date.now() }),
    touch: [`shopping/${week}`],
    apply: (client, b) =>
      updateAll<ShoppingOut>(client, `shopping/${week}`, (s) => {
        let delta = 0
        const sections = s.sections.map((sec) => ({
          ...sec,
          items: sec.items.map((i) => {
            if (i.ingredient_id !== b.ingredient_id || i.at_home === b.at_home) return i
            delta += b.at_home ? -i.price_eur : i.price_eur
            return { ...i, at_home: b.at_home }
          }),
        }))
        const atHome = s.at_home.map((i) => {
          if (i.ingredient_id !== b.ingredient_id || i.at_home === b.at_home) return i
          delta += b.at_home ? -i.price_eur : i.price_eur
          return { ...i, at_home: b.at_home }
        })
        const n = b.at_home ? 1 : -1
        return {
          ...s,
          sections,
          at_home: atHome,
          totals: { ...s.totals, to_buy_eur: Math.round((s.totals.to_buy_eur + delta) * 100) / 100, at_home: Math.max(0, s.totals.at_home + n) },
          shops: s.shops.map((sh) => (sh.shop_id === s.shop_id ? { ...sh, total_eur: Math.round((sh.total_eur + delta) * 100) / 100 } : sh)),
        }
      }),
    refreshes: REFRESH.pantry,
  })
}

export function useBuyStaple(week: string) {
  return useOptimistic<{ ingredient_id: string; buy_staple: boolean }>({
    mutationFn: (b) => api.put(`${BASE}/shopping/${week}/items/${b.ingredient_id}`, { buy_staple: b.buy_staple, client_ts: Date.now() }),
    touch: [`shopping/${week}`],
    apply: (client, b) =>
      updateAll<ShoppingOut>(client, `shopping/${week}`, (s) => ({
        ...s,
        cupboard: s.cupboard.map((c) => (c.ingredient_id === b.ingredient_id ? { ...c, buy_staple: b.buy_staple } : c)),
      })),
    refreshes: REFRESH.pantry,
  })
}

export type PriceChange = {
  ingredient_id: string
  shop_id: string | null
  price_eur: number
  amount: number
  unit: 'g' | 'ml' | 'pcs'
  /** The day the price was seen; an Undo puts a removed price back with its own date. */
  observed_on?: string
}

/** "Set my price": the row loses its "≈" and the totals move at once; rolls back on error. */
export function useSetPrice(week?: string) {
  return useOptimistic<PriceChange, OwnPrice>({
    mutationFn: ({ ingredient_id, ...b }) => api.put<OwnPrice>(`${BASE}/prices/${ingredient_id}`, b),
    touch: ['shopping', 'prices'],
    apply: (client, p) => {
      const perUnit = p.unit === 'pcs' ? p.price_eur / p.amount : (p.price_eur / p.amount) * 1000
      updateAll<ShoppingOut>(client, 'shopping', (s, key) => {
        if (week && !String(key[0]).endsWith(`/shopping/${week}`)) return undefined
        if (p.shop_id !== null && s.shop_id !== p.shop_id) return undefined
        let delta = 0
        const reprice = (i: ShoppingOut['sections'][number]['items'][number]) => {
          if (i.ingredient_id !== p.ingredient_id) return i
          const amount = i.unit === 'pcs' ? i.bought : i.bought / 1000
          const price = Math.round(perUnit * amount * 100) / 100
          if (!i.at_home) delta += price - i.price_eur
          return { ...i, price_eur: price, unit_price_eur: perUnit, price_source: 'owner' as const }
        }
        const sections = s.sections.map((sec) => ({ ...sec, items: sec.items.map(reprice) }))
        const round = (x: number) => Math.round(x * 100) / 100
        return {
          ...s,
          sections,
          totals: { ...s.totals, to_buy_eur: round(s.totals.to_buy_eur + delta) },
          shops: s.shops.map((sh) => (sh.shop_id === s.shop_id ? { ...sh, total_eur: round(sh.total_eur + delta) } : sh)),
        }
      })
    },
    refreshes: REFRESH.price,
  })
}

export function useDeletePrice() {
  return useOptimistic<{ ingredient_id: string; shop_id: string | null }>({
    mutationFn: ({ ingredient_id, shop_id }) => api.delete(`${BASE}/prices/${ingredient_id}`, { query: { shop_id: shop_id ?? undefined } }),
    touch: ['prices'],
    apply: (client, p) =>
      updateAll<{ items: OwnPrice[] }>(client, 'prices', (d) => ({
        items: d.items.filter((i) => !(i.ingredient_id === p.ingredient_id && i.shop_id === p.shop_id)),
      })),
    refreshes: REFRESH.price,
  })
}

export function useAvailability() {
  return useSave<{ ingredient_id: string; shop_id: string; available: boolean }>(
    ({ ingredient_id, shop_id, available }) => api.put(`${BASE}/availability/${ingredient_id}/${shop_id}`, { available }),
    REFRESH.price,
  )
}

/* --------------------------------------------------------------------- profile */

export function useSetup() {
  const client = useQueryClient()
  return useMutation<{ profile: Profile }, ApiError, ProfileIn>({
    mutationFn: (body) => api.post(`${BASE}/setup`, body),
    onSuccess: async (data) => {
      client.setQueryData(apiQuery('profile').queryKey, { profile: data.profile })
      await refresh(client, REFRESH.profile)
    },
  })
}

export type ProfileSaved = { profile: Profile; target_changed: boolean; program_outdated: boolean }

export function useSaveProfile() {
  const client = useQueryClient()
  return useMutation<ProfileSaved, ApiError, ProfileIn>({
    mutationFn: (body) => api.put(`${BASE}/profile`, body),
    onSuccess: async (data) => {
      client.setQueryData(apiQuery('profile').queryKey, { profile: data.profile })
      await refresh(client, REFRESH.profile)
    },
  })
}

/** Switches (screen on, vibrate, cook once eat twice): optimistic, roll back on error. */
export function useProfileSwitch() {
  return useOptimistic<{ body: ProfileIn; field: 'wake_lock' | 'vibrate' | 'meal_prep'; value: boolean }>({
    mutationFn: ({ body }) => api.put(`${BASE}/profile`, body),
    touch: ['profile'],
    apply: (client, { field, value }) =>
      updateAll<{ profile: Profile | null }>(client, 'profile', (d, key) =>
        key[0] === `${BASE}/profile` && d.profile ? { profile: { ...d.profile, [field]: value } } : undefined,
      ),
    refreshes: ['profile'],
  })
}

export function usePreview() {
  return useMutation<Preview, ApiError, ProfileIn>({ mutationFn: (body) => api.post(`${BASE}/profile/preview`, body) })
}

/** Only the fields `PUT /profile` takes. */
export function profileIn(p: Profile | ProfileIn): ProfileIn {
  return {
    sex: p.sex,
    birth_year: p.birth_year,
    height_cm: p.height_cm,
    weight_kg: p.weight_kg,
    activity: p.activity,
    goal: p.goal,
    pace: p.pace,
    training_days: p.training_days,
    training_weekdays: p.training_weekdays,
    session_min: p.session_min,
    experience: p.experience,
    equipment: p.equipment,
    diet: p.diet,
    exclude_groups: p.exclude_groups,
    exclude_ingredients: p.exclude_ingredients,
    max_cook_min: p.max_cook_min,
    meals_per_day: p.meals_per_day,
    weekly_budget_eur: p.weekly_budget_eur,
    shops: p.shops,
    protein_g_per_kg: p.protein_g_per_kg,
    meal_prep: p.meal_prep,
    wake_lock: p.wake_lock,
    vibrate: p.vibrate,
  }
}

/* -------------------------------------------------------------------- workouts */

export function useGenerateProgram() {
  return useSave<{ starts_on?: string }>((b) => api.post(`${BASE}/program/generate`, b), REFRESH.program)
}

export function usePatchSlot() {
  return useOptimistic<{ slot_id: number; exercise_id?: string; sets?: number; name_en?: string }>({
    mutationFn: ({ slot_id, exercise_id, sets }) => api.patch(`${BASE}/program/slots/${slot_id}`, { exercise_id, sets }),
    touch: ['program'],
    apply: (client, p) =>
      updateAll<ProgramOut>(client, 'program', (d) =>
        d.program
          ? {
              ...d,
              program: {
                ...d.program,
                days: d.program.days.map((day) => ({
                  ...day,
                  slots: day.slots.map((s) =>
                    s.id === p.slot_id
                      ? { ...s, ...(p.sets !== undefined ? { sets: p.sets } : {}), ...(p.exercise_id ? { exercise_id: p.exercise_id, name_en: p.name_en ?? s.name_en } : {}) }
                      : s,
                  ),
                })),
              },
            }
          : undefined,
      ),
    refreshes: REFRESH.program,
  })
}

export function useStartWorkout() {
  const client = useQueryClient()
  return useMutation<Workout, ApiError, { date: string; program_day_id?: number; kind?: 'strength' | 'cardio'; client_id: string }>({
    mutationFn: (b) => api.post<Workout>(`${BASE}/workouts`, b),
    onSuccess: (w) => {
      client.setQueryData(apiQuery(`workouts/${w.id}`).queryKey, w)
      void refresh(client, ['today', 'workouts/plan', 'workouts/week'])
    },
  })
}

export function useFinishWorkout(id: number) {
  const client = useQueryClient()
  return useMutation<{ workout: Workout; summary: FinishSummary }, ApiError, { rpe: number | null } | void>({
    // "How hard was it?" is optional: no answer sends nothing.
    mutationFn: (b) => api.post(`${BASE}/workouts/${id}/finish`, b?.rpe ? { rpe: b.rpe } : {}),
    onSuccess: (data) => {
      client.setQueryData(apiQuery(`workouts/${id}`).queryKey, data.workout)
      void refresh(client, [...REFRESH.finish.filter((n) => n !== 'workouts'), 'workouts/plan', 'workouts/week'])
      void client.invalidateQueries({ queryKey: [`${BASE}/workouts`, null] })
    },
  })
}

export function useWorkoutEdit(id: number) {
  const client = useQueryClient()
  const key = apiQuery(`workouts/${id}`).queryKey
  const done = (w: Workout) => {
    client.setQueryData(key, w)
    void refresh(client, ['today', 'workouts/plan', 'workouts/week'])
  }
  const swap = useMutation<Workout, ApiError, { weId: number; exercise_id: string; scope: 'today' | 'program' }>({
    mutationFn: (b) => api.post<Workout>(`${BASE}/workouts/${id}/exercises/${b.weId}/swap`, { exercise_id: b.exercise_id, scope: b.scope }),
    onSuccess: (w, b) => {
      done(w)
      if (b.scope === 'program') void refresh(client, ['program', 'exercise-swaps'])
    },
  })
  const remove = useMutation<Workout, ApiError, number>({
    mutationFn: (weId) => api.delete<Workout>(`${BASE}/workouts/${id}/exercises/${weId}`),
    onSuccess: done,
  })
  const note = useMutation<Workout, ApiError, { weId: number; note: string }>({
    mutationFn: (b) => api.patch<Workout>(`${BASE}/workouts/${id}/exercises/${b.weId}`, { note: b.note }),
    onSuccess: done,
  })
  return { swap, remove, note }
}

export function useExercisePrefs(id: string) {
  return useOptimistic<{ step_kg: number | null; rep_lo: number | null; rep_hi: number | null; rest_s: number | null }>({
    mutationFn: (b) => api.put(`${BASE}/exercises/${id}/prefs`, b),
    touch: [`exercises/${id}`],
    apply: (client, b) =>
      updateAll<ExerciseDetail>(client, `exercises/${id}`, (d, key) => (key[0] === `${BASE}/exercises/${id}` ? { ...d, prefs: b } : undefined)),
    refreshes: REFRESH.exercisePrefs,
  })
}

/* ----------------------------------------------------------------- suggestions */

export function useApplySuggestion() {
  return useSave<number>((id) => api.post(`${BASE}/suggestions/${id}/apply`, {}), REFRESH.suggestion)
}

export function useDismissSuggestion() {
  return useOptimistic<number>({
    mutationFn: (id) => api.post(`${BASE}/suggestions/${id}/dismiss`, {}),
    touch: ['suggestions', 'today'],
    apply: (client, id) => {
      let kind: string | undefined
      updateAll<Suggestions>(client, 'suggestions', (d) => {
        kind = d.items.find((s) => s.id === id)?.kind ?? kind
        return { items: d.items.filter((s) => s.id !== id) }
      })
      updateAll<TodayOut>(client, 'today', (t) =>
        t.profile
          ? {
              ...t,
              badges: {
                progress: kind === 'kcal' ? Math.max(0, t.badges.progress - 1) : t.badges.progress,
                workouts: kind && kind !== 'kcal' ? Math.max(0, t.badges.workouts - 1) : t.badges.workouts,
              },
            }
          : undefined,
      )
    },
    refreshes: REFRESH.suggestion,
  })
}

/* ------------------------------------------------------------- Telegram group */

/** Who I am to the bot: linked or not, owner or not, and the bot's name once it has run. */
export const useGroupMe = () => useFixedQuery<GroupMe>('group/me')

/** The owner's panel: bot status, members, chats (names, status and dates only). */
export const useGroup = (enabled: boolean) => useFixedQuery<GroupOut>('group', undefined, enabled)

/** A new one-time link code; the server kills the user's earlier codes. */
export function useLinkCode() {
  return useMutation<LinkCode, ApiError, void>({ mutationFn: () => api.post<LinkCode>(`${BASE}/group/link-code`, {}) })
}

export type MemberAction = { id: number; action: 'approve' | 'decline' | 'remove' }

/** Approve, decline or remove: the row changes at once and comes back if the request fails. */
export function useMemberAction() {
  const withMembers = (client: QueryClient, change: (members: GroupMember[]) => GroupMember[]) =>
    updateAll<GroupOut>(client, 'group$', (g) => ({ ...g, members: change(g.members) }))
  return useOptimistic<MemberAction, GroupMember>({
    mutationFn: ({ id, action }) => api.post<GroupMember>(`${BASE}/group/members/${id}/${action}`, {}),
    touch: ['group$'],
    apply: (client, { id, action }) =>
      withMembers(client, (list) =>
        action === 'decline' ? list.filter((m) => m.id !== id) : list.map((m) => (m.id === id ? { ...m, status: action === 'approve' ? 'active' : 'removed' } : m)),
      ),
    // The server's row has the dates (approved, data goes …); a declined one comes back forgotten.
    onSuccess: (client, row, { id }) => withMembers(client, (list) => (row.status === 'forgotten' ? list.filter((m) => m.id !== id) : list.map((m) => (m.id === id ? row : m)))),
    refreshes: REFRESH.member,
  })
}

export type ChatPref = { chat_id: number; field: 'announce_prs' | 'weekly_summary'; value: boolean }

/** The per-chat switches (record announcements, weekly summary): optimistic, roll back on error. */
export function useChatPrefs() {
  return useOptimistic<ChatPref, GroupChat>({
    mutationFn: ({ chat_id, field, value }) => api.put<GroupChat>(`${BASE}/group/chats/${chat_id}`, { [field]: value }),
    touch: ['group$'],
    apply: (client, { chat_id, field, value }) =>
      updateAll<GroupOut>(client, 'group$', (g) => ({ ...g, chats: g.chats.map((c) => (c.chat_id === chat_id ? { ...c, [field]: value } : c)) })),
    refreshes: REFRESH.chatPrefs,
  })
}

/* ------------------------------------------------- how hard it was */

/** "How hard was it?" on a session after the fact: optimistic, rolls back on error. */
export function useSetRpe(id: number) {
  const key = apiQuery(`workouts/${id}`).queryKey
  return useOptimistic<number | null, Workout>({
    mutationFn: (rpe) => api.patch<Workout>(`${BASE}/workouts/${id}`, { rpe }),
    touch: [`workouts/${id}$`],
    apply: (client, rpe) => client.setQueryData<Workout>(key, (w) => (w ? { ...w, rpe } : w)),
    onSuccess: (client, w) => client.setQueryData(key, w),
    refreshes: REFRESH.rpe,
  })
}

/* ------------------------------------------------- notifications */

/** The cached choices, also where `GET /notify` keeps the email state. */
function withNotify(client: QueryClient, change: (n: Notify) => Notify) {
  updateAll<Notify>(client, 'notify$', change)
}

function withEmail(client: QueryClient, e: EmailScreen) {
  withNotify(client, (n) => ({ ...n, email: e }))
  updateAll<NotifyEmail>(client, 'notify/email', (x) => ({ ...x, ...e }))
}

/** Channel, time, zone, cards and the two Telegram switches: optimistic, roll back on error. */
export function useSaveNotify() {
  return useOptimistic<NotifyIn, Notify>({
    mutationFn: (b) => api.put<Notify>(`${BASE}/notify`, b),
    touch: ['notify$'],
    apply: (client, b) => withNotify(client, (n) => ({ ...n, ...b })),
    onSuccess: (client, n) => client.setQueryData(apiQuery('notify').queryKey, n),
    refreshes: REFRESH.notify,
  })
}

/** The address, and the version of the email text the member read (the server refuses an older one). */
export type EmailAsk = { address: string; version: string }

/** The member agrees to the email text and gives the address. Not optimistic: the server checks
 *  the address first; the answer holds the masked form only. */
export function useEmailAsk() {
  const client = useQueryClient()
  return useMutation<EmailScreen, ApiError, EmailAsk>({
    mutationFn: ({ address, version }) => api.put<EmailScreen>(`${BASE}/notify/email`, { address, consent: true, consent_version: version }),
    onSuccess: (e) => {
      withEmail(client, e)
      void refresh(client, REFRESH.email)
    },
  })
}

/** The 6-digit code from the mail, or a new one. */
export function useEmailCode() {
  const client = useQueryClient()
  const after = (e: EmailScreen) => {
    withEmail(client, e)
    void refresh(client, REFRESH.email)
  }
  const confirm = useMutation<EmailScreen, ApiError, string>({
    mutationFn: (code) => api.post<EmailScreen>(`${BASE}/notify/email/confirm`, { code }),
    onSuccess: after,
    // A wrong code counts on the server: the tries left change.
    onError: () => void refresh(client, REFRESH.email),
  })
  const again = useMutation<EmailScreen, ApiError, void>({ mutationFn: () => api.post<EmailScreen>(`${BASE}/notify/email/code`, {}), onSuccess: after })
  return { confirm, again }
}

/** "Remove my address": the row and the address go; a channel that needed mail falls back
 *  (email → off, both → Telegram), as the server does. Optimistic with rollback. */
export function useEmailRemove() {
  return useOptimistic<void, EmailScreen>({
    mutationFn: () => api.delete<EmailScreen>(`${BASE}/notify/email`),
    touch: ['notify'],
    apply: (client) => {
      withEmail(client, { state: 'none', label: 'none', masked: null })
      withNotify(client, (n) => ({ ...n, preview: n.preview === 'email' ? 'off' : n.preview === 'both' ? 'telegram' : n.preview }))
    },
    refreshes: REFRESH.email,
  })
}

/* ------------------------------------------------- remembered swaps */

/** Forget: the exercise is offered again; the program does not change by itself. */
export function useForgetSwap() {
  return useOptimistic<string>({
    mutationFn: (exerciseId) => api.delete(`${BASE}/exercise-swaps/${encodeURIComponent(exerciseId)}`),
    touch: ['exercise-swaps'],
    apply: (client, exerciseId) => updateAll<{ items: RememberedSwap[] }>(client, 'exercise-swaps', (d) => ({ items: d.items.filter((x) => x.exercise_id !== exerciseId) })),
    refreshes: REFRESH.swap,
  })
}

/* ------------------------------------------------- the owner's email approvals */

/** `stamp` is the request's own (from `email_requests`): the server refuses a newer request (409 `changed`). */
export type EmailDecision = { id: number; action: 'approve' | 'decline'; stamp: number }

/** Approve or decline a member's email (the masked address only): the row goes at once and comes
 *  back if the request fails. */
export function useEmailDecision() {
  return useOptimistic<EmailDecision>({
    mutationFn: ({ id, action, stamp }) => api.post(`${BASE}/group/members/${id}/email/${action}`, { stamp }),
    touch: ['group$'],
    apply: (client, { id }) => updateAll<GroupOut>(client, 'group$', (g) => ({ ...g, email_requests: (g.email_requests ?? []).filter((r) => r.member_id !== id) })),
    refreshes: REFRESH.emailRequest,
  })
}

/* ------------------------------------------------------- watch data */

/** The member's yes (or no) to keeping watch data. */
export function useSaveWatch() {
  const client = useQueryClient()
  return useMutation<Watch, ApiError, boolean>({
    mutationFn: (on) => api.put<Watch>(`${BASE}/devices/watch`, { on }),
    onSuccess: (w) => client.setQueryData(apiQuery('devices/watch').queryKey, w),
  })
}

/** The raw file as `application/octet-stream` (the only type the route takes).
 *  The SDK client sends JSON only, so this one call uses `fetch` with the same cookie. */
export async function uploadActivity(file: Blob): Promise<DeviceActivity> {
  let response: Response
  try {
    response = await fetch(`${BASE}/devices/activities`, {
      method: 'POST',
      headers: { Accept: 'application/json', 'Content-Type': 'application/octet-stream' },
      body: file,
      credentials: 'include',
    })
  } catch {
    throw new ApiError(0, 'Could not reach the server.')
  }
  const text = await response.text()
  let data: unknown
  try {
    data = text ? JSON.parse(text) : undefined
  } catch {
    data = undefined
  }
  if (response.ok) return data as DeviceActivity
  const detail = typeof data === 'object' && data !== null && 'detail' in data ? (data as { detail: unknown }).detail : data
  throw new ApiError(response.status, `Request failed (${response.status})`, detail)
}

export function useUploadActivity() {
  const client = useQueryClient()
  return useMutation<DeviceActivity, ApiError, Blob>({ mutationFn: uploadActivity, onSuccess: () => void refresh(client, REFRESH.watch) })
}

/** The watch block's two actions on a session: "Not this session" and Delete. The block goes at
 *  once and comes back if the request fails. */
export function useActivityAction(workoutId: number) {
  const key = apiQuery(`workouts/${workoutId}`).queryKey
  return useOptimistic<{ id: number; action: 'unmatch' | 'delete' | 'match' }, DeviceActivity | undefined>({
    mutationFn: ({ id, action }) =>
      action === 'delete'
        ? api.delete(`${BASE}/devices/activities/${id}`)
        : api.post<DeviceActivity>(`${BASE}/devices/activities/${id}/match`, { workout_id: action === 'match' ? workoutId : null }),
    touch: [`workouts/${workoutId}$`],
    apply: (client, { action }) => {
      if (action !== 'match') client.setQueryData<Workout>(key, (w) => (w ? { ...w, device: null } : w))
    },
    refreshes: REFRESH.watch,
  })
}
