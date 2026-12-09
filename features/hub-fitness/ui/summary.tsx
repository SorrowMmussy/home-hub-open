// The Hub Home widget: the kit Widget with one
// figure (what is left of today's calories, protein in its note) and three rows (next meal, workout,
// weight), all from GET /api/fitness/today. Core draws the cell's head from the panel entry; the
// Widget draws loading, error and empty, at the height the card last had here (`held.tsx`). Its own
// lazy chunk: nothing here imports the screens.
import { Badge, Row, Rows, Stat, Widget } from '@homehub/sdk'
import type { ReactNode } from 'react'
import { Held } from './held'
import { useToday } from './hooks'
import type { TodayData } from './types'
import { aboutMinutes, bodyKg, bodyNum, grams, kcal } from './units'

type Line = { description?: string; value?: string }

export type WidgetParts = {
  figure: { label: string; value: string; note: string }
  meal: Line
  workout: Line & { state: TodayData['workout']['state'] }
  weight: Line
}

const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

/** "Trend 0.2 kg a week down", "Trend steady" (the rate to one decimal). */
export function trendWords(rate: number): string {
  const r = Number(rate.toFixed(1))
  if (r === 0) return 'Trend steady'
  return `Trend ${bodyNum(Math.abs(r))} kg a week ${r < 0 ? 'down' : 'up'}`
}

/** The widget's words: the figure and the three rows' description and value. */
export function widgetParts(t: TodayData): WidgetParts {
  const target = t.targets ?? { kcal: 0, protein_g: 0 }
  const nothing = t.eaten.kcal === 0 && t.meals.every((m) => m.status === 'planned') && t.extras.length === 0
  const kcalLeft = target.kcal - t.eaten.kcal
  const proteinLeft = target.protein_g - t.eaten.protein_g
  const figure = nothing
    ? { label: 'Left today', value: kcal(target.kcal), note: `${grams(target.protein_g)} protein today` }
    : {
        label: kcalLeft >= 0 ? 'Left today' : 'Over today',
        value: kcal(Math.abs(kcalLeft)),
        note: proteinLeft > 0 ? `${grams(proteinLeft)} protein to go` : 'Protein target reached',
      }

  const next = t.meals.find((m) => m.status === 'planned')
  const meal: Line = !t.has_plan ? { description: 'No meal plan this week' } : next ? { description: capital(next.slot_label), value: next.short_en } : { description: 'All meals logged' }

  const w = t.workout
  const workout: WidgetParts['workout'] =
    w.state === 'planned'
      ? { state: w.state, description: capital(aboutMinutes(w.est_min)), value: w.name }
      : w.state === 'in_progress'
        ? { state: w.state, description: 'In progress', value: w.name }
        : w.state === 'done'
          ? { state: w.state, description: 'Done', value: w.name }
          : { state: w.state, description: w.state === 'none' ? 'No program yet' : w.state === 'cardio' ? 'Optional cardio' : 'Rest day' }

  const kg = t.weight.today_kg
  const weight: Line =
    kg !== null ? { description: t.weight.rate_kg_week !== null ? trendWords(t.weight.rate_kg_week) : undefined, value: bodyKg(kg) } : { description: 'Not logged today' }

  return { figure, meal, workout, weight }
}

/** A row's value in a narrow cell: one line, cut with an ellipsis, the whole name on hover. */
function fit(text: string | undefined): ReactNode {
  return text ? (
    <span className="block max-w-48 truncate" title={text}>
      {text}
    </span>
  ) : undefined
}

function workoutState(p: WidgetParts['workout']): ReactNode {
  if (p.state === 'in_progress')
    return (
      <Badge tone="neutral" icon="timer">
        In progress
      </Badge>
    )
  if (p.state === 'done') return <Badge state="ok">Done</Badge>
  return p.description
}

export default function FitnessSummary() {
  const query = useToday()
  const data = query.data
  const parts = data?.profile ? widgetParts(data) : null
  // The Widget draws loading, error and empty in its own shapes; the card keeps the height its
  // figure and rows had the last time on this device, so Home does not jump.
  return (
    <Held name="home-card" content={!!parts} fill>
      <Widget
        data-testid="fitness-card"
        loading={!data && !query.isError}
        error={query.isError ? { title: "Couldn't load Fitness.", onRetry: () => void query.refetch() } : undefined}
        empty={data && !data.profile ? { title: 'Set up Fitness to get a plan.', action: { label: 'Set up', to: '/fitness/setup' } } : undefined}
      >
        {parts && (
          <>
            <Stat size="md" label={parts.figure.label} value={parts.figure.value} note={parts.figure.note} />
            <Rows>
              <Row title="Next meal" description={parts.meal.description} value={fit(parts.meal.value)} />
              <Row title="Workout" description={workoutState(parts.workout)} value={fit(parts.workout.value)} />
              <Row title="Weight" description={parts.weight.description} value={parts.weight.value} />
            </Rows>
          </>
        )}
      </Widget>
    </Held>
  )
}
