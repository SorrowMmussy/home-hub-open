// The evening, one screen and always optional: "Did you do it?" (yes, partly, no) and one line about a
// win. Leaving the page is fine and changes nothing. What is unfinished goes back to the inbox without
// a word: no leftovers to sort, nothing overdue.
import { Button, EmptyState, ErrorState, Field, Input, Notice, Option, OptionGroup, Page, Sheet, SheetSection, Skeleton, SkeletonRows, usePageTitle } from '@homehub/sdk'
import { useState } from 'react'
import { eveningDate, morningApi, useAction, useToday, type DidIt, type Today } from './api'
import { useDraft } from './blocks'
import { Extras } from './today'

const BACK = { to: '/morning', label: 'Today' }
const ANSWERS: { value: DidIt; title: string }[] = [
  { value: 'yes', title: 'Yes' },
  { value: 'partly', title: 'Partly' },
  { value: 'no', title: 'No' },
]

/** The closing screen: a whole-page state, also when the evening is opened again. */
export function EveningDone() {
  return (
    <div role="status">
      <EmptyState
        size="page"
        level={1}
        icon="moon"
        title="Day closed"
        body="Rest well. Tomorrow starts with one thing."
        action={
          <Button variant="primary" to="/morning">
            Back to today
          </Button>
        }
      />
    </div>
  )
}

function EveningForm({ t, onClosed }: { t: Today; onClosed: () => void }) {
  const { run, busy, error } = useAction()
  const ticks = useAction()
  const [one, ...extras] = t.mits
  // Ticked during the day already: the answer is yes unless the person says otherwise.
  const [answer, setAnswer] = useState<DidIt | null>(one?.done ? 'yes' : null)
  const [win, setWin, clearWin] = useDraft(`good:${t.date}`, t.day?.win ?? '')

  async function close(e: React.FormEvent) {
    e.preventDefault()
    const saved = await run(() => morningApi.closeEvening(t.date, { did_it: one ? answer : null, win: win.trim() || null }))
    if (!saved) return
    clearWin()
    onClosed()
  }

  return (
    <Page title={one ? 'Did you do it?' : 'Close the day'} back={BACK} width="narrow">
      <Sheet>
        <SheetSection>
          <form onSubmit={close} noValidate className="flex flex-col gap-6">
            {one ? (
              <div className="flex flex-col gap-3">
                <p className="text-title wrap-break-word">{one.title}</p>
                <OptionGroup label="Did you do it?" value={answer} onValueChange={(v) => setAnswer(v as DidIt)}>
                  {ANSWERS.map((a) => (
                    <Option key={a.value} value={a.value} title={a.title} />
                  ))}
                </OptionGroup>
              </div>
            ) : (
              <p className="text-body text-fg-2">No one thing was picked today, and that’s fine.</p>
            )}
            {extras.length > 0 && (
              <Field label="Also done?">
                <Extras mits={extras} run={ticks.run} />
              </Field>
            )}
            <Field id="good" label="One win from today" optional>
              <Input value={win} maxLength={300} placeholder="Big or small" onChange={(e) => setWin(e.target.value)} />
            </Field>
            {(error || ticks.error) && (
              <Notice tone="warn" role="alert">
                {error ?? ticks.error}
              </Notice>
            )}
            <div>
              <Button type="submit" variant="primary" icon="moon" loading={busy}>
                Close the day
              </Button>
            </div>
          </form>
        </SheetSection>
      </Sheet>
    </Page>
  )
}

export function EveningPage({ date: fixedDate }: { date?: string }) {
  usePageTitle('Evening', 'Morning')
  const [date] = useState(() => fixedDate ?? eveningDate())
  const query = useToday(date)
  const [closed, setClosed] = useState(false)
  const t = query.data

  if (query.isPending) {
    return (
      <Page title="Evening" back={BACK} width="narrow">
        <div role="status" aria-label="Loading your evening">
          <Sheet>
            <SheetSection>
              <div className="flex flex-col gap-6">
                <Skeleton className="h-10" />
                <SkeletonRows count={3} />
              </div>
            </SheetSection>
          </Sheet>
        </div>
      </Page>
    )
  }
  if (query.isError || !t) {
    return (
      <Page title="Evening" back={BACK} width="narrow">
        <ErrorState title="Couldn't load your evening" onRetry={() => void query.refetch()} />
      </Page>
    )
  }
  // Opening the evening again after it is done shows the closing screen.
  if (closed || t.day?.evening_done_at) return <EveningDone />
  return <EveningForm t={t} onClosed={() => setClosed(true)} />
}
