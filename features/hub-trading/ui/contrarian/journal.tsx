// Journal: what the owner did, why, and what it taught. One sheet:
// Results (`GET /journal/stats`, hidden until the first closed position), the toolbar (the five
// kinds, filtered on the server; a search over the loaded entries; Add a note, the screen's one
// primary) and the log by day (`GET /journal?kind=&limit=`). Each entry is a kit `Disclosure` that
// opens in place: its reasoning, then "Open the record", which opens the record dialog.
import {
  Button,
  Chip,
  ChipGroup,
  Disclosure,
  EmptyState,
  ErrorState,
  Icon,
  SearchField,
  Sheet,
  SheetSection,
  SkeletonRows,
  SkeletonStat,
  Stat,
  Toolbar,
  ToolbarSpacer,
  cn,
} from '@homehub/sdk'
import { useId, useMemo, useState, type ReactNode } from 'react'
import { useJournal, useJournalStats } from './api'
import { BackendText, MetaLine, Refetch, useStale } from './blocks'
import { NoteDialog } from './dialogs/note'
import { BreakBadges, ClosedResult, RecordViewDialog, kindOf, ruleBreaks, tradeItems } from './dialogs/record-view'
import { day, pct } from './format'
import { TabPage } from './frame'
import type { ClosedRow, JournalStats, Transaction } from './types'

const PAGE = 20

/** A reasoning longer than this is clamped to two lines with "Show all". */
const LONG = 120

type Filter = 'all' | 'buys' | 'sales' | 'notes' | 'lessons'

const FILTERS: { id: Filter; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'buys', label: 'Buys' },
  { id: 'sales', label: 'Sales' },
  { id: 'notes', label: 'Notes' },
  { id: 'lessons', label: 'Lessons' },
]

const isFilter = (v: string | null): v is Filter => FILTERS.some((f) => f.id === v)

/* ---------------------------------------------------------------- results */

/** Four small stats in a row (two by two on a phone), as in a section of the Budget overview. */
const STATS = 'grid grid-cols-2 gap-x-6 gap-y-4 md:grid-cols-4'

function days(n: number): string {
  const whole = Math.round(n)
  return `${whole} ${whole === 1 ? 'day' : 'days'}`
}

function Results() {
  const stats = useJournalStats()
  const stale = useStale(stats)
  if (stats.isLoading) {
    return (
      <SheetSection title="Results" aside="Closed positions" data-block="" data-testid="journal-results">
        <div className={STATS}>
          {Array.from({ length: 4 }, (_, i) => (
            <SkeletonStat key={i} size="sm" data-first-load="" />
          ))}
        </div>
      </SheetSection>
    )
  }
  if (stats.isError || !stats.data) {
    return (
      <SheetSection title="Results" data-block="" data-testid="journal-results">
        <ErrorState title="Couldn't load the results" onRetry={() => void stats.refetch()} />
      </SheetSection>
    )
  }
  const s = stats.data
  if (s.count === 0) return null
  return (
    <SheetSection title="Results" aside="Closed positions" data-block="" data-testid="journal-results">
      <Refetch busy={stale}>
        <div className={STATS}>
          <Stat size="sm" label="Winners" value={`${s.winners} of ${s.count}`} />
          <Stat
            size="sm"
            label="Average gain"
            tone={s.average_gain_pct === null ? 'neutral' : 'in'}
            value={s.average_gain_pct === null ? 'No gains yet' : pct(s.average_gain_pct)}
          />
          <Stat size="sm" label="Average loss" value={s.average_loss_pct === null ? 'No losses yet' : pct(s.average_loss_pct)} />
          <Stat size="sm" label="Average days held" value={s.average_days_held === null ? 'Not known' : days(s.average_days_held)} />
        </div>
        {s.count < 10 && <p className="mt-4 text-meta text-fg-2">Too few trades to judge ({s.count} so far).</p>}
      </Refetch>
    </SheetSection>
  )
}

/* -------------------------------------------------------------------- log */

function matches(t: Transaction, q: string): boolean {
  if (!q) return true
  const hay = [t.company?.name, t.company?.symbol, t.reasoning, t.lesson].filter(Boolean).join(' ').toLowerCase()
  return hay.includes(q)
}

function closedFor(t: Transaction, stats: JournalStats | undefined): ClosedRow | null {
  if (t.kind !== 'sell' || t.position_id === null) return null
  return stats?.closed.find((c) => c.position_id === t.position_id) ?? null
}

/** Struck through, for a record that was corrected. */
function struck(node: ReactNode, on: boolean): ReactNode {
  return on ? <span className="line-through">{node}</span> : node
}

/**
 * One entry of the log. Closed: the company, the kind and the trade, the result and lesson of a
 * closing sale and the rule breaks. Opened: the reasoning (two lines, "Show all" when longer) and
 * "Open the record". The opening button holds text only.
 */
function Entry({ t, closed, onOpenRecord }: { t: Transaction; closed: ClosedRow | null; onOpenRecord: () => void }) {
  const [all, setAll] = useState(false)
  const reasoningId = useId()
  const kind = kindOf(t.kind)
  const note = t.kind === 'note'
  const currency = t.company?.currency ?? t.currency
  const title = t.company?.name ?? kind.word
  const lesson = closed?.lesson ?? t.lesson
  const breaks = t.void ? [] : ruleBreaks(t)

  // A note's text is what the note is: it is the line under the title, in full once opened.
  const items = note ? [] : [title === kind.word ? null : kind.word, ...tradeItems(t)]
  const description = note ? (
    t.reasoning ? (
      struck(<BackendText text={t.reasoning} currency={currency} />, t.void)
    ) : undefined
  ) : items.some((item) => item !== null) ? (
    <MetaLine items={items.map((item, i) => (item === null ? null : <span key={i}>{struck(item, t.void)}</span>))} />
  ) : undefined

  let below: ReactNode
  if (t.void) {
    below = (
      <>
        Corrected: <BackendText text={t.voided_reason} currency={currency} />
      </>
    )
  } else if (closed || lesson || breaks.length) {
    below = (
      <>
        {closed ? (
          <span className="block">
            <ClosedResult closed={closed} />
          </span>
        ) : null}
        {lesson ? (
          <span className="block text-fg-2">
            Lesson: <BackendText text={lesson} currency={currency} />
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

  const reasoning = note ? '' : t.reasoning
  const long = reasoning.length > LONG
  return (
    <Disclosure
      data-testid="journal-row"
      data-void={t.void ? 'true' : undefined}
      leading={<Icon name={kind.icon} />}
      title={t.void ? <span className="text-fg-3 line-through">{title}</span> : title}
      aside={note && t.company ? kind.word : undefined}
      description={description}
      below={below}
    >
      <div className="flex flex-col items-start gap-3">
        {reasoning ? (
          <div className="flex flex-col items-start gap-1">
            <p id={reasoningId} className={cn('text-body text-fg-2', long && !all && 'line-clamp-2', t.void && 'line-through')}>
              <BackendText text={reasoning} currency={currency} />
            </p>
            {long ? (
              <Button variant="ghost" size="sm" aria-expanded={all} aria-controls={reasoningId} onClick={() => setAll(!all)}>
                {all ? 'Show fewer' : 'Show all'}
              </Button>
            ) : null}
          </div>
        ) : null}
        <Button variant="secondary" size="sm" aria-haspopup="dialog" onClick={onOpenRecord}>
          Open the record
        </Button>
      </div>
    </Disclosure>
  )
}

function Log({ onAddNote }: { onAddNote: () => void }) {
  const [filter, setFilter] = useState<Filter>('all')
  const [search, setSearch] = useState('')
  const [limit, setLimit] = useState(PAGE)
  const [open, setOpen] = useState<Transaction | null>(null)
  const [viewing, setViewing] = useState(false)
  const journal = useJournal({ kind: filter === 'all' ? undefined : filter, limit })
  const stats = useJournalStats()
  const stale = useStale(journal)
  const q = search.trim().toLowerCase()

  const rows = useMemo(() => (journal.data?.rows ?? []).filter((t) => matches(t, q)), [journal.data, q])
  const groups = useMemo(() => {
    const out: { day: string; rows: Transaction[] }[] = []
    for (const t of rows) {
      const key = t.trade_date ?? ''
      const last = out.at(-1)
      if (last && last.day === key) last.rows.push(t)
      else out.push({ day: key, rows: [t] })
    }
    return out
  }, [rows])

  const choose = (f: Filter) => {
    setFilter(f)
    setLimit(PAGE)
  }
  const clear = () => {
    choose('all')
    setSearch('')
  }

  let body: ReactNode
  if (journal.isLoading) body = <SkeletonRows count={5} data-first-load="" />
  else if (journal.isError || !journal.data) body = <ErrorState title="Couldn't load the journal" onRetry={() => void journal.refetch()} />
  else if (journal.data.total === 0 && filter === 'all' && !q)
    body = <EmptyState data-testid="journal-empty" title="Nothing recorded yet" body="Every buy and sale you record appears here with your reasoning." />
  else if (journal.data.total === 0 && filter === 'lessons' && !q) body = <EmptyState data-testid="journal-empty" title="No closed positions yet" />
  else if (rows.length === 0)
    body = (
      <EmptyState
        data-testid="journal-empty"
        title="No records match"
        action={
          <Button variant="secondary" onClick={clear}>
            Clear filters
          </Button>
        }
      />
    )
  else
    body = (
      <Refetch busy={stale}>
        <div className="flex flex-col gap-5">
          {groups.map((g) => (
            <div key={g.day}>
              <h2 className="text-meta font-medium text-fg-2">{day(g.day)}</h2>
              <ul className="flex flex-col divide-y divide-line">
                {g.rows.map((t) => (
                  <li key={t.id}>
                    <Entry
                      t={t}
                      closed={closedFor(t, stats.data)}
                      onOpenRecord={() => {
                        setOpen(t)
                        setViewing(true)
                      }}
                    />
                  </li>
                ))}
              </ul>
            </div>
          ))}
          {journal.data.total > journal.data.rows.length && (
            <div>
              <Button variant="secondary" onClick={() => setLimit((l) => l + PAGE)}>
                Show 20 more
              </Button>
            </div>
          )}
        </div>
      </Refetch>
    )

  return (
    <>
      <Toolbar>
        <ChipGroup type="single" label="Show" value={filter} onValueChange={(v) => isFilter(v) && choose(v)}>
          {FILTERS.map((f) => (
            <Chip key={f.id} value={f.id} data-testid={`chip-${f.id}`}>
              {f.label}
            </Chip>
          ))}
        </ChipGroup>
        <ToolbarSpacer />
        <div className="flex w-full flex-wrap items-center gap-3 md:w-auto md:flex-nowrap">
          <SearchField
            label="Search the journal"
            placeholder="Company, reason or lesson"
            value={search}
            onValueChange={setSearch}
            className="w-full min-w-0 md:w-80 md:flex-none"
          />
          <Button variant="primary" icon="plus" onClick={onAddNote}>
            Add a note
          </Button>
        </div>
      </Toolbar>
      <SheetSection aria-label="Log" data-block="" data-testid="journal-log">
        {body}
      </SheetSection>
      {open && <RecordViewDialog key={open.id} open={viewing} onOpenChange={setViewing} record={open} closed={closedFor(open, stats.data)} />}
    </>
  )
}

export function JournalPage() {
  const [note, setNote] = useState(false)
  return (
    <TabPage screen="Journal">
      <Sheet data-testid="journal-page">
        <Results />
        <Log onAddNote={() => setNote(true)} />
      </Sheet>
      <NoteDialog open={note} onOpenChange={setNote} />
    </TabPage>
  )
}
