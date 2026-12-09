// Change an input: the input, its value, the reason (required), a
// source link, and how long it holds ("until the next annual report" or "until I clear it"). It
// shows the fair values before, and after saving the ones the new valuation version gives (there is
// no preview route: the version is written on save). A number changes only by the owner's input.
import { DataTable, Field, Input, RadioGroup, SectionHeader, Select, Textarea, type RadioOption } from '@homehub/sdk'
import { useId, useRef, useState } from 'react'
import { useWrite } from '../api'
import { useAnnounce } from '../blocks'
import { price } from '../format'
import type { CompanyDetail, ValuationVersion } from '../types'
import { CancelButton, FormDialog, SaveButton, fieldError, focusFirstError, parseNumber, saveError, useOpenKey } from './form'

type Body = { field: string; value: number | boolean; reason: string; source_url: string; applies_until: 'cleared' | 'next_annual'; version_no: number | null }
type Answer = { version: ValuationVersion | null }

type Unit = 'pct' | 'money' | 'times' | 'switch' | 'plain'

/** The inputs the owner may set (valuation.OVERRIDE_FIELDS, minus one-offs, which need a filing). */
export const INPUT_FIELDS: { value: string; label: string; unit: Unit }[] = [
  { value: 'fair_value_cons', label: 'Conservative fair value', unit: 'money' },
  { value: 'fair_value_base', label: 'Base fair value (sell point)', unit: 'money' },
  { value: 'eps_cons', label: 'Earnings per share, conservative', unit: 'money' },
  { value: 'eps_base', label: 'Earnings per share, base', unit: 'money' },
  { value: 'growth_cons', label: 'Growth a year, conservative', unit: 'pct' },
  { value: 'growth_base', label: 'Growth a year, base', unit: 'pct' },
  { value: 'guidance', label: 'Growth from guidance', unit: 'pct' },
  { value: 'pe_exit_cons', label: 'Exit multiple, conservative', unit: 'times' },
  { value: 'pe_exit_base', label: 'Exit multiple, base', unit: 'times' },
  { value: 'margin_of_safety', label: 'Margin of safety', unit: 'pct' },
  { value: 'risk_discount', label: 'Risk discount', unit: 'pct' },
  { value: 'adr_ratio', label: 'ADR ratio (shares per ADR)', unit: 'plain' },
  { value: 'caution', label: 'Caution (half size)', unit: 'switch' },
]

export const fieldLabel = (field: string) => INPUT_FIELDS.find((f) => f.value === field)?.label ?? field.replace(/_/g, ' ')

const ON_OFF: RadioOption[] = [
  { value: 'yes', label: 'On' },
  { value: 'no', label: 'Off' },
]

const UNTIL: RadioOption[] = [
  { value: 'next_annual', label: 'Until the next annual report' },
  { value: 'cleared', label: 'Until I clear it' },
]

type Values = Pick<ValuationVersion, 'fair_cons' | 'buy_price' | 'sell_point'> | null

/** The fair values before the change and, once it is saved, after it. */
function BeforeAfter({ before, after, saved, currency }: { before: Values; after: Values; saved: boolean; currency: string }) {
  const id = useId()
  const rows = [
    { key: 'cons', label: 'Conservative value', before: before?.fair_cons, after: after?.fair_cons },
    { key: 'buy', label: 'Buy price', before: before?.buy_price, after: after?.buy_price },
    { key: 'sell', label: 'Sell point', before: before?.sell_point, after: after?.sell_point },
  ]
  return (
    <section aria-labelledby={id} className="flex flex-col gap-2" data-testid="input-before-after">
      <SectionHeader id={id} title="Fair values" level={3} description={saved ? undefined : 'The values after the change show here once it is saved.'} />
      <DataTable
        caption="Fair values before and after the change"
        rowKey="key"
        rows={rows}
        columns={[
          { key: 'level', header: 'Level', cell: (row) => row.label },
          { key: 'before', header: 'Before', numeric: true, cell: (row) => price(row.before, currency) },
          ...(saved ? [{ key: 'after', header: 'After', numeric: true, cell: (row: (typeof rows)[number]) => price(row.after, currency) }] : []),
        ]}
      />
    </section>
  )
}

type Props = { open: boolean; onOpenChange: (open: boolean) => void; company: CompanyDetail }

function ChangeInput({ open, onOpenChange, company }: Props) {
  const c = company.company
  const current = company.valuation.current
  const root = useRef<HTMLDivElement | null>(null)
  const [field, setField] = useState(INPUT_FIELDS[0]?.value ?? '')
  const [text, setText] = useState('')
  const [on, setOn] = useState<'yes' | 'no'>('yes')
  const [reason, setReason] = useState('')
  const [source, setSource] = useState('')
  const [until, setUntil] = useState<'cleared' | 'next_annual'>('next_annual')
  const [tried, setTried] = useState(false)
  const [after, setAfter] = useState<ValuationVersion | null | undefined>(undefined)
  const save = useWrite<Body, Answer>('POST', `/companies/${c.id}/overrides`, ['/companies', '/holdings', '/summary', '/candidates', '/watchlist'])
  const announce = useAnnounce()

  const spec = INPUT_FIELDS.find((f) => f.value === field) ?? INPUT_FIELDS[0]
  const unit = spec?.unit ?? 'plain'
  const n = parseNumber(text)
  const positive = unit === 'money' || unit === 'times' || unit === 'plain'
  const badLink = Boolean(source.trim()) && !/^https?:\/\//.test(source.trim())
  const valueError =
    tried && unit !== 'switch' && n === null ? 'Type a number.' : tried && positive && n !== null && n <= 0 ? 'Type a number above 0.' : fieldError(save.error, 'value')
  const reasonError = tried && !reason.trim() ? 'Say why: the owner of the number is you.' : fieldError(save.error, 'reason')
  const sourceError = tried && badLink ? 'A link starts with https://.' : fieldError(save.error, 'source_url')

  const submit = () => {
    setTried(true)
    if (!reason.trim() || (unit !== 'switch' && n === null) || badLink || (positive && n !== null && n <= 0)) {
      focusFirstError(root)
      return
    }
    const value = unit === 'switch' ? on === 'yes' : unit === 'pct' ? Math.round((n ?? 0) * 1000) / 100000 : (n ?? 0)
    save.mutate(
      { field, value, reason: reason.trim(), source_url: source.trim(), applies_until: until, version_no: current?.version_no ?? null },
      {
        onSuccess: (data) => {
          announce('Input saved')
          setAfter(data?.version ?? null)
        },
      },
    )
  }

  const saved = after !== undefined
  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Change an input: ${c.symbol}`}
      description={saved ? 'Saved as a new valuation version.' : undefined}
      onSubmit={saved ? () => onOpenChange(false) : submit}
      size="lg"
      testId="change-input-dialog"
      error={saved ? null : saveError(save.error)}
      actions={
        saved ? (
          <CancelButton>Close</CancelButton>
        ) : (
          <>
            <CancelButton />
            <SaveButton saving={save.isPending}>Save the input</SaveButton>
          </>
        )
      }
    >
      <div ref={root} className="flex flex-col gap-4">
        {!saved ? (
          <>
            <Field label="Input">
              <Select options={INPUT_FIELDS.map((f) => ({ value: f.value, label: f.label }))} value={field} onValueChange={setField} />
            </Field>
            {unit === 'switch' ? (
              <Field label="Value">
                <RadioGroup options={ON_OFF} value={on} onValueChange={(v) => setOn(v as 'yes' | 'no')} className="flex-row flex-wrap gap-x-6" />
              </Field>
            ) : (
              <Field
                label={unit === 'pct' ? 'Value (%)' : unit === 'money' ? `Value (${c.currency})` : 'Value'}
                error={valueError}
                hint={unit === 'pct' ? 'In percent: 3.5 means 3.5% a year.' : undefined}
              >
                <Input inputMode="decimal" autoComplete="off" value={text} onChange={(e) => setText(e.target.value)} />
              </Field>
            )}
            <Field label="Reason" error={reasonError}>
              <Textarea value={reason} onChange={(e) => setReason(e.target.value)} />
            </Field>
            <Field label="Source link" error={sourceError} optional>
              <Input type="url" placeholder="https://" value={source} onChange={(e) => setSource(e.target.value)} />
            </Field>
            <Field label="How long it holds">
              <RadioGroup options={UNTIL} value={until} onValueChange={(v) => setUntil(v as 'cleared' | 'next_annual')} />
            </Field>
          </>
        ) : null}
        <BeforeAfter before={current} after={after ?? null} saved={saved} currency={c.currency} />
      </div>
    </FormDialog>
  )
}

/** Change one input of a company's valuation; the fair values are worked out again on save. */
export function ChangeInputDialog(props: Props) {
  const key = useOpenKey(props.open)
  return <ChangeInput key={key} {...props} />
}
