// Profile › Notifications: tomorrow's workout the evening before (channel, time, time zone, picture cards), the email
// address in its five states, and the two Telegram switches. Every change is optimistic and rolls
// back; the full address is never shown back, only its masked form; the email row
// has the same parts in every state.
import {
  Badge,
  Button,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  ErrorState,
  Facts,
  Field,
  Input,
  Notice,
  RadioGroup,
  Select,
  SheetSection,
  Skeleton,
  Switch,
  type ApiError,
} from '@homehub/sdk'
import { useRef, useState, type ReactNode, type Ref } from 'react'
import { focusQuietly } from './blocks'
import { EditSkeleton, Held } from './held'
import { useEmailAsk, useEmailCode, useEmailRemove, useNotify, useNotifyEmail, useSaveNotify } from './hooks'
import type { CardsMode, EmailState, Notify, NotifyIn, PreviewChannel } from './types'

/** The bot's six zones (`bot/render_preview.ZONES`): all within 3 hours of Vilnius. */
export const ZONES: { name: string; tz: string }[] = [
  { name: 'Vilnius', tz: 'Europe/Vilnius' },
  { name: 'Helsinki', tz: 'Europe/Helsinki' },
  { name: 'Berlin', tz: 'Europe/Berlin' },
  { name: 'Oslo', tz: 'Europe/Oslo' },
  { name: 'London', tz: 'Europe/London' },
  { name: 'Dublin', tz: 'Europe/Dublin' },
]

/** 06:00 to 22:00 in 15-minute steps (`services/notify.parse_time`). */
export const TIMES: string[] = Array.from({ length: (22 - 6) * 4 + 1 }, (_, i) => {
  const m = 6 * 60 + i * 15
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
})

const CHANNELS: { value: PreviewChannel; label: string }[] = [
  { value: 'off', label: 'Off' },
  { value: 'telegram', label: 'Telegram' },
  { value: 'email', label: 'Email' },
  { value: 'both', label: 'Telegram and email' },
]

/** The bot's `CARD_WORDS`. */
export const CARD_WORDS: Record<CardsMode, string> = { new: 'for exercises that are new to you', all: 'for every exercise', none: 'none' }

/** The device's own zone, when the browser says. */
export function deviceZone(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null
  } catch {
    return null
  }
}

/** The city of an IANA name: "Riga", "New York". */
function city(tz: string): string {
  return ZONES.find((z) => z.tz === tz)?.name ?? (tz.split('/').pop() ?? tz).replace(/_/g, ' ')
}

/** "Vilnius time", "Riga time" (the city of an IANA name). */
export function zoneWords(tz: string | null, fallback: string): string {
  return `${city(tz ?? fallback)} time`
}

/** "In Telegram at 18:00" / "Off". */
export function channelWords(n: Pick<Notify, 'preview' | 'preview_time'>): string {
  const where = { off: null, telegram: 'In Telegram', email: 'By email', both: 'In Telegram and by email' }[n.preview]
  return where ? `${where} at ${n.preview_time}` : 'Off'
}

/** What a refused change says (the old value is already back). */
export function notifyError(e: ApiError | null): string {
  const code = (e?.detail as { code?: string } | undefined)?.code
  const why: Record<string, string> = {
    far_zone: 'Only zones near Vilnius for now.',
    bad_zone: 'That time zone is not known here.',
    no_telegram: 'Link your Telegram first.',
    no_email: 'Prove an email address first.',
    bad_time: 'Pick a time from 06:00 to 22:00.',
  }
  return `${(code && why[code]) || "Couldn't save."} Changed back.`
}

/** The email row's words per state: the badge beside the address and the help under it. */
const EMAIL_ROW: Record<EmailState, { badge: ReactNode; help: string }> = {
  none: { badge: null, help: "Tomorrow's workout by email as well, if you like." },
  asked: { badge: <Badge state="waiting">Waiting for approval</Badge>, help: 'The owner approves it before anything is mailed.' },
  approved: { badge: <Badge icon="pencil">Enter the code</Badge>, help: 'The bot mailed you a 6-digit code.' },
  active: { badge: <Badge state="ok">Active</Badge>, help: 'Pick Email or both under Edit.' },
  stopped: { badge: <Badge icon="minus">Stopped</Badge>, help: 'Mail to this address did not arrive.' },
}

/** Profile's Notifications section: one part of the profile sheet. */
export function NotifyCard() {
  const notify = useNotify()
  const save = useSaveNotify()
  const edit = useRef<HTMLButtonElement>(null)
  const n = notify.data
  const change = (b: NotifyIn) =>
    save.mutate(b, {
      // M6: focus on the control that was changed back.
      onError: () => requestAnimationFrame(() => focusQuietly(edit.current)),
    })
  return (
    <SheetSection
      title="Notifications"
      data-testid="card-notify"
      data-block=""
      action={n ? <NotifyDialog n={n} buttonRef={edit} onSave={change} /> : notify.isError ? undefined : <EditSkeleton />}
    >
      <Held name="card-notify" content={!!n}>
        {n ? (
          <NotifyBody n={n} change={change} error={save.isError ? notifyError(save.error) : null} />
        ) : notify.isError ? (
          <ErrorState title="Couldn't load your notifications." onRetry={() => void notify.refetch()} />
        ) : (
          <NotifySkeleton />
        )}
      </Held>
    </SheetSection>
  )
}

function NotifySkeleton() {
  return (
    <div className="flex flex-col gap-4" aria-busy="true" aria-label="Loading your notifications">
      {[0, 1, 2].map((i) => (
        <div key={i} className="flex flex-col gap-1.5" data-skeleton="">
          <Skeleton className="h-4 w-32" />
          <Skeleton className={i === 1 ? 'h-5 w-40' : 'h-5 w-56'} />
        </div>
      ))}
    </div>
  )
}

function NotifyBody({ n, change, error }: { n: Notify; change: (b: NotifyIn) => void; error: string | null }) {
  const linked = n.telegram.linked
  const telegramOn = n.preview === 'telegram' || n.preview === 'both'
  const hint = !linked ? 'Link your Telegram (below) to get it there.' : telegramOn && !n.telegram.can_dm ? 'The bot can’t message you yet: open it in Telegram and press Start.' : ''
  const firstLink = 'Link your Telegram first.'
  return (
    <div className="flex flex-col gap-4">
      {error && <Notice tone="out">{error}</Notice>}
      {/* One column with the labels beside the values from md: the email row has the same width in
          every state, so its height does not change with the state. */}
      <Facts
        items={[
          {
            label: "Tomorrow's workout",
            value: (
              <div className="flex flex-col gap-1" data-testid="notify-preview">
                <span data-testid="notify-channel">{channelWords(n)}</span>
                <span className="text-meta text-fg-2">
                  The evening before a training day; nothing on rest days. {zoneWords(n.tz, n.tz_default)}, with picture cards {CARD_WORDS[n.cards]}.
                </span>
                <span className="text-meta text-fg-2 empty:hidden" data-testid="notify-hint">
                  {hint}
                </span>
              </div>
            ),
          },
          { label: 'Email', value: <EmailRow n={n} /> },
        ]}
      />
      <div className="flex flex-col gap-2" data-testid="notify-telegram">
        <Switch
          checked={n.recap}
          disabled={!linked}
          label="Monday recap"
          description={linked ? 'Last week in a few lines.' : firstLink}
          onChange={(e) => change({ recap: e.target.checked })}
        />
        <Switch
          checked={n.ask_effort}
          disabled={!linked}
          label="Ask how hard a session was"
          description={linked ? 'One question after a session.' : firstLink}
          onChange={(e) => change({ ask_effort: e.target.checked })}
        />
      </div>
    </div>
  )
}

/* ------------------------------------------------------------ the edit dialog */

/** Edit: the choices in a dialog (no inputs at rest). Save closes it and the section shows
 *  the new values at once; a refused change comes back with its reason. */
function NotifyDialog({ n, buttonRef, onSave }: { n: Notify; buttonRef: Ref<HTMLButtonElement>; onSave: (b: NotifyIn) => void }) {
  const [open, setOpen] = useState(false)
  const device = deviceZone()
  const [channel, setChannel] = useState<PreviewChannel>(n.preview)
  const [time, setTime] = useState(n.preview_time)
  const [tz, setTz] = useState(n.tz ?? n.tz_default)
  const [cards, setCards] = useState<CardsMode>(n.cards)
  const reset = () => {
    setChannel(n.preview)
    setTime(n.preview_time)
    setTz(n.tz ?? n.tz_default)
    setCards(n.cards)
  }
  const mail = n.email.state === 'active' ? null : 'Needs a proved email address (below).'
  const tg = n.telegram.linked ? null : 'Needs your Telegram linked (below).'
  const zones = [...ZONES]
  for (const extra of [tz, device]) if (extra && !zones.some((z) => z.tz === extra)) zones.push({ name: city(extra), tz: extra })
  const submit = () => {
    const b: NotifyIn = {}
    if (channel !== n.preview) b.preview = channel
    if (time !== n.preview_time) b.preview_time = time
    const nextTz = tz === n.tz_default ? null : tz
    if (nextTz !== n.tz) b.tz = nextTz
    if (cards !== n.cards) b.cards = cards
    setOpen(false)
    if (Object.keys(b).length) onSave(b)
  }
  return (
    <>
      <Button
        ref={buttonRef}
        size="sm"
        variant="secondary"
        onClick={() => {
          reset()
          setOpen(true)
        }}
      >
        Edit
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        {open && (
          <DialogContent title="Tomorrow's workout" description="The evening before a training day, at your time. Nothing on rest days, nothing after 23:30.">
            <form
              className="flex flex-col gap-5"
              onSubmit={(e) => {
                e.preventDefault()
                submit()
              }}
            >
              <Field label="Send it">
                <RadioGroup
                  value={channel}
                  onValueChange={(v) => setChannel(v as PreviewChannel)}
                  options={CHANNELS.map((c) => {
                    const why = c.value === 'off' ? null : c.value === 'telegram' ? tg : c.value === 'email' ? mail : (tg ?? mail)
                    return { value: c.value, label: c.label, disabled: !!why, description: why ?? undefined }
                  })}
                />
              </Field>
              <Field label="At">
                <Select value={time} onValueChange={setTime} options={TIMES.map((t) => ({ value: t, label: t }))} />
              </Field>
              <Field label="Time zone" hint="Only zones within 3 hours of Vilnius for now.">
                <Select value={tz} onValueChange={setTz} options={zones.map((z) => ({ value: z.tz, label: z.name }))} />
              </Field>
              {device && device !== tz && (
                <div className="-mt-3">
                  <Button size="sm" variant="ghost" onClick={() => setTz(device)}>
                    Use this device&apos;s ({device.replace(/_/g, ' ')})
                  </Button>
                </div>
              )}
              <Field label="Picture cards in Telegram">
                <RadioGroup
                  value={cards}
                  onValueChange={(v) => setCards(v as CardsMode)}
                  options={(['new', 'all', 'none'] as const).map((c) => ({ value: c, label: c === 'none' ? 'None' : `${CARD_WORDS[c][0]?.toUpperCase()}${CARD_WORDS[c].slice(1)}` }))}
                />
              </Field>
              <DialogActions>
                <DialogClose asChild>
                  <Button variant="ghost">Cancel</Button>
                </DialogClose>
                <Button type="submit">Save</Button>
              </DialogActions>
            </form>
          </DialogContent>
        )}
      </Dialog>
    </>
  )
}

/* -------------------------------------------------------------- the email row */

/** The same four parts in every state: the address line, one help line, the actions, the alert line. */
function EmailRow({ n }: { n: Notify }) {
  const email = useNotifyEmail()
  const remove = useEmailRemove()
  const [confirm, setConfirm] = useState(false)
  const [dialog, setDialog] = useState<'address' | 'code' | null>(null)
  const removeBtn = useRef<HTMLButtonElement>(null)
  const actionsRef = useRef<HTMLDivElement>(null)
  const removed = useRef(false)
  const e = n.email
  const row = EMAIL_ROW[e.state]
  const available = email.data?.available ?? false
  const linked = n.telegram.linked
  const help = e.state === 'none' ? (!email.data ? '' : !available ? 'Email is not switched on for this bot yet.' : !linked ? 'Email needs your Telegram linked first.' : row.help) : row.help
  const canAdd = available && linked
  const actions: ReactNode[] = []
  if (e.state === 'none' && canAdd)
    actions.push(
      <Button key="add" variant="secondary" onClick={() => setDialog('address')}>
        Add an address
      </Button>,
    )
  if (e.state === 'approved')
    actions.push(
      <Button key="code" variant="secondary" onClick={() => setDialog('code')}>
        Enter the code
      </Button>,
    )
  if (e.state === 'stopped' && canAdd)
    actions.push(
      <Button key="new" variant="secondary" onClick={() => setDialog('address')}>
        New address
      </Button>,
    )
  if (e.state !== 'none')
    actions.push(
      <Button key="remove" ref={removeBtn} variant="ghost" onClick={() => setConfirm(true)}>
        Remove my address
      </Button>,
    )
  return (
    <div className="flex flex-col gap-1" data-testid="notify-email">
      <p className="flex min-h-6 flex-wrap items-center gap-x-2 gap-y-1" data-testid="email-line">
        {e.masked ? <span className="tabular-nums text-fg">{e.masked}</span> : <span className="text-fg-2">No address</span>}
        {row.badge}
      </p>
      {/* Two lines' room on a phone, where the longest help wraps. */}
      <p className="min-h-4.5 text-meta text-fg-2 max-md:min-h-9" data-testid="email-help">
        {help}
      </p>
      {/* Every one of the five states has a button; with none to offer the row takes no room. */}
      <div ref={actionsRef} className="flex min-h-11 flex-wrap items-center gap-x-2 gap-y-2 empty:hidden" data-testid="email-actions">
        {actions}
      </div>
      {/* The alert takes room only when it shows (no reserved heights on Profile but the group's). */}
      <div className="empty:hidden" data-testid="email-alert">
        {remove.isError && <Notice tone="out">Couldn&apos;t save. Changed back.</Notice>}
      </div>
      <Dialog open={confirm} onOpenChange={setConfirm}>
        <DialogContent
          size="sm"
          title="Remove your email address?"
          description="Nothing more is mailed to it. A new address needs the owner's approval and a code again."
          onCloseAutoFocus={(ev) => {
            if (!removed.current) return
            // "Remove my address" is gone with the address: focus goes to what the row shows now.
            removed.current = false
            ev.preventDefault()
            focusQuietly(actionsRef.current?.querySelector('button') ?? actionsRef.current?.closest<HTMLElement>('[data-block]')?.querySelector('button'))
          }}
        >
          <DialogActions>
            <DialogClose asChild>
              <Button variant="ghost">Cancel</Button>
            </DialogClose>
            <Button
              variant="danger"
              onClick={() => {
                removed.current = true
                setConfirm(false)
                remove.mutate(undefined, { onError: () => requestAnimationFrame(() => focusQuietly(removeBtn.current)) })
              }}
            >
              Remove
            </Button>
          </DialogActions>
        </DialogContent>
      </Dialog>
      {dialog === 'address' && <AddressDialog onClose={() => setDialog(null)} consent={email.data?.consent.text ?? ''} version={email.data?.consent.version ?? ''} />}
      {dialog === 'code' && <CodeDialog onClose={() => setDialog(null)} />}
    </div>
  )
}

function apiMessage(err: ApiError | null, words: Record<string, string>, fallback: string): string | null {
  if (!err) return null
  const code = (err.detail as { code?: string } | undefined)?.code
  if (code && words[code]) return words[code]
  if (err.status === 0) return 'Could not reach the server. Try again.'
  return fallback
}

/** The email text to agree to, then the address. Saved only after the server checks it; the
 *  field is gone when the dialog closes, so the address is never shown back. */
function AddressDialog({ onClose, consent, version }: { onClose: () => void; consent: string; version: string }) {
  const ask = useEmailAsk()
  const [address, setAddress] = useState('')
  const error = apiMessage(
    ask.error,
    {
      bad_address: 'Not an email address (for example name@example.com).',
      in_use: 'That address is in use.',
      too_many: 'Three addresses a day at most. Try again tomorrow.',
      no_telegram: 'Email needs your Telegram linked first.',
      mail_off: 'Email is not switched on for this bot yet.',
      old_consent: 'The email text changed. Close this and open it again.',
      locked: 'Email cannot be saved right now. Try again later.',
    },
    "Couldn't save the address. Try again.",
  )
  const submit = () => address.trim() && ask.mutate({ address: address.trim(), version }, { onSuccess: onClose })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title="Tomorrow's workout by email">
        <form
          className="flex flex-col gap-4"
          noValidate
          onSubmit={(ev) => {
            ev.preventDefault()
            submit()
          }}
        >
          <p className="text-meta whitespace-pre-line text-fg-2" data-testid="email-consent">
            {consent}
          </p>
          <Field label="Email address" error={error}>
            <Input type="email" value={address} onChange={(ev) => setAddress(ev.target.value)} autoComplete="email" maxLength={254} />
          </Field>
          <DialogActions>
            <DialogClose asChild>
              <Button variant="ghost">Cancel</Button>
            </DialogClose>
            <Button type="submit" disabled={!address.trim()} loading={ask.isPending}>
              I agree, save it
            </Button>
          </DialogActions>
        </form>
      </DialogContent>
    </Dialog>
  )
}

/** The 6-digit code from the mail; "Send a new code" when it expired or five were wrong. */
function CodeDialog({ onClose }: { onClose: () => void }) {
  const { confirm, again } = useEmailCode()
  const [code, setCode] = useState('')
  const error = apiMessage(
    confirm.error ?? again.error,
    {
      code_wrong: 'That code is not right.',
      code_expired: 'That code has expired: send a new one.',
      code_tries: 'Five wrong codes: send a new one.',
      too_many: 'Three codes a day at most. Try again tomorrow.',
      conflict: 'No code is waiting. Send a new one.',
    },
    "Couldn't check the code. Try again.",
  )
  const digits = code.replace(/\D/g, '')
  const submit = () => digits.length === 6 && confirm.mutate(digits, { onSuccess: onClose })
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent size="sm" title="Enter the code" description="The bot mailed a 6-digit code to your address. It works for 30 minutes.">
        <form
          className="flex flex-col gap-3"
          noValidate
          onSubmit={(ev) => {
            ev.preventDefault()
            submit()
          }}
        >
          <Field label="Code" error={error} hint={again.isSuccess && !confirm.error ? 'A new code is on its way.' : undefined}>
            <Input value={code} onChange={(ev) => setCode(ev.target.value)} inputMode="numeric" autoComplete="one-time-code" maxLength={9} />
          </Field>
          <div>
            <Button size="sm" variant="ghost" loading={again.isPending} onClick={() => again.mutate()}>
              Send a new code
            </Button>
          </div>
          <DialogActions>
            <DialogClose asChild>
              <Button variant="ghost">Cancel</Button>
            </DialogClose>
            <Button type="submit" disabled={digits.length !== 6} loading={confirm.isPending}>
              Confirm
            </Button>
          </DialogActions>
        </form>
      </DialogContent>
    </Dialog>
  )
}
