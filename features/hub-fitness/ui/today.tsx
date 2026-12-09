// Today: how much can I still eat today, and
// what is next? One sheet: the hero (energy left, the two meters, the weight row) beside today's
// meals, then today's workout. Exactly three blocks (`data-block`).
import {
  Badge,
  Button,
  Cell,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  EmptyState,
  ErrorState,
  Field,
  IconButton,
  Input,
  Menu,
  MenuItem,
  Meter,
  MetaList,
  Notice,
  NumberField,
  Row,
  Rows,
  Sheet,
  SheetGrid,
  SheetSection,
  Skeleton,
  SkeletonStat,
  Stat,
  TextLink,
  toast,
  useIsPhone,
  usePageTitle,
} from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { focusQuietly } from './blocks'
import { TabPage } from './frame'
import { Held, useHeld } from './held'
import { prefetch, useAddExtra, useDeleteExtra, useGenerate, useGenerateProgram, useLogMeal, useProfile, useSaveWeight, useStartWorkout, useToday, useWorkout, useWorkoutPlan } from './hooks'
import { MealDialog } from './mealdialog'
import { clientId } from './queue'
import type { PlanExercise, TodayData, TodayMeal, TodayWorkout, Workout, WorkoutExercise } from './types'
import { aboutMinutes, bodyKg, grams, int, kcal, kcalNum, load, parseDecimal, plural } from './units'
import { dateLabel, isIsoDate, todayIso, weekOf } from './weeks'

/* ------------------------------------------------------------------- sizes */

/**
 * The workout body keeps one height in every state: three kit rows with a title and a
 * description (56 px each) and the two hairlines between them.
 */
export const WORKOUT_BODY_H = 3 * 56 + 2

/* --------------------------------------------------------------------- screen */

export function TodayPage() {
  usePageTitle('Today', 'Fitness')
  const [params, setParams] = useSearchParams()
  const today = todayIso()
  const asked = params.get('date')
  const date = asked && isIsoDate(asked) && asked < today ? asked : undefined
  const query = useToday(date)
  const client = useQueryClient()
  const navigate = useNavigate()

  // A future or malformed date is corrected with replace.
  useEffect(() => {
    if (asked !== null && !date) {
      const next = new URLSearchParams(params)
      next.delete('date')
      setParams(next, { replace: true })
    }
  }, [asked, date, params, setParams])

  // M5: after Today loads, today's session and today's recipes are prefetched.
  const data = query.data?.profile ? query.data : null
  useEffect(() => {
    if (!data || date) return
    void prefetch(client, 'workouts/plan')
    for (const m of data.meals) void prefetch(client, `recipes/${m.recipe_id}`, { entry: `${data.date}.${m.slot}` })
  }, [data, date, client])

  return (
    <TabPage>
      <Sheet>
        {date && (
          <SheetSection>
            <Notice
              data-testid="past-day"
              action={
                <Button size="sm" variant="secondary" onClick={() => navigate('/fitness', { replace: true })}>
                  Back to today
                </Button>
              }
            >
              Showing {dateLabel(date)}.
            </Notice>
          </SheetSection>
        )}
        <SheetGrid columns="5-7">
          <Hero query={query} />
          <Meals query={query} past={!!date} />
        </SheetGrid>
        <WorkoutSection query={query} past={!!date} />
      </Sheet>
    </TabPage>
  )
}

type TodayQuery = ReturnType<typeof useToday>

/* ----------------------------------------------------------------------- hero */

function Hero({ query }: { query: TodayQuery }) {
  const data = query.data?.profile ? query.data : null
  if (!data) {
    return (
      <Cell data-testid="today-hero" data-block="">
        <Held name="today-hero" content={false} fill>
          {query.isError ? <ErrorState title="Couldn't load today." onRetry={() => void query.refetch()} /> : <HeroSkeleton />}
        </Held>
      </Cell>
    )
  }
  const target = data.targets?.kcal ?? 0
  const protein = data.targets?.protein_g ?? 0
  const eaten = data.eaten.kcal
  const nothing = eaten === 0 && data.meals.every((m) => m.status === 'planned') && data.extras.length === 0
  const over = eaten - target
  // Over by more than 10% is a warning; the label "Over today" is the word beside the colour. Never red.
  const warnOver = target > 0 && over > target * 0.1
  const proteinEaten = data.eaten.protein_g
  const proteinLeft = protein - proteinEaten
  return (
    <Cell data-testid="today-hero" data-block="">
      <Held name="today-hero" content fill>
        <div className="flex flex-1 flex-col gap-5">
          <Stat
            size="hero"
            label={over > 0 ? 'Over today' : 'Left today'}
            value={<span data-testid="hero-kcal">{kcal(over > 0 ? over : target - eaten)}</span>}
            note={nothing ? 'Nothing logged yet' : undefined}
            tone={warnOver ? 'warn' : 'neutral'}
          />
          <div className="flex flex-col gap-4">
            <Meter
              data-testid="kcal-meter"
              label="Eaten"
              value={eaten}
              max={target * 1.15}
              target={target}
              valueText={`${kcalNum(eaten)} of ${kcal(target)}`}
            />
            <Meter
              data-testid="protein-meter"
              label="Protein"
              value={proteinEaten}
              max={protein * 1.15}
              target={protein}
              valueText={`${int(proteinEaten)} of ${grams(protein)}, ${proteinLeft > 0 ? `${grams(proteinLeft)} to go` : 'target reached'}`}
            />
          </div>
          <Rows className="mt-auto border-t border-line">
            <WeightRow data={data} />
          </Rows>
        </div>
      </Held>
    </Cell>
  )
}

function HeroSkeleton() {
  return (
    <div className="flex flex-1 flex-col gap-5" aria-busy="true" aria-label="Loading today">
      <SkeletonStat size="hero" />
      <div className="flex flex-col gap-4">
        <MeterSkeleton />
        <MeterSkeleton />
      </div>
      <div className="mt-auto flex min-h-14 items-center gap-3 border-t border-line">
        <Skeleton className="h-4 w-1/3" />
        <Skeleton className="ml-auto h-9 w-24" />
      </div>
    </div>
  )
}

function MeterSkeleton() {
  return (
    <div className="flex flex-col gap-1.5" data-skeleton="">
      <Skeleton className="h-4 w-full" />
      <Skeleton className="h-2 w-full" />
    </div>
  )
}

/* ---------------------------------------------------------------- weight row */

function WeightRow({ data }: { data: TodayData }) {
  const w = data.weight
  const [editing, setEditing] = useState(false)
  const save = useSaveWeight()
  const row = useRef<HTMLLIElement>(null)
  const start = w.today_kg ?? w.last_kg ?? 80
  const close = () => {
    setEditing(false)
    // Back to the pencil (or "Log weight"): whichever button the row shows now.
    requestAnimationFrame(() => focusQuietly(row.current?.querySelector('button')))
  }
  if (editing)
    return (
      <li ref={row} className="py-3">
        <WeightEditor
          initial={start}
          onCancel={close}
          onSave={(kg) => {
            save.mutate({ date: data.date, kg })
            close()
          }}
        />
      </li>
    )
  const description =
    w.today_kg !== null
      ? w.trend_kg !== null
        ? `Trend ${bodyKg(w.trend_kg)}`
        : undefined
      : w.last_kg !== null && w.last_date
        ? `Last ${bodyKg(w.last_kg)} on ${dateLabel(w.last_date)}`
        : 'Not logged yet'
  return (
    <Row
      ref={row}
      data-testid="weight-row"
      title="Weight"
      description={save.isError ? "Couldn't save. Changed back." : description}
      value={w.today_kg !== null ? `${bodyKg(w.today_kg)} today` : undefined}
      action={
        w.today_kg !== null ? (
          <IconButton icon="pencil" label="Change today's weight" onClick={() => setEditing(true)} />
        ) : (
          <Button size="sm" variant="secondary" onClick={() => setEditing(true)}>
            Log weight
          </Button>
        )
      }
    />
  )
}

/**
 * The weight, edited in place in Today's weight row: 0.1 kg steps, typing
 * (a comma works), Enter saves, Esc cancels. 35 to 300 kg.
 */
function WeightEditor({ initial, onSave, onCancel }: { initial: number; onSave: (kg: number) => void; onCancel: () => void }) {
  const [value, setValue] = useState<number | null>(Math.round(initial * 10) / 10)
  const [invalid, setInvalid] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    focusQuietly(input.current)
    input.current?.select()
  }, [])
  const commit = () => {
    if (value === null || value < 35 || value > 300) {
      setInvalid(true)
      return
    }
    onSave(Math.round(value * 10) / 10)
  }
  // Enter saves here, not through `onCommit`: that also fires when focus leaves the box, and
  // leaving it for "Cancel" must not save.
  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key !== 'Enter') return
    e.preventDefault()
    commit()
  }
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-3 gap-y-2" data-testid="weight-editor">
      <NumberField
        ref={input}
        label="Weight"
        value={value}
        onValueChange={(v) => {
          setValue(v)
          setInvalid(false)
        }}
        step={0.1}
        min={35}
        max={300}
        unit="kg"
        decreaseLabel="0.1 kg less"
        increaseLabel="0.1 kg more"
        error={invalid ? 'Enter a weight from 35 to 300 kg.' : undefined}
        onKeyDown={onKeyDown}
        onCancel={onCancel}
        data-testid="weight-value"
      />
      <div className="flex items-center gap-2">
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button variant="secondary" onClick={commit}>
          Save
        </Button>
      </div>
    </div>
  )
}

/* ----------------------------------------------------------------------- meals */

function Meals({ query, past }: { query: TodayQuery; past: boolean }) {
  const data = query.data?.profile ? query.data : null
  const profile = useProfile()
  const log = useLogMeal()
  const [swap, setSwap] = useState<TodayMeal | null>(null)
  const [other, setOther] = useState<TodayMeal | 'extra' | null>(null)
  const [failed, setFailed] = useState(false)
  const controls = useRef(new Map<string, HTMLButtonElement | null>())
  const addFood = (
    <Button size="sm" variant="ghost" icon="plus" disabled={!data} onClick={() => setOther('extra')}>
      Add food
    </Button>
  )

  if (!data) {
    const rows = profile.data?.profile?.meals_per_day ?? 4
    return (
      <Cell title="Today's meals" action={addFood} data-testid="today-meals" data-block="">
        <Held name="today-meals" content={false} fill>
          {query.isError ? <ErrorState title="Couldn't load today's meals." onRetry={() => void query.refetch()} /> : <MealSkeleton rows={rows} />}
        </Held>
      </Cell>
    )
  }

  const run = (meal: TodayMeal, change: Parameters<typeof log.mutate>[0]) => {
    setFailed(false)
    log.mutate(change, {
      onError: () => {
        setFailed(true)
        focusQuietly(controls.current.get(meal.slot))
      },
    })
  }
  const planned = (m: TodayMeal) => run(m, { date: data.date, slot: m.slot, status: 'planned' })
  const ate = (m: TodayMeal) => run(m, { date: data.date, slot: m.slot, status: 'eaten', kcal: m.kcal, protein_g: m.protein_g })
  const skipped = (m: TodayMeal) => run(m, { date: data.date, slot: m.slot, status: 'skipped', kcal: 0, protein_g: 0 })
  const empty = data.meals.length === 0 && data.extras.length === 0

  return (
    <Cell title="Today's meals" action={addFood} data-testid="today-meals" data-block="">
      <Held name="today-meals" content fill>
        {empty ? (
          <NoPlan date={data.date} past={past} />
        ) : (
          <Rows size="lg" aria-label="Meals">
            {data.meals.map((m) => (
              <MealRow
                key={m.slot}
                meal={m}
                date={data.date}
                past={past}
                controlRef={(el) => controls.current.set(m.slot, el)}
                onStatus={() => (m.status === 'planned' ? ate(m) : planned(m))}
                onPlanned={() => planned(m)}
                onSkipped={() => skipped(m)}
                onOther={() => setOther(m)}
                onSwap={() => setSwap(m)}
              />
            ))}
            {data.extras.map((x) => (
              <ExtraRow key={x.id} id={x.id} date={data.date} label={x.label} kcalValue={x.kcal} protein={x.protein_g} onFailed={() => setFailed(true)} />
            ))}
          </Rows>
        )}
        {failed && (
          <Notice tone="out" role="alert" className="mt-3">
            Couldn&apos;t save. Changed back.
          </Notice>
        )}
        {data.has_plan && (
          <div className="mt-auto pt-3">
            <TextLink to={`/fitness/meals?week=${weekOf(data.date)}`} standalone>
              Week plan
            </TextLink>
          </div>
        )}
        <OtherFoodDialog
          target={other}
          date={data.date}
          onClose={() => setOther(null)}
          onSave={(m, values) => {
            if (m === 'extra') return
            run(m, { date: data.date, slot: m.slot, status: 'other', ...values })
          }}
        />
        {swap && <MealDialog week={data.plan_week} date={data.date} slot={swap.slot} open onOpenChange={(o) => !o && setSwap(null)} />}
      </Held>
    </Cell>
  )
}

/** The meal rows' shape while today loads: the same count and height as the rows to come, and the link. */
function MealSkeleton({ rows }: { rows: number }) {
  return (
    <>
      <MealSkeletonRows rows={rows} />
      <div className="mt-auto pt-3">
        <Skeleton className="h-6 w-24" />
      </div>
    </>
  )
}

function MealSkeletonRows({ rows }: { rows: number }) {
  return (
    <Rows size="lg" aria-busy="true" aria-label="Loading today's meals">
      {Array.from({ length: rows }, (_, i) => (
        <li key={i} className="flex min-h-16 items-center gap-3" data-skeleton="">
          <div className="flex min-w-0 flex-1 flex-col gap-2">
            <Skeleton className={i % 2 ? 'h-4 w-1/2' : 'h-4 w-2/5'} />
            <Skeleton className="h-3 w-3/5" />
          </div>
          <Skeleton className="h-7 w-16" />
          <Skeleton className="size-9" />
        </li>
      ))}
    </Rows>
  )
}

function NoPlan({ date, past }: { date: string; past: boolean }) {
  const week = weekOf(date)
  const generate = useGenerate(week)
  if (past) return <EmptyState title="No meals were planned for this day." />
  return (
    <EmptyState
      data-testid="today-no-plan"
      title="No meal plan for this week."
      action={
        <div className="flex flex-col items-start gap-3">
          <Button variant="secondary" loading={generate.isPending} onClick={() => generate.mutate()}>
            Plan this week
          </Button>
          {generate.isError && (
            <Notice tone="out" role="alert">
              Couldn&apos;t plan the week. Try again.
            </Notice>
          )}
        </div>
      }
    />
  )
}

/** The recipe page opened from Today goes back to Today. */
const FROM_TODAY_BACK = { back: { to: '/fitness', label: 'Today' } }

/** One planned meal: the name, its slot, energy and protein; the status control and the menu. */
function MealRow({
  meal: m,
  date,
  past,
  onStatus,
  onPlanned,
  onSkipped,
  onOther,
  onSwap,
  controlRef,
}: {
  meal: TodayMeal
  date: string
  past: boolean
  onStatus: () => void
  onPlanned: () => void
  onSkipped: () => void
  onOther: () => void
  onSwap: () => void
  controlRef: (el: HTMLButtonElement | null) => void
}) {
  const href = `/fitness/meals/recipes/${m.recipe_id}?entry=${date}.${m.slot}`
  const other = m.status === 'other' && m.log
  const shownKcal = other ? m.log!.kcal : m.kcal
  const shownProtein = other ? (m.log!.protein_g ?? 0) : m.protein_g
  const leftover = m.kind === 'leftover' ? (m.leftover_from_day ? `Leftover from ${m.leftover_from_day}` : 'Leftover') : null
  // On a phone the badge would leave the name no room: the words go to the line under it.
  const phone = useIsPhone()
  return (
    <Row
      data-testid={`meal-${m.slot}`}
      title={
        <span className="flex min-w-0 items-center gap-2">
          <span className={m.status === 'skipped' ? 'truncate text-fg-3' : 'truncate'}>{m.short_en}</span>
          {leftover && !phone && <Badge icon="repeat">{leftover}</Badge>}
        </span>
      }
      description={<MetaList items={[m.slot_label, kcal(shownKcal), `${grams(shownProtein)} protein`, phone && leftover]} />}
      action={
        <>
          <StatusControl meal={m} onClick={onStatus} buttonRef={controlRef} />
          <Menu trigger={<IconButton icon="ellipsis" label={`${m.slot_label}: more`} />}>
            {m.status !== 'planned' && <MenuItem onSelect={onPlanned}>Mark as planned</MenuItem>}
            {m.status !== 'skipped' && <MenuItem onSelect={onSkipped}>Skipped</MenuItem>}
            <MenuItem onSelect={onOther}>Ate something else…</MenuItem>
            {m.status === 'planned' && !past && <MenuItem onSelect={onSwap}>Swap…</MenuItem>}
            <MenuItem to={href} state={FROM_TODAY_BACK}>
              Open recipe
            </MenuItem>
          </Menu>
        </>
      }
    />
  )
}

/** One tap logs the planned meal; a second tap on the logged state undoes it. */
function StatusControl({ meal: m, onClick, buttonRef }: { meal: TodayMeal; onClick: () => void; buttonRef: (el: HTMLButtonElement | null) => void }) {
  const slot = m.slot_label.toLowerCase()
  if (m.status === 'planned')
    return (
      <Button ref={buttonRef} size="sm" variant="secondary" onClick={onClick} data-testid="status-control">
        Ate it
      </Button>
    )
  if (m.status === 'eaten')
    return (
      <Button ref={buttonRef} size="sm" variant="ghost" icon="tick" onClick={onClick} aria-label={`Eaten. Mark ${slot} as planned`} data-testid="status-control">
        Eaten
      </Button>
    )
  if (m.status === 'skipped')
    return (
      <Button ref={buttonRef} size="sm" variant="ghost" icon="x" onClick={onClick} aria-label={`Skipped. Mark ${slot} as planned`} data-testid="status-control">
        Skipped
      </Button>
    )
  const text = `Other, ${kcal(m.log?.kcal ?? 0)}`
  return (
    <Button ref={buttonRef} size="sm" variant="ghost" onClick={onClick} aria-label={`${text}. Mark ${slot} as planned`} data-testid="status-control">
      {text}
    </Button>
  )
}

/** Food logged on top of the plan. Remove takes it out at once; the toast's Undo adds it back. */
function ExtraRow({ id, date, label, kcalValue, protein, onFailed }: { id: number; date: string; label: string | null; kcalValue: number; protein: number | null; onFailed: () => void }) {
  const remove = useDeleteExtra(date)
  const add = useAddExtra(date)
  const name = label || 'Something else'
  const removeIt = () => {
    remove.mutate({ id, kcal: kcalValue, protein_g: protein }, { onError: onFailed })
    toast({
      title: `${label || 'Food'} removed`,
      action: { label: 'Undo', onClick: () => add.mutate({ kcal: kcalValue, protein_g: protein, label }, { onError: onFailed }) },
    })
  }
  return (
    <Row
      data-testid="extra-row"
      title={<span className="block truncate">{name}</span>}
      description={<MetaList items={['Extra', kcal(kcalValue), protein ? `${grams(protein)} protein` : null]} />}
      action={
        <Menu trigger={<IconButton icon="ellipsis" label="Extra: more" />}>
          <MenuItem onSelect={removeIt}>Remove</MenuItem>
        </Menu>
      }
    />
  )
}

/* ------------------------------------------------------------ quick kcal dialog */

type OtherValues = { kcal: number; protein_g: number; label?: string }

/**
 * "Ate something else" (prefilled from the planned meal) and "Add food" (an extra): kcal
 * (required, 0 to 5,000), protein (optional, 0 to 300), name (optional).
 */
export function OtherFoodDialog({
  target,
  date,
  onClose,
  onSave,
}: {
  target: TodayMeal | 'extra' | null
  date: string
  onClose: () => void
  onSave: (meal: TodayMeal | 'extra', values: OtherValues) => void
}) {
  // The kit gives focus back to what opened the dialog (the meal's menu button, or "Add food").
  const open = target !== null
  const title = target === 'extra' ? 'Add food' : target ? `${target.slot_label}: something else` : ''
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      {target && (
        <DialogContent
          size="sm"
          title={title}
          description={target === 'extra' ? 'Logged as an extra for today.' : 'Logged instead of the planned meal.'}
        >
          <OtherFoodForm key={target === 'extra' ? 'extra' : target.slot} target={target} date={date} onClose={onClose} onSave={onSave} />
        </DialogContent>
      )}
    </Dialog>
  )
}

function OtherFoodForm({
  target,
  date,
  onClose,
  onSave,
}: {
  target: TodayMeal | 'extra'
  date: string
  onClose: () => void
  onSave: (meal: TodayMeal | 'extra', values: OtherValues) => void
}) {
  const addExtra = useAddExtra(date)
  const [kcalText, setKcal] = useState(target === 'extra' ? '' : String(target.kcal))
  const [proteinText, setProtein] = useState(target === 'extra' ? '' : String(target.protein_g))
  const [name, setName] = useState('')
  const [errors, setErrors] = useState<{ kcal?: string; protein?: string }>({})
  const save = () => {
    const k = parseDecimal(kcalText)
    const p = proteinText.trim() ? parseDecimal(proteinText) : 0
    const e: typeof errors = {}
    if (k === undefined || k > 5000) e.kcal = 'Enter kcal from 0 to 5,000.'
    if (p === undefined || p > 300) e.protein = 'Enter protein from 0 to 300 g, or leave it empty.'
    setErrors(e)
    if (e.kcal || e.protein) return
    const values = { kcal: Math.round(k as number), protein_g: Math.round(p as number), label: name.trim() || undefined }
    if (target === 'extra') addExtra.mutate({ kcal: values.kcal, protein_g: proteinText.trim() ? values.protein_g : null, label: values.label ?? null })
    else onSave(target, values)
    onClose()
  }
  const onEnter = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key !== 'Enter') return
    e.preventDefault()
    save()
  }
  return (
    <form
      className="flex flex-col gap-4"
      noValidate
      onSubmit={(e) => {
        e.preventDefault()
        save()
      }}
    >
      <Field label="kcal" error={errors.kcal}>
        <Input value={kcalText} onChange={(e) => setKcal(e.target.value)} inputMode="numeric" onKeyDown={onEnter} />
      </Field>
      <Field label="Protein (g)" optional error={errors.protein}>
        <Input value={proteinText} onChange={(e) => setProtein(e.target.value)} inputMode="decimal" onKeyDown={onEnter} />
      </Field>
      <Field label="Name" optional hint="For example: pizza with colleagues">
        <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} onKeyDown={onEnter} />
      </Field>
      <DialogActions>
        <DialogClose asChild>
          <Button variant="ghost">Cancel</Button>
        </DialogClose>
        <Button type="submit">Save</Button>
      </DialogActions>
    </form>
  )
}

/* --------------------------------------------------------------------- workout */

/** A session opened from Today goes back to Today (the logger's `back`). */
const FROM_TODAY = { from: 'today' }

function WorkoutSection({ query, past }: { query: TodayQuery; past: boolean }) {
  const data = query.data?.profile ? query.data : null
  const navigate = useNavigate()
  const start = useStartWorkout()
  const program = useGenerateProgram()
  const [cid] = useState(() => clientId())
  const [heldRef, heldFloor] = useHeld('today-workout', !!data)
  const w = data?.workout
  const aside = w ? workoutAside(w, past) : undefined
  // Every state of today has one action, so the head keeps its height; while loading, its shape.
  // (The empty text gives the shape a baseline in the middle, as a button's label has.)
  let action: ReactNode = !data && !query.isError ? <Skeleton className="inline-flex h-9 w-32 items-center touch:h-11">{'\u200b'}</Skeleton> : null
  if (w && data && !past) {
    if (w.state === 'planned')
      action = (
        <Button loading={start.isPending} onClick={() => start.mutate({ date: data.date, program_day_id: w.program_day_id, client_id: cid }, { onSuccess: (out) => navigate(`/fitness/workouts/session/${out.id}`, { state: FROM_TODAY }) })}>
          Start workout
        </Button>
      )
    else if (w.state === 'in_progress')
      action = (
        <Button to={`/fitness/workouts/session/${w.workout_id}`} state={FROM_TODAY}>
          Continue
        </Button>
      )
    else if (w.state === 'cardio')
      action = (
        <Button variant="secondary" icon="tick" loading={start.isPending} onClick={() => start.mutate({ date: data.date, kind: 'cardio', client_id: cid })}>
          Done
        </Button>
      )
    else if (w.state === 'rest')
      action = (
        <Button variant="secondary" to="/fitness/workouts">
          See this week
        </Button>
      )
    else if (w.state === 'none')
      action = (
        <Button loading={program.isPending} onClick={() => program.mutate({})}>
          Create program
        </Button>
      )
  }
  if (w?.state === 'done')
    action = (
      <Button variant="secondary" to={`/fitness/workouts/session/${w.workout_id}`} state={FROM_TODAY}>
        See session
      </Button>
    )
  return (
    <SheetSection title="Today's workout" aside={aside} action={action} data-testid="today-workout" data-block="">
      <div ref={heldRef} style={{ minHeight: Math.max(WORKOUT_BODY_H, heldFloor ?? 0) }} data-testid="workout-body">
        {!data ? (
          query.isError ? (
            <ErrorState title="Couldn't load today's workout." onRetry={() => void query.refetch()} />
          ) : (
            <WorkoutSkeleton />
          )
        ) : (
          <WorkoutBody w={data.workout} date={data.date} past={past} failed={start.isError} programFailed={program.isError} />
        )}
      </div>
    </SheetSection>
  )
}

/** The section head's quiet line: the session and where it stands, in words. */
function workoutAside(w: TodayWorkout, past: boolean): ReactNode {
  const lighter = (on: boolean) =>
    on ? (
      <>
        {' '}
        <Badge>Lighter week</Badge>
      </>
    ) : null
  if (w.state === 'planned' && !past)
    return (
      <>
        {`${w.name}, ${plural(w.exercises, 'exercise')}, ${aboutMinutes(w.est_min)}`}
        {lighter(w.is_deload)}
      </>
    )
  if (w.state === 'in_progress') return `${w.name}, ${w.done_exercises} of ${plural(w.exercises, 'exercise')} done, ${int(w.elapsed_min)} min`
  if (w.state === 'done') return `${w.name}, ${plural(w.sets, 'set')}, ${int(w.duration_min)} min`
  return undefined
}

function WorkoutSkeleton() {
  return (
    <Rows aria-busy="true" aria-label="Loading today's workout">
      {[0, 1, 2].map((i) => (
        <li key={i} className="flex min-h-14 items-center gap-3" data-skeleton="">
          <div className="flex min-w-0 flex-1 flex-col gap-2">
            <Skeleton className={i === 1 ? 'h-4 w-1/2' : 'h-4 w-1/3'} />
            <Skeleton className="h-3 w-1/4" />
          </div>
          <Skeleton className="h-4 w-14" />
        </li>
      ))}
    </Rows>
  )
}

function WorkoutBody({ w, date, past, failed, programFailed }: { w: TodayWorkout; date: string; past: boolean; failed: boolean; programFailed: boolean }) {
  if (w.state === 'none')
    return (
      <div className="flex flex-col gap-3">
        <EmptyState title="No program yet." />
        {programFailed && (
          <Notice tone="out" role="alert">
            Couldn&apos;t make the program. Try again.
          </Notice>
        )}
      </div>
    )
  if (w.state === 'rest') return <p className="text-body text-fg">{w.next ? `Rest day. Next: ${dateLabel(w.next.date)}, ${w.next.name}.` : 'Rest day.'}</p>
  if (w.state === 'cardio')
    return (
      <div className="flex flex-col gap-3">
        <p className="text-body text-fg">Optional cardio. Walk or cycle for 30 to 45 minutes.</p>
        {failed && <StartFailed />}
      </div>
    )
  if (w.state === 'planned') {
    if (past) return <p className="text-body text-fg-2">No workout logged on {dateLabel(date)}.</p>
    return <PlannedRows names={w.names} failed={failed} />
  }
  if (w.state === 'in_progress') return <SessionRows id={w.workout_id} />
  if (w.state === 'done') return <DoneRows w={w} />
  return null
}

function StartFailed() {
  return (
    <Notice tone="out" role="alert">
      Couldn&apos;t start the workout. Try again.
    </Notice>
  )
}

/** "3 sets of 6–8" (or "3 sets of 30–45 s" for a timed exercise). */
function setsText(sets: number, lo: number, hi: number, seconds: boolean): string {
  const range = lo === hi ? int(lo) : `${int(lo)}–${int(hi)}`
  return `${plural(sets, 'set')} of ${range}${seconds ? ' s' : ''}`
}

/** At most three rows; past three, the third says how many more there are. */
function window3<T>(items: T[], from = 0): { shown: T[]; more: number } {
  if (items.length <= 3) return { shown: items, more: 0 }
  const start = Math.max(0, Math.min(from, items.length - 2))
  return { shown: items.slice(start, start + 2), more: items.length - 2 }
}

function MoreRow({ n }: { n: number }) {
  return <Row title={<span className="font-normal text-fg-2">{`and ${int(n)} more`}</span>} />
}

/** Planned: the names from /today at once, then sets, reps and the target from today's plan. */
function PlannedRows({ names, failed }: { names: string[]; failed: boolean }) {
  const plan = useWorkoutPlan()
  const exercises: (PlanExercise | string)[] = plan.data?.state === 'planned' && plan.data.day?.exercises?.length ? plan.data.day.exercises : names
  const { shown, more } = window3(exercises)
  const rows = shown.map((e, i) =>
    typeof e === 'string' ? (
      <Row key={i} title={e} />
    ) : (
      <Row
        key={e.exercise_id}
        title={e.name_en}
        description={setsText(e.sets, e.rep_lo, e.rep_hi, e.measure === 'seconds')}
        value={e.target_weight_kg !== null ? `${load(e.target_weight_kg)} kg` : undefined}
      />
    ),
  )
  if (more > 0) rows.push(<MoreRow key="more" n={more} />)
  if (failed) rows.splice(Math.max(rows.length - 1, 0), 1)
  return (
    <>
      <Rows aria-label="Exercises">{rows}</Rows>
      {failed && <StartFailed />}
    </>
  )
}

function doneSets(e: WorkoutExercise): number {
  return e.sets.filter((s) => s.done && !s.is_warmup).length
}

function ExerciseRow({ e }: { e: WorkoutExercise }) {
  const done = doneSets(e)
  const weight = e.sets.find((s) => s.weight_kg !== null)?.weight_kg ?? null
  return (
    <Row
      title={e.name_en}
      description={
        <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
          {setsText(e.sets_planned, e.rep_lo, e.rep_hi, e.measure === 'seconds')}
          {done >= e.sets_planned && e.sets_planned > 0 ? (
            <Badge state="ok">Done</Badge>
          ) : done > 0 ? (
            <Badge>{`${int(done)} of ${plural(e.sets_planned, 'set')}`}</Badge>
          ) : null}
        </span>
      }
      value={e.load === 'bodyweight' ? 'Body weight' : weight !== null ? `${load(weight)} kg` : undefined}
    />
  )
}

/** In progress: the session's exercises from where it stands. */
function SessionRows({ id }: { id: number }) {
  const session = useWorkout(id)
  if (!session.data) return <WorkoutSkeleton />
  const all = session.data.exercises
  const next = all.findIndex((e) => doneSets(e) < e.sets_planned)
  const { shown, more } = window3(all, next < 0 ? 0 : next)
  return (
    <Rows aria-label="Exercises">
      {shown.map((e) => (
        <ExerciseRow key={e.id} e={e} />
      ))}
      {more > 0 && <MoreRow n={more} />}
    </Rows>
  )
}

/** Done: the records line first, then up to two exercises. */
function DoneRows({ w }: { w: Extract<TodayWorkout, { state: 'done' }> }) {
  const session = useWorkout(w.workout_id)
  return (
    <Rows aria-label="Exercises">
      <Row title={<span className="font-normal">{recordsLine(w, session.data)}</span>} />
      {session.data?.exercises.slice(0, 2).map((e) => (
        <ExerciseRow key={e.id} e={e} />
      ))}
    </Rows>
  )
}

/** "1 PR: Barbell back squat 85 kg × 6" or "No new records this time." */
function recordsLine(w: Extract<TodayWorkout, { state: 'done' }>, session: Workout | undefined): string {
  const pr = w.prs.find((p) => p.kind === 'e1rm') ?? w.prs[0]
  if (!pr) return 'No new records this time.'
  const name = session?.exercises.find((e) => e.exercise_id === pr.exercise_id)?.name_en ?? 'Best set'
  const set = pr.set.weight_kg !== null ? ` ${load(pr.set.weight_kg)} kg × ${int(pr.set.reps ?? 0)}` : ''
  return `${w.prs.length === 1 ? '1 PR' : `${int(w.prs.length)} PRs`}: ${name}${set}`
}
