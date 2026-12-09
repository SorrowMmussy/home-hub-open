// Resolve a thesis check: the stories behind it, then three answers: Thesis
// intact, Something changed (continues to Change an input), Thesis broken (a second step in the same
// dialog asks again: "This raises a sell signal for HLDS."). The note is required. A broken thesis
// raises the sell signal; the owner still records the sale.
import { Button, Field, MetaList, Notice, RadioGroup, Row, Rows, Textarea, type RadioOption } from '@homehub/sdk'
import { useRef, useState } from 'react'
import { useWrite } from '../api'
import { useAnnounce } from '../blocks'
import { day } from '../format'
import type { FlagRow } from '../types'
import { plain } from '../words'
import { CancelButton, FormDialog, SaveButton, fieldError, focusFirstError, saveError, useOpenKey } from './form'

export type Outcome = 'intact' | 'changed' | 'broken'
type Body = { outcome: Outcome; note: string }

const TOUCH = ['/companies', '/flags', '/proposals', '/holdings', '/summary', '/candidates', '/watchlist']

const OPTIONS: RadioOption[] = [
  { value: 'intact', label: 'Thesis intact' },
  { value: 'changed', label: 'Something changed', description: 'Then change an input of the fair value.' },
  { value: 'broken', label: 'Thesis broken', description: 'This raises a sell signal.' },
]

const SEVERITY: Record<string, string> = { major: 'Major', minor: 'Minor' }

/** "Guidance cut" from the backend's "guidance cut". */
function sentenceCase(text: string): string {
  const t = plain(text)
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : t
}

type Props = {
  open: boolean
  onOpenChange: (open: boolean) => void
  flag: FlagRow | null
  symbol: string
  /** "Something changed" continues to Change an input. */
  onChangeInput?: () => void
}

function ThesisCheck({ open, onOpenChange, flag, symbol, onChangeInput }: Props) {
  const root = useRef<HTMLDivElement | null>(null)
  const [outcome, setOutcome] = useState<Outcome | null>(null)
  const [note, setNote] = useState('')
  const [tried, setTried] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const save = useWrite<Body>('POST', `/flags/${flag?.id ?? 0}/resolve`, TOUCH)
  const announce = useAnnounce()

  const outcomeError = tried && !outcome ? 'Choose what the news means for the thesis.' : null
  const noteError = tried && !note.trim() ? 'Write a note: what you read and why you decided so.' : fieldError(save.error, 'note')

  const send = (o: Outcome) =>
    save.mutate(
      { outcome: o, note: note.trim() },
      {
        onSuccess: () => {
          announce(o === 'broken' ? 'Thesis broken: sell signal raised' : 'Thesis check resolved')
          onOpenChange(false)
          if (o === 'changed') onChangeInput?.()
        },
      },
    )

  const submit = () => {
    setTried(true)
    if (!flag || !outcome || !note.trim()) {
      focusFirstError(root)
      return
    }
    if (outcome === 'broken' && !confirm) {
      setConfirm(true)
      return
    }
    send(outcome)
  }

  return (
    <FormDialog
      open={open && flag !== null}
      onOpenChange={onOpenChange}
      title={`Resolve the thesis check: ${symbol}`}
      step={confirm ? 'Step 2 of 2' : outcome === 'broken' ? 'Step 1 of 2' : undefined}
      onSubmit={submit}
      testId="thesis-check-dialog"
      error={saveError(save.error)}
      back={
        confirm ? (
          <Button
            variant="ghost"
            onClick={() => {
              save.reset()
              setConfirm(false)
            }}
          >
            Back
          </Button>
        ) : undefined
      }
      actions={
        confirm ? (
          <>
            <CancelButton />
            <SaveButton saving={save.isPending} variant="danger" testId="thesis-check-save">
              Thesis broken: raise the sell signal
            </SaveButton>
          </>
        ) : (
          <>
            <CancelButton />
            <SaveButton saving={save.isPending} testId="thesis-check-save">
              {outcome === 'changed' ? 'Save and change an input' : outcome === 'broken' ? 'Continue' : 'Save answer'}
            </SaveButton>
          </>
        )
      }
    >
      {confirm ? (
        <Notice tone="warn" title={`This raises a sell signal for ${symbol}.`} data-testid="thesis-break-step">
          The note goes into the journal. You still record the sale yourself.
        </Notice>
      ) : (
        <div ref={root} className="flex flex-col gap-4">
          {flag ? (
            <div className="flex flex-col gap-1">
              <MetaList items={[sentenceCase(flag.label), SEVERITY[flag.severity] ?? sentenceCase(flag.severity), flag.opened_at ? `Opened ${day(flag.opened_at)}` : null]} />
              {flag.stories.length === 0 ? (
                <p className="text-body text-fg-2">No story is linked: it came from a filing.</p>
              ) : (
                <Rows aria-label="The stories behind it">
                  {flag.stories.map((s) => (
                    <Row key={s.id} href={s.url} external title={s.title} description={day(s.published_at)} />
                  ))}
                </Rows>
              )}
            </div>
          ) : null}
          <Field label="What does it mean for the thesis?" error={outcomeError}>
            <RadioGroup options={OPTIONS} value={outcome} onValueChange={(v) => setOutcome(v as Outcome)} data-testid="thesis-outcome" />
          </Field>
          <Field label="Note" error={noteError} hint="What you read, and why you decided so. It goes into the journal.">
            <Textarea value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
        </div>
      )}
    </FormDialog>
  )
}

/** Resolve an open thesis check of a company. */
export function ThesisCheckDialog(props: Props) {
  const key = useOpenKey(props.open, props.flag?.id)
  return <ThesisCheck key={key} {...props} />
}
