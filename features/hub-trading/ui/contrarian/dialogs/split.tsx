// Record a split: the ex-date, the ratio ("2 for 1") and the reason; shows
// the stop, the levels and the share count before and after (every level divides by the ratio, the
// share count multiplies). The split is recorded, nothing is traded.
import { DataTable, DateField, Field, Input, Private, SectionHeader, Textarea } from '@homehub/sdk'
import { useId, useRef, useState, type ReactNode } from 'react'
import { useWrite } from '../api'
import { useAnnounce } from '../blocks'
import { NOT_SET, price, shares, todayIso } from '../format'
import type { CompanyDetail } from '../types'
import { CancelButton, FormDialog, SaveButton, fieldError, focusFirstError, parseNumber, saveError, useOpenKey } from './form'

type Body = { ex_date: string; ratio: number; reason: string }

/** "2 for 1" is 2, "1 for 10" is 0.1, "3:2" is 1.5, "2" is 2; anything else null. */
export function parseRatio(text: string): number | null {
  const t = text.trim().toLowerCase()
  const m = /^(\d+(?:[.,]\d+)?)\s*(?:for|:|\/|-for-)\s*(\d+(?:[.,]\d+)?)$/.exec(t)
  if (m) {
    const a = parseNumber(m[1] ?? '')
    const b = parseNumber(m[2] ?? '')
    return a && b ? a / b : null
  }
  const n = parseNumber(t)
  return n !== null && n > 0 ? n : null
}

type Props = { open: boolean; onOpenChange: (open: boolean) => void; company: CompanyDetail }

type PreviewRow = { key: string; label: string; before: ReactNode; after: ReactNode }

function Split({ open, onOpenChange, company }: Props) {
  const c = company.company
  const root = useRef<HTMLDivElement | null>(null)
  const previewId = useId()
  const [date, setDate] = useState(todayIso)
  const [text, setText] = useState('')
  const [reason, setReason] = useState('')
  const [tried, setTried] = useState(false)
  const save = useWrite<Body>('POST', `/companies/${c.id}/splits`, ['/companies', '/holdings', '/summary', '/journal', '/candidates', '/watchlist'])
  const announce = useAnnounce()

  const ratio = parseRatio(text)
  const validDate = /^\d{4}-\d{2}-\d{2}$/.test(date)
  const ratioError = tried && (ratio === null || ratio === 1) ? 'Type the ratio, like "2 for 1".' : fieldError(save.error, 'ratio')
  const dateError = tried && !validDate ? 'Pick the ex-date.' : fieldError(save.error, 'ex_date')
  const reasonError = tried && !reason.trim() ? 'Say where the split is announced.' : fieldError(save.error, 'reason')

  const l = company.levels
  const plan = company.position?.plan
  const qty = company.position && company.position.status === 'open' ? Number(company.position.quantity) : null
  const r = ratio && ratio !== 1 ? ratio : null
  const level = (label: string, before: number | null): PreviewRow => ({
    key: label,
    label,
    before: price(before, c.currency),
    after: r && before !== null ? price(before / r, c.currency) : NOT_SET,
  })
  const rows: PreviewRow[] = [
    level('Stop', plan?.stop ?? l.stop),
    level('Buy price', l.buy_price),
    level('Sell point', l.sell_point),
    ...(plan?.tranche_levels ?? []).map((v, i) => level(`Step ${i + 1}`, v)),
    ...(qty !== null
      ? [
          {
            key: 'shares',
            label: 'Shares',
            before: <Private reveal>{shares(qty)}</Private>,
            after: r ? <Private reveal>{shares(Math.round(qty * r * 10000) / 10000)}</Private> : NOT_SET,
          },
        ]
      : []),
  ]

  const submit = () => {
    setTried(true)
    if (ratio === null || ratio === 1 || !reason.trim() || !validDate) {
      focusFirstError(root)
      return
    }
    save.mutate(
      { ex_date: date, ratio, reason: reason.trim() },
      {
        onSuccess: () => {
          announce('Split recorded')
          onOpenChange(false)
        },
      },
    )
  }

  return (
    <FormDialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Record a split: ${c.symbol}`}
      onSubmit={submit}
      testId="split-dialog"
      error={saveError(save.error)}
      actions={
        <>
          <CancelButton />
          <SaveButton saving={save.isPending}>Record the split</SaveButton>
        </>
      }
    >
      <div ref={root} className="flex flex-col gap-4">
        <DateField label="Ex-date" value={date} onValueChange={setDate} error={dateError} />
        <Field label="Ratio" error={ratioError} hint={'"2 for 1" doubles the shares; "1 for 10" is a reverse split.'}>
          <Input autoComplete="off" placeholder="2 for 1" value={text} onChange={(e) => setText(e.target.value)} />
        </Field>
        <Field label="Reason" error={reasonError}>
          <Textarea value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <section aria-labelledby={previewId} className="flex flex-col gap-2">
          <SectionHeader id={previewId} title="Before and after" level={3} />
          <DataTable
            caption="Before and after the split"
            rowKey="key"
            rows={rows}
            data-testid="split-preview"
            columns={[
              { key: 'level', header: 'Level', cell: (row) => row.label },
              { key: 'before', header: 'Before', numeric: true, cell: (row) => row.before },
              { key: 'after', header: 'After', numeric: true, cell: (row) => row.after },
            ]}
          />
        </section>
      </div>
    </FormDialog>
  )
}

/** Record a split of a company's shares. */
export function SplitDialog(props: Props) {
  const key = useOpenKey(props.open)
  return <Split key={key} {...props} />
}
