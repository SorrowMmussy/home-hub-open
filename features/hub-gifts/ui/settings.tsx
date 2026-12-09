// Calendar settings: names, dates, budget, archiving; and deleting the calendar, which asks first.
import {
  Button,
  Checkbox,
  DateField,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  Field,
  Input,
  Notice,
  NumberField,
  isApiError,
} from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type FormEvent, type RefObject } from 'react'
import { useNavigate } from 'react-router-dom'
import { SAVE_ERROR, giftsApi, keys, type CalendarDetail, type CalendarPatch } from './api'
import { centsToInput, parseEuros } from './lib'

export function SettingsDialog({
  calendar,
  open,
  onOpenChange,
}: {
  calendar: CalendarDetail
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open ? (
        <DialogContent
          title="Settings"
          size="md"
          // Focus goes to the dialog (named by its title), not into the filled Title field, so a phone
          // does not open its keyboard just to look. Tab reaches Title first.
          onOpenAutoFocus={(e) => {
            e.preventDefault()
            ;(e.currentTarget as HTMLElement | null)?.focus()
          }}
        >
          <SettingsForm calendar={calendar} onDone={() => onOpenChange(false)} />
        </DialogContent>
      ) : null}
    </Dialog>
  )
}

export type SettingsForm = {
  title: string
  recipient_name: string
  start_date: string
  days: number | null
  timezone: string
  budget: string
  archived: boolean
}

type Key = Exclude<keyof SettingsForm, 'archived'>
export type SettingsErrors = Partial<Record<Key, string>>

/** The fields in the order they are drawn: a refused Save moves focus to the first one with an error. */
const ORDER: Key[] = ['title', 'recipient_name', 'start_date', 'days', 'timezone', 'budget']

function toForm(c: CalendarDetail): SettingsForm {
  return {
    title: c.title,
    recipient_name: c.recipient_name ?? '',
    start_date: c.start_date,
    days: c.days,
    timezone: c.timezone,
    budget: centsToInput(c.budget_cents),
    archived: c.status === 'archived',
  }
}

function knownZone(zone: string): boolean {
  try {
    new Intl.DateTimeFormat('en-GB', { timeZone: zone })
    return true
  } catch {
    return false
  }
}

/** Only what changed; empty optional text is `null`. Errors are per field, in the field's own words. */
export function settingsPatch(form: SettingsForm, initial: SettingsForm): { body: CalendarPatch; errors: SettingsErrors } {
  const body: CalendarPatch = {}
  const errors: SettingsErrors = {}
  const changed = (key: keyof SettingsForm) => form[key] !== initial[key]
  if (changed('title')) {
    if (!form.title.trim()) errors.title = 'Give the calendar a title.'
    else body.title = form.title.trim()
  }
  if (changed('recipient_name')) body.recipient_name = form.recipient_name.trim() || null
  if (changed('start_date')) {
    if (!form.start_date) errors.start_date = 'Pick a start date.'
    else body.start_date = form.start_date
  }
  if (changed('days')) {
    const days = form.days
    if (days === null || !Number.isInteger(days) || days < 1 || days > 31) errors.days = 'Enter a number of days from 1 to 31.'
    else body.days = days
  }
  if (changed('timezone')) {
    const zone = form.timezone.trim()
    if (!zone || !knownZone(zone)) errors.timezone = 'Enter a time zone, like Europe/Vilnius.'
    else body.timezone = zone
  }
  if (changed('budget')) {
    const euros = parseEuros(form.budget)
    if (!euros.ok) errors.budget = 'Enter the budget in euros, like 200 or 150.50.'
    else body.budget_cents = euros.cents
  }
  if (changed('archived')) body.status = form.archived ? 'archived' : 'active'
  return { body, errors }
}

function SettingsForm({ calendar, onDone }: { calendar: CalendarDetail; onDone: () => void }) {
  const qc = useQueryClient()
  const refs: Record<Key, RefObject<HTMLInputElement>> = {
    title: useRef<HTMLInputElement>(null),
    recipient_name: useRef<HTMLInputElement>(null),
    start_date: useRef<HTMLInputElement>(null),
    days: useRef<HTMLInputElement>(null),
    timezone: useRef<HTMLInputElement>(null),
    budget: useRef<HTMLInputElement>(null),
  }
  const [initial] = useState(() => toForm(calendar))
  const [form, setForm] = useState(initial)
  const [errors, setErrors] = useState<SettingsErrors>({})
  const [failed, setFailed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [deleting, setDeleting] = useState(false)

  function set<K extends keyof SettingsForm>(key: K, value: SettingsForm[K]) {
    setForm((f) => ({ ...f, [key]: value }))
    if (key !== 'archived' && errors[key as Key]) setErrors((x) => ({ ...x, [key]: undefined }))
  }

  function refuse(found: SettingsErrors) {
    setErrors(found)
    const first = ORDER.find((key) => found[key])
    if (first) refs[first].current?.focus()
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    setFailed(false)
    const { body, errors: found } = settingsPatch(form, initial)
    if (Object.keys(found).length > 0) return refuse(found)
    setErrors({})
    if (Object.keys(body).length === 0) return onDone()
    setBusy(true)
    try {
      const out = await giftsApi.patchCalendar(calendar.id, body)
      qc.setQueryData(keys.calendar(calendar.id), out)
      void qc.invalidateQueries({ queryKey: keys.all })
      onDone()
    } catch (e) {
      setBusy(false)
      // The server's words stay in its log; the field that caused it says what to do.
      if (isApiError(e) && e.status === 409 && body.days !== undefined) {
        refuse({ days: `Days after day ${body.days} have gifts. Clear them or swap them into the first ${body.days} days first.` })
      } else if (isApiError(e) && e.status === 422 && body.timezone !== undefined) {
        refuse({ timezone: 'Enter a time zone, like Europe/Vilnius.' })
      } else {
        setFailed(true)
      }
    }
  }

  return (
    <>
      <form onSubmit={save} className="flex flex-col gap-4" noValidate>
        <Field label="Title" error={errors.title}>
          <Input ref={refs.title} value={form.title} onChange={(e) => set('title', e.target.value)} maxLength={120} />
        </Field>
        <Field label="Who is it for" optional>
          <Input
            ref={refs.recipient_name}
            value={form.recipient_name}
            onChange={(e) => set('recipient_name', e.target.value)}
            maxLength={80}
          />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <DateField
            ref={refs.start_date}
            label="Start date"
            value={form.start_date}
            onValueChange={(v) => set('start_date', v)}
            error={errors.start_date}
          />
          <NumberField
            ref={refs.days}
            label="Days"
            min={1}
            max={31}
            value={form.days}
            onValueChange={(v) => set('days', v)}
            error={errors.days}
          />
        </div>
        <Field label="Time zone" hint="Today and the buy-by dates follow this time zone." error={errors.timezone}>
          <Input
            ref={refs.timezone}
            value={form.timezone}
            onChange={(e) => set('timezone', e.target.value)}
            maxLength={64}
            placeholder="Europe/Vilnius"
            autoCapitalize="off"
            spellCheck={false}
          />
        </Field>
        <Field label="Budget in euros" optional error={errors.budget}>
          <Input
            ref={refs.budget}
            inputMode="decimal"
            value={form.budget}
            onChange={(e) => set('budget', e.target.value)}
            placeholder="200"
          />
        </Field>
        <Checkbox
          label="Archived"
          description="Archived calendars are not shown on Home."
          checked={form.archived}
          onChange={(e) => set('archived', e.target.checked)}
        />
        {failed ? <Notice tone="warn">{SAVE_ERROR}</Notice> : null}
        <DialogActions className="mt-2">
          <DialogClose asChild>
            <Button variant="ghost" disabled={busy}>
              Cancel
            </Button>
          </DialogClose>
          <Button variant="primary" type="submit" loading={busy}>
            Save
          </Button>
        </DialogActions>
      </form>
      <div className="mt-6 border-t border-line pt-4">
        <Button variant="secondary" icon="trash" onClick={() => setDeleting(true)} disabled={busy}>
          Delete calendar
        </Button>
      </div>
      <DeleteCalendar calendar={calendar} open={deleting} onOpenChange={setDeleting} />
    </>
  )
}

/** A deleted calendar cannot be put back, so this asks in its own dialog; "Keep it" has the focus. */
function DeleteCalendar({
  calendar,
  open,
  onOpenChange,
}: {
  calendar: CalendarDetail
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)

  async function remove() {
    setBusy(true)
    setFailed(false)
    try {
      await giftsApi.deleteCalendar(calendar.id)
      qc.removeQueries({ queryKey: keys.calendar(calendar.id) })
      void qc.invalidateQueries({ queryKey: keys.calendars })
      navigate('/gifts')
    } catch {
      setFailed(true)
      setBusy(false)
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (busy) return
        setFailed(false)
        onOpenChange(next)
      }}
    >
      {open ? (
        <DialogContent
          size="sm"
          role="alertdialog"
          title={`Delete ${calendar.title}?`}
          description={`This deletes ${calendar.title} with all its days, ideas and photos. It cannot be undone.`}
        >
          {failed ? (
            <Notice tone="warn" className="mt-4">
              Couldn't delete the calendar. Check the connection and try again.
            </Notice>
          ) : null}
          <DialogActions>
            <DialogClose asChild>
              <Button variant="secondary" disabled={busy}>
                Keep it
              </Button>
            </DialogClose>
            <Button variant="danger" loading={busy} onClick={() => void remove()}>
              Delete for good
            </Button>
          </DialogActions>
        </DialogContent>
      ) : null}
    </Dialog>
  )
}
