// Cash and dividends: the kind (Cash in, Cash out, Dividend), the date, the
// amount in EUR and a note; a dividend also names the company (one of the holdings).
// `POST /transactions`. The title, the submit and the toast follow the kind.
import { DateField, Field, Input, RadioGroup, Select, Textarea, type RadioOption } from '@homehub/sdk'
import { useRef, useState } from 'react'
import { AFTER_RECORD, useHoldings, useWrite } from '../api'
import { useAnnounce } from '../blocks'
import { todayIso } from '../format'
import { CancelButton, FormDialog, SaveButton, fieldError, focusFirstError, parseNumber, saveError, useOpenKey } from './form'

export type CashKind = 'cash_in' | 'cash_out' | 'dividend'

const KINDS: RadioOption[] = [
  { value: 'cash_in', label: 'Cash in' },
  { value: 'cash_out', label: 'Cash out' },
  { value: 'dividend', label: 'Dividend' },
]

type CashBody = { kind: CashKind; trade_date: string; amount_eur: number; reasoning: string; company_id?: number }

type Props = { open: boolean; onOpenChange: (open: boolean) => void; kind?: CashKind }

function Cash({ open, onOpenChange, kind: initial = 'cash_in' }: Props) {
  const announce = useAnnounce()
  const root = useRef<HTMLDivElement | null>(null)
  const holdings = useHoldings(open)
  const [kind, setKind] = useState<CashKind>(initial)
  const [date, setDate] = useState(todayIso)
  const [amount, setAmount] = useState('')
  const [note, setNote] = useState('')
  const [company, setCompany] = useState('')
  const [tried, setTried] = useState(false)
  const write = useWrite<CashBody>('POST', '/transactions', AFTER_RECORD)
  const companies = (holdings.data?.rows ?? []).map((r) => ({ value: String(r.company.id), label: `${r.company.name} (${r.company.symbol})` }))
  const dividend = kind === 'dividend'

  const value = parseNumber(amount)
  const problems = (): Record<string, string> => {
    const next: Record<string, string> = {}
    if (!date) next.date = 'Enter the date.'
    if (value === null || value <= 0) next.amount = 'Enter an amount above 0.'
    if (dividend && !company) next.company = 'Choose the company that paid it.'
    return next
  }
  const errors = tried ? problems() : {}

  const submit = () => {
    setTried(true)
    if (Object.keys(problems()).length || value === null) {
      focusFirstError(root)
      return
    }
    const body: CashBody = { kind, trade_date: date, amount_eur: value, reasoning: note.trim() }
    if (dividend) body.company_id = Number(company)
    write.mutate(body, {
      onSuccess: () => {
        announce(dividend ? 'Dividend recorded' : 'Cash recorded')
        onOpenChange(false)
      },
    })
  }

  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      title={dividend ? 'Record a dividend' : 'Record cash in or out'}
      onSubmit={submit}
      testId="cash-dialog"
      error={saveError(write.error)}
      actions={
        <>
          <CancelButton />
          <SaveButton saving={write.isPending}>{dividend ? 'Record dividend' : 'Record cash'}</SaveButton>
        </>
      }
    >
      <div ref={root} className="flex flex-col gap-4">
        <Field label="Kind">
          <RadioGroup options={KINDS} value={kind} onValueChange={(v) => setKind(v as CashKind)} className="flex-row flex-wrap gap-x-6" />
        </Field>
        {dividend ? (
          <Field label="Company" error={errors.company ?? fieldError(write.error, 'company_id')}>
            <Select options={companies} value={company || undefined} onValueChange={setCompany} placeholder="Choose a holding" />
          </Field>
        ) : null}
        <div className="grid gap-4 sm:grid-cols-2">
          <DateField label="Date" value={date} onValueChange={setDate} error={errors.date ?? fieldError(write.error, 'trade_date')} />
          <Field label="Amount (EUR)" error={errors.amount ?? fieldError(write.error, 'amount_eur')}>
            <Input private inputMode="decimal" autoComplete="off" value={amount} onChange={(e) => setAmount(e.target.value)} />
          </Field>
        </div>
        <Field label="Note" error={fieldError(write.error, 'reasoning')} optional>
          <Textarea value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
      </div>
    </FormDialog>
  )
}

/** Cash in or out, and dividends (8.7). `kind` preselects one. */
export function CashDialog(props: Props) {
  const key = useOpenKey(props.open)
  return <Cash key={key} {...props} />
}
