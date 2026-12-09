// A note in the journal: the text (required) and an optional day; about one company
// when opened from it. `POST /notes`. A note never moves a number.
import { DateField, Field, Textarea } from '@homehub/sdk'
import { useRef, useState } from 'react'
import { AFTER_RECORD, useWrite } from '../api'
import { useAnnounce } from '../blocks'
import type { CompanyRef } from '../types'
import { CancelButton, FormDialog, SaveButton, fieldError, focusFirstError, saveError } from './form'

type NoteBody = { text: string; company_id?: number; day?: string }

/** Add a note to the journal (optionally about one company). */
export function NoteDialog({ open, onOpenChange, company }: { open: boolean; onOpenChange: (open: boolean) => void; company?: CompanyRef | null }) {
  const announce = useAnnounce()
  const [text, setText] = useState('')
  const [date, setDate] = useState('')
  const [error, setError] = useState<string | null>(null)
  const content = useRef<HTMLDivElement | null>(null)
  const write = useWrite<NoteBody>('POST', '/notes', AFTER_RECORD)

  const change = (next: boolean) => {
    if (!next) {
      setText('')
      setDate('')
      setError(null)
      write.reset()
    }
    onOpenChange(next)
  }

  const submit = () => {
    if (!text.trim()) {
      setError('Write the note.')
      focusFirstError(content)
      return
    }
    setError(null)
    const body: NoteBody = { text: text.trim() }
    if (company) body.company_id = company.id
    if (date) body.day = date
    write.mutate(body, {
      onSuccess: () => {
        announce('Note added')
        change(false)
      },
    })
  }

  return (
    <FormDialog
      open={open}
      onOpenChange={change}
      title={company ? `Add a note: ${company.symbol}` : 'Add a note'}
      onSubmit={submit}
      testId="note-dialog"
      error={saveError(write.error)}
      actions={
        <>
          <CancelButton />
          <SaveButton saving={write.isPending}>Add note</SaveButton>
        </>
      }
    >
      <div ref={content} className="flex flex-col gap-4">
        <Field label="Note" error={error ?? fieldError(write.error, 'text')}>
          <Textarea value={text} onChange={(e) => setText(e.target.value)} />
        </Field>
        <DateField label="Day" optional hint="Leave it empty for today." value={date} onValueChange={setDate} error={fieldError(write.error, 'day')} />
      </div>
    </FormDialog>
  )
}
