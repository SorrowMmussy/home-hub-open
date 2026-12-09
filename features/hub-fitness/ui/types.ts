// Shapes of the /api/fitness responses. Snake case, as sent.

export type Slot = 'breakfast' | 'snack1' | 'lunch' | 'snack' | 'dinner'
export type Sex = 'm' | 'f'
export type Activity = 'sedentary' | 'light' | 'moderate' | 'very' | 'extra'
export type Goal = 'lose' | 'maintain' | 'gain'
export type Pace = 'slow' | 'steady' | 'faster'
export type Experience = 'new' | 'some' | 'experienced'
export type Equipment = 'gym' | 'dumbbells' | 'bench' | 'pullup-bar' | 'bands' | 'bodyweight'
export type Diet = 'omnivore' | 'pescatarian' | 'vegetarian'

/** What setup and every profile edit send (`PUT /profile`, `POST /setup`, `POST /profile/preview`). */
export type ProfileIn = {
  sex: Sex
  birth_year: number
  height_cm: number
  weight_kg: number
  activity: Activity
  goal: Goal
  pace: Pace
  training_days: number
  training_weekdays: number[]
  session_min: number
  experience: Experience
  equipment: Equipment[]
  diet: Diet
  exclude_groups: string[]
  exclude_ingredients: string[]
  max_cook_min: number
  meals_per_day: number
  weekly_budget_eur: number
  shops: string[]
  protein_g_per_kg: number | null
  meal_prep: boolean
  wake_lock: boolean
  vibrate: boolean
}

export type Profile = ProfileIn & {
  version: number
  updated_at: string
  age: number
  current_weight_kg: number
}

export type Targets = { kcal: number; protein_g: number; fat_g: number; carbs_g: number; fibre_g?: number; effective_from?: string }

export type ExplanationLine = { label: string; value: number; unit: string; formula: string }

export type TargetsOut = { current: Targets; explanation: ExplanationLine[]; rails: string[]; history_count: number }

export type Preview = { targets: Targets; explanation: ExplanationLine[]; rails: string[] }

export type TargetHistory = {
  items: { effective_from: string; kcal: number; protein_g: number; fat_g: number; carbs_g: number; reason: string }[]
}

export type Shop = { id: string; name: string; leaflet_url: string; factor_is_estimate: boolean }

export type Meta = {
  catalog_version: string
  prices_as_of: string
  price_source: string
  shops: Shop[]
  sections: { id: string; name: string }[]
  exclusion_groups: { id: string; name: string }[]
  slot_labels?: Record<string, string>
}

/* ------------------------------------------------------------------------ today */

export type MealStatus = 'planned' | 'eaten' | 'skipped' | 'other'

export type TodayMeal = {
  slot: Slot
  slot_label: string
  recipe_id: string
  short_en: string
  kind: 'cook' | 'leftover'
  portion: number
  kcal: number
  protein_g: number
  leftover_from: string | null
  leftover_from_day: string | null
  status: MealStatus
  log: { kcal: number; protein_g: number | null; label: string | null } | null
}

export type LogOut = {
  id: number
  date: string
  slot: Slot | null
  slot_label: string
  status: 'eaten' | 'skipped' | 'other' | 'extra'
  recipe_id: string | null
  portion: number | null
  kcal: number
  protein_g: number | null
  fat_g: number | null
  carbs_g: number | null
  label: string | null
  logged_at: string
}

export type PrSummary = { exercise_id: string; kind: string; value: number; set: { weight_kg: number | null; reps: number | null } }

export type TodayWorkout =
  | { state: 'none' }
  | { state: 'rest' | 'cardio'; next: { date: string; name: string } | null; name: string | null }
  | {
      state: 'planned'
      name: string
      exercises: number
      est_min: number
      workout_id: null
      program_day_id: number
      names: string[]
      is_deload: boolean
    }
  | { state: 'in_progress'; name: string; workout_id: number; exercises: number; done_exercises: number; elapsed_min: number }
  | { state: 'done'; name: string; workout_id: number; sets: number; duration_min: number; prs: PrSummary[] }

export type TodayWeight = {
  today_kg: number | null
  last_kg: number | null
  last_date: string | null
  trend_kg: number | null
  rate_kg_week: number | null
}

export type TodayOut =
  | { date: string; profile: null }
  | {
      date: string
      profile: true
      targets: { kcal: number; protein_g: number; fat_g: number; carbs_g: number } | null
      eaten: { kcal: number; protein_g: number; fat_g: number; carbs_g: number }
      meals: TodayMeal[]
      extras: LogOut[]
      workout: TodayWorkout
      weight: TodayWeight
      badges: { progress: number; workouts: number }
      plan_week: string
      has_plan: boolean
    }

export type TodayData = Extract<TodayOut, { profile: true }>

/* ------------------------------------------------------------------------ plans */

export type EntryRef = { date: string; slot: Slot }

export type PlanEntry = {
  slot: Slot
  slot_label: string
  kind: 'cook' | 'leftover'
  recipe_id: string
  short_en: string
  portion: number
  cook_portions: number
  feeds: EntryRef | null
  leftover_of: EntryRef | null
  locked: boolean
  kcal: number
  protein_g: number
  log: { status: 'eaten' | 'skipped' | 'other'; kcal: number; protein_g: number | null } | null
  retired: boolean
}

export type DayFlag = 'under' | 'over' | 'protein_short'

export type PlanDay = {
  date: string
  kcal: number
  protein_g: number
  fat_g: number
  carbs_g: number
  fibre_g: number
  flags: DayFlag[]
  gap: { kcal: number; protein_g: number }
  entries: PlanEntry[]
}

export type PlanWarning =
  | { code: 'miss_days'; value: number; days: string[] }
  | { code: 'over_budget_eur'; value: number }
  | { code: 'few_recipes' | 'no_recipes'; slot: Slot }

export type WeekRange = { first: string; last: string }

export type Plan = {
  week: string
  version: number
  seed: number
  created_at: string
  shop_id: string
  generator_version: string
  targets: { kcal: number; protein_g: number }
  targets_changed_since: string | null
  days: PlanDay[]
  summary: {
    cost_eur: number
    budget_eur: number
    over_budget_eur: number
    avg_kcal: number
    avg_protein_g: number
    items_to_buy: number
    locked: number
    leftovers: number
    estimate: boolean
    own_prices: number
    observed_prices: number
    observed_on: string | null
  }
  warnings: PlanWarning[]
  can_undo: boolean
  weeks: WeekRange
}

export type EmptyPlan = { week: string; plan: null; plan_from: string; weeks: WeekRange }

export type PlanOut = Plan | EmptyPlan

export function hasPlan(p: PlanOut | undefined): p is Plan {
  return !!p && 'days' in p
}

export type Alternative = {
  recipe_id: string
  short_en: string
  portion: number
  kcal: number
  protein_g: number
  active_min: number
  delta_cost_eur: number
  reason_code: string
  reason: string
}

/* ---------------------------------------------------------------------- recipes */

export type RecipeRow = {
  id: string
  short_en: string
  name_en: string
  name_lt: string
  meal_types: string[]
  active_min: number
  total_min: number
  kcal: number
  protein_g: number
  cost_eur: number
  cost_is_estimate: boolean
  cost_checked_on: string | null
  tags: string[]
  diet: Diet
  in_season: boolean
  easy: boolean
  side: boolean
  fridge_days: number
}

export type RecipeList = { items: RecipeRow[]; applied: { diet: Diet; exclude_groups: string[]; exclude_ingredients: string[] }; shop_id: string }

export type RecipeIngredient = {
  id: string
  name_lt: string
  name_en: string
  amount: number
  unit: 'g' | 'ml' | 'pcs'
  display: string
  pieces: number | null
  staple: boolean
}

export type RecipeDetail = {
  recipe: {
    id: string
    name_en: string
    name_lt: string
    short_en: string
    meal_types: string[]
    active_min: number
    total_min: number
    servings: number
    steps: string[]
    tags: string[]
    fridge_days: number
    diet: Diet
    easy: boolean
    retired: boolean
  }
  portions: number
  cook_note: string | null
  ingredients: RecipeIngredient[]
  per_portion: { kcal: number; protein_g: number; fat_g: number; carbs_g: number; fibre_g: number }
  cost_per_portion_eur: number
  cost_is_estimate: boolean
  cost_checked_on: string | null
  as_of: string
  shop_id: string
  entry: { date: string; slot: Slot; kind: 'cook' | 'leftover'; portion: number; cook_portions: number; status: MealStatus } | null
}

/* --------------------------------------------------------------------- shopping */

export type ShoppingItem = {
  ingredient_id: string
  name_lt: string
  name_en: string
  section: string
  need: number
  unit: 'g' | 'ml' | 'pcs'
  piece_g: number | null
  packs: { amount: number; count: number; label: string }[]
  bought: number
  leftover: number
  leftover_warn: boolean
  price_eur: number
  unit_price_eur: number
  price_source: 'owner' | 'observed' | 'estimate'
  price_as_of: string
  used_in: string[]
  used_in_more: number
  checked: boolean
  checked_amount: number | null
  at_home: boolean
  grew_by: number | null
  no_longer_needed: boolean
  available: boolean
}

export type CupboardItem = {
  ingredient_id: string
  name_lt: string
  name_en: string
  buy_staple: boolean
  checked: boolean
  price_eur: number | null
}

export type ShopTotal = {
  shop_id: string
  name: string
  total_eur: number
  elsewhere: number
  cheapest: boolean
  about_same: boolean
  leaflet_url: string
}

export type ShoppingOut = {
  week: string
  days: number[]
  shop_id: string
  as_of: string
  has_plan: boolean
  totals: {
    to_buy_eur: number
    items: number
    checked: number
    at_home: number
    estimate_share: number
    estimate: boolean
    own_prices: number
    observed_prices: number
    observed_on: string | null
  }
  shops: ShopTotal[]
  sections: { id: string; name: string; items: ShoppingItem[] }[]
  cupboard: CupboardItem[]
  at_home: ShoppingItem[]
}

export type OwnPrice = {
  ingredient_id: string
  name_lt: string
  name_en: string
  shop_id: string | null
  price_eur: number
  amount: number
  unit: 'g' | 'ml' | 'pcs'
  unit_price_eur: number
  observed_on: string
}

/* --------------------------------------------------------------------- workouts */

export type ProgramSlot = {
  id: number
  order: number
  pattern: string
  priority: number
  exercise_id: string
  name_en: string
  sets: number
  rep_lo: number
  rep_hi: number
  rest_s: number
}

export type ProgramDay = { id: number; day_index: number; name: string; weekday: number; est_min: number; slots: ProgramSlot[] }

export type Program = {
  id: number
  template: string
  name: string
  days_per_week: number
  equipment: string[]
  experience: Experience
  /** The program's own level in words (the backend's LEVEL_WORDS; here: units.ts levelWord). */
  experience_label?: string
  starts_on: string
  last_deload_on: string | null
  training_weeks: number
  days: ProgramDay[]
  optional_cardio_weekdays: number[]
}

export type ProgramOut = { program: Program | null; warnings: { code: string; slot_id: number | null; text: string }[] }

export type PlanExercise = {
  /** The program slot behind this exercise (for a swap "from now on"). */
  slot_id?: number
  exercise_id: string
  name_en: string
  sets: number
  rep_lo: number
  rep_hi: number
  rest_s: number
  measure: 'reps' | 'seconds'
  target_weight_kg: number | null
  target_reps: number[] | null
  suggestion: { kind: string; text: string } | null
  last: { date: string; sets: string } | null
}

export type WorkoutPlan = {
  state: 'none' | 'rest' | 'cardio' | 'planned' | 'in_progress' | 'done'
  program_day_id?: number
  is_deload?: boolean
  workout_id?: number
  /** For a started or finished session only the name (the session itself has the rest). */
  day?: { name: string; est_min?: number; exercises?: PlanExercise[] } | null
  next?: { date: string; name: string } | null
}

export type WeekDayState = 'done' | 'in_progress' | 'today' | 'planned' | 'missed' | 'rest' | 'cardio'

export type WorkoutWeek = {
  week: string
  days: { date: string; weekday: string; name: string | null; state: WeekDayState; workout_id: number | null }[]
}

export type WorkoutSet = {
  client_id: string
  set_index: number
  weight_kg: number | null
  reps: number | null
  seconds: number | null
  done: boolean
  done_at: string | null
  is_warmup: boolean
  prefill: boolean
}

export type WorkoutExercise = {
  id: number
  order: number
  exercise_id: string
  name_en: string
  measure: 'reps' | 'seconds'
  load: 'external' | 'bodyweight' | 'assisted'
  step_kg: number
  sets_planned: number
  rep_lo: number
  rep_hi: number
  rest_s: number
  note: string | null
  swapped_from: string | null
  last: { date: string; sets: string } | null
  suggestion: { kind: string; text: string } | null
  sets: WorkoutSet[]
}

export type Workout = {
  id: number
  date: string
  kind: 'strength' | 'cardio'
  name: string
  status: 'in_progress' | 'finished'
  is_deload: boolean
  started_at: string
  finished_at: string | null
  /** How hard it was, 1 to 10; null = not answered. Missing in older fixtures. */
  rpe?: number | null
  /** The watch activity next to the session. */
  device?: DeviceActivity | null
  exercises: WorkoutExercise[]
}

export type FinishSummary = {
  duration_min: number
  sets: number
  volume_kg: number
  prs: PrSummary[]
  unfinished: number[]
}

export type SetOut = { set: WorkoutSet; prs: string[]; exercise_done: boolean }

export type WorkoutList = { items: { id: number; date: string; kind: string; name: string; status: string; sets: number; duration_min: number; prs: number }[] }

/** `tier`: the same movement first, then the same main muscle. */
export type ExerciseAlternative = { exercise_id: string; name_en: string; equipment: string[]; tier?: 'same' | 'muscle'; last: string | null }

/** `GET /exercises/{id}` → `media`: the picture, our own steps, one video link. */
export type ExerciseMedia = {
  image: {
    url: string
    w: number
    h: number
    alt: string
    /** A small difference the picture shows ("shows the dumbbell version"), or null. */
    shows: string | null
    /** The picture is borrowed from this exercise (same movement). */
    of: { id: string; name_en: string } | null
  } | null
  steps: string[]
  steps_review: boolean
  /** Null when there is none, or the weekly link check found it dead. */
  video: { url: string; title: string; channel: string; channel_url: string; seconds: number | null } | null
}

export type Credit = {
  file: string
  url: string
  exercise_id: string
  title: string
  author: string
  source_url: string
  after_url: string | null
  licence: string
  licence_url: string
  changes: string
  fetched_on: string
}

export type Credits = { items: Credit[]; licence_url: string }

export type ExerciseDetail = {
  exercise: {
    id: string
    name_en: string
    name_lt: string
    pattern: string
    equipment: string[]
    level: string
    measure: 'reps' | 'seconds'
    load: 'external' | 'bodyweight' | 'assisted'
    unilateral: boolean
    /** Null for an exercise without a load (bodyweight, timed). */
    step_kg: number | null
    primary_muscles: string[]
    secondary_muscles: string[]
    cues: string[]
    alternatives: string[]
    next: string | null
    prev: string | null
    retired: boolean
  }
  prefs: { step_kg: number | null; rep_lo: number | null; rep_hi: number | null; rest_s: number | null }
  media?: ExerciseMedia | null
}

export type HistorySet = { weight_kg: number | null; reps: number | null; seconds: number | null }

export type RecordValue = { value: number; set: HistorySet; date: string } | null

export type ExerciseHistory = {
  sessions: { date: string; workout_id: number; is_deload: boolean; sets: HistorySet[]; text: string }[]
  e1rm: { date: string; kg: number }[]
  records: { best_e1rm: RecordValue; heaviest: RecordValue; most_reps: RecordValue }
  trend: 'up' | 'steady' | 'stalled' | 'new'
}

/* --------------------------------------------------------------------- progress */

export type WeighIn = { date: string; kg: number; trend_kg: number }

/** `unsure` = off the goal, but by less than the scale noise can explain;
 * `gaining` / `losing` are the maintain goal's verdicts; `unknown` = not enough weigh-ins. */
export type PaceStatus = 'on_pace' | 'unsure' | 'slower' | 'faster' | 'gaining' | 'losing' | 'unknown'

export type ProgressOut = {
  range: string
  weight: {
    items: WeighIn[]
    trend: number | null
    last_kg: number | null
    rate_kg_week: number | null
    goal_rate_kg_week: number | null
    status: PaceStatus
    enough_data: boolean
    weighins_in_window: number
    weighins_missing: number
    days_missing: number
  }
  volume: { week: string; groups: { id: string; done: number; planned_rest: number; band: [number, number] }[] }
  adherence: {
    meals_eaten: number
    meals_planned: number
    protein_days: number
    days: number
    workouts_done: number
    workouts_planned: number
    avg_kcal: number | null
    vs_last_week: number | null
  }
  records: { date: string; exercise_id: string; name_en: string; kind: string; set: { weight_kg: number | null; reps: number | null }; e1rm: number }[]
}

export type KcalPayload = {
  from_kg: number // the fitted line at the window's first weigh-in (rows before 2026-12: the trend)
  to_kg: number
  span_days?: number // first to last weigh-in of the window; missing in rows before 2026-12
  rate_kg_week: number
  goal_rate_kg_week: number
  logged_share: number
  logged: number
  planned: number
  current_kcal: number
  new_kcal: number
  delta: number
  protein_g: number
  fat_g: number
  carbs_g: number
  rail: string | null
  tdee: number
}

export type DeloadPayload = { stalled: string[]; names: string[]; training_weeks: number; reason: string; deload_days: number }

/** "12 weeks in. Move to Intermediate?" (asked once). */
export type LevelPayload = { from: Experience; to: Experience; from_label: string; label: string; training_weeks: number; sessions: number }

export type Suggestion =
  | { id: number; kind: 'kcal'; key: string; payload: KcalPayload; created_at: string }
  | { id: number; kind: 'deload'; key: string; payload: DeloadPayload; created_at: string }
  | { id: number; kind: 'variation'; key: string; payload: Record<string, unknown>; created_at: string }
  | { id: number; kind: 'level'; key: string; payload: LevelPayload; created_at: string }

export type Suggestions = { items: Suggestion[] }

/* ----------------------------------------------- insights */

export type TrendWord = 'up' | 'steady' | 'stalled' | 'new'

export type StrengthRow = {
  exercise_id: string
  name_en: string
  unit: 'kg' | 'reps' | 's'
  now: number | null
  then_4w: number | null
  then_12w: number | null
  change_4w: number | null
  change_4w_pct: number | null
  change_12w: number | null
  change_12w_pct: number | null
  trend: TrendWord
  sessions: number
}

export type Insights = {
  weeks: number
  week: string
  strength: StrengthRow[]
  volume: { weeks: string[]; band: [number, number]; groups: { id: string; sets: number[]; avg_4w: number | null; word: 'below' | 'in_range' | 'above' | null }[] }
  as_planned: { weeks: number; as_planned: number; items: { week: string; planned: number; done: number }[] }
  effort: {
    weeks: { week: string; sessions: number; rated: number; load: number | null }[]
    last_week: { week: string; word: 'lighter' | 'normal' | 'harder' | 'first'; text: string; ratio: number | null } | null
  }
}

export type Weights = { items: WeighIn[]; rate_kg_week: number | null; goal_rate_kg_week: number | null; status: PaceStatus }

/* ------------------------------------------------- the Telegram group */

/** `GET /group/me`: any Hub user. No bot username = the bot has never run (not configured). */
export type GroupMe = { member_id: number; linked: boolean; role: 'owner' | 'member'; bot_username: string | null }

export type MemberStatus = 'pending' | 'active' | 'left' | 'removed' | 'forgotten'

/** One member as the owner's panel sees them: names, status and dates, never a health value. */
export type GroupMember = {
  id: number
  name: string | null
  username: string | null
  status: MemberStatus
  role: 'owner' | 'member'
  hub: boolean
  telegram: boolean
  joined_at: string | null
  approved_at: string | null
  last_seen_at: string | null
  delete_after: string | null
  has_profile: boolean
}

export type GroupChat = {
  chat_id: number
  title: string | null
  kind: string
  allowed: boolean
  announce_prs: boolean
  weekly_summary: boolean
  added_at: string | null
  left_at: string | null
}

/** A member waiting for the owner's yes to email: the masked address only. */
export type EmailRequest = { member_id: number; name: string | null; masked: string; asked_at: string | null; stamp: number }

/** `GET /group`: the owner only (403 `not_owner` for anyone else). Times are naive UTC. */
export type GroupOut = {
  bot: { configured: boolean; running: boolean; last_seen_at: string | null; username: string | null }
  me: { member_id: number; linked: boolean; role: 'owner' | 'member' }
  chats: GroupChat[]
  members: GroupMember[]
  llm: { mode: 'off' | 'read' | 'coach'; month_cost_eur: number; cap_eur: number }
  /** Missing in older fixtures. */
  email_requests?: EmailRequest[]
}

/** `POST /group/link-code`: a 9-digit one-time code, 10 minutes. */
export type LinkCode = { code: string; expires_at: string; bot_username: string | null }

/* -------------------------------------- notifications and swaps */

export type PreviewChannel = 'off' | 'telegram' | 'email' | 'both'
export type CardsMode = 'new' | 'all' | 'none'
/** `emails.SCREEN`: the five states a screen shows. */
export type EmailState = 'none' | 'asked' | 'approved' | 'active' | 'stopped'
export type EmailScreen = { state: EmailState; label: string; masked: string | null }

/** `GET /notify`: the member's choices (the defaults before the first change). */
export type Notify = {
  tz: string | null
  preview: PreviewChannel
  preview_time: string
  cards: CardsMode
  recap: boolean
  ask_effort: boolean
  updated_at: string | null
  tz_default: string
  telegram: { linked: boolean; can_dm: boolean }
  email: EmailScreen
}

export type NotifyIn = Partial<Pick<Notify, 'tz' | 'preview' | 'preview_time' | 'cards' | 'recap' | 'ask_effort'>>

/** `GET /notify/email`: where the member stands, whether the bot has mail on, the text to agree to. */
export type NotifyEmail = EmailScreen & { available: boolean; consent: { version: string; text: string } }

export type RememberedSwap = { exercise_id: string; name_en: string; replacement_id: string; replacement_name: string; created_at: string }

/** `GET /workouts/preview`: tomorrow's session as the bot's evening preview shows it. */
export type TomorrowPreview =
  | {
      state: 'planned'
      for_date: string
      is_deload: boolean
      experience: Experience
      experience_label: string
      recovery?: string | null
      day: { name: string; est_min: number; exercises: (PlanExercise & { name_lt: string; load: 'external' | 'bodyweight' | 'assisted'; delta_kg: number | null; known: boolean; media: ExerciseMedia | null })[] }
    }
  | { state: 'skipped'; for_date: string; reason: 'rest' | 'no_program' | 'started'; next: { date: string; name: string } | null }

/* ----------------------------------------------------- watch data */

export type ActivitySet = { start_s: number; duration_s: number; kind: 'active' | 'rest'; reps: number | null; weight_kg: number | null }

/** `ActivityOut`: totals, zones and set times; never the file or a place. */
export type DeviceActivity = {
  id: number
  source: string
  device: string | null
  sport: string
  sport_label: string
  date: string
  started_at: string
  duration_s: number
  moving_s: number | null
  avg_hr: number | null
  max_hr: number | null
  kcal: number | null
  kcal_rough: boolean
  /** Seconds in zones 1 to 5. */
  zones: number[] | null
  aerobic_te: number | null
  anaerobic_te: number | null
  load: number | null
  sets_n: number | null
  avg_rest_s: number | null
  planned_rest_s: number | null
  workout_id: number | null
  match: 'auto' | 'manual' | 'none'
  sets?: ActivitySet[] | null
  duplicate?: boolean
  candidates?: { workout_id: number; date: string; name: string }[]
}

export type Watch = { on: boolean; activities: number; days?: number; consent: { version: string; text: string }; max_bytes: number }
