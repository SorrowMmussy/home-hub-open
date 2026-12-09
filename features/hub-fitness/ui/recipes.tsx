// Meals › Recipes and the recipe page. Both are sub-pages: a kit `Page` with Back and their own title, no tab row.
import {
  Badge,
  Button,
  Cell,
  Chip,
  ChipGroup,
  EmptyState,
  ErrorState,
  MetaList,
  Notice,
  NumberField,
  Page,
  Row,
  Rows,
  SearchField,
  Segmented,
  Select,
  Sheet,
  SheetGrid,
  SheetSection,
  Skeleton,
  SkeletonRows,
  SkeletonStat,
  StackedBar,
  Stat,
  TextLink,
  Toolbar,
  ToolbarSpacer,
  formatPercent,
  useIsPhone,
  usePageTitle,
} from '@homehub/sdk'
import { useEffect, useMemo, useState, type KeyboardEvent } from 'react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { fade, useStale } from './blocks'
import { useLogMeal, useMeta, usePatchEntry, usePlan, useRecipe, useRecipes } from './hooks'
import { entryTitle } from './mealdialog'
import { SLOT_LABEL } from './meals'
import { hasPlan, type MealStatus, type RecipeDetail, type RecipeRow, type Slot } from './types'
import { amountText, approx, grams, int, kcal, minutes, num } from './units'
import { checkedAt, dayLong, isIsoDate, isWeek, longDate, todayIso, weekOf } from './weeks'

/* ------------------------------------------------------------------- filters */

export const TYPES = [
  { id: 'breakfast', label: 'Breakfast' },
  { id: 'lunch', label: 'Lunch' },
  { id: 'dinner', label: 'Dinner' },
  { id: 'snack', label: 'Snack' },
] as const

export const FILTERS = [
  { id: 'high-protein', label: 'High protein' },
  { id: 'budget', label: 'Budget' },
  { id: 'leftovers', label: 'Good for leftovers' },
  { id: 'no-cook', label: 'No cooking' },
  { id: 'season', label: 'In season' },
  { id: 'lt-classic', label: 'Lithuanian classic' },
] as const

export const SORTS = [
  { value: 'fit', label: 'Best fit' },
  { value: 'protein', label: 'Protein' },
  { value: 'cost', label: 'Cheapest' },
  { value: 'time', label: 'Quickest' },
] as const

type SortId = (typeof SORTS)[number]['value']

/** The time chips: `max=15` or `max=30`. */
export const TIMES = [15, 30] as const

function list(text: string | null, allowed: readonly string[]): string[] {
  if (!text) return []
  return [...new Set(text.split(',').filter((t) => allowed.includes(t)))]
}

/** The list caption: estimates say so with their date; fetched shop prices
 * say "Maxima prices, checked ‹date›". */
export function listCaption(rows: RecipeRow[], shop: string, asOf: string): string {
  const checked = rows.map((r) => r.cost_checked_on).filter((d): d is string => !!d).sort()[0]
  const estimates = `Costs are estimates${asOf ? ` (prices of ${asOf})` : ''}`
  if (!checked) return `Per portion. ${estimates}.`
  const shopPrices = checkedAt(shop, checked, true)
  if (!rows.some((r) => r.cost_is_estimate)) return `Per portion. ${shopPrices}.`
  return `Per portion. ${shopPrices}; ≈ marks an estimate${asOf ? ` (${asOf})` : ''}.`
}

/** A recipe's cost line note: "estimate, prices of ‹date›", the shop's checked
 * prices when no estimate is in it, else nothing (the member's own prices). */
export function costNote(estimate: boolean, checkedOn: string | null, shop: string, asOf: string): string {
  if (estimate) return `estimate, prices of ${asOf}`
  return checkedOn ? checkedAt(shop, checkedOn, true) : ''
}

/** The browser's filters from the URL, and the corrected query when a value was not valid. */
export function readFilters(params: URLSearchParams) {
  const types = list(params.get('type'), TYPES.map((t) => t.id))
  const flags = list(params.get('f'), FILTERS.map((f) => f.id))
  const maxRaw = params.get('max')
  const max = maxRaw === '15' || maxRaw === '30' ? Number(maxRaw) : null
  const sortRaw = params.get('sort')
  const sort: SortId = SORTS.some((s) => s.value === sortRaw) ? (sortRaw as SortId) : 'fit'
  const q = params.get('q') ?? ''
  const pickRaw = params.get('pick')
  const pickMatch = pickRaw ? /^(\d{4}-\d{2}-\d{2})\.(breakfast|snack1|lunch|snack|dinner)$/.exec(pickRaw) : null
  const pick = pickMatch && isIsoDate(pickMatch[1]) ? { date: pickMatch[1] as string, slot: pickMatch[2] as Slot } : null
  const weekRaw = params.get('week')
  const week = isWeek(weekRaw) ? weekRaw : pick ? weekOf(pick.date) : null

  const fixed = new URLSearchParams(params)
  let changed = false
  const put = (key: string, value: string | null, original: string | null) => {
    if (value === original) return
    changed = true
    if (value === null || value === '') fixed.delete(key)
    else fixed.set(key, value)
  }
  put('type', types.length ? types.join(',') : null, params.get('type'))
  put('f', flags.length ? flags.join(',') : null, params.get('f'))
  put('max', max ? String(max) : null, maxRaw)
  put('sort', sortRaw === null ? null : sort, sortRaw)
  put('pick', pick ? `${pick.date}.${pick.slot}` : null, pickRaw)
  put('week', week, weekRaw)
  return { types, flags, max, sort, q, pick, week, fixed: changed ? fixed : null }
}

/* ------------------------------------------------------------------- browser */

/** Where the recipe page's Back goes: the page the person came from. */
type BackTo = { to: string; label: string }

/** Phone: a chip group stays one row and scrolls sideways. */
const SIDEWAYS = 'max-md:w-full max-md:flex-nowrap max-md:overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden'

export function RecipesPage() {
  const [params, setParams] = useSearchParams()
  const f = readFilters(params)
  const navigate = useNavigate()
  const location = useLocation()
  const meta = useMeta()
  const phone = useIsPhone()
  usePageTitle(f.pick ? 'Pick a recipe' : 'Recipes', 'Meals', 'Fitness')
  const [text, setText] = useState(f.q)

  useEffect(() => {
    if (f.fixed) setParams(f.fixed, { replace: true })
  }, [f.fixed, setParams])

  // Typing filters after 200 ms without typing; q= in the URL (replace).
  useEffect(() => {
    if (text === f.q) return
    const timer = setTimeout(() => {
      const next = new URLSearchParams(params)
      if (text.trim()) next.set('q', text.trim())
      else next.delete('q')
      setParams(next, { replace: true })
    }, 200)
    return () => clearTimeout(timer)
  }, [text, f.q, params, setParams])

  const query = useRecipes({
    q: f.q || undefined,
    type: f.types.length ? f.types.join(',') : undefined,
    f: f.flags.length ? f.flags.join(',') : undefined,
    max: f.max ?? undefined,
    sort: f.sort,
    week: f.week ?? undefined,
  })
  const stale = useStale(query)

  const toggle = (key: 'type' | 'f', id: string, current: string[]) => {
    const next = new URLSearchParams(params)
    const set = current.includes(id) ? current.filter((x) => x !== id) : [...current, id]
    if (set.length) next.set(key, set.join(','))
    else next.delete(key)
    setParams(next, { replace: true })
  }
  const setMax = (m: number) => {
    const next = new URLSearchParams(params)
    if (f.max === m) next.delete('max')
    else next.set('max', String(m))
    setParams(next, { replace: true })
  }
  const setSort = (s: string) => {
    const next = new URLSearchParams(params)
    if (s === 'fit') next.delete('sort')
    else next.set('sort', s)
    setParams(next, { replace: true })
  }
  const clearFilters = () => {
    const next = new URLSearchParams()
    if (f.week) next.set('week', f.week)
    if (f.pick) next.set('pick', `${f.pick.date}.${f.pick.slot}`)
    setText('')
    setParams(next, { replace: true })
  }
  const onSearchKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key !== 'Escape' || !text) return
    e.preventDefault()
    setText('')
  }

  const backWeek = f.week ?? weekOf(todayIso())
  const asOf = meta.data ? longDate(meta.data.prices_as_of) : ''
  const listShop = query.data?.shop_id ?? ''
  const shopName = meta.data?.shops.find((s) => s.id === listShop)?.name ?? listShop
  const applied = query.data?.applied
  const groupName = (id: string) => meta.data?.exclusion_groups.find((g) => g.id === id)?.name.toLowerCase() ?? id
  const without = applied ? [...applied.exclude_groups.map(groupName), ...(applied.exclude_ingredients.length ? [`${applied.exclude_ingredients.length} more foods`] : [])] : []
  const here: BackTo = { to: `${location.pathname}${location.search}`, label: f.pick ? 'Pick a recipe' : 'Recipes' }

  return (
    <Page
      title={f.pick ? <span data-testid="pick-heading">Pick for {entryTitle(f.pick.date, SLOT_LABEL[f.pick.slot])}</span> : 'Recipes'}
      back={{ to: `/fitness/meals?week=${backWeek}`, label: 'Meals' }}
    >
      <Sheet>
        <Toolbar>
          <SearchField label="Search recipes" placeholder="Search recipes" value={text} onValueChange={setText} onKeyDown={onSearchKey} className="w-full md:w-72" />
          <ChipGroup label="Meal" className={SIDEWAYS}>
            {TYPES.map((t) => (
              <Chip key={t.id} pressed={f.types.includes(t.id)} onPressedChange={() => toggle('type', t.id, f.types)}>
                {t.label}
              </Chip>
            ))}
          </ChipGroup>
          <ChipGroup label="Time" className={SIDEWAYS}>
            {TIMES.map((m) => (
              <Chip key={m} pressed={f.max === m} onPressedChange={() => setMax(m)}>
                {m} min or less
              </Chip>
            ))}
          </ChipGroup>
          <ChipGroup label="Tags" className={SIDEWAYS}>
            {FILTERS.map((x) => (
              <Chip key={x.id} pressed={f.flags.includes(x.id)} onPressedChange={() => toggle('f', x.id, f.flags)}>
                {x.label}
              </Chip>
            ))}
          </ChipGroup>
          <ToolbarSpacer />
          <span className="text-meta text-fg-2 tabular-nums" aria-live="polite" data-testid="recipe-count">
            {query.data ? plural(query.data.items.length) : ''}
          </span>
          {phone ? (
            <Select aria-label="Sort" options={SORTS.map((s) => ({ value: s.value, label: s.label }))} value={f.sort} onValueChange={setSort} className="w-36" />
          ) : (
            <Segmented label="Sort" options={SORTS.map((s) => ({ value: s.value, label: s.label }))} value={f.sort} onValueChange={setSort} />
          )}
        </Toolbar>
        <SheetSection data-testid="recipe-list" data-block="" aria-label="Recipes">
          <p className="mb-2 text-meta text-fg-2">
            {applied ? (
              <>
                Showing {applied.diet} recipes{without.length ? ` without ${without.join(', ')}` : ''}.{' '}
                <TextLink to="/fitness/profile" standalone>
                  Change in Profile
                </TextLink>
              </>
            ) : (
              ' '
            )}
          </p>
          {query.isError ? (
            <ErrorState title="Couldn't load recipes." onRetry={() => void query.refetch()} />
          ) : !query.data ? (
            <SkeletonRows count={8} aria-label="Loading recipes" />
          ) : query.data.items.length === 0 ? (
            <EmptyState
              title="No recipe matches these filters."
              action={
                <Button variant="secondary" onClick={clearFilters}>
                  Clear filters
                </Button>
              }
            />
          ) : (
            <Rows className={fade(stale)}>
              {query.data.items.map((r) => (
                <RecipeItem key={r.id} r={r} pick={f.pick} week={f.week} back={here} onUsed={(href, state) => navigate(href, { state })} />
              ))}
            </Rows>
          )}
          <p className="mt-3 text-meta text-fg-3" data-testid="recipe-list-caption">
            {listCaption(query.data?.items ?? [], shopName, asOf)}
          </p>
        </SheetSection>
      </Sheet>
    </Page>
  )
}

/** "42 recipes". */
function plural(n: number): string {
  return `${int(n)} ${n === 1 ? 'recipe' : 'recipes'}`
}

/** One recipe: it opens the recipe page; in pick mode its name opens it and "Use" puts it in the slot. */
function RecipeItem({
  r,
  pick,
  week,
  back,
  onUsed,
}: {
  r: RecipeRow
  pick: { date: string; slot: Slot } | null
  week: string | null
  back: BackTo
  onUsed: (href: string, state: unknown) => void
}) {
  const href = `/fitness/meals/recipes/${r.id}${week ? `?week=${week}` : ''}`
  const facts = <MetaList items={[minutes(r.active_min), kcal(r.kcal), `${grams(r.protein_g)} protein`]} />
  const cost = approx(r.cost_eur, r.cost_is_estimate)
  if (pick && week)
    return <Row title={r.short_en} titleHref={href} titleState={{ back }} description={facts} value={cost} action={<UseButton r={r} pick={pick} week={week} onUsed={onUsed} />} />
  return <Row title={r.short_en} href={href} state={{ back }} description={facts} value={cost} />
}

function UseButton({ r, pick, week, onUsed }: { r: RecipeRow; pick: { date: string; slot: Slot }; week: string; onUsed: (href: string, state: unknown) => void }) {
  const plan = usePlan(week)
  const patch = usePatchEntry(week)
  const entry = hasPlan(plan.data) ? plan.data.days.find((d) => d.date === pick.date)?.entries.find((e) => e.slot === pick.slot) : undefined
  return (
    <Button
      variant="secondary"
      size="sm"
      disabled={!entry}
      onClick={() => {
        if (!entry) return
        const portion = entry.portion
        const before = { recipe_id: entry.recipe_id, portion, preview: { short_en: entry.short_en, kcal: entry.kcal, protein_g: entry.protein_g } }
        patch.mutate({ date: pick.date, slot: pick.slot, recipe_id: r.id, preview: { short_en: r.short_en, kcal: Math.round(r.kcal * portion), protein_g: Math.round(r.protein_g * portion) } })
        onUsed(`/fitness/meals?week=${week}`, { focusCell: `${pick.date}.${pick.slot}`, undoSwap: { date: pick.date, slot: pick.slot, ...before } })
      }}
    >
      Use
    </Button>
  )
}

/* --------------------------------------------------------------- recipe page */

/** Amount of one ingredient for `portions`, from the amount the server gave for `base` portions. */
export function scaledAmount(amount: number, base: number, portions: number): number {
  return base > 0 ? (amount / base) * portions : amount
}

/** Portions the page takes: 0.5 to 8 in halves (`portions=` in the URL). */
export function validPortions(n: number): boolean {
  return Number.isFinite(n) && n >= 0.5 && n <= 8 && Math.abs(n * 2 - Math.round(n * 2)) < 1e-9
}

const TAG_WORDS: Record<string, string> = { 'lt-classic': 'Lithuanian classic', 'no-cook': 'No cooking', 'meal-prep': 'Good for meal prep' }

/** The facts line under the title: at most four ("20 min active", "25 min more to cook", "Keeps 3 days", a tag). */
export function recipeFacts(r: RecipeDetail['recipe']): string[] {
  const passive = r.total_min - r.active_min
  return [
    `${minutes(r.active_min)} active`,
    passive > 0 ? `${minutes(passive)} more to cook` : null,
    r.fridge_days > 0 ? `Keeps ${r.fridge_days} ${r.fridge_days === 1 ? 'day' : 'days'}` : 'Eat fresh',
    ...r.tags.filter((t) => TAG_WORDS[t]).map((t) => TAG_WORDS[t] as string),
  ]
    .filter((x): x is string => x !== null)
    .slice(0, 4)
}

export function RecipePage() {
  const { id = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const location = useLocation()
  const entryParam = params.get('entry')
  const portionsParam = Number(params.get('portions'))
  const query = useRecipe(id, { entry: entryParam ?? undefined })
  const meta = useMeta()
  const data = query.data
  usePageTitle(data ? data.recipe.short_en : 'Recipe', 'Meals', 'Fitness')
  const base = data?.portions ?? 1
  const valid = validPortions(portionsParam)
  const portions = valid ? portionsParam : base
  const week = params.get('week')
  const plan = `/fitness/meals${isWeek(week) ? `?week=${week}` : ''}`
  // Back names where the page was opened from: Recipes, Meals or Today (location state), else Meals.
  const from = (location.state as { back?: BackTo } | null)?.back
  const back = from && typeof from.to === 'string' && typeof from.label === 'string' ? from : { to: plan, label: 'Meals' }

  useEffect(() => {
    if (params.get('portions') !== null && !valid) {
      const next = new URLSearchParams(params)
      next.delete('portions')
      setParams(next, { replace: true })
    }
  }, [params, valid, setParams])

  const setPortions = (p: number | null) => {
    if (p === null || !validPortions(p)) return
    const next = new URLSearchParams(params)
    if (Math.abs(p - base) < 1e-9) next.delete('portions')
    else next.set('portions', String(p))
    setParams(next, { replace: true })
  }

  if (query.isError && !data)
    return (
      <Page title="Recipe" back={back}>
        <Sheet>
          <SheetSection data-testid="recipe-header" data-block="">
            {query.error.status === 404 || query.error.status === 400 ? (
              <EmptyState
                title="This recipe is no longer in the catalog."
                action={
                  <Button variant="secondary" to={plan}>
                    Go to the week plan
                  </Button>
                }
              />
            ) : (
              <ErrorState title="Couldn't load the recipe." onRetry={() => void query.refetch()} />
            )}
          </SheetSection>
        </Sheet>
      </Page>
    )
  if (!data)
    return (
      <Page title={<Skeleton className="inline-block h-7 w-72 max-w-full align-middle" />} back={back}>
        <RecipeSkeleton />
      </Page>
    )
  const asOf = meta.data ? longDate(meta.data.prices_as_of) : longDate(data.as_of)
  const shop = meta.data?.shops.find((s) => s.id === data.shop_id)?.name ?? data.shop_id
  const note = costNote(data.cost_is_estimate, data.cost_checked_on, shop, asOf)
  return (
    <Page title={data.recipe.name_en} subtitle={<span lang="lt">{data.recipe.name_lt}</span>} back={back}>
      <Sheet>
        <RecipeHeader data={data} portions={portions} onPortions={setPortions} note={note} />
        <SheetGrid columns="5-7">
          <Ingredients data={data} portions={portions} />
          <Steps data={data} portions={portions} />
        </SheetGrid>
      </Sheet>
    </Page>
  )
}

/** The same parts as the page: facts, portions and four stats, the bar, then the two columns. */
function RecipeSkeleton() {
  return (
    <Sheet>
      <SheetSection aria-busy="true" aria-label="Loading the recipe">
        <Skeleton className="h-4 w-80 max-w-full" />
        <div className="mt-4 flex flex-col gap-4 md:flex-row md:gap-8">
          <Skeleton className="h-11 w-full md:w-48" />
          <div className="grid flex-1 grid-cols-2 gap-4 sm:grid-cols-4">
            {Array.from({ length: 4 }, (_, i) => (
              <SkeletonStat key={i} size="sm" />
            ))}
          </div>
        </div>
        <Skeleton className="mt-4 h-2 w-full" />
      </SheetSection>
      <SheetGrid columns="5-7">
        <Cell title="Ingredients">
          <SkeletonRows count={6} />
        </Cell>
        <Cell title="Steps">
          <SkeletonRows count={5} />
        </Cell>
      </SheetGrid>
    </Sheet>
  )
}

function RecipeHeader({ data, portions, onPortions, note }: { data: RecipeDetail; portions: number; onPortions: (p: number | null) => void; note: string }) {
  const r = data.recipe
  const p = data.per_portion
  const macroKcal = p.protein_g * 4 + p.carbs_g * 4 + p.fat_g * 9
  const share = (k: number) => (macroKcal > 0 ? k / macroKcal : 0)
  const parts = [
    { id: 'protein', label: 'Protein', value: share(p.protein_g * 4), color: 'viz-1' as const },
    { id: 'carbs', label: 'Carbs', value: share(p.carbs_g * 4), color: 'viz-2' as const },
    { id: 'fat', label: 'Fat', value: share(p.fat_g * 9), color: 'viz-3' as const },
  ].map((x) => ({ ...x, valueText: formatPercent(x.value) }))
  return (
    <SheetSection data-testid="recipe-header" data-block="" aria-label="About this recipe">
      {data.entry && <EntryLog data={data} />}
      <MetaList items={recipeFacts(r)} />
      {r.retired && (
        <Notice tone="warn" className="mt-3">
          This recipe is no longer in the catalog.
        </Notice>
      )}
      <div className="mt-4 flex flex-col gap-4 md:flex-row md:items-start md:gap-8">
        <NumberField
          label="Portions"
          hint={data.cook_note ?? undefined}
          value={portions}
          onValueChange={onPortions}
          min={0.5}
          max={8}
          step={0.5}
          data-testid="recipe-portions"
          className="md:w-48 md:shrink-0"
        />
        <div className="flex min-w-0 flex-1 flex-col gap-3">
          <p className="text-meta text-fg-2">{data.entry ? 'Per your portion' : 'Per portion'}</p>
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            <Stat size="sm" label="Kcal" value={int(p.kcal)} data-testid="portion-kcal" />
            <Stat size="sm" label="Protein" value={grams(p.protein_g)} />
            <Stat size="sm" label="Carbs" value={grams(p.carbs_g)} />
            <Stat size="sm" label="Fat" value={grams(p.fat_g)} />
          </div>
          <StackedBar label="Energy from macros" parts={parts} />
          <p className="text-meta text-fg-2" data-testid="portion-cost">
            {approx(data.cost_per_portion_eur, data.cost_is_estimate)} a portion{note ? ` (${note})` : ''}. Typical values; brands differ.
          </p>
        </div>
      </div>
    </SheetSection>
  )
}

const LOG_BADGE: Record<MealStatus, { text: string; state?: 'ok'; icon?: string }> = {
  planned: { text: 'Planned' },
  eaten: { text: 'Eaten', state: 'ok' },
  skipped: { text: 'Skipped', icon: 'x' },
  other: { text: 'Other', icon: 'pencil' },
}

/** Opened for a planned meal: "Wednesday dinner", its status, and "Ate it" or "Mark as planned". */
function EntryLog({ data }: { data: RecipeDetail }) {
  const e = data.entry
  const log = useLogMeal()
  if (!e || e.date > todayIso()) return null
  const mark = LOG_BADGE[e.status]
  const planned = e.status === 'planned'
  return (
    <div className="mb-3 border-b border-line pb-1">
      <Rows aria-label="This meal">
        <Row
          title={`${dayLong(e.date)} ${SLOT_LABEL[e.slot].toLowerCase()}`}
          action={
            <>
              <Badge state={mark.state} icon={mark.icon}>
                {mark.text}
              </Badge>
              <Button
                variant={planned ? 'secondary' : 'ghost'}
                size="sm"
                onClick={() =>
                  log.mutate(
                    planned
                      ? { date: e.date, slot: e.slot, status: 'eaten', kcal: Math.round(data.per_portion.kcal * e.portion), protein_g: Math.round(data.per_portion.protein_g * e.portion) }
                      : { date: e.date, slot: e.slot, status: 'planned' },
                  )
                }
              >
                {planned ? 'Ate it' : 'Mark as planned'}
              </Button>
            </>
          }
        />
      </Rows>
      {log.isError && (
        <Notice tone="out" className="mb-2">
          Couldn't save. Changed back.
        </Notice>
      )}
    </div>
  )
}

function Ingredients({ data, portions }: { data: RecipeDetail; portions: number }) {
  const rows = useMemo(
    () =>
      data.ingredients.map((i) => ({
        ...i,
        text: portions === data.portions ? i.display : amountText(scaledAmount(i.amount, data.portions, portions), i.unit, i.id),
      })),
    [data, portions],
  )
  const buy = rows.filter((r) => !r.staple)
  const cupboard = rows.filter((r) => r.staple)
  const row = (r: (typeof rows)[number]) => (
    <Row
      key={r.id}
      title={<span lang="lt">{r.name_lt}</span>}
      description={r.name_en}
      value={<span data-testid={`amount-${r.id}`}>{r.text}</span>}
    />
  )
  return (
    <Cell title="Ingredients" data-testid="recipe-ingredients" data-block="">
      <Rows>{buy.map(row)}</Rows>
      {cupboard.length > 0 && (
        <div className="mt-4">
          <h3 className="text-meta font-semibold text-fg-2">From the cupboard</h3>
          <Rows className="mt-1">{cupboard.map(row)}</Rows>
        </div>
      )}
    </Cell>
  )
}

function Steps({ data, portions }: { data: RecipeDetail; portions: number }) {
  return (
    <Cell title="Steps" data-testid="recipe-steps" data-block="">
      <ol className="flex flex-col gap-3 text-body text-fg">
        {data.recipe.steps.map((s, i) => (
          <li key={i} className="flex gap-3">
            <span className="w-6 shrink-0 text-right font-semibold text-fg-2 tabular-nums">{i + 1}.</span>
            <span className="min-w-0">{s}</span>
          </li>
        ))}
      </ol>
      <p className="mt-4 text-meta text-fg-2">
        The ingredients are for {num(portions, 1)} {portions === 1 ? 'portion' : 'portions'}; amounts in the steps are for the recipe as written ({int(data.recipe.servings)}{' '}
        {data.recipe.servings === 1 ? 'portion' : 'portions'}).
      </p>
    </Cell>
  )
}
