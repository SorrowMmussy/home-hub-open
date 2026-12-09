// The detail pane of the Needs you inbox: one ask, whatever asked it (a chat or a roadmap question).
// The question, why, the picture or video, the options (one Recommended), the person's own words,
// and Send answer / Snooze 1 day / Not needed. A do-it ask shows its steps and "Done".
// Keys: the kit's `OptionGroup` picks with 1 to 9 while focus is in this pane and sends
// with Enter on the chosen answer; the text area sends with Ctrl+Enter or Cmd+Enter. Nothing on `window`.
import {
  Button,
  Checkbox,
  Field,
  IconButton,
  Kbd,
  MetaList,
  Notice,
  Option,
  OptionGroup,
  SectionHeader,
  TextLink,
  Textarea,
  toast,
  useFilePicker,
  useIsDesktop,
  useIsPhone,
} from '@homehub/sdk'
import { forwardRef, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import type { Ask } from '../asks'
import { relativeTime } from '../tasks'
import { AskMedia } from './Chats'

export type AskReply = { action: 'answer' | 'not_needed' | 'done'; option_key?: string; text?: string; file?: File | null }

/** Picture or video types a chat answer takes (the server checks the bytes too). */
export const ATTACH_TYPES = 'image/png,image/jpeg,image/webp,image/gif,video/mp4,video/webm'
export const MAX_ANSWER = 2000

/** What the answered row and the detail say about where the answer is. */
export function answerState(ask: Ask): { state: 'waiting' | 'ok' | 'warning'; words: string } {
  if (ask.asleep) return { state: 'warning', words: 'The chat is asleep.' }
  if (ask.status === 'seen') return { state: 'ok', words: 'Read by the agent.' }
  return { state: 'waiting', words: 'The agent has not read it yet.' }
}

/** "You said “Sunday”. The agent has not read it yet." */
export function answeredLine(ask: Ask): string {
  const said = ask.answer ? `You said “${ask.answer}”. ` : ''
  return `${said}${answerState(ask).words}`
}

/** The pick an answer starts from: the recommended option of an open ask, the given one of an answered one. */
function startPick(ask: Ask): string | null {
  if (ask.status === 'open') return ask.options.find((o) => o.recommended)?.key ?? null
  if (ask.decision) return ask.decision.answer_option !== null ? String(ask.decision.answer_option) : null
  return ask.chat?.answer?.option_key ?? null
}

type DetailProps = {
  ask: Ask
  /** "1 of 3" (open asks on desktop). */
  position?: string
  /** Why the last action on this ask failed. */
  error?: string
  /** A change of an answer is on its way. */
  saving?: boolean
  onReply: (reply: AskReply) => void
  onSnooze: () => void
}

/**
 * The ask in full. Its `h2` takes focus when the ask opens (the inbox moves it here). `ref` is the pane
 * the number keys work in.
 */
export const AskDetail = forwardRef<HTMLElement, DetailProps>(function AskDetail({ ask, position, error, saving, onReply, onSnooze }, ref) {
  const pane = useRef<HTMLElement | null>(null)
  const setPane = (node: HTMLElement | null) => {
    pane.current = node
    if (typeof ref === 'function') ref(node)
    else if (ref) ref.current = node
  }
  const titleId = `ask-title-${ask.id}`
  const open = ask.status === 'open'
  // "3 of 10" sits beside the list; a phone shows the ask alone, with "All 10" above it.
  const desktop = useIsDesktop()
  return (
    <article
      ref={setPane}
      data-testid="ask-detail"
      data-ask={ask.id}
      aria-labelledby={titleId}
      className="flex flex-col gap-4 px-(--card-pad) pt-4 pb-6 lg:px-6 lg:pt-5"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <MetaList
          items={[
            ask.project ? (
              <TextLink key="project" to={`/tasks/roadmaps/${ask.project.slug}`}>
                {ask.project.name}
              </TextLink>
            ) : (
              'Chat'
            ),
            `Asked ${relativeTime(ask.at)}`,
            ask.price,
            desktop ? position : null,
          ]}
        />
        {ask.chatUrl ? (
          <TextLink href={ask.chatUrl} external standalone className="ml-auto">
            Open chat
          </TextLink>
        ) : null}
      </div>
      <h2 id={titleId} tabIndex={-1} data-ask-title="" className="max-w-2xl text-title wrap-break-word text-fg outline-none">
        {ask.title}
      </h2>
      {open && (ask.meanwhile || ask.heldPercent) ? (
        <Notice state="waiting" className="max-w-2xl">
          {[ask.meanwhile ? `Until you answer: ${ask.meanwhile}` : null, ask.heldPercent && ask.project ? `That holds back ${ask.heldPercent}% of ${ask.project.name}.` : null]
            .filter(Boolean)
            .join(' ')}
        </Notice>
      ) : null}
      {ask.question ? <p className="max-w-2xl text-lead text-fg">{ask.question}</p> : null}
      {ask.context ? <p className="max-w-2xl text-body text-fg-2">{ask.context}</p> : null}
      {ask.media ? <AskMedia media={ask.media} title={ask.title} /> : null}
      {open ? (
        <AnswerForm key={ask.id} ask={ask} pane={pane} error={error} onReply={onReply} onSnooze={onSnooze} />
      ) : (
        <Answered key={`${ask.id}:${ask.answer ?? ''}`} ask={ask} pane={pane} error={error} saving={saving} onReply={onReply} />
      )}
    </article>
  )
})

/* ----------------------------------------------------------------- open ask */

function AnswerForm({
  ask,
  pane,
  error,
  onReply,
  onSnooze,
}: {
  ask: Ask
  pane: React.RefObject<HTMLElement | null>
  error?: string
  onReply: (reply: AskReply) => void
  onSnooze: () => void
}) {
  const phone = useIsPhone()
  const [pick, setPick] = useState<string | null>(() => startPick(ask))
  // "Or write your own answer": typing drops the agent's Recommended pick; a pick of your own stays and
  // the text goes with it as a note.
  const [ownPick, setOwnPick] = useState(false)
  const [text, setText] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [ticked, setTicked] = useState<ReadonlySet<number>>(new Set())
  const picker = useFilePicker({ accept: ATTACH_TYPES, onFile: setFile, inputProps: { 'data-testid': 'attach-input' } })
  const doIt = ask.kind === 'do_it'
  const hasOptions = ask.options.length > 0
  const canSend = pick !== null || text.trim() !== '' || file !== null

  const send = () => {
    if (!canSend) return
    onReply({ action: 'answer', option_key: pick ?? undefined, text: text.trim() || undefined, file })
  }
  const sendFromText = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
      e.preventDefault()
      send()
    }
  }

  const failure = error ? (
    <Notice tone="out" role="alert" className="max-w-2xl">
      {error}
    </Notice>
  ) : null
  const later = (
    <>
      <Button variant="secondary" icon="alarm-clock" onClick={onSnooze}>
        Snooze 1 day
      </Button>
      <Button variant="ghost" onClick={() => onReply({ action: 'not_needed' })}>
        Not needed
      </Button>
    </>
  )

  if (doIt) {
    return (
      <>
        {ask.steps.length > 0 ? (
          <div className="flex max-w-2xl flex-col gap-2">
            <SectionHeader title="Steps" aside={`${ticked.size} of ${ask.steps.length} ticked`} level={3} />
            <ol className="flex flex-col gap-1" aria-label="Steps">
              {ask.steps.map((step, i) => (
                <li key={i}>
                  <Checkbox
                    label={step}
                    checked={ticked.has(i)}
                    onChange={(e) => {
                      const next = new Set(ticked)
                      if (e.target.checked) next.add(i)
                      else next.delete(i)
                      setTicked(next)
                    }}
                  />
                </li>
              ))}
            </ol>
          </div>
        ) : null}
        <p className="max-w-2xl text-body text-fg-2">Do it yourself, then choose Done.</p>
        {failure}
        <div className="flex max-w-2xl flex-wrap items-center gap-2">
          <Button variant="primary" icon="tick" block={phone} onClick={() => onReply({ action: 'done' })}>
            Done
          </Button>
          {later}
        </div>
        <KeyHints options={0} />
      </>
    )
  }

  return (
    <>
      {hasOptions ? (
        <OptionGroup
          label="Your answer"
          value={pick}
          onValueChange={(value) => {
            setPick(value)
            setOwnPick(true)
          }}
          keysWithin={pane}
          onSubmit={send}
          className="max-w-2xl"
        >
          {ask.options.map((o) => (
            <Option key={o.key} value={o.key} title={o.label} description={o.detail ?? undefined} price={o.price ?? undefined} recommended={o.recommended} />
          ))}
        </OptionGroup>
      ) : null}
      <Field label={hasOptions ? 'Or write your own answer' : 'Your answer'} className="max-w-2xl">
        <Textarea
          value={text}
          maxLength={MAX_ANSWER}
          placeholder="Write it in your own words"
          onChange={(e) => {
            setText(e.target.value)
            if (!ownPick && e.target.value.trim() !== '') setPick(null)
          }}
          onKeyDown={sendFromText}
        />
      </Field>
      {file ? (
        <div className="flex max-w-2xl items-center gap-2 text-meta text-fg-2">
          <span className="min-w-0 truncate">Attached: {file.name}</span>
          <Button variant="ghost" size="sm" onClick={() => setFile(null)}>
            Remove
          </Button>
        </div>
      ) : null}
      {failure}
      <div className="flex max-w-2xl flex-wrap items-center gap-2">
        <Button variant="primary" icon="send" block={phone} disabled={!canSend} onClick={send}>
          Send answer
        </Button>
        {later}
        {ask.canAttach ? (
          <>
            <IconButton icon="paperclip" label="Attach a picture or video" onClick={picker.open} />
            {picker.input}
          </>
        ) : null}
      </div>
      <KeyHints options={ask.options.length} />
    </>
  )
}

/** The shortcuts, on a desktop with a keyboard only. */
function KeyHints({ options }: { options: number }) {
  const hint = (keys: ReactNode, words: string) => (
    <span className="inline-flex items-center gap-1">
      {keys}
      <span>{words}</span>
    </span>
  )
  return (
    <p className="flex max-w-2xl flex-wrap items-center gap-x-3 gap-y-1 text-meta text-fg-3 touch:hidden max-lg:hidden">
      {options > 1
        ? hint(
            <>
              <Kbd>1</Kbd>
              <span>to</span>
              <Kbd>{Math.min(options, 9)}</Kbd>
            </>,
            'pick',
          )
        : null}
      {hint(
        <>
          <Kbd>J</Kbd>
          <Kbd>K</Kbd>
        </>,
        'move',
      )}
      {options > 0 ? hint(<Kbd>Enter</Kbd>, 'send') : null}
      {options >= 0
        ? hint(
            <>
              <Kbd>Ctrl</Kbd>
              <Kbd>Enter</Kbd>
            </>,
            'send from the text box',
          )
        : null}
    </p>
  )
}

/* ----------------------------------------------------------------- answered */

function Answered({
  ask,
  pane,
  error,
  saving,
  onReply,
}: {
  ask: Ask
  pane: React.RefObject<HTMLElement | null>
  error?: string
  saving?: boolean
  onReply: (reply: AskReply) => void
}) {
  const phone = useIsPhone()
  const first = startPick(ask)
  const [pick, setPick] = useState<string | null>(first)
  const [text, setText] = useState('')
  const state = answerState(ask)
  // An answer no agent has read can still change; a done or not-needed one has nothing to pick.
  const canChange = ask.status === 'sent' && ask.kind !== 'do_it' && ask.options.length > 0
  const changed = (pick !== null && pick !== first) || text.trim() !== ''
  const change = () => {
    if (!changed || saving) return
    onReply({ action: 'answer', option_key: pick ?? undefined, text: text.trim() || undefined })
  }
  const copy = () => {
    void navigator.clipboard?.writeText(ask.answer ?? '').then(
      () => toast('Answer copied'),
      () => undefined,
    )
  }
  return (
    <>
      <Notice tone={ask.asleep ? 'warn' : 'in'} className="max-w-2xl" title={ask.answer ? `You answered “${ask.answer}”.` : 'You answered.'}>
        {ask.asleep ? 'The chat is asleep. Open the chat and paste your answer.' : state.words}
      </Notice>
      {ask.asleep ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="secondary" icon="copy" onClick={copy}>
            Copy answer
          </Button>
          {ask.chatUrl ? (
            <Button variant="ghost" href={ask.chatUrl} external>
              Open chat
            </Button>
          ) : null}
        </div>
      ) : null}
      {canChange ? (
        <>
          <OptionGroup label="Your answer" value={pick} onValueChange={setPick} keysWithin={pane} onSubmit={change} className="max-w-2xl">
            {ask.options.map((o) => (
              <Option key={o.key} value={o.key} title={o.label} description={o.detail ?? undefined} price={o.price ?? undefined} recommended={o.recommended} />
            ))}
          </OptionGroup>
          <Field label="Or write your own answer" className="max-w-2xl">
            <Textarea
              value={text}
              maxLength={MAX_ANSWER}
              placeholder="Write it in your own words"
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                  e.preventDefault()
                  change()
                }
              }}
            />
          </Field>
          {error ? (
            <Notice tone="out" role="alert" className="max-w-2xl">
              {error}
            </Notice>
          ) : null}
          <div className="flex max-w-2xl flex-wrap items-center gap-2">
            <Button variant="primary" block={phone} loading={saving} disabled={!changed} onClick={change}>
              Change answer
            </Button>
          </div>
        </>
      ) : error ? (
        <Notice tone="out" role="alert" className="max-w-2xl">
          {error}
        </Notice>
      ) : null}
    </>
  )
}
