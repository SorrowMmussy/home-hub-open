// The Home widget: the three newest notes. The core draws the card and its title; the kit's
// `Widget` draws loading, error and empty. index.tsx loads this file lazily, so keep it out of
// every static import: then it stays out of the main bundle.
import { Calm, Row, Rows, Widget } from '@homehub/sdk'
import { useNotes } from './api'

export default function HelloPanel() {
  const notes = useNotes()
  const shown = notes.data?.slice(0, 3) ?? []
  return (
    <Calm>
      <Widget
        loading={notes.isPending}
        error={notes.isError ? { title: "Couldn't load your notes", onRetry: () => void notes.refetch() } : undefined}
        empty={notes.data?.length === 0 ? { title: 'No notes yet', action: { label: 'Write one', to: '/hello' } } : undefined}
      >
        <Rows>
          {shown.map((note) => (
            <Row key={note.id} title={note.text} />
          ))}
        </Rows>
      </Widget>
    </Calm>
  )
}
