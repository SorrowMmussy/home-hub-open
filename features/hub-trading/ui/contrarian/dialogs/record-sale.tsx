// Record a sale: date, quantity (with "All"), price, fees, the exchange rate,
// the reason (prefilled from the open sell signal) and the reasoning. Selling every share closes the
// position: the dialog shows the result and asks the lesson (required). A partial sale is
// `kind: trim`, the last one `sell`. Paper only: this records a sale made at the broker.
import { Button, DateField, Field, Input, Money, Private, Select, Textarea, usePrivateText } from '@homehub/sdk'
import { useRef, useState } from 'react'
import { AFTER_RECORD, useHoldings, useWrite } from '../api'
import { useAnnounce } from '../blocks'
import { pct, shares, todayIso } from '../format'
import type { CompanyRef } from '../types'
import { SALE_REASONS } from './record-view'
import { CancelButton, FormDialog, SaveButton, fieldError, focusFirstError, parseNumber, saveError, useOpenKey } from './form'

type SaleBody = {
  kind: 'sell' | 'trim'
  trade_date: string
  company_id: number
  quantity: string
  price: number
  fees_eur: number
  fx?: number
  sale_reason: string
  reasoning: string
  lesson?: string
}

type Props = { open: boolean; onOpenChange: (open: boolean) => void; company: CompanyRef; signal?: string | null }

const REASONS = Object.entries(SALE_REASONS).map(([value, label]) => ({ value, label }))

function RecordSale({ open, onOpenChange, company, signal }: Props) {
  const announce = useAnnounce()
  const hide = usePrivateText()
  const root = useRef<HTMLDivElement | null>(null)
  const holdings = useHoldings(open)
  const holding = holdings.data?.rows.find((r) => r.company.id === company.id) ?? null
  const [date, setDate] = useState(todayIso)
  const [quantity, setQuantity] = useState('')
  const [priceText, setPrice] = useState('')
  const [fees, setFees] = useState('0')
  const [fx, setFx] = useState('')
  const [reason, setReason] = useState(signal && signal in SALE_REASONS ? signal : 'sell_point')
  const [reasoning, setReasoning] = useState('')
  const [lesson, setLesson] = useState('')
  const [tried, setTried] = useState(false)
  const write = useWrite<SaleBody>('POST', '/transactions', AFTER_RECORD)

  const q = parseNumber(quantity)
  const p = parseNumber(priceText)
  const rate = parseNumber(fx)
  const fee = fees.trim() === '' ? 0 : parseNumber(fees)
  const held = holding ? Number(holding.quantity) : null
  const closes = held !== null && q !== null && q > 0 && Math.abs(q - held) < 1e-9
  const proceeds = q !== null && p !== null ? (q * p) / (rate && rate > 0 ? rate : 1) - (fee ?? 0) : null
  const result = closes && proceeds !== null && holding?.cost_eur != null ? proceeds + (holding.realized_eur ?? 0) - holding.cost_eur : null
  const resultPct = result !== null && holding?.cost_eur ? result / holding.cost_eur : null

  const problems = (): Record<string, string> => {
    const next: Record<string, string> = {}
    if (!date) next.date = 'Enter the date of the sale.'
    if (q === null || q <= 0) next.quantity = 'Enter a quantity above 0.'
    else if (held !== null && q > held + 1e-9) next.quantity = `You hold ${hide(shares(held))}. Enter that or less.`
    if (p === null || p <= 0) next.price = 'Enter a price above 0.'
    if (fee === null || fee < 0) next.fees = 'Fees cannot be negative. Enter 0 or more.'
    if (fx && (rate === null || rate <= 0)) next.fx = 'Enter a rate above 0, or leave it empty.'
    if (!reasoning.trim()) next.reasoning = 'Write why you sell.'
    if (closes && !lesson.trim()) next.lesson = 'Write what this position taught you.'
    return next
  }
  const errors = tried ? problems() : {}

  const submit = () => {
    setTried(true)
    if (Object.keys(problems()).length || q === null || p === null) {
      focusFirstError(root)
      return
    }
    const body: SaleBody = {
      kind: closes ? 'sell' : 'trim',
      trade_date: date,
      company_id: company.id,
      quantity: String(q),
      price: p,
      fees_eur: fee ?? 0,
      sale_reason: reason,
      reasoning: reasoning.trim(),
    }
    if (rate) body.fx = rate
    if (closes) body.lesson = lesson.trim()
    write.mutate(body, {
      onSuccess: () => {
        announce('Sale recorded')
        onOpenChange(false)
      },
    })
  }

  const err = (field: string, api = field) => errors[field] ?? fieldError(write.error, api)
  const gain = resultPct !== null && resultPct > 0

  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Record a sale: ${company.symbol}`}
      description={company.name}
      onSubmit={submit}
      testId="record-sale"
      error={saveError(write.error)}
      actions={
        <>
          <CancelButton />
          <SaveButton saving={write.isPending}>Record sale</SaveButton>
        </>
      }
    >
      <div ref={root} className="flex flex-col gap-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <DateField label="Date" value={date} onValueChange={setDate} error={err('date', 'trade_date')} />
          <Field
            label="Quantity"
            error={err('quantity')}
            hint={
              holding ? (
                <>
                  You hold <Private reveal>{shares(holding.quantity)}</Private>.
                </>
              ) : undefined
            }
          >
            <div className="flex gap-2">
              <Input private inputMode="decimal" autoComplete="off" value={quantity} onChange={(e) => setQuantity(e.target.value)} className="min-w-0" />
              <Button variant="secondary" disabled={!holding} onClick={() => holding && setQuantity(holding.quantity)}>
                All
              </Button>
            </div>
          </Field>
          <Field label={`Price (${company.currency})`} error={err('price')}>
            <Input inputMode="decimal" autoComplete="off" value={priceText} onChange={(e) => setPrice(e.target.value)} />
          </Field>
          <Field label="Fees (EUR)" error={err('fees', 'fees_eur')}>
            <Input private inputMode="decimal" autoComplete="off" value={fees} onChange={(e) => setFees(e.target.value)} />
          </Field>
          <Field label={`Exchange rate (${company.currency} per EUR)`} hint="Leave it empty to use the rate of the day." error={err('fx')} optional>
            <Input inputMode="decimal" autoComplete="off" value={fx} onChange={(e) => setFx(e.target.value)} />
          </Field>
          <Field label="Reason" error={err('reason', 'sale_reason')}>
            <Select options={REASONS} value={reason} onValueChange={setReason} />
          </Field>
        </div>
        <Field label="Reasoning" error={err('reasoning')}>
          <Textarea value={reasoning} onChange={(e) => setReasoning(e.target.value)} />
        </Field>
        {closes ? (
          <>
            <div data-testid="sale-result" className="flex flex-col gap-0.5 rounded-lg bg-surface-2 px-3.5 py-3">
              <p className="text-meta text-fg-2">This sale closes the position. The result, about:</p>
              <p className={`text-body font-semibold tabular-nums ${gain ? 'text-in-ink' : 'text-fg'}`}>
                {pct(resultPct)}, {result === null ? 'Not known' : <Money amount={result} sign="always" />}
              </p>
            </div>
            <Field label="Lesson" hint="What did this position teach you?" error={err('lesson')}>
              <Textarea value={lesson} onChange={(e) => setLesson(e.target.value)} />
            </Field>
          </>
        ) : null}
      </div>
    </FormDialog>
  )
}

/** Record a sale (8.7). `signal`: the open sell reason that prefills the reason. */
export function RecordSaleDialog(props: Props) {
  const key = useOpenKey(props.open)
  return <RecordSale key={key} {...props} />
}
