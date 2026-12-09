// Add or edit one person of the Birthdays list: name (with the star beside it), group, birthday (day
// and month; the year only when it is known), whether a gift is planned, this birthday's gift and the
// ideas note. Saved with the Save button, the star too: in the list it is one tap and saves at once.
// Deleting asks first: the years of gifts go with the person.
import {
  Button,
  Checkbox,
  Chip,
  ChipGroup,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  Field,
  Input,
  Notice,
  Select,
  Textarea,
  toast,
} from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useId, useState, type FormEvent } from 'react'
import { SAVE_ERROR, giftsApi, keys, type BirthdaySettings, type Group, type PersonOut } from './api'
import {
  DAYS,
  GROUPS,
  GROUP_LABEL,
  MONTHS,
  PERSON_FIELDS,
  personBody,
  personChanges,
  personForm,
  starHint,
  type PersonErrors,
  type PersonField,
  type PersonForm,
} from './birthdays-lib'
import { dateParts, formatDay } from './lib'
import { StarToggle, toEdge } from './star'

export type PersonDialogProps = {
  /** The person to edit, `'new'` to add one, `null` when closed. */
  target: PersonOut | 'new' | null
  /** The server's date: a birth year cannot be after its year. */
  today: string
  settings: BirthdaySettings
  onOpenChange: (open: boolean) => void
}

export function PersonDialog({ target, today, settings, onOpenChange }: PersonDialogProps) {
  const person = target === 'new' || target === null ? undefined : target
  return (
    <Dialog open={target !== null} onOpenChange={onOpenChange}>
      {target !== null ? (
        <DialogContent
          title={person ? person.name : 'Add person'}
          size="md"
          // An existing person opens on the dialog itself, so a phone does not raise its keyboard just
          // to look; a new one starts in the empty Name field.
          onOpenAutoFocus={
            person
              ? (e) => {
                  e.preventDefault()
                  ;(e.currentTarget as HTMLElement | null)?.focus()
                }
              : undefined
          }
        >
          <PersonEditor key={person?.id ?? 'new'} person={person} today={today} settings={settings} onDone={() => onOpenChange(false)} />
        </DialogContent>
      ) : null}
    </Dialog>
  )
}

function PersonEditor({
  person,
  today,
  settings,
  onDone,
}: {
  person: PersonOut | undefined
  today: string
  settings: BirthdaySettings
  onDone: () => void
}) {
  const qc = useQueryClient()
  // Each field's control has an id of its own, so a refused Save can move focus to it (a `Select` takes no ref).
  const ids: Record<PersonField, string> = { name: useId(), day: useId(), month: useId(), year: useId() }
  const focus = (field: PersonField) => document.getElementById(ids[field])?.focus()
  const [form, setForm] = useState<PersonForm>(() => personForm(person))
  const [errors, setErrors] = useState<PersonErrors>({})
  const [failed, setFailed] = useState(false)
  const [busy, setBusy] = useState<'save' | 'another' | null>(null)
  const [deleting, setDeleting] = useState(false)

  function set<K extends keyof PersonForm>(key: K, value: PersonForm[K]) {
    setForm((f) => ({ ...f, [key]: value }))
    // A change to the birthday clears all three of its errors: they depend on each other.
    if (key === 'name') setErrors((x) => ({ ...x, name: undefined }))
    else if (key === 'day' || key === 'month' || key === 'year') setErrors((x) => ({ name: x.name }))
  }

  async function save(another: boolean) {
    setFailed(false)
    const { body, errors: found } = personBody(form, dateParts(today).year)
    if (!body) {
      setErrors(found)
      // A refused press moves focus to the first field with an error.
      const first = PERSON_FIELDS.find((key) => found[key])
      if (first) focus(first)
      return
    }
    setErrors({})
    setBusy(another ? 'another' : 'save')
    const gift = form.gift.trim().replace(/\s+/g, ' ') || null
    try {
      let saved: PersonOut
      if (person) {
        const changes = personChanges(body, person)
        saved = Object.keys(changes).length > 0 ? await giftsApi.patchPerson(person.id, changes) : person
      } else {
        saved = await giftsApi.createPerson(body)
      }
      // The gift belongs to one birthday: it is saved on the year the row is about.
      if (body.gift_on && gift !== saved.birthday.gift) {
        await giftsApi.setPersonYear(saved.id, saved.birthday.year, { gift })
      }
      void qc.invalidateQueries({ queryKey: keys.birthdays })
      if (another) {
        toast({ title: `${saved.name} added` })
        setForm(personForm(undefined, form.group))
        setBusy(null)
        focus('name')
      } else {
        onDone()
      }
    } catch {
      // What was saved before the failure shows after the refetch; the form keeps what was typed.
      void qc.invalidateQueries({ queryKey: keys.birthdays })
      setFailed(true)
      setBusy(null)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    void save(false)
  }

  const b = person?.birthday
  return (
    <>
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        <Field id={ids.name} label="Name" hint={starHint(form.starred, settings)} error={errors.name}>
          <div className="flex items-center gap-2">
            <Input
              value={form.name}
              onChange={(e) => set('name', e.target.value)}
              maxLength={80}
              autoComplete="off"
            />
            <StarToggle name={form.name} on={form.starred} onChange={(starred) => set('starred', starred)} className={toEdge} />
          </div>
        </Field>
        <Field label="Group">
          <ChipGroup type="single" value={form.group} onValueChange={(value) => value && set('group', value as Group)}>
            {GROUPS.map((group) => (
              <Chip key={group} value={group}>
                {GROUP_LABEL[group]}
              </Chip>
            ))}
          </ChipGroup>
        </Field>
        <div className="grid grid-cols-[5.5rem_minmax(0,1fr)] gap-4 sm:grid-cols-[5.5rem_minmax(0,1fr)_7rem]">
          <Field id={ids.day} label="Day" error={errors.day}>
            <Select
              options={DAYS}
              value={form.day}
              onValueChange={(value) => set('day', value)}
              placeholder="Day"
            />
          </Field>
          <Field id={ids.month} label="Month" error={errors.month}>
            <Select
              options={MONTHS}
              value={form.month}
              onValueChange={(value) => set('month', value)}
              placeholder="Month"
            />
          </Field>
          <Field id={ids.year} label="Year" optional error={errors.year} className="max-sm:col-span-2">
            <Input
              inputMode="numeric"
              value={form.year}
              onChange={(e) => set('year', e.target.value)}
              maxLength={4}
              placeholder="1990"
              autoComplete="off"
            />
          </Field>
        </div>
        <Checkbox
          label="Plan a gift"
          description="Off: the birthday still shows, with nothing to tick."
          checked={form.gift_on}
          onChange={(e) => set('gift_on', e.target.checked)}
        />
        {form.gift_on ? (
          <Field
            label={b ? `Gift for ${formatDay(b.date)} ${b.year}` : 'Gift for the next birthday'}
            optional
            hint={person?.last ? `Last time: ${person.last.gift} (${person.last.year})` : undefined}
          >
            <Input value={form.gift} onChange={(e) => set('gift', e.target.value)} maxLength={300} autoComplete="off" />
          </Field>
        ) : null}
        <Field label="Ideas" optional hint="Jot down ideas at any time of the year.">
          <Textarea value={form.ideas} onChange={(e) => set('ideas', e.target.value)} maxLength={4000} rows={3} />
        </Field>
        {failed ? <Notice tone="warn">{SAVE_ERROR}</Notice> : null}
        <DialogActions className="mt-2">
          <DialogClose asChild>
            <Button variant="ghost" disabled={busy !== null}>
              Cancel
            </Button>
          </DialogClose>
          {person ? null : (
            <Button variant="secondary" loading={busy === 'another'} disabled={busy === 'save'} onClick={() => void save(true)}>
              Save and add another
            </Button>
          )}
          <Button variant="primary" type="submit" loading={busy === 'save'} disabled={busy === 'another'}>
            {person ? 'Save' : 'Add person'}
          </Button>
        </DialogActions>
      </form>
      {person ? (
        <>
          <div className="mt-6 border-t border-line pt-4">
            <Button variant="secondary" icon="trash" onClick={() => setDeleting(true)} disabled={busy !== null}>
              Delete person
            </Button>
          </div>
          <DeletePerson person={person} open={deleting} onOpenChange={setDeleting} onDeleted={onDone} />
        </>
      ) : null}
    </>
  )
}

/** A deleted person cannot be put back (their years of gifts go too), so this asks; "Keep" has the focus. */
function DeletePerson({
  person,
  open,
  onOpenChange,
  onDeleted,
}: {
  person: PersonOut
  open: boolean
  onOpenChange: (open: boolean) => void
  onDeleted: () => void
}) {
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)

  async function remove() {
    setBusy(true)
    setFailed(false)
    try {
      await giftsApi.deletePerson(person.id)
      void qc.invalidateQueries({ queryKey: keys.birthdays })
      toast({ title: `${person.name} deleted` })
      onDeleted()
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
          title={`Delete ${person.name}?`}
          description={`This deletes ${person.name} with the ideas note and every year of gifts. It cannot be undone.`}
        >
          {failed ? (
            <Notice tone="warn" className="mt-4">
              Couldn't delete. Check the connection and try again.
            </Notice>
          ) : null}
          <DialogActions>
            <DialogClose asChild>
              <Button variant="secondary" disabled={busy}>
                Keep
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
