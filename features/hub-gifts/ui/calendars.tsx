// The Calendars tab of the Gifts page: one sheet with a row per calendar (today's line first), and
// the New calendar dialog. The page and its tabs are in gifts-page.tsx.
import {
  Badge,
  Button,
  Count,
  DateField,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  EmptyState,
  ErrorState,
  Field,
  Icon,
  Input,
  MetaList,
  Meter,
  Money,
  Notice,
  NumberField,
  Sheet,
  SheetSection,
  SkeletonRows,
  cn,
  focusRingInset,
  usePrivateText,
} from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { giftsApi, keys, useCalendars, type CalendarCreate, type CalendarOut } from './api'
import { parseEuros, spentLine, todaySummary } from './lib'

/** "7 of 24 planned", "3 to buy", "2 to buy now" and the money: what a calendar row says under its title. */
function CalendarRow({ calendar }: { calendar: CalendarOut }) {
  const hide = usePrivateText()
  const s = calendar.summary
  const buyNow = calendar.today.buy_now.length
  const budget = calendar.budget_cents
  const over = budget !== null && s.spent_cents > budget
  return (
    <li>
      <Link
        to={`/gifts/${calendar.id}`}
        className={cn(
          'flex min-w-0 items-start gap-3 px-(--card-pad) py-4 text-fg transition-colors hover:bg-hover active:bg-press',
          focusRingInset,
        )}
      >
        <div className="flex min-w-0 flex-1 flex-col gap-3 md:grid md:grid-cols-[minmax(0,1fr)_auto_15rem] md:items-center md:gap-x-8">
          <div className="min-w-0">
            <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
              <h2 className="line-clamp-2 min-w-0 text-body font-semibold break-words">{calendar.title}</h2>
              {calendar.status === 'archived' ? <Badge tone="neutral">Archived</Badge> : null}
            </div>
            {calendar.recipient_name ? <p className="text-meta break-words text-fg-2">for {calendar.recipient_name}</p> : null}
            <p className="mt-1 text-body break-words">{todaySummary(calendar.today, calendar.start_date)}</p>
          </div>
          <div className="flex min-w-0 flex-col items-start gap-1.5">
            <MetaList
              items={[
                `${s.planned_count} of ${calendar.days} planned`,
                <span key="buy" className="inline-flex items-center gap-1.5">
                  <Count value={s.to_buy_count} /> to buy
                </span>,
              ]}
            />
            {buyNow > 0 ? <Badge state="waiting">{buyNow} to buy now</Badge> : null}
          </div>
          <div className="min-w-0">
            {budget === null ? (
              <p className="text-meta text-fg-2">
                <Money cents={s.spent_cents} currency={calendar.currency} /> spent
              </p>
            ) : (
              <Meter
                thin
                private
                label="Spent"
                labelHidden
                value={s.spent_cents}
                max={budget}
                valueText={hide(spentLine(s.spent_cents, budget, calendar.currency))}
                tone={over ? 'warn' : 'accent'}
                // Under the bar, so the value text keeps one line in the narrow money column.
                note={over ? <Badge state="warning">Over the budget</Badge> : undefined}
              />
            )}
          </div>
        </div>
        <span className="mt-0.5 shrink-0 text-fg-3 md:self-center">
          <Icon name="chevron-right" size={16} />
        </span>
      </Link>
    </li>
  )
}

export function CalendarsList({ onCreate }: { onCreate: () => void }) {
  const { data, isLoading, error, refetch } = useCalendars()
  return (
    <Sheet>
      {isLoading ? (
        <div aria-busy="true" className="px-(--card-pad) py-2">
          <SkeletonRows count={3} />
        </div>
      ) : error || !data ? (
        <SheetSection>
          <ErrorState title="Couldn't load your calendars" onRetry={() => void refetch()} />
        </SheetSection>
      ) : data.length > 0 ? (
        <ul aria-label="Calendars" className="flex flex-col divide-y divide-line">
          {data.map((calendar) => (
            <CalendarRow key={calendar.id} calendar={calendar} />
          ))}
        </ul>
      ) : (
        <SheetSection>
          <EmptyState
            title="No calendars yet"
            body="A calendar holds one small gift for each day, with what to buy and by when."
            action={
              <Button variant="secondary" onClick={onCreate}>
                New calendar
              </Button>
            }
          />
        </SheetSection>
      )}
    </Sheet>
  )
}

export function NewCalendarDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open ? (
        <DialogContent title="New calendar" size="md" description="You can change all of this later in Settings.">
          <NewCalendarForm />
        </DialogContent>
      ) : null}
    </Dialog>
  )
}

type Errors = Partial<Record<'title' | 'days' | 'budget', string>>

function NewCalendarForm() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const titleRef = useRef<HTMLInputElement>(null)
  const daysRef = useRef<HTMLInputElement>(null)
  const budgetRef = useRef<HTMLInputElement>(null)
  const [title, setTitle] = useState('')
  const [recipient, setRecipient] = useState('')
  const [start, setStart] = useState('')
  const [days, setDays] = useState<number | null>(24)
  const [budget, setBudget] = useState('')
  const [errors, setErrors] = useState<Errors>({})
  const [failed, setFailed] = useState(false)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    const euros = parseEuros(budget)
    const found: Errors = {}
    if (!title.trim()) found.title = 'Give the calendar a title.'
    if (days === null || !Number.isInteger(days) || days < 1 || days > 31) found.days = 'Enter a number of days from 1 to 31.'
    if (!euros.ok) found.budget = 'Enter the budget in euros, like 200 or 150.50.'
    setErrors(found)
    setFailed(false)
    // A refused press moves focus to the first field with an error.
    const first = found.title ? titleRef : found.days ? daysRef : found.budget ? budgetRef : null
    if (first) return first.current?.focus()
    const body: CalendarCreate = { title: title.trim(), days: days ?? 24 }
    if (recipient.trim()) body.recipient_name = recipient.trim()
    if (start) body.start_date = start
    if (euros.ok && euros.cents !== null) body.budget_cents = euros.cents
    setBusy(true)
    try {
      const created = await giftsApi.createCalendar(body)
      qc.setQueryData(keys.calendar(created.id), created)
      void qc.invalidateQueries({ queryKey: keys.calendars })
      navigate(`/gifts/${created.id}`)
    } catch {
      setFailed(true)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
      <Field label="Title" error={errors.title}>
        <Input
          ref={titleRef}
          value={title}
          onChange={(e) => {
            setTitle(e.target.value)
            if (errors.title && e.target.value.trim()) setErrors((x) => ({ ...x, title: undefined }))
          }}
          maxLength={120}
          placeholder="Advent 2026"
          autoFocus
        />
      </Field>
      <Field label="Who is it for" optional>
        <Input value={recipient} onChange={(e) => setRecipient(e.target.value)} maxLength={80} />
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <DateField label="Start date" hint="Empty means 1 December." value={start} onValueChange={setStart} />
        <NumberField
          ref={daysRef}
          label="Days"
          min={1}
          max={31}
          value={days}
          onValueChange={(value) => {
            setDays(value)
            if (errors.days) setErrors((x) => ({ ...x, days: undefined }))
          }}
          error={errors.days}
        />
      </div>
      <Field label="Budget in euros" optional error={errors.budget}>
        <Input
          ref={budgetRef}
          inputMode="decimal"
          value={budget}
          onChange={(e) => {
            setBudget(e.target.value)
            if (errors.budget) setErrors((x) => ({ ...x, budget: undefined }))
          }}
          placeholder="200"
        />
      </Field>
      {failed ? <Notice tone="warn">Couldn't create the calendar. Check the connection and try again.</Notice> : null}
      <DialogActions className="mt-2">
        <DialogClose asChild>
          <Button variant="ghost">Cancel</Button>
        </DialogClose>
        <Button variant="primary" type="submit" loading={busy}>
          Create calendar
        </Button>
      </DialogActions>
    </form>
  )
}
