// Journal section (entries as in 1.3): this company's records and notes, newest
// first, each a kit `Disclosure` (closed: the kind and day, the trade and its value or the note's
// text, the lesson and the rule breaks; opened: the reasoning in full and "Open the record", which
// opens the record dialog of the Journal).
// A closed position reads as one sentence ("Closed on 23 Oct: −46.5%, −€181 after 260 days.").
// "Add a note" is the section's action.
import { Button, Disclosure, EmptyState, ErrorState, Icon, Money, Sheet, SheetSection, SkeletonRows, cn, formatNumber } from '@homehub/sdk'
import { useState, type ReactNode } from 'react'
import { useCompanyJournal, useJournalStats } from '../api'
import { BackendText, MetaLine, Refetch, useStale } from '../blocks'
import { NoteDialog } from '../dialogs/note'
import { BreakBadges, RecordViewDialog, kindOf, ruleBreaks, tradeItems } from '../dialogs/record-view'
import { day, pct } from '../format'
import type { ClosedRow, CompanyDetail, JournalStats, PositionOut, Transaction } from '../types'

const DAY_MS = 86_400_000

/** Whole days between two ISO dates, or null when one is missing. */
function daysBetween(from: string | null, to: string | null): number | null {
  if (!from || !to) return null
  const n = Math.round((Date.parse(to) - Date.parse(from)) / DAY_MS)
  return Number.isFinite(n) ? n : null
}

/** "Closed on 23 Oct: −46.5%, −€181 after 260 days." A gain in the in-ink with a plus; a loss in plain ink. */
function ClosedLine({ p }: { p: PositionOut }) {
  const gain = (p.result_pct ?? p.realized_eur ?? 0) > 0
  const days = daysBetween(p.opened_at, p.closed_at)
  return (
    <p className="text-body text-fg" data-testid="closed-result">
      Closed on {day(p.closed_at)}:{' '}
      <span className={cn('font-medium', gain ? 'text-in-ink' : 'text-fg')}>
        {pct(p.result_pct)}
        {p.realized_eur !== null ? (
          <>
            , <Money amount={p.realized_eur} whole sign="always" />
          </>
        ) : null}
      </span>
      {days !== null ? ` after ${formatNumber(days)} ${days === 1 ? 'day' : 'days'}` : null}.
    </p>
  )
}

/** Struck through, for a record that was corrected. */
function struck(node: ReactNode, on: boolean): ReactNode {
  return on ? <span className="line-through">{node}</span> : node
}

/** The closed position a closing sale belongs to, from the journal's results. */
function closedFor(t: Transaction, stats: JournalStats | undefined): ClosedRow | null {
  if (t.kind !== 'sell' || t.position_id === null) return null
  return stats?.closed.find((c) => c.position_id === t.position_id) ?? null
}

/**
 * One record. Closed: the kind and its day, the trade ("3.141 shares at $31.20", its euro value) or
 * the note's text, the lesson and the rule breaks. Opened: the reasoning in full and "Open the record".
 */
function Entry({ t, onOpenRecord }: { t: Transaction; onOpenRecord: () => void }) {
  const kind = kindOf(t.kind)
  const note = t.kind === 'note'
  const currency = t.company?.currency ?? t.currency
  const items = tradeItems(t)
  const breaks = t.void ? [] : ruleBreaks(t)
  const description = note
    ? t.reasoning
      ? struck(<BackendText text={t.reasoning} currency={currency} />, t.void)
      : undefined
    : items.some((item) => item !== null)
      ? <MetaLine items={items.map((item, i) => (item === null ? null : <span key={i}>{struck(item, t.void)}</span>))} />
      : undefined

  let below: ReactNode
  if (t.void) {
    below = (
      <>
        Corrected: <BackendText text={t.voided_reason} currency={currency} />
      </>
    )
  } else if (t.lesson || breaks.length) {
    below = (
      <>
        {t.lesson ? (
          <span className="block text-fg-2">
            Lesson: <BackendText text={t.lesson} currency={currency} />
          </span>
        ) : null}
        {breaks.length ? (
          <span className="mt-1 flex flex-wrap gap-1.5">
            <BreakBadges t={t} />
          </span>
        ) : null}
      </>
    )
  }

  return (
    <Disclosure
      data-testid="journal-row"
      data-void={t.void ? 'true' : undefined}
      leading={<Icon name={kind.icon} />}
      title={t.void ? <span className="text-fg-3 line-through">{kind.word}</span> : kind.word}
      aside={day(t.trade_date ?? t.created_at)}
      description={description}
      below={below}
    >
      <div className="flex flex-col items-start gap-3">
        {note ? null : t.reasoning ? (
          <p className={cn('text-body whitespace-pre-line text-fg-2', t.void && 'line-through')}>
            <BackendText text={t.reasoning} currency={currency} />
          </p>
        ) : (
          <p className="text-body text-fg-3">No reasoning written.</p>
        )}
        <Button variant="secondary" size="sm" aria-haspopup="dialog" onClick={onOpenRecord}>
          Open the record
        </Button>
      </div>
    </Disclosure>
  )
}

export function JournalSection({ d }: { d: CompanyDetail }) {
  const journal = useCompanyJournal(d.company.id)
  const stale = useStale(journal)
  const stats = useJournalStats()
  const [open, setOpen] = useState(false)
  const [record, setRecord] = useState<Transaction | null>(null)
  const [viewing, setViewing] = useState(false)
  const closed = (journal.data?.positions ?? []).filter((p) => p.status === 'closed')

  let body
  if (journal.isError) body = <ErrorState title="Couldn't load the records" onRetry={() => void journal.refetch()} />
  else if (!journal.data) body = <SkeletonRows count={5} data-first-load="" />
  else if (journal.data.rows.length === 0) body = <EmptyState title="Nothing recorded for this company yet" data-testid="journal-empty" />
  else {
    body = (
      <Refetch busy={stale}>
        {closed.length > 0 ? (
          <div className="mb-3 flex flex-col gap-1">
            {closed.map((p) => (
              <ClosedLine key={p.id} p={p} />
            ))}
          </div>
        ) : null}
        <div className="flex flex-col" data-testid="journal-entries">
          {journal.data.rows.map((t) => (
            <Entry
              key={t.id}
              t={t}
              onOpenRecord={() => {
                setRecord(t)
                setViewing(true)
              }}
            />
          ))}
        </div>
      </Refetch>
    )
  }

  return (
    <Sheet>
      <SheetSection
        title="Records and notes"
        data-block=""
        data-testid="journal-block"
        action={
          <Button variant="secondary" size="sm" icon="plus" onClick={() => setOpen(true)}>
            Add a note
          </Button>
        }
      >
        {body}
      </SheetSection>
      <NoteDialog open={open} onOpenChange={setOpen} company={d.company} />
      {record ? <RecordViewDialog key={record.id} open={viewing} onOpenChange={setViewing} record={record} closed={closedFor(record, stats.data)} /> : null}
    </Sheet>
  )
}
