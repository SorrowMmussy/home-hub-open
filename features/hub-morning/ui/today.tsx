// Today: the question while nothing is picked, then the one thing in big type with its round tick, a
// gentle two-minute start and the extras as small ticks. Beside it the backlog: quick add, Inbox, Later.
// The Home widget (today-panel.tsx) reuses the parts.
import {
  Button,
  Cell,
  EmptyState,
  ErrorState,
  Field,
  Icon,
  IconButton,
  Input,
  Menu,
  MenuItem,
  Notice,
  Page,
  Row,
  Rows,
  Sheet,
  SheetGrid,
  Skeleton,
  SkeletonRows,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  cn,
  formatDate,
  toast,
  usePageTitle,
} from '@homehub/sdk'
import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { morningApi, useAction, useLocalDate, useToday, type Item, type Mit, type Run, type Today } from './api'
import { DoneCheck, HighlightCheck, TwoMinuteStart } from './blocks'
import { dayParts, dayPhase, isEvening, showedUpText } from './lib'
import { OneThingForm } from './morning'
import { MorningTabs } from './tabs'

/** Tick or untick one thing. Ticking says so in a toast with Undo; unticking is its own undo. */
function useSetDone(run: Run) {
  return async (mit: Mit, done: boolean) => {
    const saved = await run(() => morningApi.setDone(mit.id, done))
    if (!saved || !done) return
    toast({
      title: mit.rank === 1 ? 'One thing done' : 'Done',
      action: { label: 'Undo', onClick: () => void run(() => morningApi.setDone(mit.id, false)) },
    })
  }
}

/**
 * The one thing: the round tick, the words in the biggest type on the screen and the "when" line.
 * `compact` is the Home widget's size.
 */
export function Highlight({ mit, when, run, compact = false }: { mit: Mit; when?: string | null; run: Run; compact?: boolean }) {
  const setDone = useSetDone(run)
  const id = `${compact ? 'widget' : 'today'}-one-thing`
  return (
    <div className="flex items-start gap-3" data-testid="one-thing">
      <HighlightCheck id={id} size={compact ? 'md' : 'lg'} checked={mit.done} label={`Done: ${mit.title}`} onChange={(done) => setDone(mit, done)} />
      <div className={cn('flex min-w-0 flex-1 flex-col gap-1', compact ? 'touch:pt-2' : 'pt-0.5 touch:pt-1.5')}>
        <label
          htmlFor={id}
          className={cn(
            'cursor-pointer wrap-break-word transition-colors duration-(--dur-2)',
            compact ? 'text-heading' : 'text-figure',
            // Done is the filled tick and quieter words. No strike-through at this size: it shouts.
            mit.done ? 'text-fg-2' : 'text-fg',
          )}
        >
          {mit.title}
        </label>
        {when && (
          <p className="flex items-center gap-1.5 text-body text-fg-2">
            <span className="text-fg-3">
              <Icon name="clock" size={16} />
            </span>
            {when}
          </p>
        )}
      </div>
    </div>
  )
}

/** The extras as small ticks. */
export function Extras({ mits, run, compact = false }: { mits: Mit[]; run: Run; compact?: boolean }) {
  const setDone = useSetDone(run)
  if (mits.length === 0) return null
  return (
    <ul aria-label="Also today" className="flex flex-col">
      {mits.map((m) => {
        const id = `${compact ? 'widget' : 'today'}-extra-${m.id}`
        return (
          <li key={m.id} className="flex min-h-9 items-center gap-2.5 touch:min-h-11">
            <DoneCheck id={id} checked={m.done} label={`Done: ${m.title}`} onChange={(done) => setDone(m, done)} />
            <label htmlFor={id} className={cn('min-w-0 flex-1 cursor-pointer wrap-break-word transition-colors', m.done ? 'text-fg-3 line-through' : 'text-fg')}>
              {m.title}
            </label>
          </li>
        )
      })}
    </ul>
  )
}

/** The quiet line on a closed day, with the win when there is one. */
export function ClosedLine({ win }: { win?: string | null }) {
  return (
    <div className="flex flex-col gap-1">
      <p className="flex items-center gap-2 text-body text-fg-2">
        <span className="text-fg-3">
          <Icon name="moon" />
        </span>
        Day closed. Rest well.
      </p>
      {win && <p className="text-body text-fg-2">Today’s win: {win}</p>}
    </div>
  )
}

/* -------------------------------------------------------------------------------- backlog */

function QuickAdd({ run }: { run: Run }) {
  const [title, setTitle] = useState('')
  const [saved, setSaved] = useState<string | null>(null)
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={async (e) => {
        e.preventDefault()
        const value = title.trim()
        if (!value) return
        setTitle('')
        const ok = await run(() => morningApi.addItem(value))
        setSaved(ok ? `“${value}” is in your inbox.` : null)
        if (!ok) setTitle((now) => now || value) // nothing typed is lost when the save fails
      }}
    >
      <Field id="quick-add" label="Add to inbox">
        <div className="flex gap-2">
          <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Something for another day" maxLength={200} />
          <Button type="submit" variant="secondary">
            Add
          </Button>
        </div>
      </Field>
      <p className="text-meta text-fg-2 empty:hidden" aria-live="polite">
        {saved}
      </p>
    </form>
  )
}

type ListName = 'inbox' | 'later'

function ItemRow({ item, list, t, run }: { item: Item; list: ListName; t: Today; run: Run }) {
  const drop = async () => {
    const ok = await run(() => morningApi.patchItem(item.id, { state: 'dropped' }))
    if (ok === undefined) return
    toast({
      title: `“${item.title}” dropped`,
      action: { label: 'Undo', onClick: () => void run(() => morningApi.patchItem(item.id, { state: list })) },
    })
  }
  const room = dayPhase(t) !== 'closed' && t.mits.length < t.max_mits
  return (
    <Row
      title={item.title}
      action={
        <Menu trigger={<IconButton icon="ellipsis" label={`More for ${item.title}`} size="sm" />}>
          {room && (
            <MenuItem onSelect={() => void run(() => morningApi.addMit(t.date, { item_id: item.id }))}>
              {t.mits.length === 0 ? 'Make it today’s one thing' : 'Add to today'}
            </MenuItem>
          )}
          {list === 'inbox' ? (
            <MenuItem onSelect={() => void run(() => morningApi.patchItem(item.id, { state: 'later' }))}>Move to Later</MenuItem>
          ) : (
            <MenuItem onSelect={() => void run(() => morningApi.patchItem(item.id, { state: 'inbox' }))}>Move to the inbox</MenuItem>
          )}
          <MenuItem onSelect={() => void drop()}>Drop</MenuItem>
        </Menu>
      }
    />
  )
}

/** Inbox and Later as two tabs, kept in the URL (`?list=later`). Without one, the tab with items opens first. */
function Lists({ t, run }: { t: Today; run: Run }) {
  const [params, setParams] = useSearchParams()
  const [first] = useState<ListName>(() => (t.inbox.length === 0 && t.later.length > 0 ? 'later' : 'inbox'))
  const asked = params.get('list')
  const tab: ListName = asked === 'inbox' || asked === 'later' ? asked : first
  const setTab = (value: ListName) =>
    setParams(
      (now) => {
        const next = new URLSearchParams(now)
        next.set('list', value)
        return next
      },
      { replace: true, preventScrollReset: true },
    )
  const lists: { value: ListName; label: string; items: Item[]; empty: { title: string; body: string } }[] = [
    {
      value: 'inbox',
      label: 'Inbox',
      items: t.inbox,
      empty: { title: 'Nothing in your inbox', body: 'Things for another day go here. Add one above.' },
    },
    {
      value: 'later',
      label: 'Later',
      items: t.later,
      empty: { title: 'Nothing saved for later', body: 'Move something here from the inbox when it can wait.' },
    },
  ]
  return (
    <Tabs value={tab} onValueChange={(v) => setTab(v as ListName)}>
      <TabsList aria-label="Your lists">
        {lists.map((l) => (
          <TabsTrigger key={l.value} value={l.value} count={l.items.length || undefined}>
            {l.label}
          </TabsTrigger>
        ))}
      </TabsList>
      {lists.map((l) => (
        <TabsContent key={l.value} value={l.value}>
          {l.items.length > 0 ? (
            <Rows aria-label={l.label}>
              {l.items.map((item) => (
                <ItemRow key={item.id} item={item} list={l.value} t={t} run={run} />
              ))}
            </Rows>
          ) : (
            <EmptyState title={l.empty.title} body={l.empty.body} />
          )}
        </TabsContent>
      ))}
    </Tabs>
  )
}

/* -------------------------------------------------------------------------------- the day */

type DayProps = { t: Today; run: Run; error: string | null }

/** The day once the one thing is picked: tick it, start with two minutes, tick the extras. */
function DayView({ t, run, error, onChange }: DayProps & { onChange: () => void }) {
  const { one, extras } = dayParts(t)
  const closed = dayPhase(t) === 'closed'
  const evening = !closed && isEvening(t.settings, new Date())
  return (
    <div className="flex flex-col gap-5">
      {one && <Highlight mit={one} when={t.day?.when} run={run} />}
      {one && !one.done && !closed && <TwoMinuteStart mitId={one.id} />}
      {extras.length > 0 && (
        <div className="border-t border-line pt-3">
          <Extras mits={extras} run={run} />
        </div>
      )}
      {error && (
        <Notice tone="warn" role="alert">
          {error}
        </Notice>
      )}
      {closed ? (
        <div className={one || extras.length > 0 ? 'border-t border-line pt-4' : undefined}>
          <ClosedLine win={t.day?.win} />
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-2 border-t border-line pt-4">
          <Button variant="secondary" size="sm" icon="pencil" onClick={onChange}>
            Change
          </Button>
          {evening && (
            <Button variant="secondary" size="sm" icon="moon" to="/morning/evening">
              Close the day
            </Button>
          )}
        </div>
      )}
    </div>
  )
}

function DayCell({ t, run, error, plan }: DayProps & { plan: boolean }) {
  const navigate = useNavigate()
  const phase = dayPhase(t)
  const [changing, setChanging] = useState(plan)
  const form = phase === 'pick' || (phase === 'day' && changing)
  const leave = () => {
    setChanging(false)
    if (plan) navigate('/morning', { replace: true })
  }
  return (
    <Cell title={formatDate(t.date, 'weekday')} aside={showedUpText(t.showed_up.month)}>
      {form ? (
        <OneThingForm t={t} onSaved={leave} onCancel={phase === 'day' ? leave : undefined} />
      ) : (
        <DayView t={t} run={run} error={error} onChange={() => setChanging(true)} />
      )}
    </Cell>
  )
}

function TodayLoading() {
  return (
    <div role="status" aria-label="Loading today">
      <Sheet>
        <SheetGrid columns="7-5">
          <Cell>
            <div className="flex flex-col gap-6">
              <Skeleton className="h-10" />
              <SkeletonRows count={2} />
            </div>
          </Cell>
          <Cell>
            <div className="flex flex-col gap-6">
              <Skeleton className="h-10" />
              <SkeletonRows count={4} />
            </div>
          </Cell>
        </SheetGrid>
      </Sheet>
    </div>
  )
}

/** `plan` opens the form at once (the widget's and the nudge's link), also to change a saved plan. */
export function TodayPage({ plan = false }: { plan?: boolean }) {
  usePageTitle('Today', 'Morning')
  const date = useLocalDate()
  const query = useToday(date)
  const { run, error } = useAction()
  const t = query.data
  return (
    <Page title="Morning" tabs={<MorningTabs />}>
      {query.isPending ? (
        <TodayLoading />
      ) : query.isError || !t ? (
        <ErrorState title="Couldn't load today" onRetry={() => void query.refetch()} />
      ) : (
        <Sheet>
          <SheetGrid columns="7-5">
            {/* A new day starts the cell over: yesterday's half-typed form does not follow into it. */}
            <DayCell key={t.date} t={t} run={run} error={error} plan={plan} />
            <Cell title="Backlog">
              <div className="flex flex-col gap-6">
                <QuickAdd run={run} />
                <Lists t={t} run={run} />
              </div>
            </Cell>
          </SheetGrid>
        </Sheet>
      )}
    </Page>
  )
}
