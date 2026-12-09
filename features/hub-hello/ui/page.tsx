// The widget's page at /hello: a box to add a note and the list of notes.
// Build screens from the kit (`@homehub/sdk`); `/kit` in the running Hub shows every part.
import { Button, EmptyState, ErrorState, Field, Input, Page, Row, Rows, Sheet, SheetSection, SkeletonRows } from '@homehub/sdk'
import { useState, type FormEvent } from 'react'
import { useAddNote, useNotes } from './api'

export default function HelloPage() {
  const notes = useNotes()
  const add = useAddNote()
  const [text, setText] = useState('')

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!text.trim()) return
    add.mutate({ text }, { onSuccess: () => setText('') })
  }

  return (
    <Page title="Hello" subtitle="Short notes only you can see." width="narrow">
      <Sheet>
        <SheetSection>
          <form onSubmit={submit} className="flex items-end gap-2">
            <Field label="New note" className="flex-1" error={add.isError ? "Couldn't save the note." : undefined}>
              <Input value={text} maxLength={200} onChange={(e) => setText(e.target.value)} />
            </Field>
            <Button type="submit" loading={add.isPending}>
              Add
            </Button>
          </form>
        </SheetSection>
        <SheetSection title="Notes">
          {notes.isPending ? (
            <SkeletonRows />
          ) : notes.isError ? (
            <ErrorState title="Couldn't load your notes" onRetry={() => void notes.refetch()} />
          ) : notes.data.length === 0 ? (
            <EmptyState title="No notes yet" body="Write one above." />
          ) : (
            <Rows>
              {notes.data.map((note) => (
                <Row key={note.id} title={note.text} />
              ))}
            </Rows>
          )}
        </SheetSection>
      </Sheet>
    </Page>
  )
}
