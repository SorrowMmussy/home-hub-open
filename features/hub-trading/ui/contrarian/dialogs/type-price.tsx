// Type a price: the price, its day, and a reason when it replaces the
// provider's price of that day. It is kept as typed. If it changes a stage the dialog says so
// before saving.
import { DateField, Field, Input, Notice, Textarea } from '@homehub/sdk'
import { useRef, useState } from 'react'
import { AFTER_RECORD, useWrite } from '../api'
import { useAnnounce } from '../blocks'
import { price as fmtPrice, todayIso } from '../format'
import type { CompanyRef, Quote } from '../types'
import { CancelButton, FormDialog, SaveButton, fieldError, focusFirstError, parseNumber, saveError, useOpenKey } from './form'

type Body = { price: number; day: string; reason: string }

/** What the typed price does to the stage, in words, before saving. */
export function stageWarning(value: number | null, stop: number | null, sellPoint?: number | null): string | null {
  if (value === null || value <= 0) return null
  if (stop !== null && value <= stop) return 'This price is under the stop: it raises the stop signal.'
  if (sellPoint !== null && sellPoint !== undefined && value >= sellPoint) return 'This price is at the sell point: it raises the sell signal.'
  return null
}

type Props = {
  open: boolean
  onOpenChange: (open: boolean) => void
  company: CompanyRef | null
  stop: number | null
  /** The provider's latest price: a typed price for the same day replaces it and needs a reason. */
  providerPrice?: Quote | null
  sellPoint?: number | null
}

function TypePrice({ open, onOpenChange, company, stop, providerPrice = null, sellPoint = null }: Props) {
  const root = useRef<HTMLDivElement | null>(null)
  const [text, setText] = useState('')
  const [dayText, setDay] = useState(todayIso)
  const [reason, setReason] = useState('')
  const [tried, setTried] = useState(false)
  const save = useWrite<Body>('PUT', `/companies/${company?.id ?? 0}/price`, AFTER_RECORD)
  const announce = useAnnounce()

  const currency = company?.currency ?? 'USD'
  const value = parseNumber(text)
  const validDay = /^\d{4}-\d{2}-\d{2}$/.test(dayText)
  const replaces = providerPrice !== null && providerPrice.source !== 'typed' && providerPrice.as_of === dayText
  const priceError = tried && (value === null || value <= 0) ? 'Type the price, above 0.' : fieldError(save.error, 'price')
  const dayError = tried && !validDay ? 'Pick the day of this price.' : fieldError(save.error, 'day')
  const reasonError = tried && replaces && !reason.trim() ? "Say why it replaces the provider's price." : fieldError(save.error, 'reason')
  const warning = stageWarning(value, stop, sellPoint)

  const submit = () => {
    setTried(true)
    if (!company || value === null || value <= 0 || !validDay || (replaces && !reason.trim())) {
      focusFirstError(root)
      return
    }
    save.mutate(
      { price: value, day: dayText, reason: reason.trim() },
      {
        onSuccess: () => {
          announce('Price saved')
          onOpenChange(false)
        },
      },
    )
  }

  return (
    <FormDialog
      open={open && company !== null}
      onOpenChange={onOpenChange}
      title={`Type a price for ${company?.symbol ?? ''}`}
      onSubmit={submit}
      testId="type-price-dialog"
      error={saveError(save.error)}
      actions={
        <>
          <CancelButton />
          <SaveButton saving={save.isPending}>Save the price</SaveButton>
        </>
      }
    >
      <div ref={root} className="flex flex-col gap-4">
        <Field label={`Price (${currency})`} error={priceError} hint={stop !== null ? `The stop is at ${fmtPrice(stop, currency)}.` : undefined}>
          <Input inputMode="decimal" autoComplete="off" value={text} onChange={(e) => setText(e.target.value)} />
        </Field>
        <DateField label="Day" value={dayText} onValueChange={setDay} error={dayError} />
        <Field
          label="Reason"
          optional={!replaces}
          hint={replaces ? "It replaces the provider's price of that day, so say why." : undefined}
          error={reasonError}
        >
          <Textarea value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        {warning ? (
          <Notice tone="warn" data-testid="price-warning">
            {warning}
          </Notice>
        ) : null}
      </div>
    </FormDialog>
  )
}

/** Type a price for a company by hand. Renders nothing without a company. */
export function TypePriceDialog(props: Props) {
  const key = useOpenKey(props.open, props.company?.id)
  return <TypePrice key={key} {...props} />
}
