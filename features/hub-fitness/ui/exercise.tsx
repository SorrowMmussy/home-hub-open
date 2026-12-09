// Exercise history: is this lift going
// up, and how is it done? A sub-page of Workouts: the facts, the picture and "How to do it" beside
// the estimated-max chart, then the records and the sessions.
import {
  Badge,
  Button,
  Cell,
  ChartFrame,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  Disclosure,
  EmptyState,
  ErrorState,
  Facts,
  LineChart,
  Notice,
  NumberField,
  Page,
  Row,
  Rows,
  Segmented,
  Sheet,
  SheetGrid,
  SheetSection,
  Skeleton,
  SkeletonRows,
  SkeletonStat,
  Stat,
  usePageTitle,
} from '@homehub/sdk'
import { useEffect, useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import { useStale } from './blocks'
import { useExercise, useExerciseHistory, useExercisePrefs } from './hooks'
import { CreditsDialog, PictureBox, PictureLine, StepsAndCues, VideoLink } from './media'
import type { ExerciseDetail, ExerciseHistory, HistorySet, RecordValue } from './types'
import { int, load } from './units'
import { dateLabel, dayMonth } from './weeks'

const RANGES = [
  { value: '12w', label: '12 weeks' },
  { value: '6m', label: '6 months' },
  { value: '1y', label: '1 year' },
  { value: 'all', label: 'All' },
] as const

type RangeId = (typeof RANGES)[number]['value']

const EQUIPMENT: Record<string, string> = {
  none: 'no equipment',
  dumbbell: 'dumbbells',
  barbell: 'barbell',
  rack: 'rack',
  bench: 'bench',
  machine: 'machine',
  cable: 'cable',
  'pullup-bar': 'pull-up bar',
  'dip-bars': 'dip bars',
  band: 'band',
  kettlebell: 'kettlebell',
}

/** "Quads, glutes" from ["quads", "glutes"]: one capital for the list. */
function wordList(items: string[], words: Record<string, string> = {}): string {
  const text = items.map((m) => words[m] ?? m.replace(/-/g, ' ')).join(', ')
  return text ? text[0]!.toUpperCase() + text.slice(1) : text
}

/** A set in words: "80 kg × 6", "12 reps", "45 s". */
export function setText(s: HistorySet): string {
  if (s.seconds !== null) return `${int(s.seconds)} s`
  if (s.weight_kg !== null) return `${load(s.weight_kg)} kg × ${int(s.reps ?? 0)}`
  return `${int(s.reps ?? 0)} reps`
}

/** A session summary from the API ("80 × 6, 6, 6", "BW × 10", "+5 × 8") with its unit. */
export function sessionText(text: string): string {
  return text
    .replace(/^BW\b/, 'Body weight')
    .replace(/^\+([\d.]+) ×/, 'Body weight + $1 kg ×')
    .replace(/^([\d.]+) ×/, '$1 kg ×')
}

/** A date as a number of days, for the chart's x axis, and back. */
const DAY = 86_400_000
const dayNumber = (iso: string) => Math.round(Date.parse(`${iso}T00:00:00Z`) / DAY)
const isoOf = (n: number) => new Date(n * DAY).toISOString().slice(0, 10)

export function ExercisePage() {
  const { id = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const raw = params.get('range')
  const range: RangeId = RANGES.some((r) => r.value === raw) ? (raw as RangeId) : '12w'
  const detail = useExercise(id)
  const history = useExerciseHistory(id, range)
  const stale = useStale(history)
  const [settings, setSettings] = useState(false)
  const x = detail.data?.exercise
  usePageTitle(x?.name_en ?? 'Exercise', 'Fitness')

  useEffect(() => {
    if (raw !== null && raw !== range) {
      const next = new URLSearchParams(params)
      next.delete('range')
      setParams(next, { replace: true })
    }
  }, [raw, range, params, setParams])

  const setRange = (r: RangeId) => {
    const next = new URLSearchParams(params)
    if (r === '12w') next.delete('range')
    else next.set('range', r)
    setParams(next, { replace: true })
  }

  return (
    <Page
      title={x ? x.name_en : detail.isError ? 'Exercise' : <Skeleton className="inline-block h-7 w-56 align-middle" />}
      subtitle={x ? <span lang="lt">{x.name_lt}</span> : undefined}
      back={{ to: '/fitness/workouts', label: 'Workouts' }}
      actions={
        x ? (
          <Button variant="secondary" onClick={() => setSettings(true)}>
            Settings
          </Button>
        ) : undefined
      }
      data-testid="exercise-header"
    >
      <Sheet>
        <SheetGrid columns="5-7">
          <AboutCell query={detail} />
          <Cell>
            <ChartBlock query={history} range={range} onRange={setRange} stale={stale} />
          </Cell>
        </SheetGrid>
        <Records query={history} />
        <Sessions query={history} />
      </Sheet>
      {detail.data && (
        <Dialog open={settings} onOpenChange={setSettings}>
          {settings && (
            <DialogContent size="sm" title={`${detail.data.exercise.name_en} settings`}>
              <SettingsForm detail={detail.data} onClose={() => setSettings(false)} />
            </DialogContent>
          )}
        </Dialog>
      )}
    </Page>
  )
}

/** What the exercise is and how it is done: the facts, the picture, the video and the steps. The
 *  skeleton draws the same box, so the first load does not jump. */
function AboutCell({ query }: { query: ReturnType<typeof useExercise> }) {
  const [credits, setCredits] = useState(false)
  const d = query.data
  if (!d)
    return (
      <Cell>
        {query.isError ? (
          <ErrorState title="Couldn't load the exercise." onRetry={() => void query.refetch()} />
        ) : (
          <div className="flex flex-col gap-4" aria-busy="true" aria-label="Loading the exercise">
            <div className="flex flex-col gap-2" data-skeleton="">
              <Skeleton className="h-4 w-2/3" />
              <Skeleton className="h-4 w-1/2" />
            </div>
            <PictureBox image={undefined} loading />
            <Skeleton className="h-9 w-48" />
          </div>
        )}
      </Cell>
    )
  const x = d.exercise
  const m = d.media ?? null
  return (
    <Cell>
      <div className="flex flex-col gap-4">
        <Facts
          items={[
            { label: 'Equipment', value: wordList(x.equipment, EQUIPMENT) },
            { label: 'Muscles', value: wordList(x.primary_muscles) },
            ...(x.secondary_muscles.length ? [{ label: 'Also works', value: wordList(x.secondary_muscles) }] : []),
          ]}
        />
        <div className="flex flex-col gap-1">
          <PictureBox image={m?.image} />
          <PictureLine media={m} onCredits={() => setCredits(true)} />
        </div>
        {m?.video ? (
          <div>
            <VideoLink video={m.video} />
          </div>
        ) : (
          <p className="text-meta text-fg-2">No video link for this exercise yet.</p>
        )}
        {(m?.steps.length || x.cues.length) > 0 && (
          <Disclosure title="How to do it" data-testid="how-to">
            <StepsAndCues steps={m?.steps ?? []} cues={x.cues} />
          </Disclosure>
        )}
      </div>
      <CreditsDialog open={credits} onClose={() => setCredits(false)} image={m?.image} />
    </Cell>
  )
}

function SettingsForm({ detail, onClose }: { detail: ExerciseDetail; onClose: () => void }) {
  const save = useExercisePrefs(detail.exercise.id)
  const p = detail.prefs
  const [step, setStep] = useState<number | null>(p.step_kg)
  const [lo, setLo] = useState<number | null>(p.rep_lo)
  const [hi, setHi] = useState<number | null>(p.rep_hi)
  const [rest, setRest] = useState<number | null>(p.rest_s)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const whole = (n: number | null) => n === null || (Number.isInteger(n) && n >= 0)
  const submit = () => {
    const e: Record<string, string> = {}
    if (step !== null && (step <= 0 || step > 50)) e.step = 'Enter a step from 0.5 to 50 kg, or leave it empty.'
    if (!whole(lo) || !whole(hi) || (lo !== null && hi !== null && lo > hi)) e.reps = 'Enter whole reps, the low number first.'
    if (!whole(rest) || (rest !== null && rest > 900)) e.rest = 'Enter seconds from 0 to 900, or leave it empty.'
    setErrors(e)
    if (Object.keys(e).length) return
    save.mutate({ step_kg: step, rep_lo: lo, rep_hi: hi, rest_s: rest })
    onClose()
  }
  return (
    <form
      className="flex flex-col gap-4"
      noValidate
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      {save.isError && (
        <Notice tone="out" role="alert">
          Couldn&apos;t save. Changed back.
        </Notice>
      )}
      {detail.exercise.load === 'external' && (
        <NumberField
          label="Weight step"
          unit="kg"
          value={step}
          onValueChange={setStep}
          min={0.5}
          max={50}
          step={0.5}
          startAt={detail.exercise.step_kg ?? 2.5}
          error={errors.step}
          hint={`Leave it empty for the default, ${load(detail.exercise.step_kg ?? 2.5)} kg.`}
        />
      )}
      <div className="flex flex-wrap gap-x-6 gap-y-4">
        <NumberField label="Reps from" value={lo} onValueChange={setLo} min={1} max={50} error={errors.reps} />
        <NumberField label="Reps to" value={hi} onValueChange={setHi} min={1} max={50} />
      </div>
      <p className="-mt-2 text-meta text-fg-2">Leave the reps empty to use the program&apos;s range.</p>
      <NumberField label="Rest" unit="s" value={rest} onValueChange={setRest} min={0} max={900} step={15} error={errors.rest} hint="Leave it empty to use the program's rest." />
      <DialogActions>
        <DialogClose asChild>
          <Button variant="secondary">Cancel</Button>
        </DialogClose>
        <Button type="submit">Save</Button>
      </DialogActions>
    </form>
  )
}

function ChartBlock({ query, range, onRange, stale }: { query: ReturnType<typeof useExerciseHistory>; range: RangeId; onRange: (r: RangeId) => void; stale: boolean }) {
  const h = query.data
  const best = h?.records.best_e1rm ?? null
  const points = (h?.e1rm ?? []).map((p) => ({ x: dayNumber(p.date), y: p.kg }))
  return (
    <ChartFrame
      title="Estimated max per session"
      aside={<Segmented label="Range" value={range} onValueChange={onRange} options={RANGES.map((r) => ({ value: r.value, label: r.label }))} />}
      loading={!h || stale}
      error={query.isError && !h ? { title: "Couldn't load the history.", onRetry: () => void query.refetch() } : undefined}
      empty={h && !h.e1rm.length ? (h.sessions.length ? 'No estimated max yet: it is worked out from sets of 12 reps or fewer.' : 'No sessions yet: your first set starts the chart.') : undefined}
      caption={best ? `Best: ${setText(best.set)} on ${dayMonth(best.date)}, an estimated max of ${int(Math.floor(best.value + 0.5))} kg.` : undefined}
      table={{
        caption: 'Estimated max per session',
        columns: ['Date', { label: 'Estimated max (kg)', numeric: true }],
        rows: (h?.e1rm ?? []).map((p) => [dateLabel(p.date), int(Math.floor(p.kg + 0.5))]),
      }}
      data-testid="e1rm-block"
    >
      <LineChart
        series={[{ key: 'e1rm', label: 'Estimated max', color: 'viz-1', data: points }]}
        level
        formatValue={(v) => `${int(Math.floor(v + 0.5))} kg`}
        formatLabel={(x, form) => (form === 'short' ? dayMonth(isoOf(x)) : dateLabel(isoOf(x)))}
        aria-label="Estimated max per session"
        data-testid="e1rm-chart"
      />
    </ChartFrame>
  )
}

function recordValue(x: RecordValue, kind: 'e1rm' | 'weight' | 'reps'): string {
  if (!x) return 'Not enough data'
  if (kind === 'e1rm') return `${int(Math.floor(x.value + 0.5))} kg`
  if (kind === 'weight') return `${load(x.value)} kg`
  return `${int(x.value)} reps`
}

function Records({ query }: { query: ReturnType<typeof useExerciseHistory> }) {
  const h: ExerciseHistory | undefined = query.data
  const r = h?.records
  return (
    <SheetSection title="Records" data-testid="records">
      {query.isError && !r ? (
        <ErrorState title="Couldn't load records." onRetry={() => void query.refetch()} />
      ) : !r ? (
        <div className="grid grid-cols-3 gap-4">
          <SkeletonStat size="sm" />
          <SkeletonStat size="sm" />
          <SkeletonStat size="sm" />
        </div>
      ) : !h?.sessions.length && !r.best_e1rm && !r.heaviest && !r.most_reps ? (
        <EmptyState title="Records appear after your first session." />
      ) : (
        <div className="grid grid-cols-3 gap-4">
          <Stat size="sm" label="Estimated max" value={recordValue(r.best_e1rm, 'e1rm')} note={r.best_e1rm ? setText(r.best_e1rm.set) : undefined} />
          <Stat size="sm" label="Heaviest" value={recordValue(r.heaviest, 'weight')} note={r.heaviest ? setText(r.heaviest.set) : undefined} />
          <Stat size="sm" label="Most reps" value={recordValue(r.most_reps, 'reps')} note={r.most_reps ? setText(r.most_reps.set) : undefined} />
        </div>
      )}
    </SheetSection>
  )
}

const SESSIONS_SHOWN = 7

function Sessions({ query }: { query: ReturnType<typeof useExerciseHistory> }) {
  const [all, setAll] = useState(false)
  const s = query.data?.sessions
  const shown = all ? s : s?.slice(0, SESSIONS_SHOWN)
  const action =
    s && s.length > SESSIONS_SHOWN ? (
      <Button size="sm" variant="ghost" aria-expanded={all} onClick={() => setAll(!all)}>
        {all ? 'Show fewer' : `Show all ${s.length}`}
      </Button>
    ) : null
  return (
    <SheetSection title="Sessions" action={action} data-testid="sessions">
      {query.isError && !s ? (
        <ErrorState title="Couldn't load sessions." onRetry={() => void query.refetch()} />
      ) : !s ? (
        <SkeletonRows count={SESSIONS_SHOWN} />
      ) : !s.length ? (
        <EmptyState title="No sessions yet." />
      ) : (
        <Rows aria-label="Sessions">
          {shown?.map((x) => (
            <Row
              key={`${x.date}-${x.workout_id}`}
              href={`/fitness/workouts/session/${x.workout_id}`}
              title={dateLabel(x.date)}
              description={x.is_deload ? <Badge>Lighter week</Badge> : undefined}
              value={sessionText(x.text)}
            />
          ))}
        </Rows>
      )}
    </SheetSection>
  )
}
