// One record of the journal, read-only, with "Correct this record": a second step in the
// same dialog that asks why and the right values, then voids the record and stores the new one
// (`POST /transactions/{id}/correct`). Records are append-only: nothing is edited in place, so the
// correction is never the dialog's primary action.
import { Badge, Button, DateField, DialogClose, Facts, Field, Input, Money, Private, Textarea, formatNumber, type Fact } from '@homehub/sdk'
import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import { AFTER_RECORD, useWrite } from '../api'
import { BackendText, useAnnounce } from '../blocks'
import { day, levelsIn, longDay, pct, price as formatPrice, shares } from '../format'
import type { ClosedRow, Transaction } from '../types'
import { plain } from '../words'
import { CancelButton, FormDialog, SaveButton, fieldError, focusFirstError, parseNumber, saveError } from './form'

/* --------------------------------------------------------------- shared words */

/** The kind's icon is a thing, never a plus or a minus: beside a disclosure's chevron those read as open and close. */
export const KIND: Record<string, { word: string; icon: string }> = {
  buy: { word: 'Buy', icon: 'shopping-bag' },
  add: { word: 'Buy more', icon: 'shopping-bag' },
  trim: { word: 'Partial sale', icon: 'tag' },
  sell: { word: 'Sale', icon: 'tag' },
  dividend: { word: 'Dividend', icon: 'piggy' },
  cash_in: { word: 'Cash in', icon: 'wallet' },
  cash_out: { word: 'Cash out', icon: 'wallet' },
  note: { word: 'Note', icon: 'pencil' },
}

/** The word and icon of a record's kind; an unknown kind reads as sent, in sentence case. */
export const kindOf = (kind: string) => KIND[kind] ?? { word: kind.charAt(0).toUpperCase() + kind.slice(1).replace(/_/g, ' '), icon: 'file' }

export const SALE_REASONS: Record<string, string> = {
  sell_point: 'Sell point reached',
  thesis_break: 'Thesis broken',
  stop: 'Stop hit',
  take_profit: 'Taking profit',
  other: 'Other',
}

/** The seven questions of the buy checklist, by number. */
export const CHECKLIST = [
  'Down a lot while revenue and cash flow grow',
  'Fear overblown or priced in',
  'Cash flow positive, debt manageable',
  'Price below the conservative value',
  'Chart near support, not mid-fall',
  'Trust management',
  'Can sleep through another 30% drop',
]

const ANSWERS: Record<string, string> = { yes: 'Yes', no: 'No', not_sure: 'Not sure', unsure: 'Not sure' }

const TRADES = new Set(['buy', 'add', 'trim', 'sell'])

/** True for a buy, a buy more, a partial sale and a sale. */
export const isTrade = (t: Transaction) => TRADES.has(t.kind)

const currencyOf = (t: Transaction) => t.company?.currency ?? t.currency

/** The EUR value of a trade: its stored amount, else quantity × price ÷ the rate. */
export function tradeEur(t: Transaction): number | null {
  if (t.amount_eur !== null) return t.amount_eur
  const q = t.quantity === null ? NaN : Number(t.quantity)
  if (t.price === null || !Number.isFinite(q)) return null
  return (q * t.price) / (t.fx && t.fx > 0 ? t.fx : 1)
}

/**
 * The facts of a record for a meta line: "13.8613 shares at $16.36" and "€209.97" for a trade, the
 * amount for cash and a dividend, nothing for a note. Shares and euros hide in Present mode.
 */
export function tradeItems(t: Transaction): ReactNode[] {
  if (isTrade(t)) {
    const value = tradeEur(t)
    return [
      <Fragment key="trade">
        <Private reveal>{shares(t.quantity)}</Private> at {formatPrice(t.price, currencyOf(t))}
      </Fragment>,
      value === null ? null : <Money key="value" amount={value} />,
    ]
  }
  if (t.amount_eur !== null) return [<Money key="amount" amount={t.amount_eur} />]
  return []
}

/* ------------------------------------------------------------ rules and result */

/** The rule breaks of a record, as words: "Against checklist: 4, 5", "Outside the plan". */
export function ruleBreaks(t: Transaction): string[] {
  const out: string[] = []
  const against = (t.checklist ?? []).filter((a) => a.answer === 'no' || a.answer === 'not_sure' || a.answer === 'unsure').map((a) => a.item)
  if (against.length) out.push(`Against checklist: ${against.join(', ')}`)
  if (t.rule_breaks.some((r) => r.startsWith('outside_plan')) || t.risk_check?.allowed === false) out.push('Outside the plan')
  return out
}

/** The rule breaks of a record as warning badges. */
export function BreakBadges({ t }: { t: Transaction }) {
  return (
    <>
      {ruleBreaks(t).map((b) => (
        <Badge key={b} state="warning">
          {b}
        </Badge>
      ))}
    </>
  )
}

/**
 * The result of a closed position: "Result +94.1%, +€367 after 315 days." (`sentence`), or the
 * value alone for a labelled fact. A gain in the in-ink with a plus; a loss in plain ink, never red.
 */
export function ClosedResult({ closed, sentence = true }: { closed: ClosedRow; sentence?: boolean }) {
  const gain = (closed.result_pct ?? closed.result_eur ?? 0) > 0
  const days = closed.days_held
  return (
    <span className={gain ? 'font-medium text-in-ink' : 'font-medium text-fg'} data-testid="closed-result">
      {sentence ? 'Result ' : null}
      {pct(closed.result_pct)}
      {closed.result_eur !== null ? (
        <>
          , <Money amount={closed.result_eur} whole sign="always" />
        </>
      ) : null}
      {days !== null ? ` after ${formatNumber(days)} ${days === 1 ? 'day' : 'days'}` : null}
      {sentence ? '.' : null}
    </span>
  )
}

/* ------------------------------------------------------------------ the view */

/** "Sale of DUNM, 23 Oct", "Note on NWTL, 18 Nov", "Cash in, 6 Jan 2025". */
export function recordTitle(t: Transaction): string {
  const kind = kindOf(t.kind)
  const when = day(t.trade_date)
  if (!t.company) return `${kind.word}, ${when}`
  const link = t.kind === 'note' ? 'on' : t.kind === 'dividend' ? 'from' : 'of'
  return `${kind.word} ${link} ${t.company.symbol}, ${when}`
}

/** An exchange rate with the decimals it was typed with, at most 4 ("1.0834"). */
function rate(fx: number): string {
  return formatNumber(fx, { digits: Math.min(4, (String(fx).split('.')[1] ?? '').length) })
}

function facts(t: Transaction, closed: ClosedRow | null | undefined): Fact[] {
  const kind = kindOf(t.kind)
  const currency = currencyOf(t)
  const trade = isTrade(t)
  const items: Fact[] = [{ label: 'Kind', value: kind.word }]
  if (t.company) items.push({ label: 'Company', value: t.company.name })
  items.push({ label: 'Date', value: longDay(t.trade_date) })
  if (trade) {
    const value = tradeEur(t)
    items.push({ label: 'Shares', value: <Private reveal>{shares(t.quantity, { unit: false })}</Private> })
    items.push({ label: 'Price', value: formatPrice(t.price, currency) })
    items.push({ label: 'Value', value: value === null ? null : <Money amount={value} /> })
    if (t.fees_eur > 0) items.push({ label: 'Fees', value: <Money amount={t.fees_eur} /> })
    if (t.fx !== null && t.fx !== 1) items.push({ label: `Exchange rate (${currency} per EUR)`, value: rate(t.fx) })
  } else if (t.amount_eur !== null) {
    items.push({ label: 'Amount', value: <Money amount={t.amount_eur} /> })
  }
  if (t.sale_reason) items.push({ label: 'Reason', value: SALE_REASONS[t.sale_reason] ?? plain(t.sale_reason) })
  if (t.reasoning) items.push({ label: t.kind === 'note' ? 'Note' : 'Reasoning', value: <BackendText text={t.reasoning} currency={currency} /> })
  if (t.checklist && t.checklist.length > 0) {
    items.push({
      label: 'Checklist',
      value: (
        <ol className="flex flex-col gap-1">
          {t.checklist.map((a) => (
            <li key={a.item}>
              {a.item}. {CHECKLIST[a.item - 1] ?? `Question ${a.item}`}: <span className={a.answer === 'yes' ? undefined : 'font-medium'}>{ANSWERS[a.answer] ?? a.answer}</span>
            </li>
          ))}
        </ol>
      ),
    })
  }
  if (ruleBreaks(t).length > 0) {
    items.push({
      label: 'Rules',
      value: (
        <span className="flex flex-wrap gap-1.5">
          <BreakBadges t={t} />
        </span>
      ),
    })
  }
  if (t.risk_check) items.push({ label: 'Risk check', value: <BackendText text={levelsIn(plain(t.risk_check.reason), currency)} currency={currency} /> })
  if (closed) items.push({ label: 'Result', value: <ClosedResult closed={closed} sentence={false} /> })
  const lesson = t.lesson ?? closed?.lesson
  if (lesson) items.push({ label: 'Lesson', value: <BackendText text={lesson} currency={currency} /> })
  if (t.void) items.push({ label: 'Corrected', value: <BackendText text={t.voided_reason} currency={currency} /> })
  return items
}

/* ------------------------------------------------------------ the correction */

type CorrectBody = { reason: string; record?: Record<string, unknown>; text?: string }

type Draft = { date: string; quantity: string; price: string; fx: string; fees: string; amount: string; reasoning: string; lesson: string }

function draftOf(t: Transaction): Draft {
  return {
    date: t.trade_date ?? '',
    quantity: t.quantity ?? '',
    price: t.price === null ? '' : String(t.price),
    fx: t.fx === null ? '' : String(t.fx),
    fees: String(t.fees_eur ?? 0),
    amount: t.amount_eur === null ? '' : String(t.amount_eur),
    reasoning: t.reasoning,
    lesson: t.lesson ?? '',
  }
}

/** The record dialog: the record as facts, then "Correct this record" as a second step. */
export function RecordViewDialog({
  open,
  onOpenChange,
  record: t,
  closed,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  record: Transaction
  closed?: ClosedRow | null
}) {
  const announce = useAnnounce()
  const [step, setStep] = useState<'view' | 'correct'>('view')
  const [draft, setDraft] = useState<Draft>(() => draftOf(t))
  const [reason, setReason] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const write = useWrite<CorrectBody>('POST', `/transactions/${t.id}/correct`, AFTER_RECORD)
  const trade = isTrade(t)
  const note = t.kind === 'note'
  const currency = currencyOf(t)
  const content = useRef<HTMLDivElement | null>(null)
  const reasonField = useRef<HTMLTextAreaElement | null>(null)
  const correctButton = useRef<HTMLButtonElement | null>(null)
  // After a step change focus goes to the step's first control: the reason, or back to "Correct this record".
  const moved = useRef(false)
  useEffect(() => {
    if (!moved.current) return
    moved.current = false
    if (step === 'correct') reasonField.current?.focus()
    else correctButton.current?.focus()
  }, [step])
  const go = (next: 'view' | 'correct') => {
    moved.current = true
    setStep(next)
  }

  const change = (next: boolean) => {
    if (!next) {
      setStep('view')
      setDraft(draftOf(t))
      setReason('')
      setErrors({})
      write.reset()
    }
    onOpenChange(next)
  }
  const set = (key: keyof Draft) => (value: string) => setDraft((d) => ({ ...d, [key]: value }))

  const submit = () => {
    if (step === 'view') return
    const next: Record<string, string> = {}
    if (!reason.trim()) next.reason = 'Say why this record is corrected.'
    let body: CorrectBody
    if (note) {
      if (!draft.reasoning.trim()) next.reasoning = 'Write the note.'
      body = { reason: reason.trim(), text: draft.reasoning.trim() }
    } else {
      if (!draft.date) next.date = 'Enter the date.'
      const record: Record<string, unknown> = { kind: t.kind, trade_date: draft.date, company_id: t.company?.id ?? null, reasoning: draft.reasoning.trim() }
      if (trade) {
        const q = parseNumber(draft.quantity)
        const p = parseNumber(draft.price)
        const fx = parseNumber(draft.fx)
        const fees = parseNumber(draft.fees) ?? 0
        if (q === null || q <= 0) next.quantity = 'Enter the number of shares, for example 3.5'
        if (p === null || p <= 0) next.price = 'Enter a price, for example 24.73'
        if (fees < 0) next.fees = 'Fees cannot be below 0.'
        Object.assign(record, {
          quantity: q === null ? null : String(q),
          price: p,
          fx: fx,
          fees_eur: fees,
          checklist: t.checklist,
          sale_reason: t.sale_reason,
          lesson: draft.lesson.trim() || null,
        })
      } else {
        const a = parseNumber(draft.amount)
        if (a === null || a <= 0) next.amount = 'Enter an amount above 0, for example 250'
        record.amount_eur = a
      }
      body = { reason: reason.trim(), record }
    }
    setErrors(next)
    if (Object.keys(next).length) {
      focusFirstError(content)
      return
    }
    write.mutate(body, {
      onSuccess: () => {
        announce('Record corrected')
        change(false)
      },
    })
  }

  const err = (field: string, api = field) => errors[field] ?? fieldError(write.error, api)
  const symbol = t.company ? `: ${t.company.symbol}` : ''

  return (
    <FormDialog
      open={open}
      onOpenChange={change}
      title={step === 'view' ? recordTitle(t) : `Correct this record${symbol}`}
      step={step === 'correct' ? 'Step 2 of 2' : undefined}
      description={step === 'correct' ? 'The record stays in the journal, struck through, and the corrected one takes its place.' : undefined}
      onSubmit={submit}
      testId="record-view"
      error={step === 'correct' ? saveError(write.error) : null}
      back={
        step === 'correct' ? (
          <Button variant="ghost" onClick={() => go('view')}>
            Back
          </Button>
        ) : undefined
      }
      actions={
        step === 'view' ? (
          <>
            <DialogClose asChild>
              <Button variant="ghost">Close</Button>
            </DialogClose>
            {!t.void && (
              <Button ref={correctButton} variant="secondary" onClick={() => go('correct')}>
                Correct this record
              </Button>
            )}
          </>
        ) : (
          <>
            <CancelButton />
            <SaveButton saving={write.isPending}>Save correction</SaveButton>
          </>
        )
      }
    >
      <div ref={content} className="flex flex-col gap-4">
        {step === 'view' ? (
          <Facts items={facts(t, closed)} />
        ) : (
          <>
            <Field label="Why the correction" error={err('reason')}>
              <Textarea ref={reasonField} value={reason} onChange={(e) => setReason(e.target.value)} />
            </Field>
            {!note && <DateField label="Date" value={draft.date} onValueChange={set('date')} error={err('date', 'trade_date')} />}
            {trade && (
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <Field label="Shares" error={err('quantity')}>
                  <Input private inputMode="decimal" value={draft.quantity} onChange={(e) => set('quantity')(e.target.value)} />
                </Field>
                <Field label={`Price (${currency})`} error={err('price')}>
                  <Input inputMode="decimal" value={draft.price} onChange={(e) => set('price')(e.target.value)} />
                </Field>
                <Field label="Fees (EUR)" error={err('fees', 'fees_eur')}>
                  <Input private inputMode="decimal" value={draft.fees} onChange={(e) => set('fees')(e.target.value)} />
                </Field>
                <Field label={`Exchange rate (${currency} per EUR)`} error={err('fx')}>
                  <Input inputMode="decimal" value={draft.fx} onChange={(e) => set('fx')(e.target.value)} />
                </Field>
              </div>
            )}
            {!trade && !note && (
              <Field label="Amount (EUR)" error={err('amount', 'amount_eur')}>
                <Input private inputMode="decimal" value={draft.amount} onChange={(e) => set('amount')(e.target.value)} />
              </Field>
            )}
            <Field label={note ? 'Note' : 'Reasoning'} error={err('reasoning', note ? 'text' : 'reasoning')}>
              <Textarea value={draft.reasoning} onChange={(e) => set('reasoning')(e.target.value)} />
            </Field>
            {t.lesson !== null && (
              <Field label="Lesson" error={err('lesson')}>
                <Textarea value={draft.lesson} onChange={(e) => set('lesson')(e.target.value)} />
              </Field>
            )}
          </>
        )}
      </div>
    </FormDialog>
  )
}
