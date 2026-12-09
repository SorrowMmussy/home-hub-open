// Write or edit the thesis: three texts (the thesis, the fear, management).
// Saving keeps every version and adds a new one, sent with the version the owner was shown (a newer
// one answers 409, and the dialog says it changed meanwhile).
import { Field, Textarea } from '@homehub/sdk'
import { useRef, useState } from 'react'
import { useWrite } from '../api'
import { useAnnounce } from '../blocks'
import type { Thesis } from '../types'
import { CancelButton, FormDialog, SaveButton, fieldError, focusFirstError, saveError, useOpenKey } from './form'

type Body = { thesis: string; fear_narrative: string; management_note: string; version_no: number | null }

type Props = {
  open: boolean
  onOpenChange: (open: boolean) => void
  companyId: number
  symbol: string
  thesis: Thesis | null
}

function EditThesis({ open, onOpenChange, companyId, symbol, thesis }: Props) {
  const root = useRef<HTMLDivElement | null>(null)
  const [text, setText] = useState(thesis?.thesis ?? '')
  const [fear, setFear] = useState(thesis?.fear_narrative ?? '')
  const [management, setManagement] = useState(thesis?.management_note ?? '')
  const [tried, setTried] = useState(false)
  const save = useWrite<Body>('PUT', `/companies/${companyId}/thesis`, ['/companies', '/journal'])
  const announce = useAnnounce()

  const thesisError = tried && !text.trim() ? 'Write the thesis: why the company is worth more than its price.' : fieldError(save.error, 'thesis')

  const submit = () => {
    setTried(true)
    if (!text.trim()) {
      focusFirstError(root)
      return
    }
    // the store keeps every version: an unchanged thesis adds none
    const same = thesis && text.trim() === thesis.thesis.trim() && fear.trim() === thesis.fear_narrative.trim() && management.trim() === thesis.management_note.trim()
    if (same) {
      announce('Nothing changed, so no new version')
      onOpenChange(false)
      return
    }
    save.mutate(
      { thesis: text.trim(), fear_narrative: fear.trim(), management_note: management.trim(), version_no: thesis?.version_no ?? null },
      {
        onSuccess: () => {
          announce(thesis ? 'Thesis saved as a new version' : 'Thesis saved')
          onOpenChange(false)
        },
      },
    )
  }

  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      title={thesis ? `Edit the thesis for ${symbol}` : `Write the thesis for ${symbol}`}
      description={thesis ? `Saving keeps version ${thesis.version_no} and adds a new one.` : undefined}
      onSubmit={submit}
      size="lg"
      testId="edit-thesis-dialog"
      error={saveError(save.error)}
      actions={
        <>
          <CancelButton />
          <SaveButton saving={save.isPending}>Save the thesis</SaveButton>
        </>
      }
    >
      <div ref={root} className="flex flex-col gap-4">
        <Field label="Thesis" error={thesisError} hint="Why the company is worth more than its price.">
          <Textarea rows={4} value={text} onChange={(e) => setText(e.target.value)} />
        </Field>
        <Field label="The fear, and why it is overblown" error={fieldError(save.error, 'fear_narrative')} optional>
          <Textarea value={fear} onChange={(e) => setFear(e.target.value)} />
        </Field>
        <Field label="Management" error={fieldError(save.error, 'management_note')} optional>
          <Textarea value={management} onChange={(e) => setManagement(e.target.value)} />
        </Field>
      </div>
    </FormDialog>
  )
}

/** Write the first thesis of a company, or edit it as a new version. */
export function EditThesisDialog(props: Props) {
  const key = useOpenKey(props.open)
  return <EditThesis key={key} {...props} />
}
