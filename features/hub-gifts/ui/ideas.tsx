// The idea bank: quick capture ("they mentioned ..."), the built-in suggestions, and one button
// to turn an idea into the gift of a day.
import {
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  EmptyState,
  ErrorState,
  Field,
  IconButton,
  Input,
  Notice,
  Row,
  Rows,
  Select,
  Sheet,
  SheetSection,
  SkeletonRows,
} from '@homehub/sdk'
import { useRef, useState, type FormEvent } from 'react'
import { giftsApi, useAction, useIdeaSeeds, useIdeas, type CalendarDetail, type Idea, type IdeaSeed } from './api'
import { nextEmptyDay, weekdayDay } from './lib'

function grouped(seeds: IdeaSeed[]): [string, IdeaSeed[]][] {
  const groups = new Map<string, IdeaSeed[]>()
  for (const seed of seeds) groups.set(seed.group, [...(groups.get(seed.group) ?? []), seed])
  return [...groups.entries()]
}

export function IdeaBank({ calendar }: { calendar: CalendarDetail }) {
  const ideas = useIdeas(calendar.id)
  const seeds = useIdeaSeeds()
  const { run, busy, error } = useAction()
  const input = useRef<HTMLInputElement>(null)
  const [text, setText] = useState('')
  const [missing, setMissing] = useState(false)
  const [deleting, setDeleting] = useState<Idea | null>(null)
  // The day ideas go to: the next day without a gift, until the owner picks another.
  const [picked, setPicked] = useState<number | null>(null)
  const day = picked ?? nextEmptyDay(calendar.doors, calendar.today.give?.day ?? 1) ?? 1
  const target = calendar.doors.find((d) => d.day === day)
  const taken = new Set(calendar.doors.map((d) => d.gift_name?.toLowerCase()).filter(Boolean))
  const options = calendar.doors.map((d) => ({
    value: String(d.day),
    label: `Day ${d.day}, ${weekdayDay(d.date)}${d.gift_name ? `: ${d.gift_name}` : ''}`,
  }))

  async function add(event: FormEvent) {
    event.preventDefault()
    const value = text.trim()
    if (!value) {
      setMissing(true)
      input.current?.focus()
      return
    }
    if (await run('add', () => giftsApi.addIdea(calendar.id, value))) setText('')
  }

  // After an idea is used the picker moves on to the next empty day by itself.
  const use = (key: string, write: () => Promise<unknown>) => void run(key, write).then((ok) => ok && setPicked(null))
  const labelFor = (what: string) => `Use for day ${day}: ${what}`

  return (
    <Sheet>
      {error ? (
        <SheetSection>
          <Notice tone="warn">{error}</Notice>
        </SheetSection>
      ) : null}
      <SheetSection title="Your ideas">
        <div className="flex flex-col gap-4">
          <form onSubmit={add} className="flex flex-col gap-2 sm:flex-row sm:items-start" noValidate>
            <Field label="New idea" error={missing ? 'Write the idea first.' : undefined} className="min-w-0 flex-1">
              <Input
                ref={input}
                value={text}
                onChange={(e) => {
                  setText(e.target.value)
                  if (missing) setMissing(false)
                }}
                maxLength={300}
                placeholder="They mentioned…"
              />
            </Field>
            {/* Lined up with the box, under the label. */}
            <Button type="submit" variant="primary" icon="plus" loading={busy === 'add'} className="sm:mt-6">
              Add idea
            </Button>
          </form>
          <Field
            label="Day to use ideas for"
            hint={target?.gift_name ? `Replaces ${target.gift_name}.` : undefined}
            className="max-w-sm"
          >
            <Select options={options} value={String(day)} onValueChange={(v) => setPicked(Number(v))} />
          </Field>
          {ideas.isPending ? (
            <div aria-busy="true">
              <SkeletonRows count={2} />
            </div>
          ) : ideas.isError ? (
            <ErrorState title="Couldn't load your ideas" onRetry={() => void ideas.refetch()} />
          ) : ideas.data.length === 0 ? (
            <EmptyState title="No ideas yet" body="Note things they mention here, then use them for a day." />
          ) : (
            <Rows aria-label="Your ideas">
              {ideas.data.map((idea) => (
                <Row
                  key={idea.id}
                  title={<span className="wrap-break-word">{idea.text}</span>}
                  description={idea.used_day ? `Used for day ${idea.used_day}` : undefined}
                  action={
                    <>
                      <Button
                        size="sm"
                        variant="secondary"
                        aria-label={labelFor(idea.text)}
                        loading={busy === `use-${idea.id}`}
                        disabled={busy !== null && busy !== `use-${idea.id}`}
                        onClick={() => use(`use-${idea.id}`, () => giftsApi.applyIdea(calendar.id, idea.id, day))}
                      >
                        Use
                      </Button>
                      <IconButton
                        icon="trash"
                        label={`Delete idea: ${idea.text}`}
                        tooltip="Delete idea"
                        size="sm"
                        variant="ghost"
                        disabled={busy !== null}
                        onClick={() => setDeleting(idea)}
                      />
                    </>
                  }
                />
              ))}
            </Rows>
          )}
        </div>
      </SheetSection>

      <SheetSection title="Suggestions" aside="Ones already planned are greyed out">
        {seeds.isPending ? (
          <div aria-busy="true">
            <SkeletonRows count={3} />
          </div>
        ) : seeds.isError ? (
          <ErrorState title="Couldn't load the suggestions" onRetry={() => void seeds.refetch()} />
        ) : (
          <div className="flex flex-col gap-4">
            {grouped(seeds.data).map(([group, items]) => (
              <div key={group} className="flex flex-col gap-2">
                <h3 className="text-meta font-medium text-fg-2">{group}</h3>
                <ul aria-label={group} className="flex flex-wrap gap-2">
                  {items.map((seed) => {
                    const used = taken.has(seed.text.toLowerCase())
                    return (
                      <li key={seed.text}>
                        <Button
                          size="sm"
                          variant="secondary"
                          aria-label={`${labelFor(seed.text)}${used ? ' (already planned)' : ''}`}
                          disabled={used || (busy !== null && busy !== `seed-${seed.text}`)}
                          loading={busy === `seed-${seed.text}`}
                          onClick={() =>
                            use(`seed-${seed.text}`, () => giftsApi.patchDoor(calendar.id, day, { gift_name: seed.text }))
                          }
                        >
                          {seed.text}
                        </Button>
                      </li>
                    )
                  })}
                </ul>
              </div>
            ))}
          </div>
        )}
      </SheetSection>

      <DeleteIdea
        idea={deleting}
        busy={deleting !== null && busy === `del-${deleting.id}`}
        onCancel={() => setDeleting(null)}
        onDelete={(idea) =>
          void run(`del-${idea.id}`, () => giftsApi.deleteIdea(calendar.id, idea.id)).then(() => setDeleting(null))
        }
      />
    </Sheet>
  )
}

/** An idea cannot be put back exactly (a new one gets a new place), so deleting asks first. */
function DeleteIdea({
  idea,
  busy,
  onCancel,
  onDelete,
}: {
  idea: Idea | null
  busy: boolean
  onCancel: () => void
  onDelete: (idea: Idea) => void
}) {
  return (
    <Dialog open={idea !== null} onOpenChange={(open) => (open || busy ? null : onCancel())}>
      {idea ? (
        <DialogContent
          size="sm"
          role="alertdialog"
          title="Delete this idea?"
          description={`“${idea.text}” is deleted from your ideas. A day that already uses it keeps its gift.`}
        >
          <DialogActions>
            <Button variant="secondary" onClick={onCancel} disabled={busy}>
              Cancel
            </Button>
            <Button variant="danger" loading={busy} onClick={() => onDelete(idea)}>
              Delete idea
            </Button>
          </DialogActions>
        </DialogContent>
      ) : null}
    </Dialog>
  )
}
