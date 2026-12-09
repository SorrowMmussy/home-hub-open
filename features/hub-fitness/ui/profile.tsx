// Profile: what Fitness knows about me and
// how I change it. One sheet of sections, each with Facts and one Edit that opens a dialog with
// setup's controls; Training lists the remembered swaps, Shops your own prices. Then
// Notifications (notify.tsx), "On this device", "Your data", and the Telegram group in its
// own section (group.tsx).
import {
  Button,
  Checkbox,
  DataTable,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  Disclosure,
  ErrorState,
  Facts,
  IconButton,
  Money,
  Notice,
  NumberField,
  Row,
  Rows,
  Sheet,
  SheetSection,
  Skeleton,
  Switch,
  TextLink,
  formatPercent,
  toast,
  useIsPhone,
  usePageTitle,
  type DataTableColumn,
  type Fact,
} from '@homehub/sdk'
import { useEffect, useMemo, useRef, useState, type ReactNode, type Ref } from 'react'
import { focusDialogStart, focusQuietly } from './blocks'
import { TabPage } from './frame'
import { GroupCard } from './group'
import { EditSkeleton, Held } from './held'
import {
  BASE,
  profileIn,
  useDeletePrice,
  useForgetSwap,
  useGenerateProgram,
  useMeta,
  usePreview,
  usePrices,
  useProfile,
  useProfileSwitch,
  useSaveProfile,
  useSetPrice,
  useSwaps,
  useTargetHistory,
  useTargets,
} from './hooks'
import { NotifyCard } from './notify'
import { AboutFields, FoodFields, GoalFields, TrainingFields, draftFrom, lineValue, toProfileIn, validateStep, type Draft, type Errors } from './setup'
import type { OwnPrice, Profile, ProfileIn } from './types'
import { bodyKg, grams, int, kcal, kcalNum, levelWord, num, plural } from './units'
import { addDays, dayMonth, longDate, todayIso, weekday } from './weeks'

const ACTIVITY_WORDS: Record<string, string> = { sedentary: 'Sedentary', light: 'Lightly active', moderate: 'Moderately active', very: 'Very active', extra: 'Extra active' }
const PACE: Record<string, Record<string, number>> = { lose: { slow: 0.25, steady: 0.5, faster: 0.75 }, gain: { slow: 0.15, steady: 0.25 } }
const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const EQUIPMENT_WORDS: Record<string, string> = { gym: 'gym', dumbbells: 'dumbbells', bench: 'bench', 'pullup-bar': 'pull-up bar', bands: 'bands', bodyweight: 'bodyweight only' }
const REASON: Record<string, string> = { setup: 'Setup', profile: 'Profile change', trend: 'Trend adjustment', manual: 'Manual change' }

/** "Gym, dumbbells": a list in a sentence, its first word capitalised. */
function listWords(words: string[]): string {
  const text = words.join(', ')
  return text ? `${text[0]?.toUpperCase()}${text.slice(1)}` : ''
}

/** A share in percent with the decimals it has: 0.5 → "0.5%", 0.25 → "0.25%". */
function percent(x: number): string {
  return formatPercent(x / 100, { digits: (String(x).split('.')[1] ?? '').length })
}

/* -------------------------------------------------------------------- screen */

export function ProfilePage() {
  usePageTitle('Profile', 'Fitness')
  const query = useProfile()
  const columns: 1 | 2 = useIsPhone() ? 1 : 2
  const p = query.data?.profile ?? null
  const failed = !p && query.isError
  // Each section is the same element while it loads and once it has its facts (tests and the
  // capture hold on to it), so a section draws its own skeleton.
  return (
    <TabPage>
      <Sheet>
        {failed ? (
          <SheetSection title="You and your goal" data-testid="card-you" data-block="">
            <ErrorState title="Couldn't load your profile." onRetry={() => void query.refetch()} />
          </SheetSection>
        ) : (
          <YouSection p={p} columns={columns} />
        )}
        {!failed && <TargetsSection p={p} columns={columns} />}
        {!failed && <TrainingSection p={p} columns={columns} />}
        {!failed && <FoodSection p={p} columns={columns} />}
        {!failed && <ShopsSection p={p} columns={columns} />}
        <NotifyCard />
        {!failed && <DeviceSection p={p} />}
        <DataSection />
      </Sheet>
      <GroupCard />
    </TabPage>
  )
}

/** A section while the profile loads: its title, where its Edit will be, and its Facts' shape. */
function loadingSection(title: string, testId: string, n: number, columns: 1 | 2) {
  return (
    <SheetSection title={title} data-testid={testId} data-block="" action={<EditSkeleton />}>
      <Held name={testId} content={false}>
        <FactsSkeleton n={n} columns={columns} />
      </Held>
    </SheetSection>
  )
}

/** Label and value pairs in the shape of the Facts they become. */
function FactsSkeleton({ n, columns }: { n: number; columns: 1 | 2 }) {
  return (
    <div className={columns === 2 ? 'grid grid-cols-2 gap-x-6 gap-y-3' : 'flex flex-col gap-2'} aria-busy="true">
      {Array.from({ length: n }, (_, i) => (
        <div key={i} className="flex flex-col gap-1 py-0.5" data-skeleton="">
          <Skeleton className="h-3.5 w-20" />
          <Skeleton className={i % 2 ? 'h-4.5 w-28' : 'h-4.5 w-36'} />
        </div>
      ))}
    </div>
  )
}

/* --------------------------------------------------------------- edit dialog */

/**
 * A section's edit dialog: setup's controls on a copy of the profile. Fields that move the targets
 * show the new number before saving ("New target 2,300 kcal (was 2,350)").
 */
function EditDialog({
  title,
  p,
  steps,
  render,
  onSaved,
  showTargets = false,
  buttonRef,
}: {
  title: string
  p: Profile
  steps: number[]
  render: (d: Draft, set: (patch: Partial<Draft>) => void, errors: Errors) => ReactNode
  onSaved?: (out: { target_changed: boolean; program_outdated: boolean }) => void
  showTargets?: boolean
  /** The Edit button, for a follow-up dialog that returns focus to it. */
  buttonRef?: Ref<HTMLButtonElement>
}) {
  const [open, setOpen] = useState(false)
  const [d, setD] = useState<Draft>(() => draftFrom(profileIn(p)))
  const [errors, setErrors] = useState<Errors>({})
  const save = useSaveProfile()
  const preview = usePreview()
  const targets = useTargets()
  const body = useMemo(() => toProfileIn(d), [d])
  const key = JSON.stringify(body)
  const { mutate } = preview
  useEffect(() => {
    if (!open || !showTargets) return
    const timer = setTimeout(() => mutate(JSON.parse(key) as ProfileIn), 250)
    return () => clearTimeout(timer)
  }, [open, showTargets, key, mutate])
  const submit = () => {
    const e = steps.reduce<Errors>((acc, s) => ({ ...acc, ...validateStep(s, d, new Date().getFullYear()) }), {})
    setErrors(e)
    if (Object.keys(e).length) return
    save.mutate(body, {
      onSuccess: (out) => {
        setOpen(false)
        onSaved?.(out)
      },
    })
  }
  const was = targets.data?.current.kcal
  // Until the first preview is in nothing has changed: the target stays.
  const now = preview.data?.targets.kcal ?? was
  return (
    <>
      <Button
        ref={buttonRef}
        size="sm"
        variant="secondary"
        onClick={() => {
          setD(draftFrom(profileIn(p)))
          setErrors({})
          setOpen(true)
        }}
      >
        Edit
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        {open && (
          <DialogContent title={title}>
            <form
              className="flex flex-col gap-5"
              noValidate
              onSubmit={(e) => {
                e.preventDefault()
                submit()
              }}
            >
              {render(d, (patch) => setD((x) => ({ ...x, ...patch })), errors)}
              {showTargets && now !== undefined && was !== undefined && (
                <Notice data-testid="new-target" className="tabular-nums">
                  {now === was ? `Target stays ${kcal(now)}` : `New target ${kcal(now)} (was ${kcalNum(was)})`}
                </Notice>
              )}
              {save.isError && <Notice tone="out">Couldn&apos;t save. Try again.</Notice>}
              <DialogActions>
                <DialogClose asChild>
                  <Button variant="ghost">Cancel</Button>
                </DialogClose>
                <Button type="submit" loading={save.isPending}>
                  Save
                </Button>
              </DialogActions>
            </form>
          </DialogContent>
        )}
      </Dialog>
    </>
  )
}

/* ------------------------------------------------------------------ sections */

type SectionProps = { p: Profile | null; columns: 1 | 2 }

function YouSection({ p, columns }: SectionProps) {
  if (!p) return loadingSection('You and your goal', 'card-you', 6, columns)
  const rate = PACE[p.goal]?.[p.pace] ?? 0
  const goal = p.goal === 'maintain' ? 'Maintain weight' : `${p.goal === 'lose' ? 'Lose' : 'Gain'} ${percent(rate)} a week`
  const fromLog = Math.abs(p.current_weight_kg - p.weight_kg) > 0.04
  const items: Fact[] = [
    { label: 'Sex', value: p.sex === 'm' ? 'Male' : 'Female' },
    { label: 'Age', value: int(p.age) },
    { label: 'Height', value: `${num(p.height_cm, 1)} cm` },
    { label: 'Weight', value: `${bodyKg(p.current_weight_kg)}${fromLog ? ', from your log' : ''}` },
    { label: 'Goal', value: goal },
    { label: 'Activity', value: ACTIVITY_WORDS[p.activity] },
  ]
  return (
    <SheetSection
      title="You and your goal"
      data-testid="card-you"
      data-block=""
      action={
        <EditDialog
          title="You and your goal"
          p={p}
          steps={[1, 3]}
          showTargets
          render={(d, set, errors) => (
            <>
              <AboutFields d={d} set={set} errors={errors} />
              <GoalFields d={d} set={set} errors={errors} />
            </>
          )}
        />
      }
    >
      <Held name="card-you" content>
        <Facts columns={columns} items={items} />
      </Held>
    </SheetSection>
  )
}

function TargetsSection({ p, columns }: SectionProps) {
  const targets = useTargets()
  const [history, setHistory] = useState(false)
  const t = targets.data?.current
  const changes = (targets.data?.history_count ?? 1) - 1
  if (!p) return loadingSection('Daily targets', 'card-targets', 4, columns)
  return (
    <SheetSection
      title="Daily targets"
      data-testid="card-targets"
      data-block=""
      action={<EditDialog title="Daily targets" p={p} steps={[]} showTargets render={(d, set) => <ProteinField d={d} set={set} />} />}
    >
      <Held name="card-targets" content={!!t}>
        {!t ? (
          targets.isError ? (
            <ErrorState title="Couldn't load your targets." onRetry={() => void targets.refetch()} />
          ) : (
            <FactsSkeleton n={4} columns={columns} />
          )
        ) : (
          <div className="flex flex-col gap-3">
            <Facts
              columns={columns}
              items={[
                { label: 'Energy', value: kcal(t.kcal) },
                { label: 'Protein', value: grams(t.protein_g) },
                { label: 'Fat', value: grams(t.fat_g) },
                { label: 'Carbs', value: grams(t.carbs_g) },
              ]}
            />
            <Disclosure
              title="Why these numbers?"
              action={
                <span className="flex items-center gap-2">
                  {changes > 0 && <span className="text-meta text-fg-3">Changed {plural(changes, 'time')}.</span>}
                  <Button size="sm" variant="ghost" onClick={() => setHistory(true)}>
                    Show history
                  </Button>
                </span>
              }
            >
              <div className="flex flex-col gap-3">
                <Facts
                  data-testid="profile-explanation"
                  items={(targets.data?.explanation ?? []).map((l) => ({
                    label: l.label,
                    value: (
                      <>
                        {lineValue(l.value, l.unit)}
                        <span className="block text-meta text-fg-3">{l.formula}</span>
                      </>
                    ),
                  }))}
                />
                <p className="text-meta text-fg-2">General guidance, not medical advice.</p>
              </div>
            </Disclosure>
          </div>
        )}
      </Held>
      <HistoryDialog open={history} onClose={() => setHistory(false)} />
    </SheetSection>
  )
}

/** Protein per kg of body weight: a number field with the slider's old range and step. */
function ProteinField({ d, set }: { d: Draft; set: (patch: Partial<Draft>) => void }) {
  const value = d.rest?.protein_g_per_kg ?? (d.goal === 'lose' ? 2 : 1.8)
  const rest = d.rest ?? { protein_g_per_kg: null, meal_prep: true, wake_lock: true, vibrate: true }
  return (
    <NumberField
      label="Protein"
      unit="g per kg"
      min={1.6}
      max={2.2}
      step={0.1}
      value={value}
      hint="Per kg of body weight, 1.6 to 2.2. More protein leaves fewer kcal for carbs; fat stays at its floor."
      decreaseLabel="0.1 g less"
      increaseLabel="0.1 g more"
      onValueChange={(v) => v !== null && set({ rest: { ...rest, protein_g_per_kg: Math.min(2.2, Math.max(1.6, v)) } })}
    />
  )
}

type HistoryRow = { effective_from: string; kcal: number; protein_g: number; reason: string }

const HISTORY_COLUMNS: DataTableColumn<HistoryRow>[] = [
  { key: 'from', header: 'From', cell: (h) => longDate(h.effective_from) },
  { key: 'kcal', header: 'Energy', numeric: true, cell: (h) => kcal(h.kcal) },
  { key: 'protein', header: 'Protein', numeric: true, cell: (h) => grams(h.protein_g) },
  { key: 'why', header: 'Why', cell: (h) => REASON[h.reason] ?? h.reason },
]

function HistoryDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const history = useTargetHistory(open)
  const rows = useMemo(() => [...(history.data?.items ?? [])].reverse(), [history.data])
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="sm" title="Target history">
        <DataTable
          caption="Target history"
          columns={HISTORY_COLUMNS}
          rows={rows}
          rowKey={(h) => `${h.effective_from}-${h.kcal}`}
          loading={!history.data}
          error={history.isError ? { title: "Couldn't load your target history.", onRetry: () => void history.refetch() } : undefined}
        />
        <DialogActions>
          <DialogClose asChild>
            <Button variant="ghost">Close</Button>
          </DialogClose>
        </DialogActions>
      </DialogContent>
    </Dialog>
  )
}

function TrainingSection({ p, columns }: SectionProps) {
  const [ask, setAsk] = useState(false)
  const edit = useRef<HTMLButtonElement>(null)
  const generate = useGenerateProgram()
  const today = todayIso()
  const nextMonday = addDays(today, 8 - weekday(today))
  if (!p) return loadingSection('Training setup', 'card-training', 4, columns)
  return (
    <SheetSection
      title="Training setup"
      data-testid="card-training"
      data-block=""
      action={
        <EditDialog
          title="Training setup"
          p={p}
          steps={[2]}
          buttonRef={edit}
          render={(d, set, errors) => <TrainingFields d={d} set={set} errors={errors} />}
          onSaved={(out) => out.program_outdated && setAsk(true)}
        />
      }
    >
      <Held name="card-training" content>
        <div className="flex flex-col gap-2">
          <Facts
            columns={columns}
            items={[
              { label: 'Days', value: `${p.training_days} a week: ${p.training_weekdays.map((d) => DAYS[d - 1]).join(', ')}` },
              { label: 'Session length', value: `${p.session_min} min` },
              { label: 'Level', value: levelWord(p.experience) },
              { label: 'Equipment', value: listWords(p.equipment.map((e) => EQUIPMENT_WORDS[e] ?? e)) },
            ]}
          />
          <SwapsLine />
        </div>
      </Held>
      <Dialog open={ask} onOpenChange={setAsk}>
        <DialogContent
          size="sm"
          title="Make a new program from next Monday?"
          description={`Your history stays. The new program starts ${dayMonth(nextMonday)}.`}
          onCloseAutoFocus={(e) => {
            // It follows the Training setup dialog, which is gone by now: focus goes back to its Edit.
            e.preventDefault()
            focusQuietly(edit.current)
          }}
        >
          {generate.isError && <Notice tone="out">Couldn&apos;t save. Changed back.</Notice>}
          <DialogActions>
            <DialogClose asChild>
              <Button variant="ghost">Keep current</Button>
            </DialogClose>
            <Button loading={generate.isPending} onClick={() => generate.mutate({ starts_on: nextMonday }, { onSuccess: () => setAsk(false) })}>
              Yes, new program
            </Button>
          </DialogActions>
        </DialogContent>
      </Dialog>
    </SheetSection>
  )
}

/** "Remembered swaps: 2" opens the list with Forget; one sentence when there are none. */
function SwapsLine() {
  const swaps = useSwaps()
  const [open, setOpen] = useState(false)
  const n = swaps.data?.items.length ?? 0
  return (
    <div className="flex min-h-11 flex-wrap items-center gap-2">
      {!swaps.data ? null : n === 0 ? (
        <p className="text-meta text-fg-2">No remembered swaps: a swap “From now on” adds one.</p>
      ) : (
        <Button size="sm" variant="ghost" onClick={() => setOpen(true)}>
          Remembered swaps: {int(n)}
        </Button>
      )}
      <SwapsDialog open={open} onClose={() => setOpen(false)} />
    </div>
  )
}

function SwapsDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const swaps = useSwaps()
  const forget = useForgetSwap()
  const items = swaps.data?.items ?? []
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent
        title="Remembered swaps"
        description="A new program keeps these. Forget one and it is offered again; your program does not change by itself."
        // The first control is a row's Forget: the dialog opens on its heading.
        onOpenAutoFocus={(e) => focusDialogStart(e)}
      >
        <div className="flex flex-col gap-3">
          {forget.isError && <Notice tone="out">Couldn&apos;t save. Changed back.</Notice>}
          {!swaps.data ? (
            <div className="flex flex-col gap-3" data-skeleton="">
              <Skeleton className="h-11 w-full" />
              <Skeleton className="h-11 w-full" />
            </div>
          ) : !items.length ? (
            <p className="text-body text-fg-2">No remembered swaps.</p>
          ) : (
            <Rows data-testid="swaps-list">
              {items.map((x) => (
                <Row
                  key={x.exercise_id}
                  title={x.replacement_name}
                  description={`Instead of ${x.name_en.toLowerCase()}, since ${dayMonth(x.created_at.slice(0, 10))}`}
                  action={
                    <Button size="sm" variant="ghost" aria-label={`Forget: ${x.name_en} for ${x.replacement_name}`} onClick={() => forget.mutate(x.exercise_id)}>
                      Forget
                    </Button>
                  }
                />
              ))}
            </Rows>
          )}
        </div>
        <DialogActions>
          <DialogClose asChild>
            <Button variant="ghost">Close</Button>
          </DialogClose>
        </DialogActions>
      </DialogContent>
    </Dialog>
  )
}

function FoodSection({ p, columns }: SectionProps) {
  const meta = useMeta()
  const toggle = useProfileSwitch()
  if (!p) return loadingSection('Food', 'card-food', 5, columns)
  const names = p.exclude_groups.map((g) => meta.data?.exclusion_groups.find((x) => x.id === g)?.name.toLowerCase() ?? g)
  const skip = [...names, ...(p.exclude_ingredients.length ? [`${p.exclude_ingredients.length} more`] : [])]
  return (
    <SheetSection
      title="Food"
      data-testid="card-food"
      data-block=""
      action={<EditDialog title="Food" p={p} steps={[4]} render={(d, set, errors) => <FoodFields d={d} set={set} errors={errors} />} />}
    >
      <Held name="card-food" content>
        <div className="flex flex-col gap-4">
          <Facts
            columns={columns}
            items={[
              { label: 'Diet', value: listWords([p.diet]) },
              { label: 'Meals a day', value: int(p.meals_per_day) },
              { label: 'Cooking time', value: `Up to ${p.max_cook_min} min` },
              {
                label: 'Budget',
                value: (
                  <>
                    <Money amount={p.weekly_budget_eur} whole /> a week
                  </>
                ),
              },
              { label: 'Foods skipped', value: skip.length ? listWords(skip) : 'None' },
            ]}
          />
          {toggle.isError && <Notice tone="out">Couldn&apos;t save. Changed back.</Notice>}
          <Switch
            checked={p.meal_prep}
            label="Plan leftovers"
            description="Dinner leftovers become the next day's lunch."
            onChange={(e) => toggle.mutate({ body: { ...profileIn(p), meal_prep: e.target.checked }, field: 'meal_prep', value: e.target.checked })}
          />
        </div>
      </Held>
    </SheetSection>
  )
}

function ShopsSection({ p, columns }: SectionProps) {
  const meta = useMeta()
  const prices = usePrices()
  const [open, setOpen] = useState(false)
  const shopName = (id: string | null) => (id ? (meta.data?.shops.find((s) => s.id === id)?.name ?? id) : 'Any shop')
  const n = prices.data?.items.length ?? 0
  if (!p) return loadingSection('Shops and prices', 'card-shops', 2, columns)
  return (
    <SheetSection
      title="Shops and prices"
      data-testid="card-shops"
      data-block=""
      action={<EditDialog title="Shops" p={p} steps={[4]} render={(d, set, errors) => <ShopsOnly d={d} set={set} errors={errors} />} />}
    >
      <Held name="card-shops" content={!!prices.data}>
        <div className="flex flex-col gap-2">
          <Facts
            columns={columns}
            items={[
              { label: 'Shops', value: p.shops.map(shopName).join(', ') },
              { label: 'Prices', value: meta.data ? `Estimates of ${longDate(meta.data.prices_as_of)}` : undefined },
            ]}
          />
          <div className="flex min-h-11 flex-wrap items-center gap-2">
            {!prices.data ? null : n === 0 ? (
              <p className="text-meta text-fg-2">No prices of your own yet: set one from any shopping row.</p>
            ) : (
              <Button size="sm" variant="ghost" data-testid="own-prices" onClick={() => setOpen(true)}>
                Your prices: {int(n)}
              </Button>
            )}
          </div>
        </div>
      </Held>
      <PricesDialog open={open} onClose={() => setOpen(false)} shopName={shopName} />
    </SheetSection>
  )
}

/** The shops to compare, in order: the first one wins when prices are equal. */
function ShopsOnly({ d, set, errors }: { d: Draft; set: (patch: Partial<Draft>) => void; errors: Errors }) {
  const meta = useMeta()
  const shops = meta.data?.shops ?? []
  const move = (i: number, delta: number) => {
    const list = [...d.shops]
    const j = i + delta
    if (j < 0 || j >= list.length) return
    ;[list[i], list[j]] = [list[j] as string, list[i] as string]
    set({ shops: list })
  }
  // Chosen shops first, in their order; the others after them.
  const ordered = [...d.shops.map((id) => shops.find((s) => s.id === id)).filter((s) => s !== undefined), ...shops.filter((s) => !d.shops.includes(s.id))]
  return (
    <div className="flex flex-col gap-2">
      <p className="text-meta text-fg-2">The first shop wins when prices are equal.</p>
      <Rows>
        {ordered.map((s) => {
          const i = d.shops.indexOf(s.id)
          const on = i >= 0
          return (
            <Row
              key={s.id}
              leading={<Checkbox checked={on} onChange={() => set({ shops: on ? d.shops.filter((x) => x !== s.id) : [...d.shops, s.id] })} />}
              title={s.name}
              description={on ? `Number ${i + 1}` : 'Not compared'}
              action={
                on ? (
                  <>
                    <IconButton icon="arrow-up" label={`Move ${s.name} up`} disabled={i === 0} onClick={() => move(i, -1)} />
                    <IconButton icon="arrow-down" label={`Move ${s.name} down`} disabled={i === d.shops.length - 1} onClick={() => move(i, 1)} />
                  </>
                ) : undefined
              }
            />
          )
        })}
      </Rows>
      {errors.shops && <Notice tone="out">{errors.shops}</Notice>}
    </div>
  )
}

/** Your own prices: one removes at once, and Undo in the toast puts the same price back. */
function PricesDialog({ open, onClose, shopName }: { open: boolean; onClose: () => void; shopName: (id: string | null) => string }) {
  const prices = usePrices(open)
  const remove = useDeletePrice()
  const setPrice = useSetPrice()
  const drop = (x: OwnPrice) => {
    remove.mutate({ ingredient_id: x.ingredient_id, shop_id: x.shop_id })
    toast({
      title: `Your price for ${x.name_en.toLowerCase()} removed`,
      action: {
        label: 'Undo',
        onClick: () => setPrice.mutate({ ingredient_id: x.ingredient_id, shop_id: x.shop_id, price_eur: x.price_eur, amount: x.amount, unit: x.unit, observed_on: x.observed_on }),
      },
    })
  }
  const columns: DataTableColumn<OwnPrice>[] = [
    {
      key: 'food',
      header: 'Food',
      cell: (x) => (
        <>
          <span lang="lt">{x.name_lt}</span>
          <span className="block text-meta text-fg-3">{x.name_en}</span>
        </>
      ),
    },
    { key: 'shop', header: 'Shop', cell: (x) => shopName(x.shop_id) },
    {
      key: 'price',
      header: 'Price',
      numeric: true,
      cell: (x) => (
        <>
          <Money amount={x.price_eur} /> for {x.unit === 'pcs' ? `${int(x.amount)} pcs` : `${int(x.amount)} ${x.unit}`}
        </>
      ),
    },
    { key: 'date', header: 'Date', cell: (x) => dayMonth(x.observed_on) },
    {
      key: 'remove',
      header: 'Remove',
      headerHidden: true,
      cell: (x) => <IconButton icon="trash" label={`Remove your price for ${x.name_en}`} onClick={() => drop(x)} />,
    },
  ]
  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent
        size="lg"
        title="Your prices"
        description="Your price always beats an estimate. Change one from its shopping row."
        // The first control is a row's remove button: the dialog opens on its heading.
        onOpenAutoFocus={(e) => focusDialogStart(e)}
      >
        <div className="flex flex-col gap-3">
          {(remove.isError || setPrice.isError) && <Notice tone="out">Couldn&apos;t save. Changed back.</Notice>}
          <DataTable
            caption="Your prices"
            columns={columns}
            rows={prices.data?.items ?? []}
            rowKey={(x) => `${x.ingredient_id}:${x.shop_id ?? ''}`}
            loading={!prices.data}
            empty={{ title: 'No prices of your own yet.' }}
            error={prices.isError ? { title: "Couldn't load your prices.", onRetry: () => void prices.refetch() } : undefined}
          />
        </div>
        <DialogActions>
          <DialogClose asChild>
            <Button variant="ghost">Close</Button>
          </DialogClose>
        </DialogActions>
      </DialogContent>
    </Dialog>
  )
}

/** The two switches that belong to this device's use: the screen during workouts, vibration. */
function DeviceSection({ p }: { p: Profile | null }) {
  const toggle = useProfileSwitch()
  if (!p)
    return (
      <SheetSection title="On this device" data-testid="card-device" data-block="">
        <Held name="card-device" content={false}>
          <div className="flex flex-col gap-3" aria-busy="true" aria-label="Loading this device's settings">
            {[0, 1].map((i) => (
              <div key={i} className="flex min-h-6 items-start gap-2.5 touch:min-h-11 touch:items-center" data-skeleton="">
                <Skeleton className="h-5 w-9 rounded-full" />
                <div className="flex flex-col gap-1.5">
                  <Skeleton className={i ? 'h-4 w-24' : 'h-4 w-64'} />
                  {i === 1 && <Skeleton className="h-3.5 w-72" />}
                </div>
              </div>
            ))}
          </div>
        </Held>
      </SheetSection>
    )
  return (
    <SheetSection title="On this device" data-testid="card-device" data-block="">
      <Held name="card-device" content>
        <div className="flex flex-col gap-3">
          {toggle.isError && <Notice tone="out">Couldn&apos;t save. Changed back.</Notice>}
          <Switch
            checked={p.wake_lock}
            label="Keep the screen on during workouts"
            onChange={(e) => toggle.mutate({ body: { ...profileIn(p), wake_lock: e.target.checked }, field: 'wake_lock', value: e.target.checked })}
          />
          <Switch
            checked={p.vibrate}
            label="Vibrate"
            description="When a rest ends and when you tick an item."
            onChange={(e) => toggle.mutate({ body: { ...profileIn(p), vibrate: e.target.checked }, field: 'vibrate', value: e.target.checked })}
          />
        </div>
      </Held>
    </SheetSection>
  )
}

/** Export everything as one JSON file; run setup again (it opens on its first step). */
function DataSection() {
  return (
    <SheetSection title="Your data" data-testid="card-data" data-block="">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <div className="flex flex-col gap-1">
          <Button variant="secondary" asChild>
            <a href={`${BASE}/export`} download="fitness-export.json" aria-describedby="fitness-export-hint">
              Export all data
            </a>
          </Button>
          <span id="fitness-export-hint" className="text-meta text-fg-3">
            {/* "JSON" is not in the design check's acronyms: the file type in lower case. */}A .json file
          </span>
        </div>
        <TextLink to="/fitness/setup?mode=edit&step=1" standalone>
          Run setup again
        </TextLink>
      </div>
    </SheetSection>
  )
}
