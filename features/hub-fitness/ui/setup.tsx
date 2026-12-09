// Setup: a kit StepFlow of five steps, four of
// ≤ 6 fields and the targets. Answers are kept in the person's own storage per step (`userStorage`: a
// reload keeps them, nobody else on this browser reads them); nothing reaches the server before "Create
// my plan" (which deletes them). `?mode=edit` (Profile › Run setup again) starts prefilled, saves with
// PUT /profile and ends on Profile. The field groups are shared with Profile's edit dialogs.
import {
  Button,
  Chip,
  ChipGroup,
  Disclosure,
  ErrorState,
  Facts,
  Field,
  Input,
  Notice,
  NumberField,
  Option,
  OptionGroup,
  Row,
  Rows,
  SearchField,
  Skeleton,
  SkeletonStat,
  Stat,
  StepFlow,
  cn,
  usePageTitle,
  userStorage,
} from '@homehub/sdk'
import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { fade, focusQuietly } from './blocks'
import { profileIn, useIngredients, useMeta, usePreview, useProfile, useSaveProfile, useSetup } from './hooks'
import type { Activity, Diet, Equipment, Experience, Goal, Pace, Preview, ProfileIn, Sex } from './types'
import { grams, int, kcal, levelWord, num, parseDecimal, parseWhole } from './units'

/* ------------------------------------------------------------------- drafts */

export type Draft = {
  sex: Sex | null
  birth_year: string
  height_cm: string
  weight_kg: string
  training_days: number
  training_weekdays: number[]
  session_min: number
  experience: Experience
  equipment: Equipment[]
  goal: Goal
  pace: Pace
  activity: Activity | null
  diet: Diet
  exclude_groups: string[]
  exclude_ingredients: { id: string; name: string }[]
  max_cook_min: number
  meals_per_day: number
  weekly_budget_eur: number
  shops: string[]
  /** Fields setup does not ask; kept from the profile in edit mode. */
  rest?: Pick<ProfileIn, 'protein_g_per_kg' | 'meal_prep' | 'wake_lock' | 'vibrate'>
}

export const DEFAULT_WEEKDAYS: Record<number, number[]> = {
  2: [1, 4],
  3: [1, 3, 5],
  4: [1, 3, 5, 6],
  5: [1, 2, 3, 5, 6],
  6: [1, 2, 3, 4, 5, 6],
}

export function emptyDraft(): Draft {
  return {
    sex: null,
    birth_year: '',
    height_cm: '',
    weight_kg: '',
    training_days: 3,
    training_weekdays: DEFAULT_WEEKDAYS[3] ?? [1, 3, 5],
    session_min: 60,
    experience: 'some',
    equipment: ['gym'],
    goal: 'lose',
    pace: 'steady',
    activity: null,
    diet: 'omnivore',
    exclude_groups: [],
    exclude_ingredients: [],
    max_cook_min: 30,
    meals_per_day: 4,
    weekly_budget_eur: 50,
    shops: ['lidl', 'maxima'],
  }
}

export function draftFrom(p: ProfileIn): Draft {
  return {
    sex: p.sex,
    birth_year: String(p.birth_year),
    height_cm: num(p.height_cm, 1),
    weight_kg: num(p.weight_kg, 1),
    training_days: p.training_days,
    training_weekdays: p.training_weekdays,
    session_min: p.session_min,
    experience: p.experience,
    equipment: p.equipment,
    goal: p.goal,
    pace: p.pace,
    activity: p.activity,
    diet: p.diet,
    exclude_groups: p.exclude_groups,
    exclude_ingredients: p.exclude_ingredients.map((id) => ({ id, name: id })),
    max_cook_min: p.max_cook_min,
    meals_per_day: p.meals_per_day,
    weekly_budget_eur: p.weekly_budget_eur,
    shops: p.shops,
    rest: { protein_g_per_kg: p.protein_g_per_kg, meal_prep: p.meal_prep, wake_lock: p.wake_lock, vibrate: p.vibrate },
  }
}

/** Activity prefilled from the training days (0–2 light, 3–5 moderate, 6 very active). */
export function activityFor(days: number): Activity {
  return days <= 2 ? 'light' : days <= 5 ? 'moderate' : 'very'
}

export type Errors = Partial<Record<'sex' | 'birth_year' | 'height_cm' | 'weight_kg' | 'training_weekdays' | 'equipment' | 'activity' | 'shops' | 'weekly_budget_eur', string>>

/** Validation per step: ranges, required choices. Messages under the field; Next stays enabled. */
export function validateStep(step: number, d: Draft, thisYear: number): Errors {
  const e: Errors = {}
  if (step === 1) {
    if (!d.sex) e.sex = 'Choose one.'
    const y = parseWhole(d.birth_year)
    if (y === undefined || y < 1930 || y > thisYear - 16) e.birth_year = `Enter a year from 1930 to ${thisYear - 16}.`
    const h = parseDecimal(d.height_cm)
    if (h === undefined || h < 120 || h > 230) e.height_cm = 'Enter a height from 120 to 230 cm.'
    const w = parseDecimal(d.weight_kg)
    if (w === undefined || w < 35 || w > 300) e.weight_kg = 'Enter a weight from 35 to 300 kg.'
  }
  if (step === 2) {
    if (d.training_weekdays.length !== d.training_days) e.training_weekdays = `Pick ${d.training_days} days.`
    if (!d.equipment.length) e.equipment = 'Pick at least one.'
  }
  if (step === 3 && !d.activity) e.activity = 'Choose one.'
  if (step === 4) {
    if (!d.shops.length) e.shops = 'Pick at least one shop.'
    if (d.weekly_budget_eur < 10 || d.weekly_budget_eur > 300) e.weekly_budget_eur = 'Choose €10 to €300.'
  }
  return e
}

export function toProfileIn(d: Draft): ProfileIn {
  return {
    sex: d.sex ?? 'm',
    birth_year: parseWhole(d.birth_year) ?? 1990,
    height_cm: parseDecimal(d.height_cm) ?? 175,
    weight_kg: parseDecimal(d.weight_kg) ?? 75,
    activity: d.activity ?? activityFor(d.training_days),
    goal: d.goal,
    pace: d.goal === 'gain' && d.pace === 'faster' ? 'steady' : d.pace,
    training_days: d.training_days,
    training_weekdays: [...d.training_weekdays].sort((a, b) => a - b),
    session_min: d.session_min,
    experience: d.experience,
    equipment: d.equipment,
    diet: d.diet,
    exclude_groups: d.exclude_groups,
    exclude_ingredients: d.exclude_ingredients.map((i) => i.id),
    max_cook_min: d.max_cook_min,
    meals_per_day: d.meals_per_day,
    weekly_budget_eur: d.weekly_budget_eur,
    shops: d.shops,
    protein_g_per_kg: d.rest?.protein_g_per_kg ?? null,
    meal_prep: d.rest?.meal_prep ?? true,
    wake_lock: d.rest?.wake_lock ?? true,
    vibrate: d.rest?.vibrate ?? true,
  }
}

/** The draft's name in the person's storage (`userStorage('fitness')`); edit mode has its own. */
const STORE = 'setup'
const drafts = userStorage('fitness')

function loadDraft(key: string): Draft | null {
  try {
    const raw = drafts.get(key)
    return raw ? { ...emptyDraft(), ...(JSON.parse(raw) as Partial<Draft>) } : null
  } catch {
    return null
  }
}

/* -------------------------------------------------------------- field groups */

type FieldProps = { d: Draft; set: (patch: Partial<Draft>) => void; errors: Errors }

/** The id of the field an error is about: focus goes to the first of them on Next. */
const fieldId = (key: keyof Errors) => `setup-${key}`

/** Focus on the first field with an error; a group of chips takes it on its tab stop. */
function focusFirstError(errors: Errors) {
  const order: (keyof Errors)[] = ['sex', 'birth_year', 'height_cm', 'weight_kg', 'training_weekdays', 'equipment', 'activity', 'weekly_budget_eur', 'shops']
  const key = order.find((k) => errors[k])
  const el = key ? document.getElementById(fieldId(key)) : null
  if (!el) return
  const target = el.matches('input, button') ? el : el.querySelector<HTMLElement>('[tabindex="0"], input, button')
  focusQuietly(target ?? el)
}

/** A typed number in the draft's text ("86,5" stays readable): null while the box is empty or not a number. */
const asNumber = (text: string) => parseDecimal(text) ?? null
const asText = (n: number | null) => (n === null ? '' : String(n))

export function AboutFields({ d, set, errors }: FieldProps) {
  return (
    <>
      <Field label="Sex" error={errors.sex} id={fieldId('sex')}>
        <ChipGroup type="single" value={d.sex} onValueChange={(sex) => sex && set({ sex: sex as Sex })}>
          <Chip value="m">Male</Chip>
          <Chip value="f">Female</Chip>
        </ChipGroup>
      </Field>
      <Field label="Birth year" error={errors.birth_year} id={fieldId('birth_year')}>
        <Input value={d.birth_year} onChange={(e) => set({ birth_year: e.target.value })} inputMode="numeric" maxLength={4} autoComplete="bday-year" className="w-28" />
      </Field>
      <NumberField
        id={fieldId('height_cm')}
        label="Height"
        unit="cm"
        step={1}
        min={120}
        max={230}
        startAt={170}
        decreaseLabel="1 cm less"
        increaseLabel="1 cm more"
        value={asNumber(d.height_cm)}
        onValueChange={(n) => set({ height_cm: asText(n) })}
        error={errors.height_cm}
      />
      <NumberField
        id={fieldId('weight_kg')}
        label="Weight"
        unit="kg"
        step={0.1}
        min={35}
        max={300}
        startAt={75}
        decreaseLabel="0.1 kg less"
        increaseLabel="0.1 kg more"
        value={asNumber(d.weight_kg)}
        onValueChange={(n) => set({ weight_kg: asText(n) })}
        error={errors.weight_kg}
      />
    </>
  )
}

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const LEVELS: Experience[] = ['new', 'some', 'experienced']
const EQUIPMENT: { id: Equipment; label: string }[] = [
  { id: 'gym', label: 'Gym' },
  { id: 'dumbbells', label: 'Dumbbells' },
  { id: 'bench', label: 'Bench' },
  { id: 'pullup-bar', label: 'Pull-up bar' },
  { id: 'bands', label: 'Bands' },
  { id: 'bodyweight', label: 'Bodyweight only' },
]

/** One answer of a few fixed values (a form answer, so chips; `Segmented` only switches views). */
function Choice<T extends string | number>({
  label,
  value,
  options,
  onChange,
  hint,
}: {
  label: string
  value: T
  options: { value: T; label: string }[]
  onChange: (value: T) => void
  hint?: string
}) {
  return (
    <Field label={label} hint={hint || undefined}>
      <ChipGroup
        type="single"
        value={String(value)}
        onValueChange={(v) => {
          const picked = options.find((o) => String(o.value) === v)
          if (picked) onChange(picked.value)
        }}
      >
        {options.map((o) => (
          <Chip key={String(o.value)} value={String(o.value)}>
            {o.label}
          </Chip>
        ))}
      </ChipGroup>
    </Field>
  )
}

export function TrainingFields({ d, set, errors }: FieldProps) {
  const setDays = (n: number) => {
    let days = [...d.training_weekdays]
    if (days.length > n) days = days.slice(0, n)
    else for (const extra of DEFAULT_WEEKDAYS[n] ?? []) if (days.length < n && !days.includes(extra)) days.push(extra)
    for (let x = 1; days.length < n && x <= 7; x++) if (!days.includes(x)) days.push(x)
    set({ training_days: n, training_weekdays: days.sort((a, b) => a - b) })
  }
  const toggleDay = (x: number) => {
    const has = d.training_weekdays.includes(x)
    const days = has ? d.training_weekdays.filter((y) => y !== x) : [...d.training_weekdays, x].sort((a, b) => a - b)
    // The day count follows the chips while it stays in 2–6.
    set({ training_weekdays: days, ...(days.length >= 2 && days.length <= 6 ? { training_days: days.length } : {}) })
  }
  const toggleEquipment = (id: Equipment) => {
    let eq = d.equipment.includes(id) ? d.equipment.filter((x) => x !== id) : [...d.equipment, id]
    // "Gym" implies everything; "Bodyweight only" excludes the rest.
    if (id === 'gym' && eq.includes('gym')) eq = ['gym']
    else if (id === 'bodyweight' && eq.includes('bodyweight')) eq = ['bodyweight']
    else eq = eq.filter((x) => (id === 'gym' || id === 'bodyweight' ? true : x !== 'gym' && x !== 'bodyweight'))
    set({ equipment: eq })
  }
  return (
    <>
      <NumberField
        id="setup-training_days"
        label="Days a week"
        min={2}
        max={6}
        step={1}
        decreaseLabel="Fewer days a week"
        increaseLabel="More days a week"
        value={d.training_days}
        onValueChange={(n) => {
          if (n !== null) setDays(Math.min(6, Math.max(2, Math.round(n))))
        }}
      />
      <Field label="Which days" error={errors.training_weekdays} id={fieldId('training_weekdays')}>
        <ChipGroup>
          {DAYS.map((name, i) => (
            <Chip key={name} pressed={d.training_weekdays.includes(i + 1)} onPressedChange={() => toggleDay(i + 1)}>
              {name}
            </Chip>
          ))}
        </ChipGroup>
      </Field>
      <Choice<number> label="Session length" value={d.session_min} options={[30, 45, 60, 75, 90].map((m) => ({ value: m, label: `${m} min` }))} onChange={(session_min) => set({ session_min })} />
      <Choice<Experience> label="Training level" value={d.experience} options={LEVELS.map((value) => ({ value, label: levelWord(value) }))} onChange={(experience) => set({ experience })} />
      <Field label="Equipment" error={errors.equipment} hint="Gym includes everything." id={fieldId('equipment')}>
        <ChipGroup>
          {EQUIPMENT.map((e) => (
            <Chip key={e.id} pressed={d.equipment.includes(e.id)} onPressedChange={() => toggleEquipment(e.id)}>
              {e.label}
            </Chip>
          ))}
        </ChipGroup>
      </Field>
    </>
  )
}

export const ACTIVITY: { id: Activity; label: string; example: string }[] = [
  { id: 'sedentary', label: 'Sedentary', example: 'Sitting most of the day, no workouts' },
  { id: 'light', label: 'Lightly active', example: 'Desk job and 1–2 workouts a week' },
  { id: 'moderate', label: 'Moderately active', example: 'Desk job and 3–5 workouts a week' },
  { id: 'very', label: 'Very active', example: 'On your feet all day, or 6 workouts a week' },
  { id: 'extra', label: 'Extra active', example: 'Physical job and hard training' },
]

const LOSE = { slow: 0.0025, steady: 0.005, faster: 0.0075 }
const GAIN = { slow: 0.0015, steady: 0.0025 }

export function paceResult(goal: Goal, pace: Pace, kg: number | undefined): string {
  if (!kg) return ''
  if (goal === 'lose') return `≈ ${num(kg * LOSE[pace], 1)} kg a week`
  if (goal === 'gain') return `≈ ${num(kg * (pace === 'slow' ? GAIN.slow : GAIN.steady) * 4.345, 1)} kg a month`
  return ''
}

export function GoalFields({ d, set, errors }: FieldProps) {
  const kg = parseDecimal(d.weight_kg)
  const paces: { value: Pace; label: string }[] =
    d.goal === 'lose'
      ? [
          { value: 'slow', label: 'Slow' },
          { value: 'steady', label: 'Steady' },
          { value: 'faster', label: 'Faster' },
        ]
      : [
          { value: 'slow', label: 'Slow' },
          { value: 'steady', label: 'Steady' },
        ]
  return (
    <>
      <Choice<Goal>
        label="Goal"
        value={d.goal}
        options={[
          { value: 'lose', label: 'Lose' },
          { value: 'maintain', label: 'Maintain' },
          { value: 'gain', label: 'Gain' },
        ]}
        onChange={(goal) => set({ goal, pace: goal === 'gain' && d.pace === 'faster' ? 'steady' : d.pace })}
      />
      {d.goal !== 'maintain' && <Choice<Pace> label="Pace" hint={paceResult(d.goal, d.pace, kg)} value={d.pace} options={paces} onChange={(pace) => set({ pace })} />}
      <Field label="Daily activity" error={errors.activity} id={fieldId('activity')}>
        <OptionGroup value={d.activity} onValueChange={(activity) => set({ activity: activity as Activity })}>
          {ACTIVITY.map((a) => (
            <Option key={a.id} value={a.id} title={a.label} description={a.example} recommended={a.id === activityFor(d.training_days)} />
          ))}
        </OptionGroup>
      </Field>
    </>
  )
}

export function FoodFields({ d, set, errors }: FieldProps) {
  const meta = useMeta()
  const [search, setSearch] = useState('')
  const found = useIngredients(search)
  const groups = meta.data?.exclusion_groups ?? []
  const shops = meta.data?.shops ?? []
  const toggle = <T,>(list: T[], x: T) => (list.includes(x) ? list.filter((y) => y !== x) : [...list, x])
  const results = search.trim() && found.data ? found.data.items.slice(0, 8) : null
  return (
    <>
      <Choice<Diet>
        label="Diet"
        value={d.diet}
        options={[
          { value: 'omnivore', label: 'Omnivore' },
          { value: 'pescatarian', label: 'Pescatarian' },
          { value: 'vegetarian', label: 'Vegetarian' },
        ]}
        onChange={(diet) => set({ diet })}
      />
      {/* Enter in the search finds foods; it is not Next. */}
      <div className="flex flex-col gap-3" data-enter="own">
        <Field label="Foods to skip">
          <ChipGroup>
            {groups.map((g) => (
              <Chip key={g.id} pressed={d.exclude_groups.includes(g.id)} onPressedChange={() => set({ exclude_groups: toggle(d.exclude_groups, g.id) })}>
                {g.name}
              </Chip>
            ))}
            {d.exclude_ingredients.map((i) => (
              <Chip key={i.id} pressed onPressedChange={() => set({ exclude_ingredients: d.exclude_ingredients.filter((x) => x.id !== i.id) })}>
                {i.name}
              </Chip>
            ))}
          </ChipGroup>
        </Field>
        <SearchField label="Add a food" placeholder="Add a food" hint="Search in English or Lithuanian" value={search} onValueChange={setSearch} />
        {results &&
          (results.length ? (
            <Rows aria-label="Foods found">
              {results.map((i) => (
                <Row
                  key={i.id}
                  title={<span lang="lt">{i.name_lt}</span>}
                  description={i.name_en}
                  action={
                    <Button
                      size="sm"
                      variant="secondary"
                      aria-label={`Skip ${i.name_en}`}
                      onClick={() => {
                        if (!d.exclude_ingredients.some((x) => x.id === i.id)) set({ exclude_ingredients: [...d.exclude_ingredients, { id: i.id, name: i.name_en }] })
                        setSearch('')
                      }}
                    >
                      Skip
                    </Button>
                  }
                />
              ))}
            </Rows>
          ) : (
            <p className="text-meta text-fg-2">No food matches.</p>
          ))}
      </div>
      <Choice<number> label="Max cooking time (active)" value={d.max_cook_min} options={[15, 20, 30, 45].map((m) => ({ value: m, label: `${m} min` }))} onChange={(max_cook_min) => set({ max_cook_min })} />
      <Choice<number> label="Meals a day" value={d.meals_per_day} options={[2, 3, 4, 5].map((m) => ({ value: m, label: String(m) }))} onChange={(meals_per_day) => set({ meals_per_day })} />
      <NumberField
        id={fieldId('weekly_budget_eur')}
        label="Weekly food budget"
        unit="€"
        min={10}
        max={300}
        step={5}
        value={d.weekly_budget_eur}
        onValueChange={(n) => set({ weekly_budget_eur: n ?? 0 })}
        error={errors.weekly_budget_eur}
      />
      <Field label="Shops" error={errors.shops} hint="The first one is used when shops tie." id={fieldId('shops')}>
        <ChipGroup>
          {shops.map((s) => (
            <Chip key={s.id} pressed={d.shops.includes(s.id)} onPressedChange={() => set({ shops: toggle(d.shops, s.id) })}>
              {s.name}
            </Chip>
          ))}
        </ChipGroup>
      </Field>
    </>
  )
}

/** Step 4 before the catalog's groups and shops arrive: its six fields' shapes. */
function FieldSkeletons({ count }: { count: number }) {
  return (
    <div className="flex flex-col gap-6" role="status" aria-label="Loading the food questions">
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="flex flex-col gap-2" data-skeleton="">
          <Skeleton className="h-4 w-32" />
          <Skeleton className={i % 2 ? 'h-10 w-full' : 'h-8 w-3/4'} />
        </div>
      ))}
    </div>
  )
}

/* ---------------------------------------------------------------- targets view */

/** The targets and "Why these numbers?" (step 5): one hero figure, then protein, fat and carbs. */
export function TargetsView({ preview, explain = true, stale = false }: { preview: Preview; explain?: boolean; stale?: boolean }) {
  const t = preview.targets
  const floor = preview.rails.includes('floor')
  const cap = preview.rails.includes('cap') || preview.rails.includes('deficit_cap')
  return (
    <div className={cn('flex flex-col gap-5', fade(stale))}>
      <Stat size="hero" label="Daily target" value={<span data-testid="targets-headline">{kcal(t.kcal)}</span>} />
      <div className="grid grid-cols-3 gap-4">
        <Stat size="sm" label="Protein" value={grams(t.protein_g)} />
        <Stat size="sm" label="Fat" value={grams(t.fat_g)} />
        <Stat size="sm" label="Carbs" value={grams(t.carbs_g)} />
      </div>
      {floor ? (
        <Notice tone="warn" data-testid="rail">
          Your target is held at {kcal(t.kcal)}, the safe minimum without a doctor.
        </Notice>
      ) : cap ? (
        <Notice tone="warn" data-testid="rail">
          We capped the deficit at 25%.
        </Notice>
      ) : null}
      {explain && (
        <Disclosure title="Why these numbers?">
          <Facts
            data-testid="explanation"
            items={preview.explanation.map((l) => ({
              label: l.label,
              value: (
                <>
                  {lineValue(l.value, l.unit)}
                  <span className="block text-meta text-fg-3">{l.formula}</span>
                </>
              ),
            }))}
          />
        </Disclosure>
      )}
    </div>
  )
}

/** Whole kcal in the maths (so the lines add up), grams whole, rates to 2 decimals. */
export function lineValue(value: number, unit: string): string {
  if (unit === 'kcal') return `${int(Math.round(value))} kcal`
  if (unit === 'g') return `${int(value)} g`
  return `${num(value, 2)} ${unit}`
}

/* --------------------------------------------------------------------- screen */

const STEPS = ['About you', 'Training', 'Goal', 'Food', 'Your targets'] as const

export function SetupPage() {
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const edit = params.get('mode') === 'edit'
  const profile = useProfile()
  const meta = useMeta()
  const thisYear = new Date().getFullYear()
  const storeKey = edit ? `${STORE}-edit` : STORE
  const raw = Number(params.get('step'))
  const step = Number.isInteger(raw) && raw >= 1 && raw <= 5 ? raw : 1
  const title = STEPS[step - 1] ?? STEPS[0]
  usePageTitle(title, 'Setup', 'Fitness')

  const [stored] = useState(() => loadDraft(storeKey))
  const [d, setD] = useState<Draft>(() => stored ?? emptyDraft())
  const [errors, setErrors] = useState<Errors>({})

  // Edit mode starts from the saved profile (once), unless this tab already has answers.
  const [seeded, setSeeded] = useState(false)
  if (edit && !seeded && profile.data?.profile) {
    setSeeded(true)
    if (!stored) setD(draftFrom(profileIn(profile.data.profile)))
  }

  useEffect(() => {
    drafts.set(storeKey, JSON.stringify(d))
  }, [d, storeKey])

  // A step beyond the first unfinished one is corrected.
  useEffect(() => {
    if (params.get('step') !== null && String(step) !== params.get('step')) {
      const next = new URLSearchParams(params)
      next.set('step', String(step))
      setParams(next, { replace: true })
    }
  }, [params, step, setParams])

  const set = (patch: Partial<Draft>) => {
    setD((x) => {
      const next = { ...x, ...patch }
      // Activity is prefilled from the training days until the user picks one.
      if ('training_days' in patch && !x.activity) next.activity = null
      return next
    })
    setErrors({})
  }

  // The flow moves focus to the new step's title itself.
  const go = (n: number) => {
    const next = new URLSearchParams(params)
    next.set('step', String(n))
    setParams(next)
    setErrors({})
    window.scrollTo(0, 0)
  }

  const nextStep = () => {
    const e = validateStep(step, d, thisYear)
    setErrors(e)
    if (Object.keys(e).length) {
      requestAnimationFrame(() => focusFirstError(e))
      return
    }
    if (step === 2 && !d.activity) setD((x) => ({ ...x, activity: activityFor(x.training_days) }))
    go(step + 1)
  }

  const fields: FieldProps = { d, set, errors }
  const done = (target: string) => {
    drafts.remove(storeKey)
    navigate(target, { replace: true })
  }

  const flow = {
    label: edit ? 'Run setup again' : 'Set up Fitness',
    step,
    of: 5,
    title,
    onClose: () => navigate(edit ? '/fitness/profile' : '/'),
    onBack: step > 1 ? () => go(step - 1) : undefined,
  }

  return (
    <div className="flex justify-center">
      {step === 5 ? (
        <Summary flow={flow} d={d} edit={edit} onDone={done} next={params.get('next')} />
      ) : (
        <StepFlow {...flow} onNext={nextStep} data-testid="setup-flow">
          {step === 4 && !meta.data ? (
            <FieldSkeletons count={6} />
          ) : (
            <div className="flex flex-col gap-6" data-setup-fields="">
              {step === 1 && <AboutFields {...fields} />}
              {step === 2 && <TrainingFields {...fields} />}
              {step === 3 && <GoalFields {...fields} d={{ ...d, activity: d.activity ?? activityFor(d.training_days) }} />}
              {step === 4 && <FoodFields {...fields} />}
            </div>
          )}
        </StepFlow>
      )}
    </div>
  )
}

type Flow = { label: string; step: number; of: number; title: string; onClose: () => void; onBack?: () => void }

function Summary({ flow, d, edit, onDone, next }: { flow: Flow; d: Draft; edit: boolean; onDone: (target: string) => void; next: string | null }) {
  const preview = usePreview()
  const setup = useSetup()
  const save = useSaveProfile()
  const body = useMemo(() => toProfileIn(d), [d])
  const key = JSON.stringify(body)
  const busy = setup.isPending || save.isPending
  const { mutate } = preview
  useEffect(() => {
    mutate(JSON.parse(key) as ProfileIn)
  }, [key, mutate])
  // While a new preview is on its way the last numbers stay, faded.
  const [shown, setShown] = useState<Preview | null>(null)
  if (preview.data && preview.data !== shown) setShown(preview.data)

  const create = () => {
    if (busy) return
    if (edit) save.mutate(body, { onSuccess: () => onDone('/fitness/profile') })
    else {
      const target = next && next.startsWith('/fitness') && !next.startsWith('/fitness/setup') ? next : '/fitness'
      setup.mutate(body, { onSuccess: () => onDone(target) })
    }
  }
  return (
    <StepFlow {...flow} onNext={create} nextLabel={edit ? 'Save my answers' : 'Create my plan'} nextLoading={busy} data-testid="setup-flow">
      <div className="flex flex-col gap-5" data-testid="setup-summary">
        {preview.isError ? (
          <ErrorState title="Couldn't work out your targets." onRetry={() => preview.mutate(body)} />
        ) : shown ? (
          <TargetsView preview={shown} stale={preview.isPending} />
        ) : (
          <div className="flex flex-col gap-5" role="status" aria-label="Working out your targets">
            <SkeletonStat size="hero" />
            <div className="grid grid-cols-3 gap-4">
              <SkeletonStat size="sm" />
              <SkeletonStat size="sm" />
              <SkeletonStat size="sm" />
            </div>
          </div>
        )}
        {(setup.isError || save.isError) && <Notice tone="out">Couldn&apos;t {edit ? 'save your answers' : 'create the plan'}. Try again.</Notice>}
        <p className="text-meta text-fg-2">General guidance, not medical advice.</p>
      </div>
    </StepFlow>
  )
}
