// A roadmap's answered questions, folded away: "Answered 2". An answer no agent has read yet can
// still change ("Change", then "Change answer" or "Keep answer").
import { Badge, Button, Disclosure, Field, Notice, Option, OptionGroup, Row, Rows, Textarea, toast } from '@homehub/sdk'
import { useEffect, useRef, useState } from 'react'
import { MAX_ANSWER } from '../chats/Ask'
import { answerError, answeredLocally, shortDate, useAnswerDecision, type AnswerChoice, type Decision } from './api'

export function AnsweredDecisions({ answered }: { answered: Decision[] }) {
  if (answered.length === 0) return null
  const unread = answered.some((d) => d.seen_at === null)
  return (
    // One full-width row at the foot of the roadmap; opened, its rows line up with the title.
    <Disclosure title="Answered" count={answered.length} data-testid="answered" buttonProps={{ className: 'mx-0 w-full rounded-none px-(--card-pad)' }}>
      <div className="-mb-3 px-(--card-pad)">
        {unread ? <p className="text-meta text-fg-2">Agents have not read it yet, so you can still change it.</p> : null}
        <Rows aria-label="Answered questions">
          {answered.map((d) => (
            <AnsweredRow key={d.id} decision={d} />
          ))}
        </Rows>
      </div>
    </Disclosure>
  )
}

/**
 * Focus follows the flow: an answer moves it to "Change", "Change" to the options, "Keep answer" back
 * to "Change". `next(to)` asks for it; it moves after the next render.
 */
function useFollowFocus() {
  const target = useRef<'change' | 'options' | null>(null)
  const changeRef = useRef<HTMLButtonElement>(null)
  const optionsRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!target.current) return
    const element = target.current === 'change' ? changeRef.current : optionsRef.current?.querySelector<HTMLElement>('[aria-checked="true"], [role="radio"]')
    if (element) {
      element.focus()
      target.current = null
    }
  })
  return { next: (to: 'change' | 'options') => (target.current = to), changeRef, optionsRef }
}

function AnsweredRow({ decision }: { decision: Decision }) {
  const answer = useAnswerDecision()
  const [changing, setChanging] = useState(false)
  // Shown at once; dropped as soon as the server's copy moves on.
  const [local, setLocal] = useState<{ base: string | null; decision: Decision } | null>(null)
  const shown = local && local.base === decision.answered_at ? local.decision : decision
  const first = shown.answer_option !== null ? String(shown.answer_option) : null
  const [pick, setPick] = useState<string | null>(first)
  const [text, setText] = useState('')
  const { next: focusNext, changeRef, optionsRef } = useFollowFocus()
  const unread = shown.seen_at === null
  const changed = (pick !== null && pick !== first) || text.trim() !== ''

  const send = () => {
    if (!changed || answer.isPending) return
    const choice: AnswerChoice = text.trim() ? (pick !== null && pick !== first ? { text: `${shown.options[Number(pick)] ?? ''}: ${text.trim()}` } : { text: text.trim() }) : { option: Number(pick) }
    setLocal({ base: decision.answered_at, decision: answeredLocally(shown, choice) })
    setChanging(false)
    focusNext('change')
    answer.mutate(
      { project: decision.project, key: decision.key, ...choice },
      {
        onSuccess: () => toast('Answer changed'),
        onError: () => setLocal(null),
      },
    )
  }

  const start = () => {
    if (answer.isPending) return
    answer.reset()
    setPick(first)
    setText('')
    setChanging(true)
    focusNext('options')
  }

  return (
    <Row
      title={<span className="font-normal text-fg-2">{shown.question}</span>}
      description={
        <span className="text-body font-medium text-fg">
          <span className="sr-only">Your answer: </span>
          {shown.answer}
        </span>
      }
      value={shown.answered_at ? <time dateTime={shown.answered_at}>{shortDate(shown.answered_at)}</time> : undefined}
      below={
        unread || changing || answer.isError ? (
          <span className="flex flex-col items-start gap-3">
            {unread ? <Badge tone="neutral">Not read yet</Badge> : null}
            {changing ? (
              <span className="flex w-full max-w-2xl flex-col gap-3 text-body text-fg">
                <OptionGroup ref={optionsRef} label={`Your answer to: ${shown.question}`} value={pick} onValueChange={setPick} onSubmit={send}>
                  {shown.options.map((label, i) => (
                    <Option
                      key={`${i}:${label}`}
                      value={String(i)}
                      title={label}
                      description={shown.option_details?.[i]?.detail ?? undefined}
                      price={shown.option_details?.[i]?.price ?? undefined}
                      recommended={i === shown.default}
                    />
                  ))}
                </OptionGroup>
                <Field label="Or write your own answer">
                  <Textarea
                    value={text}
                    maxLength={MAX_ANSWER}
                    placeholder="Write it in your own words"
                    onChange={(e) => setText(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
                        e.preventDefault()
                        send()
                      }
                    }}
                  />
                </Field>
                <span className="flex flex-wrap gap-2">
                  <Button variant="primary" disabled={!changed} onClick={send}>
                    Change answer
                  </Button>
                  <Button
                    variant="ghost"
                    onClick={() => {
                      setChanging(false)
                      focusNext('change')
                    }}
                  >
                    Keep answer
                  </Button>
                </span>
              </span>
            ) : null}
            {answer.isError ? (
              <Notice tone="out" role="alert">
                {answerError(answer.error)}
              </Notice>
            ) : null}
          </span>
        ) : undefined
      }
      action={
        unread && !changing ? (
          <Button
            ref={changeRef}
            variant="ghost"
            size="sm"
            aria-label={`Change your answer to: ${shown.question}`}
            aria-disabled={answer.isPending || undefined}
            onClick={start}
          >
            Change
          </Button>
        ) : undefined
      }
    />
  )
}
