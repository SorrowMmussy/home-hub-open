// The workout logger: which set do I do now,
// and what weight? Phone first, one hand between sets. Sets go through the offline queue and
// never roll back; the rest timer runs from a stored end time; a Screen Wake Lock is held while
// a session is in progress. Each exercise opens in place (a kit Disclosure) on its set grid; the
// session row and the rest row sit in the kit's ActionBar at the bottom, where the thumb is. Menu ›
// How to shows the exercise's picture and steps; a finished session shows "How hard was it?"
// and its watch section.
import {
  ActionBar,
  Badge,
  Button,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  Disclosure,
  EmptyState,
  ErrorState,
  Field,
  Icon,
  IconButton,
  Menu,
  MenuItem,
  MetaList,
  Notice,
  NumberField,
  Page,
  RadioGroup,
  Row,
  Rows,
  SectionHeader,
  Sheet,
  SheetSection,
  Skeleton,
  Textarea,
  cn,
  focusRing,
  useIsPhone,
  usePageTitle,
} from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { focusDialogStart, focusQuietly, stamp, useNow, vibrate } from './blocks'
import { EffortPicker, EffortRow } from './effort'
import { BASE, apiQuery, useExerciseAlternatives, useFinishWorkout, useProfile, useWorkout, useWorkoutEdit } from './hooks'
import { HowToDialog } from './media'
import { NOT_SYNCED_AFTER_MS, queue, useQueueState, type QueueItem } from './queue'
import { adjustRest, skipRest, startRest, useElapsedMinutes, useRest } from './timer'
import type { ExerciseAlternative, FinishSummary, Workout, WorkoutExercise, WorkoutSet } from './types'
import { clock, int, load, num, plural } from './units'
import { WatchSection } from './watch'
import { dateLabel, todayIso } from './weeks'

/* ------------------------------------------------------------------- set rows */

export type SetRow = {
  client_id: string
  set_index: number
  weight_kg: number | null
  reps: number | null
  seconds: number | null
  done: boolean
  prefill: boolean
  /** Changed by the user (an edited weight carries only to untouched sets). */
  touched: boolean
  /** Added on this page with "Add set" and not saved yet. */
  local: boolean
}

type Draft = Partial<Pick<SetRow, 'weight_kg' | 'reps' | 'seconds' | 'done'>> & { touched?: boolean }

type Field3 = 'weight_kg' | 'reps' | 'seconds'

/** The set's client id from a queue key `set:<workout>:<client id>` (server ids contain ':'). */
export function setIdOf(key: string): string {
  return key.split(':').slice(2).join(':')
}

/** Server sets, then pending queue writes, then this page's drafts (newest wins). */
export function mergeSets(we: WorkoutExercise, pending: QueueItem[], drafts: Map<string, Draft>, added: SetRow[]): SetRow[] {
  const byId = new Map(pending.map((p) => [setIdOf(p.key), p.body]))
  const rows: SetRow[] = we.sets.map((s: WorkoutSet) => {
    const q = byId.get(s.client_id)
    const base: SetRow = {
      client_id: s.client_id,
      set_index: s.set_index,
      weight_kg: s.weight_kg,
      reps: s.reps,
      seconds: s.seconds,
      done: s.done,
      prefill: s.prefill,
      touched: false,
      local: false,
    }
    const withQueue = q
      ? { ...base, weight_kg: (q.weight_kg as number | null) ?? null, reps: (q.reps as number | null) ?? null, seconds: (q.seconds as number | null) ?? null, done: Boolean(q.done), prefill: false }
      : base
    const d = drafts.get(s.client_id)
    return d ? { ...withQueue, ...d, touched: d.touched ?? false } : withQueue
  })
  const known = new Set(rows.map((r) => r.client_id))
  // Sets saved while offline that the server does not know yet (added rows).
  for (const p of pending) {
    const id = setIdOf(p.key)
    if (known.has(id) || Number(p.body.workout_exercise_id) !== we.id) continue
    rows.push({ client_id: id, set_index: Number(p.body.set_index), weight_kg: (p.body.weight_kg as number | null) ?? null, reps: (p.body.reps as number | null) ?? null, seconds: (p.body.seconds as number | null) ?? null, done: Boolean(p.body.done), prefill: false, touched: true, local: false })
    known.add(id)
  }
  for (const a of added) if (!known.has(a.client_id)) rows.push({ ...a, ...(drafts.get(a.client_id) ?? {}) })
  return rows.sort((a, b) => a.set_index - b.set_index)
}

export function doneCount(rows: SetRow[]): number {
  return rows.filter((r) => r.done).length
}

function setKey(workoutId: number, clientId: string) {
  return `set:${workoutId}:${clientId}`
}

/* ---------------------------------------------------------------------- words */

/** "3 sets of 6–8" (or "3 sets of 30–45 s" for a timed exercise). */
export function setsText(sets: number, lo: number, hi: number, seconds: boolean): string {
  const range = lo === hi ? int(lo) : `${int(lo)}–${int(hi)}`
  return `${plural(sets, 'set')} of ${range}${seconds ? ' s' : ''}`
}

/** Last time's sets with the unit on the weight: "27.5 kg × 10, 10, 10". */
export function lastText(sets: string): string {
  return sets.replace(/^([\d.,]+) ×/, '$1 kg ×')
}

/** "Done", "1 of 3 sets" or "Not started": words, never "3/3 ✓". */
function ExerciseBadge({ done, planned }: { done: number; planned: number }) {
  if (done >= planned && planned > 0) return <Badge state="ok">Done</Badge>
  if (done === 0) return <Badge>Not started</Badge>
  return <Badge>{`${int(done)} of ${plural(planned, 'set')}`}</Badge>
}

/* --------------------------------------------------------------------- screen */

type BackTo = { to: string; label: string }

/** Back names where the session was opened from: Today, or Workouts by default. */
function useBack(): BackTo {
  const state = useLocation().state as { from?: string } | null
  return state?.from === 'today' ? { to: '/fitness', label: 'Today' } : { to: '/fitness/workouts', label: 'Workouts' }
}

export function LoggerPage() {
  const { id: idParam = '' } = useParams()
  const id = Number(idParam)
  const query = useWorkout(Number.isInteger(id) ? id : 0)
  const back = useBack()
  const w = query.data
  usePageTitle(w?.name ?? 'Session', 'Workouts', 'Fitness')
  if (query.isError && !w)
    return (
      <Page title="Session" back={back} width="narrow">
        <Sheet>
          <SheetSection>
            {query.error.status === 404 ? (
              <EmptyState
                title="This session does not exist."
                action={
                  <Button variant="secondary" to="/fitness/workouts">
                    Go to Workouts
                  </Button>
                }
              />
            ) : (
              <ErrorState title="Couldn't load the session." onRetry={() => void query.refetch()} />
            )}
          </SheetSection>
        </Sheet>
      </Page>
    )
  if (!w) return <LoggerSkeleton back={back} />
  return <Logger key={w.id} w={w} back={back} />
}

/** Rows for the exercises and the bar, the shapes of what loads. */
function LoggerSkeleton({ back }: { back: BackTo }) {
  return (
    <Page title="Session" back={back} width="narrow">
      <Sheet>
        <SheetSection aria-busy="true" aria-label="Loading the session">
          <div className="flex flex-col divide-y divide-line">
            {Array.from({ length: 6 }, (_, i) => (
              <div key={i} className="flex min-h-14 items-center gap-3" data-skeleton="">
                <Skeleton className="size-4" />
                <div className="flex flex-1 flex-col gap-2">
                  <Skeleton className={i % 2 ? 'h-4 w-1/2' : 'h-4 w-2/5'} />
                  <Skeleton className="h-3 w-1/4" />
                </div>
                <Skeleton className="h-5 w-20" />
              </div>
            ))}
          </div>
        </SheetSection>
        <div className="flex min-h-16 items-center gap-3 px-(--card-pad)" data-skeleton="">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="ml-auto h-9 w-20" />
        </div>
      </Sheet>
    </Page>
  )
}

function Logger({ w, back }: { w: Workout; back: BackTo }) {
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const client = useQueryClient()
  const profile = useProfile().data?.profile
  const q = useQueueState()
  const pending = useMemo(() => q.items.filter((i) => i.kind === 'set' && i.scope === String(w.id)), [q.items, w.id])
  const [drafts, setDrafts] = useState(() => new Map<string, Draft>())
  const [added, setAdded] = useState<Record<number, SetRow[]>>({})
  const [editing, setEditing] = useState(false)
  const today = todayIso()
  const live = w.status === 'in_progress' && w.date === today
  const writable = live || editing || (w.status === 'in_progress' && w.date !== today)
  const readOnly = !writable
  const finished = w.status === 'finished'

  const rowsOf = useCallback((we: WorkoutExercise) => mergeSets(we, pending, drafts, added[we.id] ?? []), [pending, drafts, added])

  // The open exercise is in the URL (`ex=`, 1-based); others open on tap.
  const exParam = Number(params.get('ex'))
  const firstOpen = useMemo(() => {
    const i = w.exercises.findIndex((e) => doneCount(rowsOf(e)) < e.sets_planned)
    return i >= 0 ? i : 0
  }, [w.exercises, rowsOf])
  const ex = Number.isInteger(exParam) && exParam >= 1 && exParam <= w.exercises.length ? exParam - 1 : firstOpen
  const [opened, setOpened] = useState<Set<number>>(() => new Set())
  const [shut, setShut] = useState<Set<number>>(() => new Set())
  // The exercise in the URL starts open; others stay open until they are complete or closed.
  const open = useMemo(() => new Set([...opened, ex].filter((i) => !shut.has(i))), [opened, ex, shut])

  const rowRefs = useRef(new Map<number, HTMLElement | null>())
  const keepPlace = useRef<{ index: number; top: number } | null>(null)
  useLayoutEffect(() => {
    const k = keepPlace.current
    if (!k) return
    keepPlace.current = null
    const el = rowRefs.current.get(k.index)
    if (el) window.scrollBy(0, el.getBoundingClientRect().top - k.top)
  })

  const expand = (index: number) => {
    const el = rowRefs.current.get(index)
    if (el) keepPlace.current = { index, top: el.getBoundingClientRect().top }
    setShut((s) => {
      const next = new Set(s)
      next.delete(index)
      return next
    })
    setOpened((o) => {
      const next = new Set(o)
      // The previously open exercise closes only if it is complete.
      const prev = w.exercises[ex]
      if (prev && ex !== index && doneCount(rowsOf(prev)) >= prev.sets_planned) next.delete(ex)
      next.add(index)
      return next
    })
    const p = new URLSearchParams(params)
    p.set('ex', String(index + 1))
    setParams(p, { replace: true })
  }
  const collapse = (index: number) => {
    setOpened((o) => {
      const next = new Set(o)
      next.delete(index)
      return next
    })
    setShut((s) => new Set(s).add(index))
  }

  /* --------------------------------------------------------------- writes */

  const draft = (clientId: string, change: Draft) =>
    setDrafts((m) => {
      const next = new Map(m)
      next.set(clientId, { ...(next.get(clientId) ?? {}), ...change })
      return next
    })

  const send = (we: WorkoutExercise, row: SetRow, change: Partial<SetRow>) => {
    const r = { ...row, ...change }
    const body = {
      workout_exercise_id: we.id,
      set_index: r.set_index,
      weight_kg: r.weight_kg,
      reps: r.reps,
      seconds: r.seconds,
      done: r.done,
      client_ts: stamp(),
    }
    const editFlag = finished ? '?edit=1' : ''
    queue.enqueue({ key: setKey(w.id, r.client_id), kind: 'set', scope: String(w.id), path: `${BASE}/workouts/${w.id}/sets/${r.client_id}${editFlag}`, body })
    // The draft is now in the queue (which survives a reload); keep only the "touched" mark.
    setDrafts((m) => {
      const next = new Map(m)
      next.set(r.client_id, { touched: true, done: r.done, weight_kg: r.weight_kg, reps: r.reps, seconds: r.seconds })
      return next
    })
    setAdded((a) => ({ ...a, [we.id]: (a[we.id] ?? []).filter((x) => x.client_id !== r.client_id) }))
  }

  const toggleDone = (we: WorkoutExercise, row: SetRow) => {
    const done = !row.done
    send(we, row, { done })
    if (done) startRest(w.id, we.rest_s)
  }

  const setValue = (we: WorkoutExercise, row: SetRow, field: Field3, value: number | null) => {
    if (row.done) send(we, row, { [field]: value })
    else draft(row.client_id, { [field]: value, touched: true })
    // An edited weight carries to the later, untouched sets of the same exercise.
    if (field === 'weight_kg') {
      for (const later of rowsOf(we)) {
        if (later.set_index > row.set_index && !later.done && !later.touched) draft(later.client_id, { weight_kg: value })
      }
    }
  }

  const addSet = (we: WorkoutExercise) => {
    const rows = rowsOf(we)
    const last = rows[rows.length - 1]
    const index = rows.length ? Math.max(...rows.map((r) => r.set_index)) + 1 : 0
    const row: SetRow = {
      client_id: `${w.id}-${we.id}-${index}-${stamp().toString(36)}`,
      set_index: index,
      weight_kg: last?.weight_kg ?? null,
      reps: last?.reps ?? we.rep_lo,
      seconds: last?.seconds ?? (we.measure === 'seconds' ? we.rep_lo : null),
      done: false,
      prefill: true,
      touched: false,
      local: true,
    }
    setAdded((a) => ({ ...a, [we.id]: [...(a[we.id] ?? []), row] }))
  }

  /* ----------------------------------------------------------- wake lock */

  useWakeLock(live && (profile?.wake_lock ?? true))

  const onRestEnd = useCallback(() => vibrate(200, profile?.vibrate ?? true), [profile?.vibrate])
  const rest = useRest(w.id, onRestEnd)

  const elapsed = useElapsedMinutes(w.started_at, w.finished_at)
  const now = useNow(q.failingSince !== null)
  const failingFor = q.failingSince !== null && pending.length ? now - q.failingSince : -1
  const [finishOpen, setFinishOpen] = useState(false)

  return (
    <Page
      title={w.name}
      back={back}
      // One column of sets is read between sets on a phone; on a wide screen it stays as narrow.
      width="narrow"
      badge={w.is_deload ? <Badge>Lighter week</Badge> : undefined}
      // A subtitle is a paragraph, so the date and duration are one sentence, not a MetaList.
      subtitle={finished ? `${dateLabel(w.date)}, ${int(elapsed)} min` : undefined}
      actions={
        finished ? (
          <Button variant="secondary" onClick={() => setEditing((e) => !e)}>
            {editing ? 'Done editing' : 'Edit'}
          </Button>
        ) : undefined
      }
      data-testid="logger"
    >
      {failingFor >= NOT_SYNCED_AFTER_MS && (
        <Notice tone="warn" data-testid="not-synced">
          Not synced yet. {plural(pending.length, 'change')} will be sent.
        </Notice>
      )}
      {finished && !editing && <Notice>Finished. Values can be fixed with Edit.</Notice>}

      <Sheet>
        <SheetSection aria-label="Exercises">
          {w.exercises.length === 0 ? (
            <EmptyState title="No exercises in this session." />
          ) : (
            <ol className="flex flex-col divide-y divide-line" aria-label="Exercises">
              {w.exercises.map((we, i) => {
                const rows = rowsOf(we)
                return (
                  <li key={we.id} ref={(el) => void rowRefs.current.set(i, el)}>
                    <Disclosure
                      title={we.name_en}
                      description={setsText(we.sets_planned, we.rep_lo, we.rep_hi, we.measure === 'seconds')}
                      value={<ExerciseBadge done={doneCount(rows)} planned={we.sets_planned} />}
                      open={open.has(i)}
                      onOpenChange={(o) => (o ? expand(i) : collapse(i))}
                      buttonProps={{ 'data-testid': `exercise-row-${i + 1}` }}
                    >
                      <ExerciseCard
                        w={w}
                        we={we}
                        rows={rows}
                        readOnly={readOnly}
                        onToggle={(row) => toggleDone(we, row)}
                        onValue={(row, field, v) => setValue(we, row, field, v)}
                        onAdd={() => addSet(we)}
                        onHistory={() => navigate(`/fitness/workouts/exercises/${we.exercise_id}`)}
                        onRemoved={() => {
                          const next = rowRefs.current.get(i + 1) ?? rowRefs.current.get(i - 1)
                          requestAnimationFrame(() => focusQuietly(next?.querySelector<HTMLElement>('button')))
                        }}
                      />
                    </Disclosure>
                  </li>
                )
              })}
            </ol>
          )}
        </SheetSection>

        {finished && w.kind === 'strength' && <EffortRow w={w} />}
        <WatchSection w={w} />

        {w.status === 'in_progress' && (
          <ActionBar
            data-testid="session-bar"
            above={rest.phase !== 'hidden' && rest.rest ? <RestRow seconds={rest.seconds} done={rest.phase === 'done'} /> : undefined}
            start={<MetaList className="tabular-nums" items={[`Exercise ${Math.min(ex + 1, w.exercises.length)} of ${w.exercises.length}`, `${int(elapsed)} min`]} />}
          >
            <Button variant="secondary" onClick={() => setFinishOpen(true)}>
              Finish
            </Button>
          </ActionBar>
        )}
      </Sheet>

      <FinishDialog
        w={w}
        open={finishOpen}
        onOpenChange={setFinishOpen}
        rowsOf={rowsOf}
        onFinished={() => {
          skipRest()
          void client.invalidateQueries({ queryKey: apiQuery(`workouts/${w.id}`).queryKey })
        }}
      />
    </Page>
  )
}

/* ------------------------------------------------------------- wake lock */

type Sentinel = { release: () => Promise<void> }

export function useWakeLock(active: boolean) {
  useEffect(() => {
    const nav = navigator as Navigator & { wakeLock?: { request: (type: 'screen') => Promise<Sentinel> } }
    if (!active || !nav.wakeLock) return
    let sentinel: Sentinel | null = null
    let gone = false
    const acquire = () => {
      nav.wakeLock
        ?.request('screen')
        .then((s) => {
          if (gone) void s.release()
          else sentinel = s
        })
        .catch(() => undefined)
    }
    acquire()
    // The browser drops the lock when the tab is hidden; take it again on return.
    const onVisible = () => {
      if (document.visibilityState === 'visible') acquire()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      gone = true
      document.removeEventListener('visibilitychange', onVisible)
      void sentinel?.release().catch(() => undefined)
    }
  }, [active])
}

/* ---------------------------------------------------------------- rest row */

/** The ActionBar's row over the session row while a rest runs: the clock and its own small controls. */
function RestRow({ seconds, done }: { seconds: number; done: boolean }) {
  return (
    <div className="flex w-full flex-wrap items-center gap-x-3 gap-y-2" data-testid="rest-bar">
      {done ? (
        <span className="flex items-center gap-1.5 font-medium text-fg">
          <Icon name="tick" />
          Rest done
        </span>
      ) : (
        <>
          <span className="flex items-baseline gap-2">
            <span className="text-body text-fg-2">Rest</span>
            <span role="timer" aria-label={`Rest, ${clock(seconds)} left`} className="text-heading tabular-nums text-fg" data-testid="rest-clock">
              {clock(seconds)}
            </span>
          </span>
          <span className="ml-auto flex items-center gap-1">
            <Button size="sm" variant="ghost" onClick={() => adjustRest(-15)}>
              −15 s
            </Button>
            <Button size="sm" variant="ghost" onClick={() => adjustRest(15)}>
              +15 s
            </Button>
            <Button size="sm" variant="ghost" onClick={() => skipRest()}>
              Skip rest
            </Button>
          </span>
        </>
      )}
    </div>
  )
}

/* ------------------------------------------------------------ exercise card */

function ExerciseCard({
  w,
  we,
  rows,
  readOnly,
  onToggle,
  onValue,
  onAdd,
  onHistory,
  onRemoved,
}: {
  w: Workout
  we: WorkoutExercise
  rows: SetRow[]
  readOnly: boolean
  onToggle: (row: SetRow) => void
  onValue: (row: SetRow, field: Field3, value: number | null) => void
  onAdd: () => void
  onHistory: () => void
  onRemoved: () => void
}) {
  const edit = useWorkoutEdit(w.id)
  const [swapOpen, setSwapOpen] = useState(false)
  const [noteOpen, setNoteOpen] = useState(false)
  const [howOpen, setHowOpen] = useState(false)
  const [removeOpen, setRemoveOpen] = useState(false)
  const timed = we.measure === 'seconds'
  const bodyweight = we.load !== 'external'
  const first = !we.last && rows.every((r) => r.weight_kg === null) && !bodyweight && !timed
  const up = we.suggestion?.kind === 'increase'
  return (
    <section className="flex flex-col gap-3" aria-label={we.name_en} data-testid={`exercise-card-${we.order + 1}`}>
      <div className="flex items-start gap-2">
        <div className="flex min-w-0 flex-1 flex-col gap-1.5">
          <MetaList
            className="tabular-nums"
            // "3 sets of 8–10" is the line right above, under the exercise's name: not said twice.
            items={[`Rest ${clock(we.rest_s)}`, we.last ? `Last time ${lastText(we.last.sets)}` : null]}
          />
          {first && <p className="text-meta text-fg-2">First time: pick a weight you can lift 10 times with 2 to spare.</p>}
          {we.suggestion && (
            <p className="flex items-center gap-1.5 text-meta text-fg">
              <Icon name={up ? 'trending-up' : 'trending-down'} size={16} />
              {we.suggestion.text}
            </p>
          )}
          {w.is_deload && !we.suggestion && <p className="text-meta text-fg-2">Lighter week: {plural(we.sets_planned, 'set')}.</p>}
          {we.note && <p className="text-meta text-fg-2">Note: {we.note}</p>}
        </div>
        <Menu trigger={<IconButton icon="ellipsis" label={`${we.name_en}: more`} className="-mt-1.5" />}>
          <MenuItem onSelect={() => setHowOpen(true)}>How to</MenuItem>
          {!readOnly && <MenuItem onSelect={() => setSwapOpen(true)}>Swap…</MenuItem>}
          <MenuItem onSelect={onHistory}>History</MenuItem>
          {!readOnly && <MenuItem onSelect={() => setNoteOpen(true)}>Note…</MenuItem>}
          {!readOnly && <MenuItem onSelect={() => setRemoveOpen(true)}>Remove from today</MenuItem>}
        </Menu>
      </div>
      {(edit.swap.isError || edit.note.isError) && <Notice tone="out">Couldn&apos;t save. Changed back.</Notice>}
      <SetGrid we={we} rows={rows} readOnly={readOnly} onToggle={onToggle} onValue={onValue} />
      {!readOnly && (
        <div>
          <Button variant="ghost" icon="plus" onClick={onAdd}>
            Add set
          </Button>
        </div>
      )}
      {swapOpen && <SwapDialog w={w} we={we} onClose={() => setSwapOpen(false)} />}
      <HowToDialog exerciseId={we.exercise_id} name={we.name_en} open={howOpen} onClose={() => setHowOpen(false)} />
      <NoteDialog open={noteOpen} we={we} onClose={() => setNoteOpen(false)} onSave={(note) => edit.note.mutate({ weId: we.id, note })} />
      <RemoveDialog open={removeOpen} onOpenChange={setRemoveOpen} we={we} remove={edit.remove} onRemoved={onRemoved} />
    </section>
  )
}

/* ----------------------------------------------------------------- set grid */

/**
 * SetGrid (module composite): a table of Set, kg, Reps (or Seconds) and Done. 64 px rows,
 * 48 px value and done buttons. A tapped value opens its editor: in the row from 768, a bottom-sheet
 * dialog on a phone. Each value button keeps today's name, "Set 2: 30 kg. Change".
 */
function SetGrid({
  we,
  rows,
  readOnly,
  onToggle,
  onValue,
}: {
  we: WorkoutExercise
  rows: SetRow[]
  readOnly: boolean
  onToggle: (row: SetRow) => void
  onValue: (row: SetRow, field: Field3, value: number | null) => void
}) {
  const timed = we.measure === 'seconds'
  const [editing, setEditing] = useState<{ client: string; field: Field3 } | null>(null)
  return (
    <table className="w-full border-collapse" aria-label={`Sets of ${we.name_en}`}>
      <thead>
        <tr className="text-meta text-fg-2">
          <th scope="col" className="w-10 pb-1 text-left font-normal">
            Set
          </th>
          {!timed && (
            <th scope="col" className="pb-1 text-center font-normal">
              kg
            </th>
          )}
          <th scope="col" className="pb-1 text-center font-normal">
            {timed ? 'Seconds' : 'Reps'}
          </th>
          <th scope="col" className="w-12 pb-1 font-normal">
            <span className="sr-only">Done</span>
          </th>
        </tr>
      </thead>
      <tbody className="divide-y divide-line border-t border-line">
        {rows.map((row) => (
          <SetRowView
            key={row.client_id}
            we={we}
            row={row}
            readOnly={readOnly}
            editing={editing?.client === row.client_id ? editing.field : null}
            onEdit={(field) => setEditing(field ? { client: row.client_id, field } : null)}
            onToggle={() => onToggle(row)}
            onValue={(field, v) => onValue(row, field, v)}
          />
        ))}
      </tbody>
    </table>
  )
}

const valueClass = cn(
  'inline-flex min-h-12 min-w-12 items-center justify-center rounded-lg px-2 text-heading tabular-nums',
  'transition-colors duration-(--dur-1) hover:bg-hover active:bg-press disabled:cursor-default disabled:hover:bg-transparent',
  focusRing,
)

/** One set (64 px): number, kg value, × reps value, the 48 px done button. */
function SetRowView({
  we,
  row,
  readOnly,
  editing,
  onEdit,
  onToggle,
  onValue,
}: {
  we: WorkoutExercise
  row: SetRow
  readOnly: boolean
  editing: Field3 | null
  onEdit: (field: Field3 | null) => void
  onToggle: () => void
  onValue: (field: Field3, value: number | null) => void
}) {
  const phone = useIsPhone()
  const timed = we.measure === 'seconds'
  const bodyweight = we.load !== 'external'
  const valueBtn = useRef<Partial<Record<Field3, HTMLButtonElement | null>>>({})
  const tone = row.done ? 'text-fg' : 'text-fg-2'
  const n = row.set_index + 1
  const weightText = bodyweight ? (row.weight_kg ? `Body weight + ${load(row.weight_kg)} kg` : 'Body weight') : row.weight_kg === null ? null : load(row.weight_kg)
  const close = (field: Field3) => {
    onEdit(null)
    requestAnimationFrame(() => focusQuietly(valueBtn.current[field]))
  }

  const value = (field: Field3, text: string | null, label: string) => (
    <button
      ref={(el) => {
        valueBtn.current[field] = el
      }}
      type="button"
      disabled={readOnly}
      aria-label={label}
      onClick={() => onEdit(field)}
      className={cn(valueClass, text === null ? 'text-meta text-fg-3' : tone)}
      data-testid={`set-${n}-${field}`}
    >
      {text ?? 'Add'}
    </button>
  )
  const doneButton = (
    <button
      type="button"
      aria-pressed={row.done}
      aria-label={`Set ${n} done`}
      disabled={readOnly}
      onClick={onToggle}
      className={cn(
        'flex h-12 w-12 items-center justify-center rounded-full border-2 transition-colors duration-(--dur-1) motion-reduce:transition-none',
        row.done ? 'border-accent bg-accent text-accent-fg hover:border-accent-hover hover:bg-accent-hover' : 'border-line-strong text-fg-3 hover:bg-hover',
        focusRing,
      )}
      data-testid={`set-${n}-done`}
    >
      <Icon name="tick" size={24} />
    </button>
  )

  // From 768 the editor takes the place of the row's value cells; on a phone it is a bottom sheet.
  const inPlace = editing !== null && !phone
  const editor =
    editing !== null ? (
      <SetEditor
        we={we}
        n={n}
        field={editing}
        initial={(row[editing] ?? (editing === 'weight_kg' ? 0 : we.rep_lo)) as number}
        onCommit={(v) => {
          onValue(editing, v)
          close(editing)
        }}
        onCancel={() => close(editing)}
      />
    ) : null
  return (
    <tr className="h-16 min-h-16" data-testid={`set-row-${n}`}>
      <td className="w-10 text-body text-fg-2 tabular-nums">{n}</td>
      {inPlace ? (
        <td colSpan={timed ? 1 : 2} className="py-2">
          {editor}
        </td>
      ) : (
        <>
          {!timed && (
            <td className="text-center">
              {bodyweight ? (
                <span className={cn('text-meta font-medium', tone)}>{weightText}</span>
              ) : (
                value('weight_kg', weightText, weightText === null ? `Set ${n}: add the weight` : `Set ${n}: ${weightText} kg. Change`)
              )}
            </td>
          )}
          <td className="text-center">
            <span className="inline-flex items-center gap-2">
              {!timed && (
                <span aria-hidden="true" className="text-body text-fg-3">
                  ×
                </span>
              )}
              {timed
                ? value('seconds', row.seconds === null ? null : `${int(row.seconds)} s`, row.seconds === null ? `Set ${n}: add the seconds` : `Set ${n}: ${row.seconds} seconds. Change`)
                : value('reps', row.reps === null ? null : int(row.reps), row.reps === null ? `Set ${n}: add the reps` : `Set ${n}: ${row.reps} reps. Change`)}
            </span>
          </td>
        </>
      )}
      <td className="w-12 py-2 text-right">{doneButton}</td>
      {editing !== null && phone && (
        <Dialog open onOpenChange={(o) => !o && close(editing)}>
          <DialogContent size="sm" title={`Set ${n}`}>
            {editor}
          </DialogContent>
        </Dialog>
      )}
    </tr>
  )
}

const FIELD_WORDS: Record<Field3, { label: string; unit?: string; max: number }> = {
  weight_kg: { label: 'weight', unit: 'kg', max: 1000 },
  reps: { label: 'reps', max: 500 },
  seconds: { label: 'seconds', unit: 's', max: 7200 },
}

/** The kit NumberField with 48 px steps: the exercise's weight step (reps 1, seconds 5). Enter or OK
 *  commits, Esc cancels. Its step buttons keep today's names, "Minus 2.5" and "Plus 2.5". */
function SetEditor({ we, n, field, initial, onCommit, onCancel }: { we: WorkoutExercise; n: number; field: Field3; initial: number; onCommit: (v: number) => void; onCancel: () => void }) {
  const step = field === 'weight_kg' ? we.step_kg || 2.5 : field === 'seconds' ? 5 : 1
  const words = FIELD_WORDS[field]
  const [value, setValue] = useState<number | null>(initial)
  const [invalid, setInvalid] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const committed = useRef(false)
  useEffect(() => {
    focusQuietly(input.current)
    input.current?.select()
  }, [])
  const commit = (v: number | null = value) => {
    if (committed.current) return
    if (v === null || v < 0 || v > words.max) {
      setInvalid(true)
      return
    }
    committed.current = true
    onCommit(Math.round(v * 100) / 100)
  }
  const stepText = num(step, 2)
  return (
    <div className="flex flex-wrap items-end gap-2">
      <NumberField
        ref={input}
        label={`Set ${n} ${words.label}`}
        labelHidden
        size="lg"
        value={value}
        onValueChange={(v) => {
          setValue(v)
          setInvalid(false)
        }}
        step={step}
        min={0}
        max={words.max}
        unit={words.unit}
        decreaseLabel={`Minus ${stepText}`}
        increaseLabel={`Plus ${stepText}`}
        error={invalid ? `Enter a number from 0 to ${int(words.max)}.` : undefined}
        onCommit={(v) => commit(v)}
        onCancel={onCancel}
        onKeyDown={(e: KeyboardEvent<HTMLInputElement>) => {
          // Esc closes the editor only, not the sheet it may sit in.
          if (e.key === 'Escape') e.stopPropagation()
        }}
      />
      <Button variant="secondary" className="min-h-12" onClick={() => commit()}>
        OK
      </Button>
    </div>
  )
}

/* ---------------------------------------------------------------- dialogs */

/** The swap options in two tiers: the same movement first, then the same muscle. */
const TIERS: { tier: NonNullable<ExerciseAlternative['tier']>; title: string }[] = [
  { tier: 'same', title: 'Same movement' },
  { tier: 'muscle', title: 'Same muscle' },
]

function SwapDialog({ w, we, onClose }: { w: Workout; we: WorkoutExercise; onClose: () => void }) {
  const alts = useExerciseAlternatives(w.id, we.id, true)
  const edit = useWorkoutEdit(w.id)
  const [pick, setPick] = useState<string | null>(null)
  const swap = (scope: 'today' | 'program') => pick && edit.swap.mutate({ weId: we.id, exercise_id: pick, scope }, { onSuccess: onClose })
  let body: ReactNode
  if (alts.isError) body = <ErrorState title="Couldn't load alternatives." onRetry={() => void alts.refetch()} />
  else if (!alts.data) body = <Skeleton className="h-48 w-full" />
  else if (alts.data.items.length === 0) body = <p className="text-body text-fg-2">No other exercise of this kind fits your equipment.</p>
  else
    body = (
      <div className="flex flex-col gap-4">
        {TIERS.map((t) => {
          const items = alts.data?.items.filter((a) => (a.tier ?? 'same') === t.tier) ?? []
          if (!items.length) return null
          const heading = `tier-${we.id}-${t.tier}`
          return (
            <div key={t.tier} className="flex flex-col gap-2" data-testid={`tier-${t.tier}`}>
              <h3 id={heading} className="text-meta font-medium text-fg-2">
                {t.title}
              </h3>
              <RadioGroup
                aria-labelledby={heading}
                value={pick}
                onValueChange={setPick}
                options={items.map((a) => ({ value: a.exercise_id, label: a.name_en, description: a.last ? `Last time ${lastText(a.last)}` : 'Not done before' }))}
              />
            </div>
          )
        })}
      </div>
    )
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      {/* The list arrives after opening: the dialog opens on its heading. */}
      <DialogContent title={`Swap ${we.name_en}`} description="Fits your program's equipment and level. From now on is remembered, also by a new program." onOpenAutoFocus={(e) => focusDialogStart(e)}>
        {body}
        {edit.swap.isError && (
          <Notice tone="out" role="alert" className="mt-3">
            Couldn&apos;t swap. Try again.
          </Notice>
        )}
        <DialogActions>
          <Button variant="secondary" disabled={!pick || edit.swap.isPending} onClick={() => swap('today')}>
            Just today
          </Button>
          <Button disabled={!pick} loading={edit.swap.isPending && edit.swap.variables?.scope === 'program'} onClick={() => swap('program')}>
            From now on
          </Button>
        </DialogActions>
      </DialogContent>
    </Dialog>
  )
}

function NoteDialog({ open, we, onClose, onSave }: { open: boolean; we: WorkoutExercise; onClose: () => void; onSave: (note: string) => void }) {
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      {open && (
        <DialogContent size="sm" title={`Note on ${we.name_en}`}>
          <NoteForm
            initial={we.note ?? ''}
            onSave={(note) => {
              onSave(note)
              onClose()
            }}
          />
        </DialogContent>
      )}
    </Dialog>
  )
}

function NoteForm({ initial, onSave }: { initial: string; onSave: (note: string) => void }) {
  const [text, setText] = useState(initial)
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        onSave(text.slice(0, 200))
      }}
    >
      <Field label="Note" hint="200 characters at most">
        <Textarea value={text} onChange={(e) => setText(e.target.value)} maxLength={200} rows={3} />
      </Field>
      <DialogActions>
        <DialogClose asChild>
          <Button variant="secondary">Cancel</Button>
        </DialogClose>
        <Button type="submit">Save</Button>
      </DialogActions>
    </form>
  )
}

/**
 * "Remove Plank from today?": the exercise goes with its logged sets. It can be added again, but not
 * its sets, so it cannot be put back as it was: a dialog, not Undo.
 */
function RemoveDialog({
  open,
  onOpenChange,
  we,
  remove,
  onRemoved,
}: {
  open: boolean
  onOpenChange: (o: boolean) => void
  we: WorkoutExercise
  remove: ReturnType<typeof useWorkoutEdit>['remove']
  onRemoved: () => void
}) {
  const removed = useRef(false)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <DialogContent
          size="sm"
          title={`Remove ${we.name_en} from today?`}
          description="The sets you logged for it are removed too. The rest of the session stays."
          onCloseAutoFocus={(e) => {
            // Its menu button is gone with it: focus goes to the next exercise instead.
            if (!removed.current) return
            e.preventDefault()
            onRemoved()
          }}
        >
          {remove.isError && (
            <Notice tone="out" role="alert">
              Couldn&apos;t remove it. Try again.
            </Notice>
          )}
          <DialogActions>
            <DialogClose asChild>
              <Button variant="secondary">Cancel</Button>
            </DialogClose>
            <Button
              variant="danger"
              loading={remove.isPending}
              onClick={() =>
                remove.mutate(we.id, {
                  onSuccess: () => {
                    removed.current = true
                    onOpenChange(false)
                  },
                })
              }
            >
              Remove
            </Button>
          </DialogActions>
        </DialogContent>
      )}
    </Dialog>
  )
}

function FinishDialog({
  w,
  open,
  onOpenChange,
  rowsOf,
  onFinished,
}: {
  w: Workout
  open: boolean
  onOpenChange: (o: boolean) => void
  rowsOf: (we: WorkoutExercise) => SetRow[]
  onFinished: () => void
}) {
  const finish = useFinishWorkout(w.id)
  const [result, setResult] = useState<FinishSummary | null>(null)
  const [rpe, setRpe] = useState<number | null>(null)
  const [syncError, setSyncError] = useState(false)
  const summary = useRef<HTMLDivElement>(null)
  const elapsed = useElapsedMinutes(w.started_at, w.finished_at)
  const rows = w.exercises.map((we) => ({ we, rows: rowsOf(we) }))
  const setsDone = rows.reduce((n, r) => n + doneCount(r.rows), 0)
  const volume = rows.reduce((n, r) => n + r.rows.filter((s) => s.done).reduce((m, s) => m + (s.weight_kg ?? 0) * (s.reps ?? 0), 0), 0)
  const unfinished = rows.filter((r) => doneCount(r.rows) < r.we.sets_planned)
  const names = new Map(w.exercises.map((e) => [e.exercise_id, e.name_en]))

  useEffect(() => {
    if (result) requestAnimationFrame(() => focusQuietly(summary.current))
  }, [result])

  const doFinish = async () => {
    setSyncError(false)
    await queue.flush()
    if (queue.pending('set', String(w.id)).length) {
      setSyncError(true)
      return
    }
    finish.mutate(
      { rpe },
      {
        onSuccess: (data) => {
          setResult(data.summary)
          onFinished()
        },
      },
    )
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {/* Ten effort boxes of 36 px need 472 px across: one size up from the kit's `md` box. */}
      <DialogContent size="md" className="md:max-w-lg" title={result ? 'Session saved' : 'Finish the session?'}>
        {result ? (
          <div className="flex flex-col gap-4">
            <div ref={summary} tabIndex={-1} className="outline-none" data-testid="finish-summary">
              <MetaList className="text-body tabular-nums" items={[`${int(result.duration_min)} min`, plural(result.sets, 'set'), `${int(result.volume_kg)} kg lifted`]} />
            </div>
            {result.prs.length ? (
              <div className="flex flex-col gap-1">
                <SectionHeader title="New records" level={3} />
                <Rows>
                  {result.prs.map((p) => (
                    <Row
                      key={`${p.exercise_id}-${p.kind}`}
                      leading={<Icon name="trending-up" />}
                      title={names.get(p.exercise_id) ?? p.exercise_id}
                      description={p.kind === 'e1rm' ? `Estimated max ${int(Math.floor(p.value + 0.5))} kg` : p.kind === 'weight' ? 'Heaviest' : 'Most reps'}
                      value={p.set.weight_kg !== null ? `${load(p.set.weight_kg)} kg × ${int(p.set.reps ?? 0)}` : `${int(p.set.reps ?? 0)} reps`}
                    />
                  ))}
                </Rows>
              </div>
            ) : (
              <p className="text-body text-fg-2">No new records this time.</p>
            )}
            <DialogActions>
              <DialogClose asChild>
                <Button variant="secondary">Close</Button>
              </DialogClose>
            </DialogActions>
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            <MetaList className="text-body tabular-nums" data-testid="finish-summary" items={[`${int(elapsed)} min`, plural(setsDone, 'set'), `${int(volume)} kg lifted`]} />
            {unfinished.length > 0 && (
              <div className="flex flex-col gap-1">
                <SectionHeader title="Not finished" level={3} />
                <Rows>
                  {unfinished.map((u) => (
                    <Row key={u.we.id} title={u.we.name_en} value={`${int(doneCount(u.rows))} of ${plural(u.we.sets_planned, 'set')}`} />
                  ))}
                </Rows>
              </div>
            )}
            {w.kind === 'strength' && <EffortPicker value={rpe} onChange={setRpe} />}
            {syncError && (
              <Notice tone="out" role="alert">
                Some sets are not synced yet. Finish again when you are back online.
              </Notice>
            )}
            {finish.isError && (
              <Notice tone="out" role="alert">
                Couldn&apos;t finish. Try again.
              </Notice>
            )}
            <DialogActions>
              <DialogClose asChild>
                <Button variant="secondary">Keep going</Button>
              </DialogClose>
              <Button loading={finish.isPending} onClick={() => void doFinish()}>
                {unfinished.length ? 'Finish anyway' : 'Finish'}
              </Button>
            </DialogActions>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
