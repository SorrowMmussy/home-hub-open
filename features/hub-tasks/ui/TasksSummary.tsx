// Home widget "Needs you": how many asks wait for an answer and the three oldest, each with one small
// button to it. The count is the same as on the tab and the menu (`useInboxAsks`).
import { Button, MetaList, Row, Rows, Widget, useWidgetSpace } from '@homehub/sdk'
import { useInboxAsks, waitingLabel, type Ask } from './asks'
import { useChats, workingChats } from './chats/api'
import { relativeTime } from './tasks'

const SHOWN = 3

function costLine(ask: Ask): string | null {
  if (ask.heldPercent && ask.heldPercent > 0) return `holds back ${ask.heldPercent}%`
  if (ask.price) return ask.price
  if (ask.kind === 'do_it') return 'only you can do this'
  return null
}

export default function TasksSummary() {
  const space = useWidgetSpace()
  const inbox = useInboxAsks(space)
  const chats = useChats(space)
  const working = workingChats(chats.data ?? []).length
  const { open } = inbox
  const failed = inbox.chatsFailed && inbox.questionsFailed
  return (
    <Widget
      count={{ value: open.length, label: waitingLabel(open.length), tone: 'accent' }}
      // Chats that reported in the last hour, not every chat that waits on nobody.
      aside={working > 0 ? `${working} ${working === 1 ? 'chat' : 'chats'} active in the last hour` : undefined}
      loading={inbox.loading}
      error={failed ? { title: "Couldn't load what needs you", onRetry: inbox.retry } : undefined}
      empty={open.length === 0 ? { title: 'Nothing needs you.', body: 'Agents ask here when they do.' } : undefined}
      action={open.length > SHOWN ? { label: `Show all ${open.length}`, to: '/tasks' } : undefined}
    >
      <Rows data-testid="widget-waiting" aria-label="Waiting for you">
        {open.slice(0, SHOWN).map((ask) => (
          <Row
            key={ask.id}
            title={ask.title}
            below={<MetaList items={[ask.project?.name ?? 'Chat', `asked ${relativeTime(ask.at)}`, costLine(ask)]} />}
            action={
              <Button size="sm" variant="secondary" to={`/tasks?ask=${encodeURIComponent(ask.id)}`} aria-label={`${ask.kind === 'do_it' ? 'See steps' : 'Answer'}: ${ask.title}`}>
                {ask.kind === 'do_it' ? 'See steps' : 'Answer'}
              </Button>
            }
          />
        ))}
      </Rows>
    </Widget>
  )
}
