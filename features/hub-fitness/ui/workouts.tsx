// Workouts: what is my session today? One
// sheet: the session (7) beside this week (5), then the program and its exercises. The session cell
// names tomorrow's session (`GET /workouts/preview`) and carries one attention line: a lighter
// week, a harder variation or the level suggestion.
import {
  Badge,
  Button,
  Cell,
  DataTable,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  EmptyState,
  ErrorState,
  Facts,
  Icon,
  MetaList,
  Notice,
  NumberField,
  RadioGroup,
  Row,
  Rows,
  Sheet,
  SheetGrid,
  SheetSection,
  Skeleton,
  SkeletonRows,
  TextLink,
  usePageTitle,
  type DataTableColumn,
} from '@homehub/sdk'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { focusDialogStart, focusQuietly } from './blocks'
import { TabPage } from './frame'
import { Held } from './held'
import {
  useApplySuggestion,
  useDismissSuggestion,
  useExerciseHistory,
  useFixedQuery,
  useGenerateProgram,
  usePatchSlot,
  useProfile,
  useProgram,
  useStartWorkout,
  useSuggestions,
  useTomorrow,
  useWorkout,
  useWorkoutPlan,
  useWorkoutWeek,
} from './hooks'
import { clientId } from './queue'
import type { Experience, LevelPayload, PlanExercise, Program, ProgramSlot, Suggestion, Workout, WorkoutPlan, WorkoutWeek } from './types'
import { TREND_WORDS, aboutMinutes, int, levelWord, load, plural } from './units'
import { WEEKDAY_SHORT, addDays, dateLabel, dayMonth, todayIso, weekday, weekOf, weeksBetween } from './weeks'

const EQUIPMENT_WORDS: Record<string, string> = { gym: 'gym', dumbbells: 'dumbbells', bench: 'bench', 'pullup-bar': 'pull-up bar', bands: 'bands', bodyweight: 'bodyweight' }

/** "3 × 6–8" (only in a table column titled "Sets × reps"; prose says `setsWords`). */
export function sets(e: { sets: number; rep_lo: number; rep_hi: number; measure?: string }): string {
  const unit = e.measure === 'seconds' ? ' s' : ''
  return `${e.sets} × ${e.rep_lo === e.rep_hi ? e.rep_lo : `${e.rep_lo}–${e.rep_hi}`}${unit}`
}

/** "3 sets of 6–8", "2 sets of 30–60 s". */
export function setsWords(e: { sets: number; rep_lo: number; rep_hi: number; measure?: string }): string {
  const unit = e.measure === 'seconds' ? ' s' : ''
  return `${plural(e.sets, 'set')} of ${e.rep_lo === e.rep_hi ? e.rep_lo : `${e.rep_lo}–${e.rep_hi}`}${unit}`
}

/** The first weight of a "80 × 8, 8, 8" summary. */
export function lastWeight(text: string | undefined | null): number | null {
  const m = text ? /^([\d.]+) ×/.exec(text) : null
  return m ? Number(m[1]) : null
}

function capitalise(text: string): string {
  return text ? text[0]!.toUpperCase() + text.slice(1) : text
}

export function WorkoutsPage() {
  usePageTitle('Workouts', 'Fitness')
  const today = todayIso()
  const plan = useWorkoutPlan()
  const program = useProgram()
  return (
    <TabPage>
      <Sheet>
        <SheetGrid columns="7-5">
          <SessionCell plan={plan} today={today} program={program.data?.program} hasProgram={program.data ? program.data.program !== null : true} />
          <ThisWeek today={today} />
        </SheetGrid>
        <ProgramSection query={program} today={today} />
        <ExercisesSection query={program} />
      </Sheet>
    </TabPage>
  )
}

/* ------------------------------------------------------------- session cell */

/** The skeleton's row count: the longest day of the program, else six. */
function rowsOf(program: Program | null | undefined): number {
  return Math.max(0, ...(program?.days.map((d) => d.slots.length) ?? [])) || 6
}

function SessionCell({ plan, today, program, hasProgram }: { plan: ReturnType<typeof useWorkoutPlan>; today: string; program: Program | null | undefined; hasProgram: boolean }) {
  const navigate = useNavigate()
  const start = useStartWorkout()
  const [cid] = useState(() => clientId())
  const suggestions = useSuggestions()
  const data = plan.data
  const restLike = data && (data.state === 'rest' || data.state === 'cardio' || data.state === 'done') && data.next
  const nextPlan = useWorkoutPlan(restLike ? data.next?.date : undefined, !!restLike)
  const session = useWorkout(data?.state === 'in_progress' && data.workout_id ? data.workout_id : 0)
  const generate = useGenerateProgram()
  const tomorrow = useTomorrow(!!data && data.state !== 'none')
  const [levelDone, setLevelDone] = useState<string | null>(null)

  if (!data)
    return (
      <Cell title="Today" data-testid="session-card" data-block="">
        <Held name="session-card" content={false} fill>
          {plan.isError ? <ErrorState title="Couldn't load today's session." onRetry={() => void plan.refetch()} /> : <SessionSkeleton rows={rowsOf(program)} />}
        </Held>
      </Cell>
    )

  if (data.state === 'none' || !hasProgram)
    return (
      <Cell title="Today" data-testid="session-card" data-block="">
        <Held name="session-card" content={false} fill>
          <EmptyState
            title="No program yet."
            action={
              <Button loading={generate.isPending} onClick={() => generate.mutate({})}>
                Create program
              </Button>
            }
          />
          {generate.isError && (
            <Notice tone="out" role="alert" className="mt-3">
              Couldn&apos;t make the program. Try again.
            </Notice>
          )}
        </Held>
      </Cell>
    )

  const shown: WorkoutPlan = restLike && nextPlan.data ? nextPlan.data : data
  const isNext = shown !== data
  const day = shown.day
  const exercises = day?.exercises ?? (session.data ? sessionLines(session.data) : null)
  const title = isNext && data.next ? `Next: ${dateLabel(data.next.date)}, ${data.next.name}` : day ? `Today: ${day.name}` : 'Today'
  // At most one attention line: a lighter week first, then a variation, then the level.
  const items = suggestions.data?.items ?? []
  const attention = items.find((s) => s.kind === 'deload') ?? items.find((s) => s.kind === 'variation') ?? items.find((s) => s.kind === 'level')
  // Tomorrow's session, unless the cell already shows it as "Next".
  const t = tomorrow.data
  const tomorrowLine = !isNext && t?.state === 'planned' ? `Tomorrow: ${t.day.name}, ${plural(t.day.exercises.length, 'exercise')}` : null
  const startable = !isNext && (data.state === 'planned' || data.state === 'in_progress')

  return (
    <Cell title={title} data-testid="session-card" data-block="">
      <Held name="session-card" content fill>
        <div className="flex flex-1 flex-col gap-4">
          {data.state === 'done' && (
            <p>
              <Badge state="ok">Today&apos;s session is done</Badge>
            </p>
          )}
          {data.state === 'rest' && !data.next && <p className="text-body text-fg-2">Rest day.</p>}
          {data.state === 'cardio' && <p className="text-body text-fg-2">Optional cardio today: walk or cycle for 30 to 45 minutes.</p>}
          {day && exercises ? (
            <>
              <MetaList items={[plural(exercises.length, 'exercise'), day.est_min ? aboutMinutes(day.est_min) : null, shown.is_deload ? 'Lighter week' : null]} />
              <SessionTable exercises={exercises} />
            </>
          ) : (
            isNext && <SkeletonRows count={rowsOf(program)} />
          )}
          {attention && (attention.kind === 'level' ? <LevelLine s={attention} onApplied={setLevelDone} /> : <SuggestionLine s={attention} />)}
          {tomorrowLine && (
            <p className="flex items-center gap-2 text-meta text-fg-2" data-testid="tomorrow-line">
              <Icon name="calendar" size={16} />
              {tomorrowLine}
            </p>
          )}
          {(startable || (data.state === 'done' && data.workout_id)) && (
            <div className="mt-auto flex flex-col items-start gap-3">
              {start.isError && <Notice tone="out">Couldn&apos;t start the workout. Try again.</Notice>}
              {startable ? (
                <Button
                  loading={start.isPending}
                  onClick={() =>
                    data.state === 'in_progress' && data.workout_id
                      ? navigate(`/fitness/workouts/session/${data.workout_id}`)
                      : start.mutate({ date: today, program_day_id: data.program_day_id, client_id: cid }, { onSuccess: (w) => navigate(`/fitness/workouts/session/${w.id}`) })
                  }
                >
                  {data.state === 'in_progress' ? 'Continue' : 'Start workout'}
                </Button>
              ) : (
                <Button variant="secondary" to={`/fitness/workouts/session/${data.workout_id}`}>
                  See today&apos;s session
                </Button>
              )}
            </div>
          )}
        </div>
      </Held>
      <LevelFollowUp label={levelDone} onClose={() => setLevelDone(null)} />
    </Cell>
  )
}

function SessionSkeleton({ rows }: { rows: number }) {
  return (
    <div className="flex flex-col gap-4">
      <Skeleton className="h-4 w-40" />
      <SkeletonRows count={rows} />
      <Skeleton className="h-9 w-32" />
    </div>
  )
}

/** A started session's exercises in the session cell's shape. */
function sessionLines(w: Workout): PlanExercise[] {
  return w.exercises.map((e) => ({
    exercise_id: e.exercise_id,
    name_en: e.name_en,
    sets: e.sets_planned,
    rep_lo: e.rep_lo,
    rep_hi: e.rep_hi,
    rest_s: e.rest_s,
    measure: e.measure,
    target_weight_kg: e.sets[0]?.weight_kg ?? null,
    target_reps: null,
    suggestion: e.suggestion,
    last: e.last,
  }))
}

/** The step up from last time, when the target is heavier: 2.5. */
function stepUp(e: PlanExercise): number | null {
  const before = lastWeight(e.last?.sets)
  return e.target_weight_kg !== null && before !== null && e.target_weight_kg > before ? e.target_weight_kg - before : null
}

/** "80 kg" and the step "+2.5 kg" in `fg-2`; no target reads "No target" to screen readers only. */
function Target({ e }: { e: PlanExercise }) {
  if (e.target_weight_kg === null) return <span className="sr-only">No target</span>
  const up = stepUp(e)
  return (
    <>
      {`${load(e.target_weight_kg)} kg`}
      {up !== null && <span className="ml-1.5 text-meta text-fg-2">{`+${load(up)} kg`}</span>}
    </>
  )
}

const SESSION_COLUMNS: DataTableColumn<PlanExercise>[] = [
  { key: 'name', header: 'Exercise', cell: (e) => e.name_en },
  { key: 'sets', header: 'Sets × reps', cell: (e) => sets(e) },
  { key: 'target', header: 'Target', numeric: true, cell: (e) => <Target e={e} /> },
]

function SessionTable({ exercises }: { exercises: PlanExercise[] }) {
  return (
    <DataTable
      caption="Today's exercises"
      columns={SESSION_COLUMNS}
      rows={exercises}
      rowKey="exercise_id"
      phone={(e) => <Row title={e.name_en} description={setsWords(e)} value={e.target_weight_kg !== null ? <Target e={e} /> : undefined} />}
    />
  )
}

/** The words of a lighter-week or variation suggestion. */
function suggestionText(s: Suggestion): string {
  if (s.kind === 'deload')
    return s.payload.reason === 'stalled' && s.payload.names.length
      ? `${s.payload.names.join(' and ')} ${s.payload.names.length === 1 ? 'has' : 'have'} stalled for 3 sessions. Take a lighter week?`
      : `${s.payload.training_weeks} training weeks since the last lighter week. Take one?`
  return String((s.payload as { text?: string }).text ?? 'A harder variation is ready. Try it?')
}

function SuggestionLine({ s }: { s: Suggestion }) {
  const [open, setOpen] = useState(false)
  const apply = useApplySuggestion()
  const dismiss = useDismissSuggestion()
  if (s.kind === 'kcal') return null
  const text = suggestionText(s)
  return (
    <>
      <Notice
        tone="warn"
        data-testid="deload-line"
        action={
          <Button size="sm" variant="secondary" onClick={() => setOpen(true)}>
            Review
          </Button>
        }
      >
        {text}
      </Notice>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent size="sm" title={s.kind === 'deload' ? 'A lighter week' : 'A harder variation'}>
          {s.kind === 'deload' ? (
            <div className="flex flex-col gap-2 text-body text-fg">
              <p>For the next {s.payload.deload_days} days every session is lighter: sets are halved and loads go down 10%, at the bottom of the rep range.</p>
              <p className="text-fg-2">Lighter sets do not count for records or progress. After the week, loads pick up where they were.</p>
            </div>
          ) : (
            <p className="text-body text-fg">{text}</p>
          )}
          {apply.isError && (
            <Notice tone="out" className="mt-3">
              Couldn&apos;t apply. Try again.
            </Notice>
          )}
          <DialogActions>
            <Button
              variant="secondary"
              onClick={() => {
                dismiss.mutate(s.id)
                setOpen(false)
              }}
            >
              Not now
            </Button>
            <Button loading={apply.isPending} onClick={() => apply.mutate(s.id, { onSuccess: () => setOpen(false) })}>
              {s.kind === 'deload' ? 'Start lighter week' : 'Use it'}
            </Button>
          </DialogActions>
        </DialogContent>
      </Dialog>
    </>
  )
}

/** What a level means: the exercises offered, sets per slot, the band. */
export const LEVEL_FACTS: Record<Experience, { exercises: string; sets: string; band: string; days: string | null }> = {
  new: { exercises: 'beginner exercises', sets: '3, 2 and 2 sets', band: '8 to 12 sets a week per muscle', days: 'at most 4 lifting days' },
  some: { exercises: 'exercises up to intermediate', sets: '3, 3 and 2 sets', band: '10 to 20 sets a week per muscle', days: null },
  experienced: { exercises: 'every exercise', sets: '4, 3 and 3 sets', band: '12 to 20 sets a week per muscle', days: null },
}

/** "12 weeks in. Move to Intermediate?" → Review: what changes, Apply, Not now (asked once).
 *  Applied, the suggestion leaves the list (and this line with it): the "new program?" step is
 *  `LevelFollowUp`, which the session cell keeps. */
function LevelLine({ s, onApplied }: { s: Extract<Suggestion, { kind: 'level' }>; onApplied: (label: string) => void }) {
  const [open, setOpen] = useState(false)
  const apply = useApplySuggestion()
  const dismiss = useDismissSuggestion()
  const p: LevelPayload = s.payload
  const to = LEVEL_FACTS[p.to]
  const label = p.label || levelWord(p.to)
  return (
    <>
      <Notice
        tone="warn"
        data-testid="level-line"
        action={
          <Button size="sm" variant="secondary" onClick={() => setOpen(true)}>
            Review
          </Button>
        }
      >
        {plural(p.training_weeks, 'week')} in. Move to {label}?
      </Notice>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent size="sm" title={`Move to ${label}?`}>
          <div className="flex flex-col gap-3 text-body text-fg">
            <p>
              You have trained {plural(p.training_weeks, 'week')} and finished {plural(p.sessions, 'session')} as a {p.from_label || levelWord(p.from)}.
            </p>
            {to && (
              <ul className="flex list-disc flex-col gap-1 pl-5" aria-label="What changes">
                <li>A new program uses {to.exercises}.</li>
                <li>Main, second and small lifts get {to.sets}.</li>
                <li>Weekly volume aims at {to.band}.</li>
                {LEVEL_FACTS[p.from]?.days && !to.days && <li>Every training day you chose can be a lifting day.</li>}
              </ul>
            )}
            <p className="text-fg-2">Your targets, history and weights stay. The program changes only when you make a new one.</p>
          </div>
          {apply.isError && (
            <Notice tone="out" className="mt-3">
              Couldn&apos;t apply. Try again.
            </Notice>
          )}
          <DialogActions>
            <Button
              variant="secondary"
              onClick={() => {
                dismiss.mutate(s.id)
                setOpen(false)
              }}
            >
              Not now
            </Button>
            <Button
              loading={apply.isPending}
              onClick={() =>
                apply.mutate(s.id, {
                  onSuccess: (out) => {
                    setOpen(false)
                    if ((out as { program_outdated?: boolean } | undefined)?.program_outdated) onApplied(label)
                  },
                })
              }
            >
              Move to {label}
            </Button>
          </DialogActions>
        </DialogContent>
      </Dialog>
    </>
  )
}

/** After a level change: keep the program, or make a new one from next Monday. */
function LevelFollowUp({ label, onClose }: { label: string | null; onClose: () => void }) {
  const generate = useGenerateProgram()
  const today = todayIso()
  const nextMonday = addDays(today, 8 - weekday(today))
  return (
    <Dialog open={label !== null} onOpenChange={(o) => !o && onClose()}>
      {label !== null && (
        <DialogContent
          size="sm"
          title={`You are ${label} now`}
          onCloseAutoFocus={(e) => {
            // The line it came from is gone: focus goes to the cell's own button.
            e.preventDefault()
            focusQuietly(document.querySelector<HTMLElement>('[data-testid="session-card"] button'))
          }}
        >
          <p className="text-body text-fg">Your current program stays until you make a new one. Your remembered swaps stay too.</p>
          {generate.isError && (
            <Notice tone="out" className="mt-3">
              Couldn&apos;t make the program. Try again.
            </Notice>
          )}
          <DialogActions>
            <DialogClose asChild>
              <Button variant="secondary">Keep current</Button>
            </DialogClose>
            <Button loading={generate.isPending} onClick={() => generate.mutate({ starts_on: nextMonday }, { onSuccess: onClose })}>
              New program from {dayMonth(nextMonday)}
            </Button>
          </DialogActions>
        </DialogContent>
      )}
    </Dialog>
  )
}

/* ----------------------------------------------------------------- this week */

/** Each day's state as a badge (Rest and Cardio have none: the description says it). */
function DayBadge({ state }: { state: WorkoutWeek['days'][number]['state'] }) {
  if (state === 'done') return <Badge state="ok">Done</Badge>
  if (state === 'in_progress')
    return (
      <Badge tone="neutral" icon="timer">
        In progress
      </Badge>
    )
  if (state === 'today') return <Badge tone="accent">Today</Badge>
  if (state === 'planned') return <Badge state="scheduled">Planned</Badge>
  if (state === 'missed') return <Badge tone="neutral">Missed</Badge>
  return null
}

function ThisWeek({ today }: { today: string }) {
  const week = useWorkoutWeek(weekOf(today))
  return (
    <Cell title="This week" data-testid="this-week" data-block="">
      <Held name="this-week" content={!!week.data} fill>
        {week.isError ? (
          <ErrorState title="Couldn't load this week." onRetry={() => void week.refetch()} />
        ) : !week.data ? (
          <SkeletonRows count={7} />
        ) : week.data.days.every((d) => d.state === 'rest' && !d.workout_id) ? (
          <EmptyState title="No sessions this week." />
        ) : (
          <Rows aria-label="This week">
            {week.data.days.map((d) => {
              const description = d.name ?? (d.state === 'cardio' ? 'Optional cardio' : 'Rest')
              const badge = <DayBadge state={d.state} />
              return d.workout_id ? (
                <Row key={d.date} href={`/fitness/workouts/session/${d.workout_id}`} title={d.weekday} description={description} value={badge} />
              ) : (
                <Row key={d.date} title={d.weekday} description={description} value={d.state === 'rest' || d.state === 'cardio' ? undefined : badge} />
              )
            })}
          </Rows>
        )}
      </Held>
    </Cell>
  )
}

/* ------------------------------------------------------------------ program */

function ProgramSection({ query, today }: { query: ReturnType<typeof useProgram>; today: string }) {
  const [edit, setEdit] = useState(false)
  const [fresh, setFresh] = useState(false)
  const generate = useGenerateProgram()
  const p = query.data?.program
  const profile = useProfile()
  // While the program loads the two buttons are there, not yet usable, so the head keeps its height.
  const actions =
    p || !query.data ? (
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" disabled={!p} onClick={() => setEdit(true)}>
          Edit program
        </Button>
        <Button size="sm" variant="ghost" disabled={!p} onClick={() => setFresh(true)}>
          New program
        </Button>
      </div>
    ) : null
  if (query.isError)
    return (
      <SheetSection title="Program" data-testid="program-card" data-block="">
        <Held name="program-card" content={false}>
          <ErrorState title="Couldn't load the program." onRetry={() => void query.refetch()} />
        </Held>
      </SheetSection>
    )
  if (!query.data)
    return (
      <SheetSection title="Program" action={actions} data-testid="program-card" data-block="">
        <Held name="program-card" content={false}>
          <div className="grid grid-cols-2 gap-x-6 gap-y-3" data-skeleton="">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="flex flex-col gap-1.5">
                <Skeleton className="h-3.5 w-16" />
                <Skeleton className="h-4 w-28" />
              </div>
            ))}
          </div>
        </Held>
      </SheetSection>
    )
  if (!p)
    return (
      <SheetSection title="Program" data-testid="program-card" data-block="">
        <Held name="program-card" content={false}>
          <EmptyState title="No program yet." />
        </Held>
      </SheetSection>
    )
  const nextMonday = addDays(today, 8 - weekday(today))
  const weekN = Math.max(1, weeksBetween(weekOf(p.starts_on), weekOf(today)) + 1)
  const equipment = capitalise((profile.data?.profile?.equipment ?? p.equipment).map((e) => EQUIPMENT_WORDS[e] ?? e).join(', '))
  const facts = [
    { label: 'Split', value: p.name },
    { label: 'Days', value: `${int(p.days_per_week)} a week` },
    { label: 'Equipment', value: equipment },
    { label: 'Week', value: p.starts_on > today ? `Starts ${dateLabel(p.starts_on)}` : `${int(weekN)}, started ${dayMonth(p.starts_on)}` },
    { label: 'Last lighter week', value: p.last_deload_on ? dayMonth(p.last_deload_on) : 'None yet' },
    ...(p.optional_cardio_weekdays.length ? [{ label: 'Optional cardio', value: p.optional_cardio_weekdays.map((d) => WEEKDAY_SHORT[d - 1]).join(', ') }] : []),
  ]
  return (
    <SheetSection title="Program" action={actions} data-testid="program-card" data-block="">
      <Held name="program-card" content>
        <div className="flex flex-col gap-4">
          <Facts columns={2} items={facts} />
          {query.data.warnings.map((w) => (
            <Notice key={`${w.code}-${w.slot_id}`} tone="warn">
              {w.text}
            </Notice>
          ))}
        </div>
      </Held>
      <Dialog open={edit} onOpenChange={setEdit}>
        <DialogContent size="lg" title="Edit program" description="Changes apply from the next session." onOpenAutoFocus={(e) => focusDialogStart(e)}>
          <ProgramEditor program={p} />
          <DialogActions>
            <DialogClose asChild>
              <Button variant="secondary">Close</Button>
            </DialogClose>
          </DialogActions>
        </DialogContent>
      </Dialog>
      <Dialog open={fresh} onOpenChange={setFresh}>
        <DialogContent size="sm" title="Make a new program?" description={`Your history stays. The new program starts next Monday, ${dateLabel(nextMonday)}.`}>
          {generate.isError && <Notice tone="out">Couldn&apos;t make the program. Try again.</Notice>}
          <DialogActions>
            <DialogClose asChild>
              <Button variant="secondary">Cancel</Button>
            </DialogClose>
            <Button loading={generate.isPending} onClick={() => generate.mutate({ starts_on: nextMonday }, { onSuccess: () => setFresh(false) })}>
              Make a new program
            </Button>
          </DialogActions>
        </DialogContent>
      </Dialog>
    </SheetSection>
  )
}

function ProgramEditor({ program }: { program: Program }) {
  const patch = usePatchSlot()
  const [failed, setFailed] = useState(false)
  const [swapping, setSwapping] = useState<ProgramSlot | null>(null)
  return (
    <div className="flex flex-col gap-6">
      {failed && (
        <Notice tone="out" role="alert">
          Couldn&apos;t save. Changed back.
        </Notice>
      )}
      {program.days.map((d) => (
        <section key={d.id} aria-labelledby={`day-${d.id}`} className="flex flex-col gap-1">
          <h3 id={`day-${d.id}`} className="text-body font-semibold text-fg">
            {d.name}, {WEEKDAY_SHORT[d.weekday - 1]}
          </h3>
          <Rows>
            {d.slots.map((s) => (
              <SlotRow
                key={s.id}
                slot={s}
                open={swapping?.id === s.id}
                onToggle={() => setSwapping(swapping?.id === s.id ? null : s)}
                onSets={(v) => patch.mutate({ slot_id: s.id, sets: v }, { onError: () => setFailed(true) })}
                onPick={(id, name) => {
                  setSwapping(null)
                  patch.mutate({ slot_id: s.id, exercise_id: id, name_en: name }, { onError: () => setFailed(true) })
                }}
              />
            ))}
          </Rows>
        </section>
      ))}
    </div>
  )
}

function SlotRow({ slot: s, open, onToggle, onSets, onPick }: { slot: ProgramSlot; open: boolean; onToggle: () => void; onSets: (v: number) => void; onPick: (id: string, name: string) => void }) {
  return (
    <li className="flex flex-col gap-2 py-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <span className="min-w-0 flex-1">
          <span className="block font-medium text-fg">{s.name_en}</span>
          <span className="block text-meta text-fg-3">{setsWords(s)}</span>
        </span>
        <NumberField
          label={`Sets of ${s.name_en}`}
          labelHidden
          value={s.sets}
          min={1}
          max={6}
          step={1}
          decreaseLabel={`Fewer sets of ${s.name_en}`}
          increaseLabel={`More sets of ${s.name_en}`}
          onValueChange={(v) => {
            if (v !== null && v >= 1 && v <= 6) onSets(v)
          }}
        />
        <Button size="sm" variant="secondary" icon="shuffle" aria-expanded={open} onClick={onToggle}>
          Swap
        </Button>
      </div>
      {open && <SlotAlternatives slot={s} onPick={onPick} />}
    </li>
  )
}

function SlotAlternatives({ slot, onPick }: { slot: ProgramSlot; onPick: (id: string, name: string) => void }) {
  const profile = useProfile()
  const equipment = profile.data?.profile?.equipment.join(',')
  const list = useFixedQuery<{ items: { id: string; name_en: string }[] }>('exercises', { pattern: slot.pattern, equipment }, !!equipment)
  const [choice, setChoice] = useState<string | null>(null)
  if (!list.data) return <SkeletonRows count={3} />
  const items = list.data.items.filter((x) => x.id !== slot.exercise_id).slice(0, 8)
  if (!items.length) return <p className="text-meta text-fg-2">No other exercise of this kind fits your equipment.</p>
  const picked = items.find((x) => x.id === choice)
  return (
    <div className="flex flex-col items-start gap-3 rounded-lg bg-surface-2 p-3">
      <RadioGroup label={`Alternatives for ${slot.name_en}`} value={choice} onValueChange={setChoice} options={items.map((x) => ({ value: x.id, label: x.name_en }))} />
      <Button size="sm" disabled={!picked} onClick={() => picked && onPick(picked.id, picked.name_en)}>
        Use it
      </Button>
    </div>
  )
}

/* ---------------------------------------------------------------- exercises */

/** The best set of the last session: "70 kg × 6". */
function bestSet(history: ReturnType<typeof useExerciseHistory>['data']): string | null {
  const last = history?.sessions[0]
  const best = last?.sets.reduce<{ w: number; r: number } | null>(
    (b, s) => (s.weight_kg !== null && s.reps !== null && (!b || s.weight_kg > b.w || (s.weight_kg === b.w && s.reps > b.r)) ? { w: s.weight_kg, r: s.reps } : b),
    null,
  )
  return best ? `${load(best.w)} kg × ${int(best.r)}` : null
}

function BestSet({ id }: { id: string }) {
  const history = useExerciseHistory(id, '12w')
  if (!history.data) return <Skeleton className="ml-auto h-4 w-16" />
  return <>{bestSet(history.data) ?? <span className="text-fg-3">No sets yet</span>}</>
}

function TrendBadge({ id }: { id: string }) {
  const history = useExerciseHistory(id, '12w')
  if (!history.data) return null
  const t = TREND_WORDS[history.data.trend] ?? TREND_WORDS.new!
  return (
    <Badge state={t.state} icon={t.icon}>
      {t.text}
    </Badge>
  )
}

function ExercisePhoneRow({ slot }: { slot: ProgramSlot }) {
  const history = useExerciseHistory(slot.exercise_id, '12w')
  return (
    <Row
      href={`/fitness/workouts/exercises/${slot.exercise_id}`}
      title={slot.name_en}
      description={history.data ? (bestSet(history.data) ?? 'No sets yet') : undefined}
      value={<TrendBadge id={slot.exercise_id} />}
    />
  )
}

const EXERCISE_COLUMNS: DataTableColumn<ProgramSlot>[] = [
  {
    key: 'name',
    header: 'Exercise',
    cell: (s) => (
      <TextLink to={`/fitness/workouts/exercises/${s.exercise_id}`} standalone>
        {s.name_en}
      </TextLink>
    ),
  },
  { key: 'best', header: 'Best set', numeric: true, cell: (s) => <BestSet id={s.exercise_id} /> },
  { key: 'trend', header: 'Trend', cell: (s) => <TrendBadge id={s.exercise_id} /> },
]

const SHOWN = 7

function ExercisesSection({ query }: { query: ReturnType<typeof useProgram> }) {
  const [all, setAll] = useState(false)
  const p = query.data?.program
  const seen = new Set<string>()
  const list: ProgramSlot[] = []
  for (const d of p?.days ?? [])
    for (const s of d.slots)
      if (!seen.has(s.exercise_id)) {
        seen.add(s.exercise_id)
        list.push(s)
      }
  const shown = all ? list : list.slice(0, SHOWN)
  const action =
    list.length > SHOWN ? (
      <Button size="sm" variant="ghost" aria-expanded={all} onClick={() => setAll(!all)}>
        {all ? 'Show fewer' : `Show all ${list.length}`}
      </Button>
    ) : null
  return (
    <SheetSection title="Exercises" action={action} data-testid="exercises-card" data-block="">
      {query.isError ? (
        <ErrorState title="Couldn't load exercises." onRetry={() => void query.refetch()} />
      ) : !query.data ? (
        <SkeletonRows count={SHOWN} />
      ) : !list.length ? (
        <EmptyState title="Exercises appear after your first session." />
      ) : (
        <DataTable caption="Exercises" columns={EXERCISE_COLUMNS} rows={shown} rowKey="exercise_id" phone={(s) => <ExercisePhoneRow slot={s} />} />
      )}
    </SheetSection>
  )
}
