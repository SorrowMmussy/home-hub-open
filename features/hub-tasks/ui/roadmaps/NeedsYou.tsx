// The "Needs you" tab: every open ask (chat questions and roadmap questions) in one split view, oldest
// first, answered one after another with the keyboard or a thumb; then "Working now".
import {
  Badge,
  Button,
  Count,
  Disclosure,
  EmptyState,
  ErrorState,
  Icon,
  Notice,
  Sheet,
  SheetSection,
  Skeleton,
  SkeletonRows,
  Split,
  SplitItem,
  STATES,
  formatDate,
  toast,
  useIsDesktop,
  usePageTitle,
  type ApiError,
} from '@homehub/sdk'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { settleDecision, useInboxAsks, type Ask } from '../asks'
import { AskDetail, answerState, answeredLine, type AskReply } from '../chats/Ask'
import { WorkingNow } from '../chats/Chats'
import { useAnswerChat, useSnoozeChat } from '../chats/api'
import { TasksPage } from '../TasksPage'
import { parseUtc, relativeTime } from '../tasks'
import { answerError, answeredLocally, useAnswerDecision, useSnoozeDecision, type AnswerChoice } from './api'

const MARK = { in: 'text-in', warn: 'text-warn', neutral: 'text-fg-3', accent: 'text-accent', out: 'text-out' } as const

function chatAnswerError(error: ApiError | null): string {
  if (error?.status === 409) return "The agent already has your answer, so it can't change."
  return "Couldn't send the answer. Check the connection and try again."
}

const DONE_WORDS: Record<AskReply['action'], string> = { answer: 'Answer sent', done: 'Marked done', not_needed: 'Marked not needed' }

/** "until tomorrow", else "until Thu 3 Dec". */
function until(value: string | null, now: number = Date.now()): string {
  if (!value) return 'for a day'
  const at = parseUtc(value)
  const tomorrow = new Date(now + 24 * 3600 * 1000)
  const sameDay = at.getFullYear() === tomorrow.getFullYear() && at.getMonth() === tomorrow.getMonth() && at.getDate() === tomorrow.getDate()
  return sameDay ? 'until tomorrow' : `until ${formatDate(at, 'day')}`
}

/** "Holds back 21%" on a question that holds part of a roadmap; "Only you can do this" on a do-it ask. */
function askBadge(ask: Ask): ReactNode {
  if (ask.status !== 'open') return null
  if (ask.heldPercent && ask.heldPercent > 0) return <Badge state="waiting">Holds back {ask.heldPercent}%</Badge>
  if (ask.kind === 'do_it') {
    return (
      <Badge tone="neutral" icon="user">
        Only you can do this
      </Badge>
    )
  }
  return null
}

function rowData(ask: Ask): Record<`data-${string}`, string> {
  return ask.chat ? { 'data-chat': ask.chat.id } : { 'data-decision': ask.decision?.key ?? '' }
}

function AskItem({ ask, selected, onOpen }: { ask: Ask; selected: boolean; onOpen: () => void }) {
  const answered = ask.status !== 'open'
  const state = answered ? answerState(ask) : null
  const look = state ? STATES[state.state] : null
  return (
    <SplitItem
      id={ask.id}
      title={answered && !selected ? <span className="text-fg-2">{ask.title}</span> : ask.title}
      description={
        state && look ? (
          <span className="inline-flex items-start gap-1.5">
            <span className={`mt-0.5 shrink-0 ${MARK[look.tone]}`}>
              <Icon name={look.icon} size={16} />
            </span>
            <span>{answeredLine(ask)}</span>
          </span>
        ) : ask.source === 'chat' && ask.question ? (
          ask.question
        ) : undefined
      }
      meta={answered ? undefined : [ask.project?.name ?? 'Chat', ask.snoozed ? `Until ${formatDate(parseUtc(ask.snoozedUntil ?? ask.at), 'day')}` : relativeTime(ask.at), ask.price]}
      badge={askBadge(ask)}
      onClick={onOpen}
      {...rowData(ask)}
    />
  )
}

/** The pane's head: "Waiting for you 3   Oldest first". */
function PaneHead({ count }: { count: number }) {
  return (
    <div className="flex items-center gap-2 px-(--card-pad) pt-3.5 pb-2">
      <h2 className="font-semibold text-fg">Waiting for you</h2>
      <Count value={count} />
      {count >= 2 ? <span className="ml-auto text-meta text-fg-3">Oldest first</span> : null}
    </div>
  )
}

function LoadingDetail() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-4 px-(--card-pad) pt-5 pb-6 lg:px-6">
      <Skeleton className="h-4 w-48" />
      <Skeleton className="h-8 w-3/4" />
      {[0, 1, 2].map((i) => (
        <Skeleton key={i} className="h-16 w-full max-w-2xl rounded-lg" />
      ))}
    </div>
  )
}

export default function NeedsYouTab() {
  usePageTitle('Needs you', 'Tasks')
  return (
    <TasksPage>
      <Inbox />
      <WorkingNowUnlessDetail />
    </TasksPage>
  )
}

/** On a phone with an ask open the detail is the whole screen, so "Working now" waits for the list. */
function WorkingNowUnlessDetail() {
  const desktop = useIsDesktop()
  const [params] = useSearchParams()
  if (!desktop && params.get('ask')) return null
  return <WorkingNow />
}

function Inbox() {
  const inbox = useInboxAsks()
  const { open, snoozed, answered } = inbox
  const desktop = useIsDesktop()
  const [params, setParams] = useSearchParams()
  const location = useLocation()
  const navigate = useNavigate()
  const [showSnoozed, setShowSnoozed] = useState(false)
  const [failure, setFailure] = useState<{ id: string; message: string } | null>(null)
  const [saving, setSaving] = useState<string | null>(null)
  const [replied, setReplied] = useState(false)
  const detail = useRef<HTMLElement | null>(null)
  const focusNext = useRef(false)
  const answerChat = useAnswerChat()
  const snoozeChat = useSnoozeChat()
  const answerDecision = useAnswerDecision()
  const snoozeDecision = useSnoozeDecision()

  const everything = [...open, ...snoozed, ...answered]
  const wanted = params.get('ask')
  const picked = wanted ? (everything.find((a) => a.id === wanted) ?? null) : null
  // Desktop opens the first open ask; a phone starts on the list.
  const selected = picked ?? (desktop ? (open[0] ?? null) : null)
  const selectedId = selected?.id ?? null
  // A snoozed ask opened from a link shows its list.
  const snoozedShown = showSnoozed || (selected?.snoozed ?? false)

  /** Opens an ask: replaces the address on a desktop, pushes it on a phone so Back returns to the list. */
  const select = (id: string | null, { focus = true, replace = desktop } = {}) => {
    focusNext.current = focus && id !== null
    setParams(id ? { ask: id } : {}, { replace, state: replace ? location.state : { fromList: true } })
  }
  /** Back on a phone: the way it came when the list pushed the ask, else to the list. */
  const back = () => {
    if ((location.state as { fromList?: boolean } | null)?.fromList) navigate(-1)
    else select(null, { focus: false, replace: true })
  }

  // Focus goes to the ask's title once it opens (after a pick or after an answer moved on).
  useEffect(() => {
    if (!focusNext.current || !selectedId) return
    focusNext.current = false
    requestAnimationFrame(() => detail.current?.querySelector<HTMLElement>('[data-ask-title]')?.focus({ preventScroll: !desktop }))
  }, [selectedId, desktop])

  /** After an answer or a snooze: the next open ask, or the list when none is left. */
  const advance = (from: Ask) => {
    const at = open.findIndex((a) => a.id === from.id)
    const rest = open.filter((a) => a.id !== from.id)
    const next = at < 0 ? null : (open[at + 1] ?? open[at - 1] ?? null)
    if (from.status === 'open' && next && rest.length > 0) select(next.id, { replace: true })
    else if (from.status === 'open') select(null, { focus: false, replace: true })
  }

  const fail = (ask: Ask, message: string) => {
    setFailure({ id: ask.id, message })
    select(ask.id, { replace: true })
  }

  const reply = (ask: Ask, r: AskReply) => {
    setFailure(null)
    setReplied(true)
    if (ask.chat) {
      const chat = ask.chat
      const body = r.action === 'answer' ? { id: chat.id, ...r } : { id: chat.id, action: r.action }
      if (ask.status !== 'open') setSaving(ask.id)
      advance(ask)
      answerChat.mutate(body, {
        onSuccess: () => toast(DONE_WORDS[r.action]),
        onError: (e) => fail(ask, chatAnswerError(e)),
        onSettled: () => setSaving(null),
      })
      return
    }
    const decision = ask.decision
    if (!decision) return
    let choice: AnswerChoice
    if (r.action !== 'answer') choice = { action: r.action }
    else if (r.option_key !== undefined && !r.text) choice = { option: Number(r.option_key) }
    else if (r.option_key !== undefined) choice = { text: `${decision.options[Number(r.option_key)] ?? ''}: ${r.text ?? ''}` }
    else choice = { text: r.text ?? '' }
    // Shown at once; a failure puts back what was there (the open question, or the earlier answer).
    const before = ask.status === 'open' ? null : decision
    settleDecision(decision.id, answeredLocally(decision, choice))
    if (ask.status !== 'open') setSaving(ask.id)
    advance(ask)
    answerDecision.mutate(
      { project: decision.project, key: decision.key, ...choice },
      {
        onSuccess: (saved) => {
          settleDecision(decision.id, saved)
          toast(DONE_WORDS[r.action])
        },
        onError: (e) => {
          settleDecision(decision.id, before)
          fail(ask, answerError(e))
        },
        onSettled: () => setSaving(null),
      },
    )
  }

  const snooze = (ask: Ask) => {
    setFailure(null)
    setReplied(true)
    advance(ask)
    const callbacks = {
      onSuccess: () => toast('Snoozed until tomorrow'),
      onError: () => fail(ask, "Couldn't snooze. Try again."),
    }
    if (ask.chat) snoozeChat.mutate(ask.chat.id, callbacks)
    else if (ask.decision) snoozeDecision.mutate({ project: ask.decision.project, key: ask.decision.key }, callbacks)
  }

  const bothFailed = inbox.chatsFailed && inbox.questionsFailed
  const nothing = !inbox.loading && !bothFailed && everything.length === 0

  if (nothing) {
    return (
      <Sheet id="needs-you" data-testid="needs-you">
        <SheetSection>
          <PartialFailure inbox={inbox} />
          <EmptyState title="Nothing needs you" body="Agents ask here when they need an answer." />
        </SheetSection>
      </Sheet>
    )
  }

  const position = selected && selected.status === 'open' && !selected.snoozed ? `${open.findIndex((a) => a.id === selected.id) + 1} of ${open.length}` : undefined

  const list = (
    <div data-testid="ask-list">
      {inbox.loading ? (
        <div role="status" aria-label="Loading what needs you">
          <PaneHead count={0} />
          <SkeletonRows count={3} className="px-(--card-pad)" />
        </div>
      ) : bothFailed ? (
        <div className="p-(--card-pad)">
          <ErrorState title="Couldn't load what needs you" onRetry={inbox.retry} />
        </div>
      ) : (
        <>
          <PaneHead count={open.length} />
          <PartialFailure inbox={inbox} />
          {open.length === 0 ? (
            <div className="border-t border-line px-(--card-pad) py-4">
              <EmptyState title={replied ? 'That was all' : 'Nothing needs you'} body={replied ? 'Nothing else needs you.' : 'Agents ask here when they need an answer.'} />
            </div>
          ) : (
            open.map((ask) => <AskItem key={ask.id} ask={ask} selected={ask.id === selectedId} onOpen={() => select(ask.id)} />)
          )}
          {answered.length > 0 ? (
            <Disclosure
              title="Answered"
              count={answered.length}
              defaultOpen
              className="border-t border-line"
              // The head lines up with the pane's other heads; the items run edge to edge like the open ones.
              buttonProps={{ className: 'mx-0 w-full rounded-none px-(--card-pad)' }}
            >
              <div className="-mb-3 -ml-7">
                {answered.map((ask) => (
                  <AskItem key={ask.id} ask={ask} selected={ask.id === selectedId} onOpen={() => select(ask.id)} />
                ))}
              </div>
            </Disclosure>
          ) : null}
          {snoozed.length > 0 ? (
            <>
              <div className="flex items-center gap-2 border-t border-line px-(--card-pad) py-2 text-meta text-fg-3">
                <Icon name="alarm-clock" size={16} />
                <span>
                  {snoozed.length} snoozed {until(snoozed[0]?.snoozedUntil ?? null)}
                </span>
                <Button variant="ghost" size="sm" className="ml-auto" aria-expanded={snoozedShown} onClick={() => setShowSnoozed(!snoozedShown)}>
                  {snoozedShown ? 'Hide' : 'Show'}
                </Button>
              </div>
              {snoozedShown ? (
                <div aria-label="Snoozed" role="group">
                  {snoozed.map((ask) => (
                    <AskItem key={ask.id} ask={ask} selected={ask.id === selectedId} onOpen={() => select(ask.id)} />
                  ))}
                </div>
              ) : null}
            </>
          ) : null}
        </>
      )}
    </div>
  )

  const detailPane = inbox.loading ? (
    <LoadingDetail />
  ) : selected ? (
    <AskDetail
      key={selected.id}
      ref={detail}
      ask={selected}
      position={position}
      error={failure?.id === selected.id ? failure.message : undefined}
      saving={saving === selected.id}
      onReply={(r) => reply(selected, r)}
      onSnooze={() => snooze(selected)}
    />
  ) : bothFailed ? null : (
    <div className="px-(--card-pad) py-6 lg:px-6">
      <EmptyState title="That was all" body="Nothing else needs you." />
    </div>
  )

  return (
    <Sheet id="needs-you" data-testid="needs-you">
      <Split
        list={list}
        detail={detailPane}
        selected={selectedId}
        backLabel={`All ${open.length}`}
        onBack={back}
      />
    </Sheet>
  )
}

/** One of the two sources failed: say which, and keep the other. */
function PartialFailure({ inbox }: { inbox: ReturnType<typeof useInboxAsks> }) {
  if (inbox.chatsFailed === inbox.questionsFailed) return null
  return (
    <div className="px-(--card-pad) pb-3">
      <Notice
        tone="out"
        action={
          <Button variant="secondary" size="sm" onClick={inbox.retry}>
            Try again
          </Button>
        }
      >
        {inbox.chatsFailed ? "Couldn't load the chats. The questions are here." : "Couldn't load the questions. The chats are here."}
      </Notice>
    </div>
  )
}
