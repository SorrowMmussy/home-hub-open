// The picture or video of an ask (`AskMedia`), and "Working now": the agent chats that wait on
// nobody (the ones of the last hour; the rest fold under "Earlier chats"), plus the agent task log.
import {
  Button,
  DataTable,
  Dialog,
  DialogContent,
  Disclosure,
  Row,
  Rows,
  Section,
  Sheet,
  TextLink,
} from '@homehub/sdk'
import { useState } from 'react'
import { TaskStatusBadge } from '../TaskStatusBadge'
import { orderTasks, relativeTime, useTasks } from '../tasks'
import { chatLink, earlierChats, useChats, workingChats, type Chat, type Media } from './api'

/* ----------------------------------------------------------------------- media */

/**
 * One row: a 96 x 64 thumbnail, its name and "Enlarge" (a kit `Dialog`). A video plays inline, muted,
 * with its controls. A picture that does not load says so in place of the thumbnail.
 */
export function AskMedia({ media, title }: { media: Media; title: string }) {
  const [broken, setBroken] = useState(false)
  const [open, setOpen] = useState(false)
  const video = media.kind === 'video'
  if (video) {
    return (
      <video
        src={media.url}
        aria-label={`Video: ${title}`}
        className="aspect-video w-full max-w-2xl rounded-lg border border-line bg-surface-2 object-contain"
        muted
        playsInline
        controls
        preload="metadata"
      />
    )
  }
  return (
    <div data-media="" className="flex max-w-2xl items-center gap-3.5 rounded-lg border border-line p-2.5">
      {broken ? (
        <p className="text-meta text-fg-2">Couldn't load the picture.</p>
      ) : (
        <>
          <img src={media.url} alt="" className="h-16 w-24 shrink-0 rounded-md border border-line bg-surface-2 object-cover" onError={() => setBroken(true)} />
          <p className="min-w-0 flex-1 font-medium text-fg">Picture</p>
          <Button variant="secondary" size="sm" aria-label={`Enlarge picture: ${title}`} onClick={() => setOpen(true)}>
            Enlarge
          </Button>
          <Dialog open={open} onOpenChange={setOpen}>
            <DialogContent title={title} size="lg">
              <img src={media.url} alt={title} className="max-h-[75vh] w-full rounded-lg object-contain" />
            </DialogContent>
          </Dialog>
        </>
      )}
    </div>
  )
}

/* ---------------------------------------------------------------- working now */

/** Beside the title: how many chats reported in the last hour. Chats carry no status, so it says no more than that. */
function active(count: number): string {
  if (count === 0) return 'No chat active in the last hour'
  return count === 1 ? '1 chat active in the last hour, it does not need you' : `${count} chats active in the last hour, none needs you`
}

function OpenChat({ chat }: { chat: Chat }) {
  const link = chatLink(chat.chat_url)
  if (!link) return <span className="text-fg-3">No link</span>
  return (
    <TextLink href={link} external aria-label={`Open chat: ${chat.title}`} className="whitespace-nowrap">
      Open chat
    </TextLink>
  )
}

/** A chat as one row: its task, the next step and when it last reported. The row opens the chat in a new tab. */
function ChatRow({ chat }: { chat: Chat }) {
  const link = chatLink(chat.chat_url)
  return (
    <Row
      title={chat.title}
      description={chat.next ? `Next: ${chat.next}` : 'Next: not set'}
      value={<span className="font-normal text-fg-2">{relativeTime(chat.updated_at)}</span>}
      // Named by its own words, which open the chat in a new tab (WCAG 2.5.3: no label that hides them).
      {...(link ? { href: link, external: true } : {})}
      data-chat={chat.id}
    />
  )
}

// One row of the sheet, full width like the table's rows; opened, its list lines up with its title.
const FOLD = { className: 'mx-0 w-full rounded-none px-(--card-pad)' }

/**
 * Under the inbox: the chats that work on their own and reported in the last hour (a table; rows on a
 * phone), the quieter ones folded under "Earlier chats", and the agent task log (running first, then
 * the last 10 finished). Hidden when there is none of them.
 */
export function WorkingNow() {
  const chats = useChats()
  const tasks = useTasks()
  const now = Date.now()
  const working = workingChats(chats.data ?? [], now)
  const earlier = earlierChats(chats.data ?? [], now)
  const log = orderTasks(tasks.data ?? [])
  if (working.length === 0 && earlier.length === 0 && log.length === 0) return null
  return (
    <Section title="Working now" aside={working.length + earlier.length > 0 ? active(working.length) : undefined} data-testid="chats-in-progress">
      <Sheet>
        {/* Straight in the sheet, the kit's table runs edge to edge with the card's padding inside. */}
        {working.length > 0 ? (
          <DataTable<Chat>
            caption="Chats active in the last hour"
            rows={working}
            rowKey="id"
            rowProps={(chat) => ({ 'data-chat': chat.id })}
            columns={[
              { key: 'task', header: 'Task', cell: (chat) => <span className="font-medium">{chat.title}</span> },
              { key: 'next', header: 'Next step', cell: (chat) => (chat.next ? <span className="text-fg-2">{chat.next}</span> : <span className="text-fg-3">Not set</span>) },
              { key: 'updated', header: 'Last update', numeric: true, cell: (chat) => <span className="text-fg-2">{relativeTime(chat.updated_at)}</span> },
              { key: 'open', header: 'Chat', headerHidden: true, cell: (chat) => <OpenChat chat={chat} /> },
            ]}
            phone={(chat) => <ChatRow key={chat.id} chat={chat} />}
          />
        ) : null}
        {earlier.length > 0 ? (
          <Disclosure title="Earlier chats" count={earlier.length} buttonProps={FOLD}>
            <div className="-mb-3 px-(--card-pad)">
              <Rows aria-label="Earlier chats">
                {earlier.map((chat) => (
                  <ChatRow key={chat.id} chat={chat} />
                ))}
              </Rows>
            </div>
          </Disclosure>
        ) : null}
        {log.length > 0 ? (
          <Disclosure title="Agent task log" count={log.length} buttonProps={FOLD}>
            <div className="-mb-3 px-(--card-pad)">
              <Rows aria-label="Agent task log">
                {log.map((task) => (
                  <Row key={task.id} title={task.title} description={task.detail ?? undefined} below={<TaskStatusBadge status={task.status} />} value={relativeTime(task.updated_at)} />
                ))}
              </Rows>
            </div>
          </Disclosure>
        ) : null}
      </Sheet>
    </Section>
  )
}
