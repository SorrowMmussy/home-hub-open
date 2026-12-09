// The session's "Watch" section: the watch's time, heart rate, five zones as the kit's StackedBar with numbers and words, sets
// and real rest against the plan, rough calories; "Not this session" and Delete. A finished session
// without one gets the upload. Totals only: the file itself is never kept, and neither is a place.
import {
  Button,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  Facts,
  Notice,
  SheetSection,
  StackedBar,
  formatTime,
  useFilePicker,
  type Fact,
  type VizName,
} from '@homehub/sdk'
import { useState } from 'react'
import { useActivityAction, useSaveWatch, useUploadActivity, useWatch } from './hooks'
import type { DeviceActivity, Workout } from './types'
import { clock, int, num } from './units'
import { dateLabel } from './weeks'

/** Garmin's zone names, lower case: each zone is a number and a word, never a colour alone. */
export const ZONE_WORDS = ['warm-up', 'easy', 'aerobic', 'threshold', 'maximum'] as const

/** The zones are ordered steps: the kit's sequential chart tokens, zone 1 lightest. */
export const ZONE_COLORS: readonly VizName[] = ['viz-seq-1', 'viz-seq-2', 'viz-seq-3', 'viz-seq-4', 'viz-seq-5']

/** "52:00", "1:05:00": a duration as the watch shows it. */
export function watchTime(seconds: number): string {
  const s = Math.max(0, Math.round(seconds))
  if (s < 3600) return clock(s)
  const h = Math.floor(s / 3600)
  return `${h}:${clock(s - h * 3600).padStart(5, '0')}`
}

/** An API time without a zone is UTC. */
function utcMs(s: string): number {
  return Date.parse(/(?:[zZ]|[+-]\d\d:?\d\d)$/.test(s) ? s : `${s}Z`)
}

/** A start time on the module's clock: "Thu 26 Nov, 17:00". */
function startText(a: DeviceActivity): string {
  return `${dateLabel(a.date)}, ${formatTime(new Date(utcMs(a.started_at)), { timeZone: 'Europe/Vilnius' })}`
}

/** The five zones as one bar with its legend: each part "4:00 Zone 1 warm-up" (`zone-N`). */
export function Zones({ zones }: { zones: number[] }) {
  return (
    <StackedBar
      data-testid="zones"
      label="Time in heart-rate zones"
      parts={zones.map((z, i) => ({ id: `zone-${i + 1}`, label: `Zone ${i + 1} ${ZONE_WORDS[i]}`, value: z, valueText: watchTime(z), color: ZONE_COLORS[i] }))}
      markProps={(m) => (m.kind === 'legend' && m.index !== undefined ? { 'data-testid': `zone-${m.index + 1}` } : null)}
    />
  )
}

/** "Most of the time in zone 3." (the caption under the bar). */
function zonesCaption(zones: number[]): string | null {
  const top = zones.reduce((best, z, i) => (z > (zones[best] ?? 0) ? i : best), 0)
  return (zones[top] ?? 0) > 0 ? `Most of the time in zone ${top + 1}.` : null
}

/** The block's facts, in the bot's order. */
export function watchFacts(a: DeviceActivity): Fact[] {
  const facts: Fact[] = [{ label: 'Time', value: watchTime(a.duration_s) }]
  facts.push({
    label: 'Heart rate',
    value:
      a.avg_hr !== null && a.max_hr !== null
        ? `${int(a.avg_hr)} on average, ${int(a.max_hr)} at most`
        : a.avg_hr !== null
          ? `${int(a.avg_hr)} on average`
          : 'Not in the file',
  })
  if (a.sets_n !== null) {
    facts.push({ label: 'Sets on the watch', value: int(a.sets_n) })
    if (a.avg_rest_s !== null)
      facts.push({ label: 'Rest', value: `${clock(a.avg_rest_s)} on average${a.planned_rest_s !== null ? ` (planned ${clock(a.planned_rest_s)})` : ''}` })
  }
  if (a.aerobic_te !== null || a.anaerobic_te !== null)
    facts.push({
      label: 'Training effect',
      value: [a.aerobic_te !== null ? `${num(a.aerobic_te, 1)} aerobic` : null, a.anaerobic_te !== null ? `${num(a.anaerobic_te, 1)} anaerobic` : null].filter(Boolean).join(', '),
    })
  if (a.kcal !== null) facts.push({ label: 'Energy', value: `About ${int(a.kcal)} kcal${a.kcal_rough ? ' (rough)' : ''}` })
  return facts
}

/** The section next to a session: the watch's numbers, or (finished, none yet) the upload. */
export function WatchSection({ w }: { w: Workout }) {
  // One action state for both views: "Not this session" swaps the block for the upload at once,
  // and a rollback brings the block back with its message.
  const act = useActivityAction(w.id)
  if (w.kind === 'cardio') return null
  if (w.device) return <WatchBlock a={w.device} act={act} />
  if (w.status !== 'finished') return null
  return <WatchUpload w={w} act={act} />
}

type Act = ReturnType<typeof useActivityAction>

function WatchBlock({ a, act }: { a: DeviceActivity; act: Act }) {
  const [confirm, setConfirm] = useState(false)
  const caption = a.zones && a.zones.length === 5 ? zonesCaption(a.zones) : null
  return (
    <SheetSection title="Watch" aside={a.device ?? undefined} data-testid="watch-block">
      <div className="flex flex-col gap-5">
        <Facts items={watchFacts(a)} />
        {a.zones && a.zones.length === 5 ? (
          <div className="flex flex-col gap-2">
            <Zones zones={a.zones} />
            {caption && <p className="text-meta text-fg-2">{caption}</p>}
          </div>
        ) : (
          <p className="text-meta text-fg-2">No heart-rate zones in the file.</p>
        )}
        {act.isError && act.variables?.action !== 'match' && <Notice tone="out">Couldn&apos;t save. Changed back.</Notice>}
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="secondary" onClick={() => act.mutate({ id: a.id, action: 'unmatch' })}>
            Not this session
          </Button>
          <Button variant="secondary" onClick={() => setConfirm(true)}>
            Delete
          </Button>
        </div>
      </div>
      {/* The file is not kept, so deleted watch data cannot come back: a dialog, not Undo. */}
      <Dialog open={confirm} onOpenChange={setConfirm}>
        <DialogContent size="sm" title="Delete this watch data?" description="Time, heart rate, zones and set times of this session go. The file was never kept, so they cannot come back.">
          <DialogActions>
            <DialogClose asChild>
              <Button variant="secondary">Cancel</Button>
            </DialogClose>
            <Button
              variant="danger"
              onClick={() => {
                setConfirm(false)
                act.mutate({ id: a.id, action: 'delete' })
              }}
            >
              Delete watch data
            </Button>
          </DialogActions>
        </DialogContent>
      </Dialog>
    </SheetSection>
  )
}

const UPLOAD_ERRORS: Record<number, string> = {
  413: 'The file is larger than 8 MB.',
  415: 'Send the file itself.',
  429: 'Ten watch files a day at most. Try again tomorrow.',
}

const ACCEPT = '.fit,.zip,application/zip,application/octet-stream'

/** "Add the watch file": the member's yes first (once), then the file picker. */
function WatchUpload({ w, act }: { w: Workout; act: Act }) {
  const watch = useWatch()
  const save = useSaveWatch()
  const upload = useUploadActivity()
  const [ask, setAsk] = useState(false)
  const [elsewhere, setElsewhere] = useState<DeviceActivity | null>(null)
  const [tooBig, setTooBig] = useState(false)
  const on = watch.data?.on ?? false
  const max = watch.data?.max_bytes ?? 8 * 1024 * 1024

  const reset = () => {
    setElsewhere(null)
    setTooBig(false)
    upload.reset()
  }
  const send = (file: File) => {
    reset()
    if (file.size > max) {
      setTooBig(true)
      return
    }
    upload.mutate(file, { onSuccess: (a) => setElsewhere(a.workout_id === w.id ? null : a) })
  }
  const err = upload.error
  const message = tooBig
    ? UPLOAD_ERRORS[413]
    : err
      ? (UPLOAD_ERRORS[err.status] ?? (err.status === 400 ? `${(err.detail as { message?: string } | undefined)?.message ?? 'This is not a watch file'}.` : err.status === 0 ? 'Could not reach the server. Try again.' : "Couldn't add the file. Try again."))
      : null
  // The picker's input lives in the section either way (`watch-file`): with watch data on the
  // button opens it at once (the kit's FileButton pattern); with it off the button asks first and
  // the dialog's "Choose the file" opens the same picker.
  const picker = useFilePicker({ accept: ACCEPT, onFile: send, inputProps: { 'data-testid': 'watch-file' } })
  return (
    <SheetSection title="Watch" description="Add the activity from your watch to see time, heart rate, zones and real rest here." data-testid="watch-upload">
      <div className="flex flex-col items-start gap-3">
        <p className="text-meta text-fg-2">From Garmin Connect: open the activity, then the gear menu, then Export File. A .fit file or Garmin&apos;s zip, up to 8 MB.</p>
        {message && (
          <Notice tone="out" role="alert" className="self-stretch">
            {message}
          </Notice>
        )}
        {elsewhere && (
          <Notice
            data-testid="watch-elsewhere"
            className="self-stretch"
            action={
              <Button size="sm" variant="secondary" loading={act.isPending} onClick={() => act.mutate({ id: elsewhere.id, action: 'match' }, { onSuccess: () => setElsewhere(null) })}>
                Put it on this session
              </Button>
            }
          >
            {elsewhere.duplicate ? 'This file was added before. ' : ''}It is from {startText(elsewhere)}
            {elsewhere.workout_id ? ', next to another session.' : '.'}
          </Notice>
        )}
        {act.isError && act.variables?.action === 'match' && (
          <Notice tone="out" className="self-stretch">
            Couldn&apos;t save. Changed back.
          </Notice>
        )}
        <Button
          variant="secondary"
          icon="plus"
          loading={upload.isPending}
          disabled={!watch.data}
          onClick={() => {
            reset()
            if (on) picker.open()
            else setAsk(true)
          }}
        >
          Add the watch file
        </Button>
        {picker.input}
      </div>
      <Dialog open={ask} onOpenChange={setAsk}>
        {ask && (
          <DialogContent size="sm" title="Keep watch data?">
            <div className="flex flex-col gap-2">
              <p className="text-body text-fg">{consentBody(watch.data?.consent.text)}</p>
              <p className="text-meta text-fg-2">You can switch it off in the bot&apos;s /privacy. Deleting a session&apos;s watch data is one tap.</p>
              {save.isError && (
                <Notice tone="out" role="alert">
                  Couldn&apos;t save. Try again.
                </Notice>
              )}
            </div>
            <DialogActions>
              <DialogClose asChild>
                <Button variant="secondary">No</Button>
              </DialogClose>
              {save.data?.on ? (
                <Button
                  onClick={() => {
                    setAsk(false)
                    picker.open()
                  }}
                >
                  Choose the file
                </Button>
              ) : (
                <Button loading={save.isPending} onClick={() => save.mutate(true)}>
                  Yes, keep it
                </Button>
              )}
            </DialogActions>
          </DialogContent>
        )}
      </Dialog>
    </SheetSection>
  )
}

/** The consent text without its own question: the dialog's title already asks "Keep watch data?". */
export function consentBody(text: string | undefined): string {
  return (text ?? '').replace(/^Keep watch data\?\s*/, '')
}
