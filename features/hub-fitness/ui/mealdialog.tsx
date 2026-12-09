// The meal dialog: swap, keep, portion and log
// one plan entry. Opened from a week-grid cell, a phone day row, or Today's row menu ("Swap…").
import {
  Badge,
  Button,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  ErrorState,
  Menu,
  MenuItem,
  MetaList,
  Notice,
  NumberField,
  Row,
  Rows,
  SectionHeader,
  Skeleton,
  Switch,
  TextLink,
  useIsPhone,
} from '@homehub/sdk'
import { useEffect, useRef, useState } from 'react'
import { focusDialogStart, focusQuietly, useUndoWindow } from './blocks'
import { useAlternatives, useLogMeal, useMeta, usePatchEntry, usePlan, useRecipe } from './hooks'
import { SLOT_LABEL } from './meals'
import { OtherFoodDialog } from './today'
import { hasPlan, type Alternative, type PlanEntry, type Slot, type TodayMeal } from './types'
import { approx, grams, kcal, minutes, num } from './units'
import { checkedAt, dayLong, dayShort, longDate, todayIso } from './weeks'

/** The recipe browser's meal-type chip for a slot. */
export function slotType(slot: Slot): string {
  return slot === 'snack1' ? 'snack' : slot
}

/** "Thu dinner". */
export function entryTitle(date: string, label: string): string {
  return `${dayShort(date)} ${label.toLowerCase()}`
}

export function MealDialog({
  week,
  date,
  slot,
  open,
  onOpenChange,
}: {
  week: string
  date: string
  slot: Slot
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const plan = usePlan(week)
  const data = hasPlan(plan.data) ? plan.data : null
  const entry = data?.days.find((d) => d.date === date)?.entries.find((e) => e.slot === slot) ?? null
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {/* Opens on the meal's name: the first control would be the portion's minus. The kit gives
          focus back to what opened it (the cell, the row, or Today's menu button). */}
      <DialogContent title={entry ? entryTitle(date, entry.slot_label) : 'Meal'} onOpenAutoFocus={(e) => focusDialogStart(e)}>
        {entry ? (
          <Body week={week} date={date} entry={entry} close={() => onOpenChange(false)} />
        ) : plan.isError ? (
          <ErrorState title="Couldn't load the meal." onRetry={() => void plan.refetch()} />
        ) : (
          <div className="flex flex-col gap-3" aria-busy="true">
            <Skeleton className="h-5 w-3/5" />
            <Skeleton className="h-4 w-4/5" />
            <Skeleton className="h-36 w-full" />
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}

/** The words for a logged meal: "Eaten", "Skipped" or "Other, 240 kcal". */
function LogBadge({ log }: { log: NonNullable<PlanEntry['log']> }) {
  if (log.status === 'eaten') return <Badge state="ok">Eaten</Badge>
  if (log.status === 'skipped') return <Badge icon="x">Skipped</Badge>
  return <Badge icon="pencil">{`Other, ${kcal(log.kcal)}`}</Badge>
}

function Body({ week, date, entry, close }: { week: string; date: string; entry: PlanEntry; close: () => void }) {
  const today = todayIso()
  const past = date < today
  const meta = useMeta()
  const patch = usePatchEntry(week)
  const log = useLogMeal()
  const recipe = useRecipe(entry.recipe_id, { entry: `${date}.${entry.slot}` })
  const isLeftover = entry.kind === 'leftover'
  const canSwap = !past && !entry.log && !isLeftover
  const alts = useAlternatives(week, date, entry.slot, canSwap)
  const [portion, setPortion] = useState(entry.portion)
  const [failed, setFailed] = useState(false)
  const [other, setOther] = useState(false)
  const [undo, setUndo] = useUndoWindow<{ recipe_id: string; portion: number; preview: { short_en: string; kcal: number; protein_g: number } }>()
  const heading = useRef<HTMLHeadingElement>(null)
  const sendTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  // The server's answer moves the portion only when the person is not stepping.
  useEffect(() => {
    if (!sendTimer.current) setPortion(entry.portion)
  }, [entry.portion])
  useEffect(
    () => () => {
      if (sendTimer.current) clearTimeout(sendTimer.current)
    },
    [],
  )

  const f = entry.portion > 0 ? portion / entry.portion : 1
  const shownKcal = Math.round(entry.kcal * f)
  const shownProtein = Math.round(entry.protein_g * f)
  const cost = recipe.data ? recipe.data.cost_per_portion_eur * portion : null
  const asOf = meta.data ? longDate(meta.data.prices_as_of) : null
  const r = recipe.data
  const shop = r ? (meta.data?.shops.find((x) => x.id === r.shop_id)?.name ?? r.shop_id) : ''
  const checked = r && !r.cost_is_estimate && r.cost_checked_on ? checkedAt(shop, r.cost_checked_on, true) : null

  const onFail = () => {
    setFailed(true)
    setPortion(entry.portion)
  }

  const stepPortion = (p: number | null) => {
    if (p === null || p < 0.5 || p > 2) return
    setFailed(false)
    setPortion(p)
    if (sendTimer.current) clearTimeout(sendTimer.current)
    // Quick steps are sent once the portion rests for 400 ms.
    sendTimer.current = setTimeout(() => {
      sendTimer.current = null
      patch.mutate({ date, slot: entry.slot, portion: p }, { onError: onFail })
    }, 400)
  }

  const swapTo = (a: Alternative) => {
    setFailed(false)
    const before = { recipe_id: entry.recipe_id, portion: entry.portion, preview: { short_en: entry.short_en, kcal: entry.kcal, protein_g: entry.protein_g } }
    patch.mutate(
      { date, slot: entry.slot, recipe_id: a.recipe_id, portion: a.portion, preview: { short_en: a.short_en, kcal: a.kcal, protein_g: a.protein_g } },
      { onError: onFail },
    )
    setPortion(a.portion)
    setUndo(before)
    // Focus goes to the new current meal's heading.
    requestAnimationFrame(() => focusQuietly(heading.current))
  }

  const undoSwap = () => {
    if (!undo) return
    patch.mutate({ date, slot: entry.slot, recipe_id: undo.recipe_id, portion: undo.portion, preview: undo.preview }, { onError: onFail })
    setPortion(undo.portion)
    setUndo(null)
    requestAnimationFrame(() => focusQuietly(heading.current))
  }

  const logAs = (status: 'eaten' | 'skipped' | 'planned') =>
    log.mutate(status === 'planned' ? { date, slot: entry.slot, status } : { date, slot: entry.slot, status, kcal: status === 'eaten' ? entry.kcal : 0, protein_g: status === 'eaten' ? entry.protein_g : 0 }, {
      onError: () => setFailed(true),
    })

  // "Ate something else…" reuses Today's dialog, prefilled from this meal.
  const asToday: TodayMeal = {
    slot: entry.slot,
    slot_label: entry.slot_label,
    recipe_id: entry.recipe_id,
    short_en: entry.short_en,
    kind: entry.kind,
    portion: entry.portion,
    kcal: entry.kcal,
    protein_g: entry.protein_g,
    leftover_from: null,
    leftover_from_day: null,
    status: entry.log?.status ?? 'planned',
    log: entry.log ? { kcal: entry.log.kcal, protein_g: entry.log.protein_g, label: null } : null,
  }

  const recipeHref = `/fitness/meals/recipes/${entry.recipe_id}?entry=${date}.${entry.slot}`
  const pickHref = `/fitness/meals/recipes?pick=${date}.${entry.slot}&week=${week}&type=${slotType(entry.slot)}`
  const slotWords = (ref: { date: string; slot: Slot }) => `${dayLong(ref.date)} ${SLOT_LABEL[ref.slot].toLowerCase()}`

  return (
    <div className="flex flex-col gap-5">
      <section aria-labelledby="meal-current" className="flex flex-col gap-1.5">
        <h3 id="meal-current" ref={heading} tabIndex={-1} data-dialog-start className="text-heading text-fg outline-none" data-testid="current-meal">
          {entry.short_en}
        </h3>
        <MetaList
          data-testid="current-meal-line"
          className="tabular-nums"
          items={[`${num(portion, 2)} ${portion === 1 ? 'portion' : 'portions'}`, kcal(shownKcal), `${grams(shownProtein)} protein`, cost !== null ? approx(cost, recipe.data?.cost_is_estimate ?? true) : null]}
        />
        {isLeftover && entry.leftover_of && <p className="text-meta text-fg-2">Leftover from {slotWords(entry.leftover_of)}.</p>}
        {entry.feeds && <p className="text-meta text-fg-2">Makes leftovers for {slotWords(entry.feeds)}.</p>}
        {entry.log && (
          <div className="mt-1">
            <LogBadge log={entry.log} />
          </div>
        )}
        {entry.retired && (
          <Notice tone="warn" className="mt-2">
            This recipe is no longer in the catalog.
          </Notice>
        )}
        {failed && (
          <Notice tone="out" role="alert" className="mt-2">
            Couldn&apos;t save. Changed back.
          </Notice>
        )}
      </section>

      {!isLeftover && !entry.log && !past && (
        <NumberField
          label="Portion"
          value={portion}
          onValueChange={stepPortion}
          min={0.5}
          max={2}
          step={0.25}
          decreaseLabel="Smaller portion"
          increaseLabel="Bigger portion"
          data-testid="portion-stepper"
        />
      )}

      {isLeftover ? (
        !entry.log &&
        !past && (
          <Notice
            action={
              <Button size="sm" variant="secondary" onClick={() => patch.mutate({ date, slot: entry.slot, cook_fresh: true }, { onError: onFail })}>
                Cook something fresh instead
              </Button>
            }
          >
            Leftovers come with the meal they were cooked with.
          </Notice>
        )
      ) : canSwap ? (
        <section aria-labelledby="alts-title" className="flex flex-col gap-2">
          <SectionHeader
            id="alts-title"
            level={3}
            title="Swap for"
            action={
              undo ? (
                <Button size="sm" variant="ghost" onClick={undoSwap}>
                  Undo swap
                </Button>
              ) : undefined
            }
          />
          <Alternatives query={alts} onPick={swapTo} slot={entryTitle(date, entry.slot_label)} />
          <div>
            <TextLink to={pickHref} standalone>
              More recipes
            </TextLink>
          </div>
        </section>
      ) : null}

      {!entry.log && !past && (
        <Switch checked={entry.locked} label="Keep this meal when regenerating" onChange={(e) => patch.mutate({ date, slot: entry.slot, locked: e.target.checked }, { onError: () => setFailed(true) })} />
      )}
      <p className="text-meta text-fg-3" data-testid="meal-cost-source">
        {checked ? `Costs: ${checked}.` : `Costs are estimates${asOf ? ` (prices of ${asOf})` : ''}.`}
      </p>

      {/* The actions stay in view at the bottom of the dialog, however long the list above is. */}
      <DialogActions className="sticky bottom-0 mt-0 border-t border-line bg-surface pt-3">
        <Button variant="secondary" to={recipeHref} onClick={close}>
          Open recipe
        </Button>
        {date <= today && (
          <Menu trigger={<Button variant="secondary">Log</Button>}>
            {entry.log ? (
              <>
                <MenuItem onSelect={() => logAs('planned')}>Mark as planned</MenuItem>
                {entry.log.status !== 'skipped' && <MenuItem onSelect={() => logAs('skipped')}>Skipped</MenuItem>}
              </>
            ) : (
              <>
                <MenuItem onSelect={() => logAs('eaten')}>Ate it</MenuItem>
                <MenuItem onSelect={() => logAs('skipped')}>Skipped</MenuItem>
              </>
            )}
            <MenuItem onSelect={() => setOther(true)}>Ate something else…</MenuItem>
          </Menu>
        )}
        <DialogClose asChild>
          <Button variant="secondary">Close</Button>
        </DialogClose>
      </DialogActions>
      <OtherFoodDialog
        target={other ? asToday : null}
        date={date}
        onClose={() => setOther(false)}
        onSave={(_, values) => log.mutate({ date, slot: entry.slot, status: 'other', ...values }, { onError: () => setFailed(true) })}
      />
    </div>
  )
}

function Alternatives({ query, onPick, slot }: { query: ReturnType<typeof useAlternatives>; onPick: (a: Alternative) => void; slot: string }) {
  const phone = useIsPhone()
  if (query.isError) return <ErrorState title="Couldn't load alternatives." onRetry={() => void query.refetch()} />
  if (!query.data)
    return (
      <Rows aria-hidden="true">
        {Array.from({ length: 8 }, (_, i) => (
          <li key={i} className="flex min-h-14 items-center gap-3" data-skeleton="">
            <div className="flex min-w-0 flex-1 flex-col gap-2">
              <Skeleton className={i % 2 ? 'h-4 w-1/2' : 'h-4 w-2/5'} />
              <Skeleton className="h-3 w-3/5" />
            </div>
            <Skeleton className="h-4 w-28" />
          </li>
        ))}
      </Rows>
    )
  if (query.data.items.length === 0) return <p className="text-body text-fg-2">No other recipe fits this slot.</p>
  return (
    <Rows aria-label={`Alternatives for ${slot}`} data-testid="alternatives">
      {query.data.items.map((a) => {
        const facts = `${kcal(a.kcal)}, ${grams(a.protein_g)} protein, ${minutes(a.active_min)}`
        // On a phone the numbers go under the reason, so the name keeps its room.
        return <Row key={a.recipe_id} onClick={() => onPick(a)} title={a.short_en} description={a.reason} value={phone ? undefined : facts} below={phone ? facts : undefined} />
      })}
    </Rows>
  )
}
