// Shopping: what do I still need to put in the
// basket? One shop's list for the plan's days, Lithuanian shelf names first, rounded to real packs,
// in walking order. Ticks are kept locally and sent through the offline queue: they never roll
// back and survive a reload. Rows never move when ticked; "Hide ticked" hides them only on
// request. On a phone only the aisle headings stick.
import {
  Badge,
  Button,
  Cell,
  Checkbox,
  DataTable,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  Disclosure,
  EmptyState,
  ErrorState,
  Facts,
  Field,
  Icon,
  IconButton,
  Input,
  Menu,
  MenuItem,
  Meter,
  Money,
  Notice,
  RadioGroup,
  Row,
  Rows,
  Segmented,
  Select,
  Sheet,
  SheetGrid,
  SheetSection,
  Skeleton,
  SkeletonStat,
  Stat,
  Switch,
  TextLink,
  Toolbar,
  ToolbarSpacer,
  cn,
  toast,
  useIsPhone,
  useIsDesktop as useIsWide,
  usePageTitle,
  type DataTableColumn,
} from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from 'react'
import { useSearchParams } from 'react-router-dom'
import { fade, useStale, vibrate } from './blocks'
import { TabPage } from './frame'
import { Held } from './held'
import {
  BASE,
  useAvailability,
  useBuyStaple,
  useDeletePrice,
  useMeta,
  usePantry,
  usePrices,
  useProfile,
  useSetPrice,
  useShopPrefs,
  useShopping,
  updateAll,
} from './hooks'
import { NOT_SYNCED_AFTER_MS, queue, useQueueState, type QueueItem } from './queue'
import type { OwnPrice, ShopTotal, ShoppingItem, ShoppingOut } from './types'
import { amountText, approx, formatAmount, int, money, num, packLine, parseDecimal, plural } from './units'
import { WeekBar, useWeek } from './weekbar'
import { checkedAt, dateLabel, daysLabel, defaultDays, formatDays, longDate, parseDays, weekDates, weekShort } from './weeks'

type Mode = 'shop' | 'pantry'

/* --------------------------------------------------------------- local ticks */

/** Pending ticks over the server's list: the newest local write wins per item. */
export function overlayTicks(data: ShoppingOut, pending: QueueItem[]): ShoppingOut {
  if (!pending.length) return data
  const local = new Map(pending.map((p) => [p.key.split(':').slice(2).join(':'), p.body]))
  let checked = 0
  const sections = data.sections.map((s) => ({
    ...s,
    items: s.items.map((i) => {
      const b = local.get(i.ingredient_id)
      const next = b && typeof b.checked === 'boolean' ? { ...i, checked: b.checked, checked_amount: (b.checked_amount as number | null | undefined) ?? i.checked_amount, grew_by: b.checked ? null : i.grew_by } : i
      if (next.checked && next.need > 0) checked += 1
      return next
    }),
  }))
  return { ...data, sections, totals: { ...data.totals, checked } }
}

function tickKey(week: string, ingredientId: string) {
  return `shopping:${week}:${ingredientId}`
}

/** An amount of money: "≈ €7.49" for an estimate, "€7.49" for a price that was seen. Hidden in Present mode. */
function Price({ amount, estimate = true, cents = true }: { amount: number; estimate?: boolean; cents?: boolean }) {
  return (
    <>
      {estimate ? '≈ ' : ''}
      <Money amount={amount} whole={!cents} />
    </>
  )
}

/** The rows the list showed last, so the next first load's skeleton has the same length. */
let lastRowCount = 8

/* -------------------------------------------------------------------- screen */

export function ShoppingPage() {
  const { week, today } = useWeek()
  usePageTitle(weekShort(week), 'Shopping', 'Fitness')
  const [params, setParams] = useSearchParams()
  const wide = useIsWide()
  const meta = useMeta()
  const profile = useProfile()
  const client = useQueryClient()
  const shops = meta.data?.shops ?? []

  const daysParam = params.get('days')
  const days = parseDays(daysParam)
  const shopParam = params.get('shop')
  const shopValid = shopParam === null || !meta.data || shops.some((s) => s.id === shopParam)
  const modeParam = params.get('mode')
  const mode: Mode = modeParam === 'shop' || modeParam === 'pantry' ? modeParam : wide ? 'pantry' : 'shop'

  // Bad values are corrected with replace.
  useEffect(() => {
    const next = new URLSearchParams(params)
    let changed = false
    if (daysParam !== null && !days) {
      next.delete('days')
      changed = true
    } else if (days && formatDays(days) !== daysParam) {
      next.set('days', formatDays(days))
      changed = true
    }
    if (!shopValid) {
      next.delete('shop')
      changed = true
    }
    if (modeParam !== null && modeParam !== 'shop' && modeParam !== 'pantry') {
      next.delete('mode')
      changed = true
    }
    if (changed) setParams(next, { replace: true })
  }, [days, daysParam, shopValid, modeParam, params, setParams])

  const query = useShopping(week, { days: days ? formatDays(days) : undefined, shop: shopValid && shopParam ? shopParam : undefined })
  const q = useQueueState()
  const pending = useMemo(() => q.items.filter((i) => i.kind === 'shopping' && i.scope === week), [q.items, week])
  const data = useMemo(() => (query.data ? overlayTicks(query.data, pending) : undefined), [query.data, pending])
  const stale = useStale(query)
  const prefs = useShopPrefs(week)

  const set = (key: string, value: string | null) => {
    const next = new URLSearchParams(params)
    if (value === null) next.delete(key)
    else next.set(key, value)
    setParams(next, { replace: true })
  }

  const shownDays = data?.days ?? days ?? defaultDays(week, today)
  const shopId = data?.shop_id ?? shopParam ?? profile.data?.profile?.shops[0] ?? 'lidl'
  const shopName = shops.find((s) => s.id === shopId)?.name ?? data?.shops.find((s) => s.shop_id === shopId)?.name ?? shopId

  const tick = (item: ShoppingItem) => {
    const checked = !item.checked
    const body = { checked, checked_amount: checked ? item.bought : null, client_ts: Date.now() }
    vibrate(10, profile.data?.profile?.vibrate ?? true)
    // The cached list changes too, so a refetch that lands before the PUT shows the same thing.
    updateAll<ShoppingOut>(client, `shopping/${week}`, (s) => ({
      ...s,
      sections: s.sections.map((sec) => ({ ...sec, items: sec.items.map((i) => (i.ingredient_id === item.ingredient_id ? { ...i, checked, checked_amount: body.checked_amount, grew_by: checked ? null : i.grew_by } : i)) })),
    }))
    queue.enqueue({ key: tickKey(week, item.ingredient_id), kind: 'shopping', scope: week, path: `${BASE}/shopping/${week}/items/${item.ingredient_id}`, body })
  }

  return (
    <TabPage>
      <Sheet>
        <Toolbar>
          <WeekBar />
        </Toolbar>
        <div>
          {/* On a phone it wraps: Days and Shop on the first row, the mode switch on the second. */}
          <Toolbar>
            <DaysButton
              week={week}
              days={shownDays}
              onChange={(d) => {
                set('days', formatDays(d))
                prefs.mutate({ days: d })
              }}
            />
            <ShopButton
              data={data}
              shopName={shopName}
              onChange={(id) => {
                set('shop', id)
                prefs.mutate({ shop_id: id })
              }}
            />
            <ToolbarSpacer />
            {/* The view switch, last; on a phone always on a row of its own so nothing runs past 358 px. */}
            <div className="max-md:basis-full">
              <Segmented<Mode>
                label="List mode"
                options={[
                  { value: 'shop', label: 'Shop' },
                  { value: 'pantry', label: 'Pantry' },
                ]}
                value={mode}
                onValueChange={(m) => set('mode', m)}
              />
            </div>
          </Toolbar>
          <p className="px-(--card-pad) pb-3 text-meta text-fg-2">{mode === 'shop' ? 'Tap items as they go in the basket.' : 'Tap what you already have at home.'}</p>
        </div>
        <Summary query={query} data={data} stale={stale} shopName={shopName} pending={pending.length} failingSince={q.failingSince} week={week} />
        {data?.has_plan !== false && !(query.isError && !data) && (
          <List data={data} stale={stale} mode={mode} week={week} onTick={tick} holdKey={`${mode}|${shopParam ?? ''}|${daysParam ?? ''}`} />
        )}
      </Sheet>
    </TabPage>
  )
}

/* ------------------------------------------------------------------ pickers */

function DaysButton({ week, days, onChange }: { week: string; days: number[]; onChange: (d: number[]) => void }) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(days)
  const [error, setError] = useState(false)
  const groupId = useId()
  const dates = weekDates(week)
  const label = daysLabel(days)
  return (
    <>
      <Button
        size="sm"
        variant="secondary"
        aria-label={`Days: ${label}. Change`}
        onClick={() => {
          setDraft(days)
          setError(false)
          setOpen(true)
        }}
      >
        Days: {label}
        <Icon name="chevron-down" size={16} />
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent size="sm" title="Shop for these days" description="Quantities follow the days you pick.">
          <Field label="Days" labelHidden id={groupId} error={error ? 'Pick at least one day.' : undefined}>
            <div id={groupId} role="group" aria-label="Days" className="flex flex-col gap-1">
              {dates.map((d, i) => {
                const n = i + 1
                const on = draft.includes(n)
                return (
                  <Checkbox
                    key={d}
                    label={dateLabel(d)}
                    checked={on}
                    onChange={() => {
                      setError(false)
                      setDraft(on ? draft.filter((x) => x !== n) : [...draft, n].sort((a, b) => a - b))
                    }}
                  />
                )
              })}
            </div>
          </Field>
          <DialogActions>
            <DialogClose asChild>
              <Button variant="ghost">Cancel</Button>
            </DialogClose>
            <Button
              onClick={() => {
                if (!draft.length) {
                  setError(true)
                  return
                }
                setOpen(false)
                onChange(draft)
              }}
            >
              Show these days
            </Button>
          </DialogActions>
        </DialogContent>
      </Dialog>
    </>
  )
}

/**
 * "Shop at": one shop of the list's shops, each with its total. A radio group moves its choice with
 * the arrow keys, so the choice applies on "Show this shop" (design v2: a behaviour change).
 */
function ShopButton({ data, shopName, onChange }: { data: ShoppingOut | undefined; shopName: string; onChange: (id: string) => void }) {
  const [open, setOpen] = useState(false)
  const [choice, setChoice] = useState<string | null>(null)
  return (
    <>
      <Button
        size="sm"
        variant="secondary"
        aria-label={`Shop: ${shopName}. Change`}
        onClick={() => {
          setChoice(data?.shop_id ?? null)
          setOpen(true)
        }}
      >
        Shop: {shopName}
        <Icon name="chevron-down" size={16} />
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent size="sm" title="Shop at" description="The list is priced for one shop. Totals are estimates.">
          <RadioGroup
            label="Shop"
            value={choice}
            onValueChange={setChoice}
            options={(data?.shops ?? []).map((s) => ({ value: s.shop_id, label: s.name, description: approx(s.total_eur) }))}
          />
          <DialogActions>
            <DialogClose asChild>
              <Button variant="ghost">Cancel</Button>
            </DialogClose>
            <Button
              onClick={() => {
                setOpen(false)
                if (choice && choice !== data?.shop_id) onChange(choice)
              }}
            >
              Show this shop
            </Button>
          </DialogActions>
        </DialogContent>
      </Dialog>
    </>
  )
}

/* ------------------------------------------------------------------ summary */

/** Where the estimates come from, in words people know: "Prices from a rough estimate". */
function sourceWords(source: string): string {
  return `Prices from a ${source}`
}

/**
 * The summary caption: where the list's prices come from. A fetched shop
 * price says "Maxima prices, checked ‹date›" instead of the estimate wording; a total that mixes
 * sources keeps the word "estimate".
 */
export function provenance(t: ShoppingOut['totals'], shop: string, source: string, asOf: string): string {
  const yours = `${int(t.own_prices)} of ${int(t.items)} prices are yours.`
  if (!t.observed_prices || !t.observed_on) return `${sourceWords(source)}, ${asOf}. ${yours}`
  const checked = checkedAt(shop, t.observed_on, true)
  if (!t.estimate) return t.own_prices ? `${checked}. ${yours}` : `${checked}.`
  const own = t.own_prices ? `, yours for ${int(t.own_prices)}` : ''
  return `${checked}, for ${int(t.observed_prices)} of ${int(t.items)} items${own}; the others are estimates (${sourceWords(source)}, ${asOf}).`
}

function Summary({
  query,
  data,
  stale,
  shopName,
  pending,
  failingSince,
  week,
}: {
  query: ReturnType<typeof useShopping>
  data: ShoppingOut | undefined
  stale: boolean
  shopName: string
  pending: number
  failingSince: number | null
  week: string
}) {
  const phone = useIsPhone()
  const meta = useMeta()
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (failingSince === null) return
    const id = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(id)
  }, [failingSince])

  if (!data && query.isError)
    return (
      <SheetSection data-testid="shopping-summary" data-block="">
        <Held name="shopping-summary" content={false}>
          <ErrorState title="Couldn't load the list." onRetry={() => void query.refetch()} />
        </Held>
      </SheetSection>
    )
  if (data && !data.has_plan)
    return (
      <SheetSection data-testid="shopping-summary" data-block="">
        <Held name="shopping-summary" content={false}>
          <EmptyState
            data-testid="shopping-empty"
            title={`Nothing to buy: ${weekShort(week)} has no meal plan.`}
            action={
              <Button variant="secondary" to={`/fitness/meals?week=${week}`}>
                Plan the week
              </Button>
            }
          />
        </Held>
      </SheetSection>
    )

  if (!data) {
    const stats = (
      <div className="grid grid-cols-3 gap-4">
        <SkeletonStat size="sm" />
        <SkeletonStat size="sm" />
        <SkeletonStat size="sm" />
      </div>
    )
    if (phone)
      return (
        <SheetSection data-testid="shopping-summary" data-block="" aria-busy="true" aria-label="Loading the list">
          <Held name="shopping-summary" content={false}>
            {stats}
          </Held>
        </SheetSection>
      )
    return (
      <SheetGrid columns={2}>
        <Cell data-testid="shopping-summary" data-block="" aria-busy="true" aria-label="Loading the list">
          <Held name="shopping-summary" content={false} fill>
            <div className="flex flex-col gap-4">
              {stats}
              <Skeleton className="h-4 w-4/5" />
            </div>
          </Held>
        </Cell>
        <Cell>
          <Held name="shopping-compare" content={false} fill>
            <ComparisonSkeleton />
          </Held>
        </Cell>
      </SheetGrid>
    )
  }

  const t = data.totals
  const allIn = t.items > 0 && t.checked >= t.items
  const asOf = longDate(meta.data?.prices_as_of ?? data.as_of)
  const source = meta.data?.price_source ?? 'rough estimate'
  const ownShare = 1 - t.estimate_share
  const failing = failingSince !== null && pending > 0 ? now - failingSince : -1

  const body = (
    <div className={cn('flex flex-col gap-4', fade(stale))}>
      <div className="grid grid-cols-3 gap-4">
        <Stat
          size="sm"
          label={t.estimate ? `At ${shopName} (estimate)` : `At ${shopName}`}
          value={
            <span data-testid="list-total">
              <Price amount={t.to_buy_eur} estimate={t.estimate} />
            </span>
          }
        />
        <div className="flex min-w-0 flex-col gap-2">
          <Stat size="sm" label="In basket" value={<span data-testid="basket-count">{`${int(t.checked)} of ${int(t.items)}`}</span>} />
          <Meter thin label="In basket" labelHidden valueHidden value={t.checked} max={Math.max(t.items, 1)} valueText={`${int(t.checked)} of ${int(t.items)}`} />
        </div>
        <Stat size="sm" label="At home" value={int(t.at_home)} />
      </div>
      <p className="text-meta text-fg-2" data-testid="price-provenance">
        {allIn ? 'All in the basket. ' : ''}
        {provenance(t, shopName, source, asOf)}
        {t.estimate && ownShare < 0.2 ? ' Mostly estimates: shops may differ more or less.' : ''}
      </p>
      {failing >= NOT_SYNCED_AFTER_MS && (
        <Notice tone="warn" data-testid="not-synced">
          Not synced yet. {plural(pending, 'change')} will be sent.
        </Notice>
      )}
    </div>
  )

  if (phone)
    return (
      <SheetSection data-testid="shopping-summary" data-block="">
        <Held name="shopping-summary" content>
          {body}
          <Disclosure title="Compare shops" data-testid="shopping-compare" className="mt-3">
            <Comparison shops={data.shops} />
          </Disclosure>
        </Held>
      </SheetSection>
    )
  return (
    <SheetGrid columns={2}>
      <Cell data-testid="shopping-summary" data-block="">
        <Held name="shopping-summary" content fill>
          {body}
        </Held>
      </Cell>
      <Cell>
        <Held name="shopping-compare" content fill>
          <div className={fade(stale)}>
            <Comparison shops={data.shops} />
          </div>
        </Held>
      </Cell>
    </SheetGrid>
  )
}

function ComparisonSkeleton() {
  return (
    <div className="flex flex-col" data-skeleton="">
      {[0, 1, 2].map((i) => (
        <div key={i} className="flex min-h-(--row-h) items-center gap-3 border-line not-first:border-t">
          <Skeleton className={i ? 'h-4 w-1/4' : 'h-3 w-1/5'} />
          <Skeleton className="ml-auto h-4 w-20" />
          <Skeleton className="h-4 w-16" />
        </div>
      ))}
    </div>
  )
}

/** The shops compared: totals, the cheapest marked with a word, and each shop's leaflet (a new tab). */
function Comparison({ shops }: { shops: ShopTotal[] }) {
  const sorted = [...shops].sort((a, b) => a.total_eur - b.total_eur)
  const columns: DataTableColumn<ShopTotal>[] = [
    {
      key: 'shop',
      header: 'Shop',
      cell: (s) => (
        <span className="flex min-w-0 flex-col">
          <span className="flex flex-wrap items-center gap-2">
            {s.name}
            {s.cheapest ? <Badge tone="neutral">Cheapest</Badge> : s.about_same && s.shop_id === sorted[0]?.shop_id && sorted.length > 1 ? <Badge tone="neutral">About the same</Badge> : null}
          </span>
          {s.elsewhere > 0 && <span className="text-meta text-fg-3">{plural(s.elsewhere, 'item')} not stocked: priced elsewhere</span>}
        </span>
      ),
    },
    { key: 'total', header: 'Total (estimate)', numeric: true, cell: (s) => <Price amount={s.total_eur} /> },
    {
      key: 'leaflet',
      header: 'Leaflet',
      headerHidden: true,
      cell: (s) => (
        <TextLink href={s.leaflet_url} external standalone rel="noopener noreferrer" aria-label={`${s.name} leaflet`}>
          Leaflet
        </TextLink>
      ),
    },
  ]
  return <DataTable caption="Shops compared" columns={columns} rows={sorted} rowKey="shop_id" data-testid="shop-comparison" />
}

/* --------------------------------------------------------------------- list */

/**
 * Keeps the list from shrinking under the viewport when its key (mode, shop, days) changes, so
 * scrollY stays put. The last measured height is held in the same render as the change, and
 * given back as the user scrolls up (it only ever ends at the bottom edge of the screen).
 */
function useHoldHeight(ref: RefObject<HTMLElement | null>, key: string) {
  const [measured, setMeasured] = useState(0)
  const [hold, setHold] = useState(0)
  const [prevKey, setPrevKey] = useState(key)
  if (key !== prevKey) {
    setPrevKey(key)
    setHold(Math.max(hold, measured))
  }
  useEffect(() => {
    const el = ref.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => setMeasured(el.scrollHeight))
    observer.observe(el)
    return () => observer.disconnect()
  }, [ref])
  useEffect(() => {
    if (hold <= 0) return
    const onScroll = () => {
      const el = ref.current
      if (!el) return
      const top = el.getBoundingClientRect().top + window.scrollY
      const need = Math.max(0, window.scrollY + window.innerHeight - top)
      setHold((h) => Math.min(h, need))
    }
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [hold, ref])
  return hold > 0 ? { minHeight: hold } : undefined
}

function List({
  data,
  stale,
  mode,
  week,
  onTick,
  holdKey,
}: {
  data: ShoppingOut | undefined
  stale: boolean
  mode: Mode
  week: string
  onTick: (item: ShoppingItem) => void
  holdKey: string
}) {
  const [hideTicked, setHideTicked] = useState(false)
  const pantry = usePantry(week)
  const setPrice = useSetPrice(week)
  const removePrice = useDeletePrice()
  const [failed, setFailed] = useState(false)
  const [priceFor, setPriceFor] = useState<ShoppingItem | null>(null)
  const [recipesFor, setRecipesFor] = useState<ShoppingItem | null>(null)
  const availability = useAvailability()
  const box = useRef<HTMLDivElement>(null)
  const held = useHoldHeight(box, holdKey)
  const rowCount = data ? data.sections.reduce((n, s) => n + s.items.length, 0) : 0
  useEffect(() => {
    if (rowCount) lastRowCount = rowCount
  }, [rowCount])

  if (!data)
    return (
      <SheetSection title="Shopping list" data-testid="shopping-list" data-block="">
        <ListSkeleton rows={lastRowCount} />
      </SheetSection>
    )

  const toggleHome = (i: ShoppingItem) => {
    setFailed(false)
    pantry.mutate({ ingredient_id: i.ingredient_id, at_home: !i.at_home }, { onError: () => setFailed(true) })
  }
  /** Remove my price: at once, with Undo in the toast that puts the same price back. */
  const removeOwn = (item: ShoppingItem, own: OwnPrice) => {
    removePrice.mutate({ ingredient_id: own.ingredient_id, shop_id: own.shop_id })
    toast({
      title: `Your price for ${item.name_en.toLowerCase()} removed`,
      action: {
        label: 'Undo',
        onClick: () =>
          setPrice.mutate({ ingredient_id: own.ingredient_id, shop_id: own.shop_id, price_eur: own.price_eur, amount: own.amount, unit: own.unit, observed_on: own.observed_on }),
      },
    })
  }
  const shopName = data.shops.find((s) => s.shop_id === data.shop_id)?.name ?? data.shop_id
  const menu = (i: ShoppingItem) => (
    <Menu trigger={<IconButton icon="ellipsis" label={`${i.name_en}: more`} />}>
      <MenuItem onSelect={() => setPriceFor(i)}>Set my price…</MenuItem>
      <MenuItem onSelect={() => toggleHome(i)}>{i.at_home ? 'Need to buy it' : 'Have it at home'}</MenuItem>
      <MenuItem onSelect={() => availability.mutate({ ingredient_id: i.ingredient_id, shop_id: data.shop_id, available: false })}>{`Not at ${shopName}`}</MenuItem>
      <MenuItem onSelect={() => setRecipesFor(i)}>Show recipes</MenuItem>
    </Menu>
  )

  // Pantry mode shows the at-home items in their sections, so they can be toggled back.
  const sections =
    mode === 'pantry'
      ? mergeAtHome(data)
      : data.sections.map((s) => ({ ...s, items: s.items.filter((i) => !i.no_longer_needed) })).filter((s) => s.items.length)
  const ticked = data.sections.reduce((n, s) => n + s.items.filter((i) => i.checked && !i.no_longer_needed).length, 0)
  const gone = data.sections.flatMap((s) => s.items.filter((i) => i.no_longer_needed))

  return (
    <SheetSection
      title="Shopping list"
      data-testid="shopping-list"
      data-block=""
      action={
        // Always there in Shop mode (hidden while nothing is ticked), so neither the first tick nor a
        // mode change moves a row or the scroll position.
        <Button
          size="sm"
          variant="ghost"
          aria-pressed={hideTicked}
          className={cn((mode !== 'shop' || (ticked === 0 && !hideTicked)) && 'invisible')}
          onClick={() => setHideTicked(!hideTicked)}
        >
          {hideTicked ? `Show ticked (${ticked})` : `Hide ticked (${ticked})`}
        </Button>
      }
    >
      {failed && (
        <Notice tone="out" role="alert" className="mb-3">
          Couldn&apos;t save. Changed back.
        </Notice>
      )}
      <div ref={box} style={held} className={cn('flex flex-col gap-4', fade(stale))}>
        {sections.map((s) => {
          const items = mode === 'shop' && hideTicked ? s.items.filter((i) => !i.checked) : s.items
          const done = s.items.filter((i) => (mode === 'shop' ? i.checked : i.at_home)).length
          return (
            <section key={s.id} aria-labelledby={`sec-${s.id}`} className="flex flex-col" data-testid={`section-${s.id}`}>
              <AisleHeading id={`sec-${s.id}`} name={s.name} count={`${int(done)} of ${int(s.items.length)}`} />
              <Rows size="lg">
                {items.map((i) => (
                  <ItemRow key={i.ingredient_id} item={i} mode={mode} onTap={() => (mode === 'shop' ? onTick(i) : toggleHome(i))} menu={menu(i)} />
                ))}
              </Rows>
            </section>
          )
        })}
        {(mode === 'shop' && data.at_home.length > 0) || gone.length > 0 || data.cupboard.length > 0 ? (
          <div className="flex flex-col divide-y divide-line border-t border-line">
            {mode === 'shop' && data.at_home.length > 0 && (
              <Disclosure title={`At home (${data.at_home.length})`} data-testid="group-at-home">
                <Rows size="lg">
                  {data.at_home.map((i) => (
                    <ItemRow key={i.ingredient_id} item={i} mode="pantry" onTap={() => toggleHome(i)} menu={menu(i)} />
                  ))}
                </Rows>
              </Disclosure>
            )}
            {gone.length > 0 && (
              <Disclosure title={`No longer needed (${gone.length})`} data-testid="group-gone">
                <Rows size="lg">
                  {gone.map((i) => (
                    <ItemRow key={i.ingredient_id} item={i} mode={mode} onTap={() => onTick(i)} menu={menu(i)} />
                  ))}
                </Rows>
              </Disclosure>
            )}
            {data.cupboard.length > 0 && <Cupboard data={data} week={week} />}
          </div>
        ) : null}
      </div>
      <PriceDialog item={priceFor} data={data} onClose={() => setPriceFor(null)} onRemove={removeOwn} onSave={(change) => setPrice.mutate(change)} />
      <Dialog open={recipesFor !== null} onOpenChange={(o) => !o && setRecipesFor(null)}>
        {recipesFor && (
          <DialogContent size="sm" title={recipesFor.name_en} description={<span lang="lt">{recipesFor.name_lt}</span>}>
            <p className="text-body text-fg">Used in: {[...recipesFor.used_in, ...(recipesFor.used_in_more ? [`${recipesFor.used_in_more} more`] : [])].join(', ')}.</p>
            <DialogActions>
              <DialogClose asChild>
                <Button variant="secondary">Close</Button>
              </DialogClose>
            </DialogActions>
          </DialogContent>
        )}
      </Dialog>
    </SheetSection>
  )
}

/** The list's shape for the last row count: two aisles, the first with up to four rows. */
function ListSkeleton({ rows }: { rows: number }) {
  const first = Math.min(rows, 4)
  return (
    <div className="flex flex-col gap-4" role="status" aria-label="Loading the list">
      {[first, rows - first].filter((n) => n > 0).map((n, s) => (
        <div key={s} className="flex flex-col" data-skeleton="">
          <div className="flex min-h-11 items-center border-b border-line">
            <Skeleton className="h-4 w-32" />
          </div>
          {Array.from({ length: n }, (_, i) => (
            <div key={i} className="flex min-h-16 items-center gap-3 border-line not-first:border-t">
              <Skeleton className="size-5 rounded-sm" />
              <div className="flex min-w-0 flex-1 flex-col gap-2">
                <Skeleton className={i % 2 ? 'h-4 w-1/2' : 'h-4 w-2/5'} />
                <Skeleton className="h-3 w-3/5" />
              </div>
              <Skeleton className="h-4 w-16" />
              <Skeleton className="size-9" />
            </div>
          ))}
        </div>
      ))}
    </div>
  )
}

/**
 * An aisle's heading: its name and how much of it is done. On a phone it sticks under the shell's
 * top edge (the one sticky thing on the page), with a light shadow while it is stuck.
 */
function AisleHeading({ id, name, count }: { id: string; name: string; count: string }) {
  const phone = useIsPhone()
  const ref = useRef<HTMLDivElement>(null)
  const [stuck, setStuck] = useState(false)
  useEffect(() => {
    const el = ref.current
    if (!phone || !el) return
    const onScroll = () => {
      const top = parseFloat(getComputedStyle(el).top) || 0
      const section = el.parentElement
      setStuck(el.getBoundingClientRect().top <= top + 0.5 && !!section && section.getBoundingClientRect().top < top)
    }
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [phone])
  return (
    <div
      ref={ref}
      data-stuck={stuck ? '' : undefined}
      className={cn(
        'flex min-h-11 items-center justify-between gap-3 border-b border-line bg-surface',
        'max-md:sticky max-md:top-(--shell-top) max-md:z-10 max-md:-mx-(--card-pad) max-md:px-(--card-pad)',
        'transition-shadow duration-(--dur-2) data-stuck:shadow-elev-1',
      )}
    >
      <h3 id={id} className="min-w-0 text-body font-semibold text-fg">
        {name}
      </h3>
      <span className="shrink-0 text-meta text-fg-3 tabular-nums">{count}</span>
    </div>
  )
}

/** Sections with the at-home items put back in place (Pantry mode). Same order both ways. */
export function mergeAtHome(data: ShoppingOut): ShoppingOut['sections'] {
  const out = data.sections.map((s) => ({ ...s, items: s.items.filter((i) => !i.no_longer_needed) }))
  for (const i of data.at_home) {
    let sec = out.find((s) => s.id === i.section)
    if (!sec) {
      sec = { id: i.section, name: i.section, items: [] }
      out.push(sec)
    }
    sec.items.push(i)
  }
  const collator = new Intl.Collator('lt')
  for (const s of out) s.items.sort((a, b) => collator.compare(a.name_lt, b.name_lt))
  return out.filter((s) => s.items.length)
}

function Cupboard({ data, week }: { data: ShoppingOut; week: string }) {
  const staple = useBuyStaple(week)
  return (
    <Disclosure title={`From the cupboard (${data.cupboard.length})`} data-testid="group-cupboard">
      <Rows size="lg">
        {data.cupboard.map((c) => (
          <Row
            key={c.ingredient_id}
            leading={<Checkbox checked={c.buy_staple} onChange={(e) => staple.mutate({ ingredient_id: c.ingredient_id, buy_staple: e.target.checked })} />}
            title={
              <>
                <span lang="lt">{c.name_lt}</span> <span className="font-normal text-fg-3">{c.name_en}</span>
              </>
            }
            description="Need to buy"
          />
        ))}
      </Rows>
    </Disclosure>
  )
}

/** "lazy cabbage rolls and pork loin", "cocoa quark cream and 2 more". */
function usedIn(i: ShoppingItem): string {
  const names = i.used_in.map((u) => u.toLowerCase())
  if (i.used_in_more) return `${names.join(', ')} and ${int(i.used_in_more)} more`
  if (names.length < 2) return names.join('')
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
}

/**
 * One item. Its control is the leading checkbox (Shop: in the basket) or switch (Pantry: at home);
 * the whole row except the menu is that control's label, so a tap anywhere on it ticks.
 */
function ItemRow({ item: i, mode, onTap, menu }: { item: ShoppingItem; mode: Mode; onTap: () => void; menu: ReactNode }) {
  const phone = useIsPhone()
  const own = i.price_source === 'owner'
  const seen = i.price_source === 'observed'
  const loose = i.packs.length === 0
  const pieces = loose && i.piece_g ? Math.round(i.bought / i.piece_g) : null
  const pack = loose ? `${amountText(i.bought, i.unit)}${pieces ? ` (≈ ${formatAmount(pieces, 'pcs')})` : ''}` : packLine(i.packs, i.unit)
  const ticked = mode === 'shop' && i.checked
  const home = i.at_home
  const leftover = i.leftover_warn && i.leftover > 0 ? `About ${amountText(i.leftover, i.unit)} left over.` : ''
  // On a phone the line keeps to the English name (and a leftover); the recipes are in the menu.
  const reason = !phone && i.used_in.length ? ` For ${usedIn(i)}.` : ''
  const description = `${i.name_en}.${reason}${leftover ? ` ${leftover}` : ''}`
  const control = mode === 'shop' ? <Checkbox checked={ticked} onChange={onTap} /> : <Switch checked={home} onChange={onTap} />
  return (
    <Row
      data-testid={`item-${i.ingredient_id}`}
      leading={control}
      title={
        <span lang="lt" className={ticked ? 'text-fg-2 line-through' : undefined}>
          {i.name_lt}
        </span>
      }
      description={description}
      below={i.grew_by ? <Badge state="warning">More needed since you ticked it</Badge> : undefined}
      value={
        home && mode === 'pantry' ? (
          <span className="inline-flex items-center gap-1">
            <Icon name="house" size={16} />
            At home
          </span>
        ) : (
          <span className="flex flex-col items-end">
            <span className={ticked ? 'text-fg-2' : undefined}>{pack}</span>
            {!home && (
              <span className="text-meta font-normal text-fg-2">
                <Price amount={i.price_eur} estimate={!own && !seen} />
              </span>
            )}
          </span>
        )
      }
      action={menu}
    />
  )
}

/* ----------------------------------------------------------------- my price */

/** "≈ €8.49 a kg, an estimate (prices of 25 Nov 2026)": the price the list uses now and where it comes from. */
function priceNowValue(item: ShoppingItem, shop: string, per: string): string {
  const at = `${item.price_source === 'estimate' ? '≈ ' : ''}${money(item.unit_price_eur)} ${per}`
  if (item.price_source === 'owner') return `${at}, your price`
  if (item.price_source === 'observed') return `${at}, ${checkedAt(shop, item.price_as_of)}`
  return `${at}, an estimate (prices of ${longDate(item.price_as_of)})`
}

/** The price the list uses now, and where it comes from. */
export function priceNow(item: ShoppingItem, shop: string, per: string): string {
  return `Now: ${priceNowValue(item, shop, per)}.`
}

type PriceSave = { ingredient_id: string; shop_id: string | null; price_eur: number; amount: number; unit: 'g' | 'ml' | 'pcs' }

/** "Set my price": shop (preferred + any), price (comma or dot), for how much (the pack). */
function PriceDialog({
  item,
  data,
  onClose,
  onRemove,
  onSave,
}: {
  item: ShoppingItem | null
  data: ShoppingOut
  onClose: () => void
  onRemove: (item: ShoppingItem, own: OwnPrice) => void
  onSave: (change: PriceSave) => void
}) {
  const priceRef = useRef<HTMLInputElement>(null)
  return (
    <Dialog open={item !== null} onOpenChange={(o) => !o && onClose()}>
      {item && (
        <DialogContent
          size="sm"
          title="Set my price"
          description={
            <>
              <span lang="lt">{item.name_lt}</span>, {item.name_en.toLowerCase()}
            </>
          }
          // The shop comes prefilled with the list's shop, so the form starts on the price.
          onOpenAutoFocus={(e) => {
            e.preventDefault()
            priceRef.current?.focus()
          }}
        >
          <PriceForm key={item.ingredient_id} item={item} data={data} priceRef={priceRef} onClose={onClose} onRemove={onRemove} onSave={onSave} />
        </DialogContent>
      )}
    </Dialog>
  )
}

function PriceForm({
  item,
  data,
  priceRef,
  onClose,
  onRemove,
  onSave,
}: {
  item: ShoppingItem
  data: ShoppingOut
  priceRef: RefObject<HTMLInputElement>
  onClose: () => void
  onRemove: (item: ShoppingItem, own: OwnPrice) => void
  onSave: (change: PriceSave) => void
}) {
  const prices = usePrices()
  const unit = item.unit
  const first = item.packs[0]
  const defaultAmount = first ? first.amount : unit === 'pcs' ? 1 : 1000
  const own = item.price_source === 'owner'
  const listShop = data.shops.find((s) => s.shop_id === data.shop_id)?.name ?? data.shop_id
  const [shop, setShop] = useState<string>(data.shop_id)
  const [price, setPriceText] = useState(own ? num(unit === 'pcs' ? item.unit_price_eur * defaultAmount : (item.unit_price_eur * defaultAmount) / 1000, 2) : '')
  const [amount, setAmount] = useState(String(defaultAmount))
  const [error, setError] = useState<{ price?: string; amount?: string }>({})

  const existing = prices.data?.items.find((p) => p.ingredient_id === item.ingredient_id && (p.shop_id ?? 'any') === shop)
  const p = parseDecimal(price)
  const a = parseDecimal(amount)
  const per = p !== undefined && a ? (unit === 'pcs' ? p / a : (p / a) * 1000) : null
  const perUnit = unit === 'pcs' ? 'a piece' : unit === 'g' ? 'a kg' : 'a litre'

  const save = () => {
    const e: typeof error = {}
    if (p === undefined || p <= 0 || p > 1000) e.price = 'Enter a price, for example 2,19 or 2.19.'
    if (a === undefined || a <= 0) e.amount = `Enter how much it is for, in ${unit}.`
    setError(e)
    if (e.price || e.amount || p === undefined || a === undefined) return
    onSave({ ingredient_id: item.ingredient_id, shop_id: shop === 'any' ? null : shop, price_eur: p, amount: a, unit })
    onClose()
  }
  const onEnter = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key !== 'Enter') return
    e.preventDefault()
    save()
  }

  return (
    <div className="flex flex-col gap-4">
      <Facts data-testid="price-now" items={[{ label: 'Now', value: priceNowValue(item, listShop, perUnit) }]} />
      <Field label="Shop">
        <Select value={shop} onValueChange={setShop} options={[...data.shops.map((s) => ({ value: s.shop_id, label: s.name })), { value: 'any', label: 'Any shop' }]} />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Price €" error={error.price}>
          <Input ref={priceRef} value={price} onChange={(e) => setPriceText(e.target.value)} inputMode="decimal" onKeyDown={onEnter} />
        </Field>
        <Field label={`For (${unit})`} error={error.amount} hint={per !== null && Number.isFinite(per) ? `${money(per)} ${perUnit}` : undefined}>
          <Input value={amount} onChange={(e) => setAmount(e.target.value)} inputMode="decimal" onKeyDown={onEnter} />
        </Field>
      </div>
      <DialogActions
        back={
          existing ? (
            <Button
              variant="secondary"
              onClick={() => {
                onRemove(item, existing)
                onClose()
              }}
            >
              Remove my price
            </Button>
          ) : undefined
        }
      >
        <DialogClose asChild>
          <Button variant="ghost">Cancel</Button>
        </DialogClose>
        <Button onClick={save}>Save</Button>
      </DialogActions>
    </div>
  )
}
