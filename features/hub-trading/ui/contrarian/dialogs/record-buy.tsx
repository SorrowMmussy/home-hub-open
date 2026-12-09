// Record a buy: one scrolling form in four parts, Trade, Plan check,
// Checklist and Why. Opened without a company it starts with a search (step 1 of 2). The plan
// check recomputes (`POST /plan`, 300 ms after the last keystroke) as the price and the size
// change, in a part of fixed height, and shows the risk layer's verdict before saving. A buy is
// recorded with any answers and any verdict (the trade already happened at the broker): every "No"
// and "Not sure" is stored as a rule break, and an "outside the plan" buy is stored with that
// verdict, never refused. Paper only: this records, it places nothing.
import {
  Badge,
  Button,
  DateField,
  ErrorState,
  Facts,
  Field,
  Input,
  Money,
  Notice,
  RadioGroup,
  Row,
  Rows,
  SearchField,
  SectionHeader,
  Skeleton,
  SkeletonRows,
  Textarea,
  usePrivateText,
  type RadioOption,
} from '@homehub/sdk'
import { forwardRef, useEffect, useId, useImperativeHandle, useRef, useState, type ReactNode } from 'react'
import { AFTER_RECORD, useCompany, useLookup, usePlan, useWrite } from '../api'
import { Eur, MetaLine, Refetch, useAnnounce, useDebounced } from '../blocks'
import { levelsIn, price as fmtPrice, todayIso, weight } from '../format'
import type { BuyPlan, CompanyDetail, CompanyRef } from '../types'
import { evidenceLines, holdsAmount, plain, tidyAmounts } from '../words'
import { CancelButton, FormDialog, SaveButton, focusFirstError, parseNumber, saveError, useOpenKey } from './form'

/* ------------------------------------------------------- helpers of every dialog */


/* ------------------------------------------------------------------- the form */

type Answer = 'yes' | 'no' | 'not_sure'
const ANSWERS: RadioOption[] = [
  { value: 'yes', label: 'Yes' },
  { value: 'no', label: 'No' },
  { value: 'not_sure', label: 'Not sure' },
]

export type BuyForm = {
  day: string
  quantity: string
  price: string
  fees: string
  fx: string
  size: 'full' | 'half'
  answers: Record<number, Answer | null>
  thesis: string
  fear: string
  reasoning: string
}

export type BuyErrors = Partial<Record<'day' | 'quantity' | 'price' | 'fees' | 'fx' | 'thesis' | 'reasoning' | 'answers', string>>

/** The checks of the form before it is sent (the API checks again). */
export function validateBuy(f: BuyForm, firstBuy: boolean): BuyErrors {
  const e: BuyErrors = {}
  if (!/^\d{4}-\d{2}-\d{2}$/.test(f.day)) e.day = 'Enter the trade date.'
  else if (f.day > todayIso()) e.day = 'The trade date is in the future. Enter the day you bought.'
  const q = parseNumber(f.quantity)
  if (q === null || q <= 0) e.quantity = 'Enter the number of shares, for example 3.4.'
  const p = parseNumber(f.price)
  if (p === null || p <= 0) e.price = 'Enter the price per share, for example 30.10.'
  const fees = f.fees.trim() === '' ? 0 : parseNumber(f.fees)
  if (fees === null || fees < 0) e.fees = 'Enter the fees in EUR, or leave it empty.'
  const fx = parseNumber(f.fx)
  if (fx === null || fx <= 0) e.fx = 'Enter the exchange rate of the trade, for example 1.08.'
  if (firstBuy && !f.thesis.trim()) e.thesis = 'Write down the fear and why you think it is overblown.'
  if (!f.reasoning.trim()) e.reasoning = firstBuy ? 'Say why you bought.' : 'Say what changed and why you added.'
  if (Object.values(f.answers).some((a) => a === null)) e.answers = 'Answer every question (Not sure is an answer).'
  return e
}

/** The body of `POST /transactions` for the form. */
export function buyBody(f: BuyForm, companyId: number, firstBuy: boolean) {
  return {
    kind: 'buy' as const,
    trade_date: f.day,
    company_id: companyId,
    quantity: String(parseNumber(f.quantity)),
    price: parseNumber(f.price),
    fx: parseNumber(f.fx),
    fees_eur: f.fees.trim() === '' ? 0 : parseNumber(f.fees),
    reasoning: f.reasoning.trim(),
    checklist: Object.entries(f.answers).map(([item, answer]) => ({ item: Number(item), answer: answer ?? 'not_sure' })),
    size: f.size,
    ...(firstBuy ? { thesis: { thesis: f.thesis.trim(), fear_narrative: f.fear.trim() } } : {}),
  }
}

function prefills(plan: BuyPlan | null): Record<number, Answer | null> {
  return Object.fromEntries((plan?.checklist ?? []).map((c) => [c.item, (c.prefill as Answer | null) ?? null]))
}

function blankForm(detail: CompanyDetail): BuyForm {
  const plan = detail.plan_preview
  const p = detail.price?.value
  return {
    day: todayIso(),
    quantity: plan?.quantity ? String(Number(plan.quantity)) : '',
    price: p ? String(p) : '',
    fees: '',
    fx: detail.fx_per_eur ? String(detail.fx_per_eur) : '',
    size: 'full',
    answers: prefills(plan),
    thesis: '',
    fear: '',
    reasoning: '',
  }
}

/* ------------------------------------------------------------- company search */

function CompanySearch({ text, onText, onPick }: { text: string; onText: (text: string) => void; onPick: (c: CompanyRef) => void }) {
  const q = useDebounced(text, 250)
  const found = useLookup(q)
  const rows = found.data?.rows ?? []
  return (
    <div className="flex flex-col gap-3">
      <SearchField
        label="Search for the company"
        placeholder="Ticker or name"
        value={text}
        onValueChange={onText}
        autoComplete="off"
        data-testid="buy-search"
      />
      <div className="min-h-[264px]">
        {found.isError ? (
          <ErrorState title="Couldn't search the companies" onRetry={() => void found.refetch()} />
        ) : q.trim() && found.isSuccess && rows.length === 0 ? (
          <p className="text-body text-fg-2">No company matches “{q.trim()}”.</p>
        ) : rows.length > 0 ? (
          <Rows aria-label="Companies found">
            {rows.slice(0, 6).map((c) => (
              <Row key={c.id} title={c.name} description={<MetaLine items={[c.symbol, c.exchange]} />} onClick={() => onPick(c)} />
            ))}
          </Rows>
        ) : (
          <p className="text-body text-fg-2">Type a ticker or a name to find the company you bought.</p>
        )}
      </div>
    </div>
  )
}

/* ---------------------------------------------------------------- plan check */

/** The risk layer's reason in plain words ("Step 2 needs a price at or below the buy price $32.26."). */
function riskReason(reason: string, currency: string): string {
  const text = plain(levelsIn(reason, currency), { currency })
  if (!text) return ''
  const sentence = text.charAt(0).toUpperCase() + text.slice(1)
  return /[.!?]$/.test(sentence) ? sentence : `${sentence}.`
}

/** The verdict of the risk layer: within the plan, or outside it and why. Shown before saving; never blocks. */
function Verdict({ decision, currency }: { decision: BuyPlan['decision']; currency: string }) {
  const hide = usePrivateText()
  if (decision.allowed) return <Badge state="ok">Within the plan</Badge>
  const reason = riskReason(decision.reason, currency)
  return (
    <span className="flex flex-col items-start gap-1">
      <Badge state="warning">Outside the plan</Badge>
      {reason ? <span className="text-meta text-fg-2">{holdsAmount(reason) ? hide(reason) : reason}</span> : null}
    </span>
  )
}

/** The computed part: step, sizes, stop, worst case and the risk layer's verdict, in a part of fixed height. */
export function PlanCheck({ plan, typedEur, loading, currency, failed }: { plan: BuyPlan | null; typedEur: number | null; loading: boolean; currency: string; failed: boolean }) {
  const id = useId()
  let body: ReactNode
  if (!plan && loading) body = <Skeleton className="h-[164px]" data-first-load="" />
  else if (failed && !plan) body = <Notice tone="warn">Couldn&apos;t work out the plan. You can still record the buy.</Notice>
  else if (!plan) body = <p className="text-body text-fg-2">Type the price to see the plan.</p>
  else if (!plan.has_budget)
    body = (
      <Notice tone="info" title="No budget set for Contrarian">
        The buy is recorded as not checked. Set the budget to see sizes and risk checks.
      </Notice>
    )
  else
    body = (
      <Refetch busy={loading}>
        <Facts
          columns={2}
          items={[
            { label: 'Step', value: plan.tranche_no ? `${plan.tranche_no} of 3` : undefined },
            { label: 'Planned for this step', value: plan.tranche_eur === null ? undefined : <Money amount={plan.tranche_eur} /> },
            { label: 'This buy, as typed', value: typedEur === null ? undefined : <Money amount={typedEur} /> },
            { label: 'Stop', value: plan.stop === null ? undefined : fmtPrice(plan.stop, currency) },
            {
              label: 'Worst case at the stop',
              value:
                plan.worst_loss_eur === null ? undefined : (
                  <>
                    <Eur value={Math.abs(plan.worst_loss_eur)} whole />, {weight(plan.worst_loss_pct_capital)} of capital
                  </>
                ),
            },
            {
              label: 'Risk check',
              value: (
                <span data-testid="plan-decision">
                  <Verdict decision={plan.decision} currency={currency} />
                </span>
              ),
            },
          ]}
        />
      </Refetch>
    )
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3" data-testid="plan-check" aria-busy={loading || undefined}>
      <SectionHeader id={id} title="Plan check" level={3} />
      <div className="min-h-[164px]">{body}</div>
    </section>
  )
}

/* ------------------------------------------------------------------ the form */

type Save = ReturnType<typeof useWrite<ReturnType<typeof buyBody>, { risk_check: { allowed: boolean } | null }>>
type FormHandle = { submit: () => void }

/** A question of the checklist, its evidence in plain words (an amount hidden whole in Present mode) and its answer. */
function Question({ item, question, evidence, value, error, onChange }: { item: number; question: string; evidence: string; value: Answer | null; error: string | null; onChange: (a: Answer) => void }) {
  const hide = usePrivateText()
  const lines = evidenceLines(evidence).map((line) => tidyAmounts(line))
  return (
    <div data-testid={`check-${item}`}>
      <Field
        label={`${item}. ${plain(question)}`}
        hint={
          lines.length > 0
            ? lines.map((line, i) => (
                <span key={i} className="block">
                  {holdsAmount(line) ? hide(line) : line}
                </span>
              ))
            : undefined
        }
        error={error}
      >
        <RadioGroup options={ANSWERS} value={value} onValueChange={(v) => onChange(v as Answer)} className="flex-row flex-wrap gap-x-6" />
      </Field>
    </div>
  )
}

/**
 * `focusDay`: the form came after the search step, so the date takes focus (the picked result is gone).
 * When the dialog opens on the form, the kit's own first focus does it, and nothing may take focus
 * before the kit has noted what opened the dialog (it gives focus back there on close).
 */
const BuyFormBody = forwardRef<FormHandle, { detail: CompanyDetail; save: Save; onDone: () => void; focusDay: boolean }>(function BuyFormBody({ detail, save, onDone, focusDay }, ref) {
  const announce = useAnnounce()
  const root = useRef<HTMLDivElement | null>(null)
  const firstBuy = !detail.held
  const currency = detail.company.currency
  const caution = detail.screen.badges.caution
  const planner = usePlan()
  const [plan, setPlan] = useState<BuyPlan | null>(detail.plan_preview)
  const [form, setForm] = useState<BuyForm>(() => blankForm(detail))
  const [tried, setTried] = useState(false)
  const prefilled = useRef(detail.plan_preview !== null)
  const set = <K extends keyof BuyForm>(key: K, value: BuyForm[K]) => setForm((f) => ({ ...f, [key]: value }))

  // the plan follows the typed price and size, 300 ms after the last keystroke
  const typedPrice = useDebounced(parseNumber(form.price), 300)
  const size = form.size
  const { mutate } = planner
  useEffect(() => {
    if (!typedPrice || typedPrice <= 0) return
    mutate(
      { company_id: detail.company.id, price: typedPrice, size },
      {
        onSuccess: (next) => {
          setPlan(next)
          // the checklist answers and the quantity start from the first plan's prefills, once
          if (prefilled.current) return
          prefilled.current = true
          setForm((f) => ({ ...f, answers: prefills(next), quantity: f.quantity || (next.quantity ? String(Number(next.quantity)) : '') }))
        },
      },
    )
  }, [typedPrice, size, detail.company.id, mutate])

  const errors = tried ? validateBuy(form, firstBuy) : {}
  const q = parseNumber(form.quantity)
  const p = parseNumber(form.price)
  const fx = parseNumber(form.fx)
  const typedEur = q && p && fx ? (q * p) / fx : null
  const sizes: RadioOption[] = [
    { value: 'full', label: 'Full' },
    { value: 'half', label: 'Half', disabled: !caution, description: caution ? undefined : 'Only with a caution flag' },
  ]

  const submit = () => {
    setTried(true)
    if (Object.keys(validateBuy(form, firstBuy)).length > 0) {
      focusFirstError(root)
      return
    }
    save.mutate(buyBody(form, detail.company.id, firstBuy), {
      onSuccess: (done) => {
        announce(done?.risk_check && !done.risk_check.allowed ? 'Buy recorded, outside the plan' : 'Buy recorded')
        onDone()
      },
    })
  }
  useImperativeHandle(ref, () => ({ submit }))

  const checklist = plan?.checklist ?? []
  return (
    <div ref={root} className="flex flex-col gap-6">
      <section className="flex flex-col gap-3" aria-label="Trade">
        <SectionHeader title="Trade" level={3} />
        <div className="grid gap-4 sm:grid-cols-2">
          <DateField label="Date" value={form.day} onValueChange={(v) => set('day', v)} error={errors.day} autoFocus={focusDay} data-testid="buy-day" />
          <Field label="Quantity (shares)" error={errors.quantity}>
            <Input private inputMode="decimal" autoComplete="off" value={form.quantity} onChange={(e) => set('quantity', e.target.value)} data-testid="buy-quantity" />
          </Field>
          <Field label={`Price (${currency})`} error={errors.price}>
            <Input inputMode="decimal" autoComplete="off" value={form.price} onChange={(e) => set('price', e.target.value)} data-testid="buy-price" />
          </Field>
          <Field label="Fees (EUR)" error={errors.fees} optional>
            <Input private inputMode="decimal" autoComplete="off" value={form.fees} onChange={(e) => set('fees', e.target.value)} placeholder="0" />
          </Field>
          <Field label={`Exchange rate (${currency} per EUR)`} error={errors.fx}>
            <Input inputMode="decimal" autoComplete="off" value={form.fx} onChange={(e) => set('fx', e.target.value)} />
          </Field>
          {firstBuy ? (
            <Field label="Size">
              <RadioGroup options={sizes} value={form.size} onValueChange={(v) => set('size', v as BuyForm['size'])} className="flex-row flex-wrap gap-x-6" data-testid="buy-size" />
            </Field>
          ) : null}
        </div>
      </section>

      <PlanCheck plan={plan} typedEur={typedEur} loading={planner.isPending} currency={currency} failed={planner.isError} />

      <section className="flex flex-col gap-3" aria-label="Checklist">
        <SectionHeader title="Checklist" level={3} description={checklist.length > 0 ? 'Every No and Not sure is kept with the buy as a rule break.' : undefined} />
        {checklist.length === 0 ? (
          <p className="text-body text-fg-2">The questions appear with the plan.</p>
        ) : (
          <div className="flex flex-col gap-5">
            {checklist.map((c) => {
              const value = form.answers[c.item] ?? null
              return (
                <Question
                  key={c.item}
                  item={c.item}
                  question={c.question}
                  evidence={c.evidence}
                  value={value}
                  error={errors.answers && value === null ? 'Choose an answer. Not sure is one too.' : null}
                  onChange={(a) => set('answers', { ...form.answers, [c.item]: a })}
                />
              )
            })}
          </div>
        )}
      </section>

      <section className="flex flex-col gap-3" aria-label="Why">
        <SectionHeader title="Why" level={3} />
        {firstBuy ? (
          <>
            <Field label="Thesis" error={errors.thesis} hint="What is the fear, and why is it overblown?">
              <Textarea value={form.thesis} onChange={(e) => set('thesis', e.target.value)} data-testid="buy-thesis" />
            </Field>
            <Field label="The fear, in the market's words" optional>
              <Textarea rows={2} value={form.fear} onChange={(e) => set('fear', e.target.value)} />
            </Field>
          </>
        ) : detail.thesis ? (
          <div className="flex flex-col gap-1">
            <p className="text-meta font-medium text-fg">Thesis</p>
            <p className="text-body text-fg-2">{detail.thesis.thesis}</p>
          </div>
        ) : null}
        <Field label={firstBuy ? 'Why this trade' : 'What changed, and why add now'} error={errors.reasoning}>
          <Textarea value={form.reasoning} onChange={(e) => set('reasoning', e.target.value)} data-testid="buy-reasoning" />
        </Field>
      </section>
    </div>
  )
})

/* -------------------------------------------------------------------- dialog */

function RecordBuy({ open, onOpenChange, company }: { open: boolean; onOpenChange: (open: boolean) => void; company?: CompanyRef | null }) {
  const [picked, setPicked] = useState<CompanyRef | null>(null)
  const [search, setSearch] = useState('')
  const chosen = company ?? picked
  const detail = useCompany(open && chosen ? chosen.id : null)
  const save = useWrite<ReturnType<typeof buyBody>, { risk_check: { allowed: boolean } | null }>('POST', '/transactions', AFTER_RECORD)
  const form = useRef<FormHandle | null>(null)
  const searching = !company
  const ready = Boolean(chosen && detail.data && detail.data.company.id === chosen.id)
  const d = ready ? detail.data : undefined
  const currency = chosen?.currency ?? 'USD'
  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      title={chosen ? `Record a buy of ${chosen.symbol}` : 'Record a buy'}
      step={searching ? (chosen ? 'Step 2 of 2' : 'Step 1 of 2') : undefined}
      description={
        d ? <MetaLine items={[d.company.name, d.price ? `${fmtPrice(d.price.value, currency)} on the last close` : 'No price yet']} /> : chosen ? chosen.name : undefined
      }
      size="lg"
      testId="record-buy-dialog"
      onSubmit={() => form.current?.submit()}
      error={saveError(save.error)}
      back={
        searching && chosen ? (
          <Button
            variant="ghost"
            onClick={() => {
              save.reset()
              setPicked(null)
            }}
          >
            Back to the search
          </Button>
        ) : undefined
      }
      actions={
        <>
          <CancelButton />
          {d ? (
            <SaveButton saving={save.isPending} testId="buy-save">
              Record the buy
            </SaveButton>
          ) : null}
        </>
      }
    >
      {!chosen ? (
        <CompanySearch text={search} onText={setSearch} onPick={setPicked} />
      ) : detail.isError && !d ? (
        <ErrorState title={`Couldn't load ${chosen.symbol}`} onRetry={() => void detail.refetch()} />
      ) : !d ? (
        <SkeletonRows count={8} data-first-load="" />
      ) : (
        <BuyFormBody key={d.company.id} ref={form} detail={d} save={save} onDone={() => onOpenChange(false)} focusDay={searching} />
      )}
    </FormDialog>
  )
}

/** Record a buy. With `company` it opens on the form; without, it starts with a search. */
export function RecordBuyDialog({ open, onOpenChange, company }: { open: boolean; onOpenChange: (open: boolean) => void; company?: CompanyRef | null }) {
  const key = useOpenKey(open)
  return <RecordBuy key={key} open={open} onOpenChange={onOpenChange} company={company} />
}
