// Watch a company: search by ticker or name (`GET /lookup`), then Watch. A company
// the SEC's list does not know is added by hand: name, ticker, exchange, currency; its fair values are
// typed by hand on its page. The search and the form by hand are two views of one dialog.
import { Button, ErrorState, Field, Input, MetaList, Row, Rows, SearchField, Select, SkeletonRows } from '@homehub/sdk'
import { useRef, useState } from 'react'
import { useLookup, useWrite } from '../api'
import { StatusBadge, useAnnounce, useDebounced } from '../blocks'
import type { CompanyDetail, LookupRow } from '../types'
import { CancelButton, FormDialog, SaveButton, focusFirstError, saveError } from './form'

type TrackBody = { symbol?: string; cik?: number; exchange?: string; name?: string; currency?: string }

const CURRENCIES = ['USD', 'EUR', 'GBP', 'CAD', 'CHF'].map((c) => ({ value: c, label: c }))

export type ByHand = { name: string; symbol: string; exchange: string; currency: string }

const EMPTY: ByHand = { name: '', symbol: '', exchange: '', currency: 'USD' }

/** What is wrong with a company typed by hand, field by field; empty when it can be saved. */
export function byHandErrors(hand: ByHand): Partial<Record<keyof ByHand, string>> {
  const errors: Partial<Record<keyof ByHand, string>> = {}
  if (!hand.name.trim()) errors.name = 'Enter the company name'
  if (!/^[A-Za-z0-9.-]{1,20}$/.test(hand.symbol.trim())) errors.symbol = 'Enter the ticker, for example NWTL'
  if (!hand.exchange.trim()) errors.exchange = 'Enter the exchange, for example NYSE or XETRA'
  return errors
}

export function WatchDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const [text, setText] = useState('')
  const [manual, setManual] = useState(false)
  const [hand, setHand] = useState<ByHand>(EMPTY)
  const [errors, setErrors] = useState<Partial<Record<keyof ByHand, string>>>({})
  const fields = useRef<HTMLDivElement | null>(null)
  const q = useDebounced(text.trim(), 250)
  const found = useLookup(q)
  const announce = useAnnounce()
  const save = useWrite<TrackBody, CompanyDetail>('POST', '/companies', ['/watchlist', '/summary', '/candidates', '/companies'])
  const rows = found.data?.rows ?? []
  const close = () => {
    onOpenChange(false)
    setText('')
    setManual(false)
    setHand(EMPTY)
    setErrors({})
    save.reset()
  }
  const toSearch = () => {
    setManual(false)
    setErrors({})
    save.reset()
  }
  const watch = (c: LookupRow) =>
    save.mutate(
      { symbol: c.symbol },
      {
        onSuccess: () => {
          announce(`Watching ${c.symbol}`)
          close()
        },
      },
    )
  const addByHand = () => {
    const wrong = byHandErrors(hand)
    setErrors(wrong)
    if (Object.keys(wrong).length > 0) {
      focusFirstError(fields)
      return
    }
    const symbol = hand.symbol.trim().toUpperCase()
    save.mutate(
      { symbol, exchange: hand.exchange.trim().toUpperCase(), name: hand.name.trim(), currency: hand.currency },
      {
        onSuccess: () => {
          announce(`Watching ${symbol}`)
          close()
        },
      },
    )
  }
  // Enter in the search watches the first company found, once the list matches what is typed.
  const watchFirst = () => {
    const first = rows[0]
    if (first && q === text.trim() && first.tracking !== 'owner' && !save.isPending) watch(first)
  }
  const pending = save.isPending ? save.variables?.symbol : undefined

  let results
  if (!q) results = null
  else if (found.isError) results = <ErrorState title="Couldn't search the list" onRetry={() => void found.refetch()} />
  else if (!found.data) results = <SkeletonRows count={3} data-first-load="" />
  else if (rows.length === 0) results = <p className="text-meta text-fg-2">No company matches “{q}” in the SEC&apos;s list.</p>
  else
    results = (
      <Rows aria-label="Companies found">
        {rows.slice(0, 4).map((c) => (
          <Row
            key={c.id}
            title={c.name}
            description={<MetaList items={[c.symbol, c.exchange]} />}
            action={
              c.tracking === 'owner' ? (
                <StatusBadge kind="watching" />
              ) : (
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => watch(c)}
                  loading={pending === c.symbol}
                  disabled={save.isPending && pending !== c.symbol}
                  aria-label={`Watch ${c.symbol}`}
                >
                  Watch
                </Button>
              )
            }
          />
        ))}
      </Rows>
    )

  return (
    <FormDialog
      open={open}
      onOpenChange={(o) => (o ? onOpenChange(true) : close())}
      title="Watch a company"
      testId="watch-dialog"
      onSubmit={manual ? addByHand : watchFirst}
      error={saveError(save.error)}
      back={
        manual ? (
          <Button variant="ghost" onClick={toSearch}>
            Back to the search
          </Button>
        ) : undefined
      }
      actions={
        manual ? (
          <>
            <CancelButton />
            <SaveButton saving={save.isPending}>Watch</SaveButton>
          </>
        ) : (
          <CancelButton />
        )
      }
    >
      {!manual ? (
        <>
          <SearchField
            label="Ticker or name"
            labelHidden={false}
            placeholder="For example Northwind"
            value={text}
            onValueChange={setText}
            autoComplete="off"
            data-testid="watch-search"
          />
          {/* keeps its height while the results change, so the dialog does not jump */}
          <div className="min-h-44">{results}</div>
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-meta text-fg-2">Not in the list?</span>
            <Button variant="ghost" size="sm" onClick={() => setManual(true)}>
              Add it by hand
            </Button>
          </div>
        </>
      ) : (
        <div ref={fields} className="flex flex-col gap-4">
          <p className="text-meta text-fg-2">A company outside the SEC&apos;s list has no filings here: you set its fair values by hand.</p>
          <Field label="Name" error={errors.name}>
            <Input autoFocus autoComplete="off" value={hand.name} onChange={(e) => setHand({ ...hand, name: e.target.value })} />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Ticker" error={errors.symbol}>
              <Input autoComplete="off" value={hand.symbol} onChange={(e) => setHand({ ...hand, symbol: e.target.value })} />
            </Field>
            <Field label="Exchange" error={errors.exchange}>
              <Input autoComplete="off" value={hand.exchange} onChange={(e) => setHand({ ...hand, exchange: e.target.value })} />
            </Field>
          </div>
          <Field label="Currency">
            <Select options={CURRENCIES} value={hand.currency} onValueChange={(currency) => setHand({ ...hand, currency })} />
          </Field>
        </div>
      )}
    </FormDialog>
  )
}
