// The whole morning on one screen: "What's today's one thing?", up to two extras, an optional "when",
// one button. Yesterday's unfinished things and the inbox are one-tap picks. Nothing else is asked.
import { Button, Chip, ChipGroup, Field, IconButton, Input, Notice, useIsTouch } from '@homehub/sdk'
import { useEffect, useRef, useState } from 'react'
import { morningApi, useAction, type Today } from './api'
import { useDraft } from './blocks'
import { MAX_SLOTS, WHEN_CHIPS, isFull, isPicked, planOf, slotsOf, suggestionGroups, toggleSuggestion, type Slot } from './lib'

const ONE_THING = 'one-thing'
const EXTRA_LABELS = ['Second thing for today', 'Third thing for today']
/** The chip that opens a line for a "when" in the person's own words. */
const OTHER = 'other'

type Props = {
  t: Today
  onSaved: () => void
  /** Given while a saved plan is being changed: leaves it as it was. */
  onCancel?: () => void
}

export function OneThingForm({ t, onSaved, onCancel }: Props) {
  const touch = useIsTouch()
  // Its own action: a failed save shows here, and the button's spinner is this save's alone.
  const { run, busy, error } = useAction()
  const planned = t.mits.length > 0
  // What is typed before the first save is kept for the person, so a closed tab loses nothing.
  const [draft, setDraft, clearDraft] = useDraft(`one-thing:${t.date}`, '')
  const [slots, setSlots] = useState<Slot[]>(() => slotsOf(t, draft))
  const [when, setWhen] = useState(t.day?.when ?? '')
  // "Other" opens one line for the person's own words; a saved "when" that is no chip shows there.
  const [ownWords, setOwnWords] = useState(() => when !== '' && !WHEN_CHIPS.includes(when))
  const whenInput = useRef<HTMLInputElement>(null)
  const focusWhen = useRef(false)
  const [missing, setMissing] = useState(false)
  const focusLast = useRef(false)
  const groups = suggestionGroups(t.suggestions)
  const full = isFull(slots)

  useEffect(() => {
    if (!focusLast.current) return
    focusLast.current = false
    document.getElementById(`extra-${slots.length - 1}`)?.focus()
  }, [slots.length])

  useEffect(() => {
    if (!ownWords || !focusWhen.current) return
    focusWhen.current = false
    whenInput.current?.focus()
  }, [ownWords])

  const pickWhen = (value: string | null) => {
    focusWhen.current = value === OTHER
    setOwnWords(value === OTHER)
    setWhen(value === null || value === OTHER ? '' : value)
  }

  const setTitle = (at: number, title: string) => {
    setSlots((now) => now.map((slot, i) => (i === at ? { ...slot, title } : slot)))
    if (at === 0) {
      setMissing(false)
      if (!planned) setDraft(title)
    }
  }

  async function save(e: React.FormEvent) {
    e.preventDefault()
    const plan = planOf(slots, when)
    if (!plan) {
      // The one required answer: say what is missing and put the cursor there.
      setMissing(true)
      document.getElementById(ONE_THING)?.focus()
      return
    }
    if (!(await run(() => morningApi.savePlan(t.date, plan)))) return
    clearDraft()
    onSaved()
  }

  return (
    <form onSubmit={save} noValidate className="flex flex-col gap-6" aria-labelledby="one-thing-question">
      <div className="flex flex-col gap-3">
        <h3 id="one-thing-question" className="text-title">
          What’s today’s one thing?
        </h3>
        <Field id={ONE_THING} label="Today’s one thing" labelHidden error={missing ? 'Write one thing to go on.' : undefined}>
          <Input
            // Typing is the only way forward when there is nothing to tap; on touch with picks on
            // screen the keyboard stays down until the person asks for it.
            autoFocus={!touch || t.suggestions.length === 0}
            value={slots[0]?.title ?? ''}
            maxLength={200}
            placeholder="The thing that would make today a win"
            onChange={(e) => setTitle(0, e.target.value)}
          />
        </Field>
        {groups.map((group) => (
          <Field key={group.label} label={group.label}>
            <ChipGroup>
              {group.items.map((s) => {
                const picked = isPicked(slots, s)
                return (
                  <Chip
                    key={s.item_id}
                    pressed={picked}
                    disabled={full && !picked}
                    reason="Three things is the most for one day."
                    onPressedChange={() => {
                      setMissing(false)
                      setSlots((now) => toggleSuggestion(now, s))
                    }}
                    className="max-w-full shrink"
                  >
                    <span className="truncate">{s.title}</span>
                  </Chip>
                )
              })}
            </ChipGroup>
          </Field>
        ))}
      </div>

      {(slots.length > 1 || slots.length < MAX_SLOTS) && (
        <div className="flex flex-col items-start gap-3">
          {slots.slice(1).map((slot, i) => (
            <Field key={i} id={`extra-${i + 1}`} label={EXTRA_LABELS[i]} labelHidden className="w-full">
              <div className="flex gap-2">
                <Input value={slot.title} maxLength={200} placeholder="Also today" onChange={(e) => setTitle(i + 1, e.target.value)} />
                <IconButton icon="x" label={`Remove ${slot.title.trim() || 'this one'}`} onClick={() => setSlots((now) => now.filter((_, at) => at !== i + 1))} />
              </div>
            </Field>
          ))}
          {slots.length < MAX_SLOTS && (
            <Button
              variant="ghost"
              size="sm"
              icon="plus"
              onClick={() => {
                focusLast.current = true
                setSlots((now) => [...now, { title: '' }])
              }}
            >
              Add another
            </Button>
          )}
        </div>
      )}

      <div className="flex flex-col gap-3">
        <Field label="When?" optional>
          <ChipGroup type="single" clearable label="When?" value={ownWords ? OTHER : WHEN_CHIPS.includes(when) ? when : null} onValueChange={pickWhen}>
            {WHEN_CHIPS.map((w) => (
              <Chip key={w} value={w}>
                {w}
              </Chip>
            ))}
            <Chip value={OTHER}>Other</Chip>
          </ChipGroup>
        </Field>
        {ownWords && (
          <Field id="when" label="When, in your own words" labelHidden>
            <Input ref={whenInput} value={when} maxLength={200} placeholder="9:00, at my desk" onChange={(e) => setWhen(e.target.value)} />
          </Field>
        )}
      </div>

      {error && (
        <Notice tone="warn" role="alert">
          {error}
        </Notice>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" loading={busy}>
          {planned ? 'Save' : 'Start the day'}
        </Button>
        {onCancel && (
          <Button variant="secondary" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  )
}
