// Edit names and keywords: the names the news matcher looks for and the
// negative keywords that keep a story out, each list with a remove button per word. Saves both
// lists (`PATCH /companies/{id}`).
import { Button, Field, IconButton, Input, Row, Rows, SectionHeader } from '@homehub/sdk'
import { useId, useState } from 'react'
import { useWrite } from '../api'
import { useAnnounce } from '../blocks'
import { CancelButton, FormDialog, SaveButton, fieldError, saveError, useOpenKey } from './form'

type Body = { aliases: string[]; negative_keywords: string[] }

const MAX = 30

function WordList({ title, empty, words, onRemove }: { title: string; empty: string; words: string[]; onRemove: (w: string) => void }) {
  const id = useId()
  return (
    <section aria-labelledby={id} className="flex flex-col gap-1">
      <SectionHeader id={id} title={title} aside={words.length > 0 ? `${words.length} of ${MAX}` : undefined} level={3} />
      {words.length === 0 ? (
        <p className="text-body text-fg-2">{empty}</p>
      ) : (
        <Rows aria-label={title}>
          {words.map((w) => (
            <Row key={w} title={w} action={<IconButton icon="x" size="sm" label={`Remove ${w}`} onClick={() => onRemove(w)} />} />
          ))}
        </Rows>
      )}
    </section>
  )
}

function AddWord({ label, verb, words, onAdd, error }: { label: string; verb: string; words: string[]; onAdd: (w: string) => void; error?: string | null }) {
  const [text, setText] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const add = () => {
    const w = text.trim()
    if (!w) return setProblem('Type a word first.')
    if (words.some((x) => x.toLowerCase() === w.toLowerCase())) return setProblem('It is in the list already.')
    if (words.length >= MAX) return setProblem(`The list holds at most ${MAX}. Remove one first.`)
    onAdd(w)
    setText('')
    setProblem(null)
  }
  return (
    <Field label={label} error={problem ?? error}>
      <div className="flex gap-2">
        <Input
          autoComplete="off"
          value={text}
          className="min-w-0"
          onChange={(e) => {
            setText(e.target.value)
            if (problem) setProblem(null)
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault()
              add()
            }
          }}
        />
        <Button variant="secondary" onClick={add}>
          {verb}
        </Button>
      </div>
    </Field>
  )
}

type Props = {
  open: boolean
  onOpenChange: (open: boolean) => void
  companyId: number
  symbol: string
  aliases: string[]
  negativeKeywords: string[]
}

function Names({ open, onOpenChange, companyId, symbol, aliases, negativeKeywords }: Props) {
  const [names, setNames] = useState<string[]>(aliases)
  const [negative, setNegative] = useState<string[]>(negativeKeywords)
  const save = useWrite<Body>('PATCH', `/companies/${companyId}`, ['/companies', '/watchlist'])
  const announce = useAnnounce()

  const submit = () =>
    save.mutate(
      { aliases: names, negative_keywords: negative },
      {
        onSuccess: () => {
          announce('Names and keywords saved')
          onOpenChange(false)
        },
      },
    )

  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Edit names and keywords: ${symbol}`}
      description="The news finds a story by the company's names. A negative keyword keeps a story out."
      onSubmit={submit}
      testId="names-dialog"
      error={saveError(save.error)}
      actions={
        <>
          <CancelButton />
          <SaveButton saving={save.isPending}>Save names</SaveButton>
        </>
      }
    >
      <div className="flex flex-col gap-6">
        <div className="flex flex-col gap-3">
          <AddWord label="Add a name" verb="Add name" words={names} onAdd={(w) => setNames([...names, w])} error={fieldError(save.error, 'aliases')} />
          <WordList title="Names" empty="No names yet: the news looks for the company's own name." words={names} onRemove={(w) => setNames(names.filter((x) => x !== w))} />
        </div>
        <div className="flex flex-col gap-3">
          <AddWord
            label="Add a negative keyword"
            verb="Add keyword"
            words={negative}
            onAdd={(w) => setNegative([...negative, w])}
            error={fieldError(save.error, 'negative_keywords')}
          />
          <WordList title="Negative keywords" empty="No negative keywords yet." words={negative} onRemove={(w) => setNegative(negative.filter((x) => x !== w))} />
        </div>
      </div>
    </FormDialog>
  )
}

/** Edit the names and the negative keywords the news matcher uses for one company. */
export function NamesDialog(props: Props) {
  const key = useOpenKey(props.open)
  return <Names key={key} {...props} />
}
