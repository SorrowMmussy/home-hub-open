// The day editor: a dialog (full screen on a phone). Every change autosaves (600 ms after typing,
// at once on blur and on a choice), sending only the fields that changed. The form keeps its own
// state, so a refetch never overwrites what is being typed; it is seeded again only when another
// day opens. The photo uploads as soon as it is picked or dropped (this editor saves every change).
import {
  Button,
  ChipGroup,
  Chip,
  DateField,
  Dialog,
  DialogActions,
  DialogContent,
  Field,
  FileButton,
  FileField,
  Icon,
  Input,
  RadioGroup,
  StatusDot,
  Textarea,
  cn,
  isApiError,
  useIsPhone,
} from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useId, useRef, useState, type ChangeEvent, type DragEvent, type ReactNode } from 'react'
import {
  MAX_PHOTO_BYTES,
  PHOTO_TYPES,
  SAVE_ERROR,
  UPLOAD_ERRORS,
  giftsApi,
  keys,
  photoUrl,
  type CalendarDetail,
  type DoorOut,
  type GiftStatus,
  type Source,
} from './api'
import {
  GIFT_STATUSES,
  PRICE_ERROR,
  SOURCE_LABEL,
  STATUS_LABEL,
  STATUS_TONE,
  doorForm,
  doorPatch,
  hasBegun,
  weekdayDay,
  type DoorForm,
  type DoorFormKey,
} from './lib'

export const AUTOSAVE_MS = 600
export const LINK_ERROR = 'Enter a link that starts with https://'
const PHOTO_ACCEPT = PHOTO_TYPES.join(',')

export function DoorEditor({
  calendar,
  door,
  onOpenChange,
}: {
  calendar: CalendarDetail
  door: DoorOut | undefined
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={door !== undefined} onOpenChange={onOpenChange}>
      {door ? <DoorDialog key={door.day} calendar={calendar} door={door} /> : null}
    </Dialog>
  )
}

type SaveState = 'idle' | 'saving' | 'saved' | 'failed'
type FieldErrors = Partial<Record<'price' | 'link_url', string>>

function useAutosave(calendar: CalendarDetail, door: DoorOut) {
  const qc = useQueryClient()
  const [initial] = useState(() => doorForm(door))
  const [form, setForm] = useState<DoorForm>(initial)
  const [auto, setAuto] = useState({ buyBy: door.buy_by_auto })
  const [state, setState] = useState<SaveState>('idle')
  const [errors, setErrors] = useState<FieldErrors>({})
  const latest = useRef<DoorForm>(initial)
  const saved = useRef<DoorForm>(initial)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const queue = useRef<Promise<void>>(Promise.resolve())
  const calendarId = calendar.id
  const day = door.day

  const save = useCallback(() => {
    if (timer.current !== null) {
      clearTimeout(timer.current)
      timer.current = null
    }
    // One save at a time; each one diffs against what the previous one stored.
    queue.current = queue.current.then(async () => {
      const snapshot = latest.current
      const { body, keys: changed, error } = doorPatch(snapshot, saved.current)
      // A price that does not parse stays in the draft and says so on its field.
      setErrors((old) => ({ ...old, price: error === PRICE_ERROR ? error : undefined }))
      if (changed.length === 0) return
      setState('saving')
      try {
        const out = await giftsApi.patchDoor(calendarId, day, body)
        const next = { ...saved.current }
        for (const key of changed) (next as Record<DoorFormKey, string>)[key] = snapshot[key]
        // The server works two things out: the source (from the link) and the default buy-by
        // date (from the source). Take them over, unless the owner is editing them right now.
        const follow: Partial<DoorForm> = {}
        if (latest.current.source === snapshot.source) follow.source = out.source
        if (latest.current.buy_by === snapshot.buy_by) follow.buy_by = out.buy_by
        saved.current = { ...next, ...follow }
        latest.current = { ...latest.current, ...follow }
        setForm(latest.current)
        setAuto({ buyBy: out.buy_by_auto })
        if (changed.includes('link_url')) setErrors((old) => ({ ...old, link_url: undefined }))
        setState('saved')
        qc.setQueryData<CalendarDetail>(keys.calendar(calendarId), (old) =>
          old ? { ...old, doors: old.doors.map((d) => (d.day === out.day ? out : d)) } : old,
        )
        void qc.invalidateQueries({ queryKey: keys.all })
      } catch (e) {
        // The server refuses a link that is not a web address; anything else is the connection.
        if (isApiError(e) && e.status === 422 && changed.includes('link_url')) {
          setErrors((old) => ({ ...old, link_url: LINK_ERROR }))
          setState('idle')
        } else {
          setState('failed')
        }
      }
    })
    return queue.current
  }, [calendarId, day, qc])

  const set = useCallback(
    (patch: Partial<DoorForm>, now = false) => {
      latest.current = { ...latest.current, ...patch }
      setForm(latest.current)
      if (timer.current !== null) clearTimeout(timer.current)
      if (now) void save()
      else timer.current = setTimeout(() => void save(), AUTOSAVE_MS)
    },
    [save],
  )

  /** Saves what is waiting, when there is something (on blur and when the editor closes). */
  const flush = useCallback(() => {
    if (timer.current !== null) void save()
  }, [save])

  useEffect(() => flush, [flush])

  return { form, set, flush, state, errors, auto }
}

/** "Saving", "Saved", or a failure that belongs to no field. Read out as it changes. */
function SaveLine({ state }: { state: SaveState }) {
  return (
    <span role="status" aria-live="polite" className="flex min-h-4.5 items-start gap-1.5 text-meta">
      {state === 'failed' ? (
        <span className="flex items-start gap-1.5 text-warn-ink">
          <span className="mt-px shrink-0">
            <Icon name="triangle-exclamation-point" size={16} />
          </span>
          {SAVE_ERROR}
        </span>
      ) : state === 'saving' ? (
        <span className="text-fg-3">Saving</span>
      ) : state === 'saved' ? (
        <span className="text-fg-3">Saved</span>
      ) : null}
    </span>
  )
}

const SOURCES: Source[] = ['shop', 'online']

function DoorDialog({ calendar, door }: { calendar: CalendarDetail; door: DoorOut }) {
  const phone = useIsPhone()
  const { form, set, flush, state, errors, auto } = useAutosave(calendar, door)
  // From 00:00 of its date the day is given and stays so (the server keeps it that way).
  const begun = hasBegun(door, calendar.today.local_date)
  const text = (key: Exclude<DoorFormKey, 'source' | 'status' | 'buy_by'>) => ({
    value: form[key],
    onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => set({ [key]: e.target.value } as Partial<DoorForm>),
    onBlur: flush,
  })

  const gift = (
    <Field label="Gift">
      <Input {...text('gift_name')} maxLength={120} placeholder="Wool scarf" />
    </Field>
  )
  const notes = (
    <Field label="Notes" hint="How to give it and where to hide it. The first line shows under Today.">
      <Textarea {...text('notes')} rows={3} maxLength={4000} placeholder="Under the pillow" />
    </Field>
  )
  const where = (
    <Field label="Where to buy">
      <RadioGroup
        value={form.source}
        onValueChange={(value) => set({ source: value as Source }, true)}
        options={SOURCES.map((source) => ({ value: source, label: SOURCE_LABEL[source] }))}
      />
    </Field>
  )
  const shopPrice = (
    <div className="grid grid-cols-2 gap-3">
      <Field label="Shop" optional>
        <Input {...text('shop')} maxLength={80} />
      </Field>
      <Field label="Price in euros" optional error={errors.price}>
        <Input {...text('price')} inputMode="decimal" placeholder="12.50" />
      </Field>
    </div>
  )
  const link = (
    <Field label="Link" optional error={errors.link_url}>
      <Input {...text('link_url')} type="url" inputMode="url" placeholder="https://" />
    </Field>
  )
  const buyBy = (
    <DateField
      label="Buy by"
      hint={
        auto.buyBy
          ? 'Worked out for you: 2 days before the day for a shop, 7 for an online order.'
          : 'Your own date. Clear it to go back to the default.'
      }
      value={form.buy_by}
      onValueChange={(value) => set({ buy_by: value })}
      onBlur={flush}
    />
  )
  const status = (
    <Field label="Status" hint={begun ? 'Given by itself: this day has begun.' : undefined}>
      <ChipGroup
        type="single"
        value={form.status}
        onValueChange={(value) => {
          if (value) set({ status: value as GiftStatus }, true)
        }}
        disabled={begun}
      >
        {GIFT_STATUSES.map((value) => (
          <Chip key={value} value={value}>
            <StatusDot tone={STATUS_TONE[value]} className="gap-1.5 text-meta [&>span:first-child]:mt-1.25">
              {STATUS_LABEL[value]}
            </StatusDot>
          </Chip>
        ))}
      </ChipGroup>
    </Field>
  )
  const photo = <PhotoPart calendarId={calendar.id} door={door} />

  return (
    <DialogContent
      size="lg"
      phone="full"
      title={`Day ${door.day}, ${weekdayDay(door.date)}`}
      description={<SaveLine state={state} />}
      // Focus goes to the dialog itself (it is named by the title), not into the Gift field: opening
      // a day to look at it must not select the gift's name. Tab reaches Gift first.
      onOpenAutoFocus={(e) => {
        e.preventDefault()
        ;(e.currentTarget as HTMLElement | null)?.focus()
      }}
    >
      {phone ? (
        <div className="flex flex-col gap-5">
          {gift}
          {photo}
          {status}
          {notes}
          {where}
          {shopPrice}
          {link}
          {buyBy}
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-x-8">
          <div className="flex min-w-0 flex-col gap-5">
            {gift}
            {notes}
            {where}
            {shopPrice}
            {link}
            {buyBy}
          </div>
          <div className="flex min-w-0 flex-col gap-5">
            {status}
            {photo}
          </div>
        </div>
      )}
    </DialogContent>
  )
}

/* -------------------------------------------------------------------------------- photo */

const PHOTO_HINT = 'JPG, PNG or WebP, up to 8 MB. Location data is removed.'

/** Why an upload did not work, in plain words. */
function uploadProblem(e: unknown): string {
  return (isApiError(e) && UPLOAD_ERRORS[e.status]) || "Couldn't upload the photo. Check the connection and try again."
}

/** The photo of the item: a drop field while there is none, then the picture with Replace and Delete. */
function PhotoPart({ calendarId, door }: { calendarId: number; door: DoorOut }) {
  const qc = useQueryClient()
  // Our own copy: the upload and the delete change it at once, before the refetch lands.
  const [photoId, setPhotoId] = useState<number | null>(door.photo_id)
  const [busy, setBusy] = useState<'upload' | 'delete' | null>(null)
  const [picked, setPicked] = useState<File[]>([])
  const [error, setError] = useState<string | null>(null)
  const [confirm, setConfirm] = useState(false)

  async function upload(file: File | undefined) {
    if (!file) return
    setError(null)
    if (!PHOTO_TYPES.includes(file.type)) return setError(UPLOAD_ERRORS[422]!)
    if (file.size > MAX_PHOTO_BYTES) return setError(UPLOAD_ERRORS[413]!)
    setBusy('upload')
    setPicked([file])
    try {
      const photo = await giftsApi.uploadPhoto(calendarId, door.day, file)
      setPhotoId(photo.id)
      void qc.invalidateQueries({ queryKey: keys.all })
    } catch (e) {
      setError(uploadProblem(e))
    } finally {
      setBusy(null)
      setPicked([])
    }
  }

  async function remove() {
    if (photoId === null) return
    setError(null)
    setBusy('delete')
    try {
      await giftsApi.deletePhoto(calendarId, photoId)
      setPhotoId(null)
      setConfirm(false)
      void qc.invalidateQueries({ queryKey: keys.all })
    } catch {
      setConfirm(false)
      setError("Couldn't delete the photo. Check the connection and try again.")
    } finally {
      setBusy(null)
    }
  }

  if (photoId === null) {
    return (
      <FileField
        label="Photo of the item"
        accept={PHOTO_ACCEPT}
        hint={PHOTO_HINT}
        error={error}
        busy={busy === 'upload'}
        files={picked}
        onFiles={(files) => void upload(files[0])}
      />
    )
  }
  return (
    <>
      <PhotoSlot
        day={door.day}
        src={photoUrl(calendarId, photoId)}
        busy={busy}
        error={error}
        onFile={(file) => void upload(file)}
        onDelete={() => setConfirm(true)}
      />
      <Dialog open={confirm} onOpenChange={(open) => (busy === 'delete' ? null : setConfirm(open))}>
        {confirm ? (
          <DialogContent
            size="sm"
            role="alertdialog"
            title="Delete this photo?"
            description={`The photo of day ${door.day} is deleted. The gift and its notes stay.`}
          >
            <DialogActions>
              <Button variant="secondary" onClick={() => setConfirm(false)} disabled={busy === 'delete'}>
                Cancel
              </Button>
              <Button variant="danger" loading={busy === 'delete'} onClick={() => void remove()}>
                Delete photo
              </Button>
            </DialogActions>
          </DialogContent>
        ) : null}
      </Dialog>
    </>
  )
}

/** The saved photo: a drop target that replaces it, then "Replace photo" and "Delete photo". */
function PhotoSlot({
  day,
  src,
  busy,
  error,
  onFile,
  onDelete,
}: {
  day: number
  src: string
  busy: 'upload' | 'delete' | null
  error: string | null
  onFile: (file: File) => void
  onDelete: () => void
}) {
  const labelId = useId()
  const [over, setOver] = useState(false)
  const carriesFiles = (e: DragEvent) => !e.dataTransfer || Array.from(e.dataTransfer.types ?? []).includes('Files')
  const dragOver = (e: DragEvent) => {
    if (busy || !carriesFiles(e)) return
    e.preventDefault()
    setOver(true)
  }
  return (
    <div role="group" aria-labelledby={labelId} className="flex min-w-0 flex-col gap-1.5">
      <p id={labelId} className="text-meta font-medium text-fg">
        Photo of the item
      </p>
      <div
        data-photo-drop=""
        onDragEnter={dragOver}
        onDragOver={dragOver}
        onDragLeave={(e) => {
          if (!(e.relatedTarget instanceof Node && e.currentTarget.contains(e.relatedTarget))) setOver(false)
        }}
        onDrop={(e) => {
          e.preventDefault()
          setOver(false)
          const file = e.dataTransfer?.files?.[0]
          if (!busy && file) onFile(file)
        }}
        className={cn(
          'rounded-lg bg-surface-2 transition-colors',
          over && 'bg-accent-soft outline-1 -outline-offset-1 outline-accent outline-dashed',
        )}
      >
        <img src={src} alt={`Photo for day ${day}`} className={cn('mx-auto max-h-48 w-full rounded-lg object-contain', over && 'opacity-50')} />
      </div>
      <div className="mt-1 flex flex-wrap gap-2">
        <FileButton accept={PHOTO_ACCEPT} onFile={onFile} loading={busy === 'upload'} disabled={busy === 'delete'}>
          Replace photo
        </FileButton>
        <Button variant="secondary" onClick={onDelete} disabled={busy !== null}>
          Delete photo
        </Button>
      </div>
      {error ? <PhotoError>{error}</PhotoError> : null}
    </div>
  )
}

/** The same look as a field's error: warning ink and icon inside `Calm`, read out when it appears. */
function PhotoError({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="flex items-start gap-1.5 text-meta text-warn-ink">
      <span className="mt-px shrink-0">
        <Icon name="triangle-exclamation-point" size={16} />
      </span>
      {children}
    </p>
  )
}
