// Thesis section: one sheet split 7 to 5. Left the thesis (Edit the thesis, the
// versions link to the Journal section); right what needs the owner (Resolve opens the thesis check,
// Review the proposal; Accept and Reject live in the dialog) and the position, or the plan of a buy
// for a company not held.
import { Badge, Button, Cell, Disclosure, EmptyState, Facts, MetaList, Notice, Private, Sheet, SheetGrid, useIsPhone, type Fact } from '@homehub/sdk'
import { useId, useState, type ReactNode } from 'react'
import { useHoldings } from '../api'
import { Eur, useHideAmounts } from '../blocks'
import { EditThesisDialog } from '../dialogs/edit-thesis'
import { ProposalDialog, proposalLine } from '../dialogs/proposal'
import { CHECKLIST } from '../dialogs/record-view'
import { ThesisCheckDialog } from '../dialogs/thesis-check'
import { day, levelsIn, pct, plural, price, shares } from '../format'
import type { CompanyDetail, FlagRow, ProposalRow } from '../types'
import { plain } from '../words'

const ANSWER_WORDS: Record<string, string> = { yes: 'Yes', no: 'No', unsure: 'Not sure', not_sure: 'Not sure' }

/** A risk reason in the page's words: "no budget set" for the sleeve's missing budget, levels in the currency. */
export function reasonWords(text: string, currency: string): string {
  const t = levelsIn(text, currency)
  if (/^(sleeve d|contrarian) has no budget\.?$/i.test(t.trim())) return 'no budget set'
  return plain(t, { currency })
}

/* ---------------------------------------------------------------- the thesis */

function ThesisCell({ d, onJournal }: { d: CompanyDetail; onJournal: () => void }) {
  const [open, setOpen] = useState(false)
  const t = d.thesis
  return (
    <Cell
      title="Thesis"
      data-block=""
      data-testid="thesis-block"
      aside={
        t ? (
          <Button variant="ghost" size="sm" onClick={onJournal}>
            {plural(t.versions, 'version')}
          </Button>
        ) : undefined
      }
      action={
        t ? (
          <Button variant="secondary" size="sm" onClick={() => setOpen(true)}>
            Edit the thesis
          </Button>
        ) : undefined
      }
    >
      {t ? (
        <div className="flex flex-col gap-4 text-body text-fg">
          <p className="whitespace-pre-line">{t.thesis}</p>
          {t.fear_narrative ? (
            <div className="flex flex-col gap-1">
              <h3 className="text-meta font-medium text-fg-2">The fear</h3>
              <p className="whitespace-pre-line">{t.fear_narrative}</p>
            </div>
          ) : null}
          {t.management_note ? (
            <div className="flex flex-col gap-1">
              <h3 className="text-meta font-medium text-fg-2">Management</h3>
              <p className="whitespace-pre-line">{t.management_note}</p>
            </div>
          ) : null}
          <MetaList items={[`Version ${t.version_no}`, day(t.created_at)]} />
        </div>
      ) : (
        <EmptyState
          title="No thesis yet"
          body="Write down the fear and why you think it is overblown."
          data-testid="no-thesis"
          action={
            <Button variant="secondary" onClick={() => setOpen(true)}>
              Write the thesis
            </Button>
          }
        />
      )}
      <EditThesisDialog open={open} onOpenChange={setOpen} companyId={d.company.id} symbol={d.company.symbol} thesis={t} />
    </Cell>
  )
}

/* ------------------------------------------------------------- the right column */

/**
 * One of the two parts of the right cell, titled like a cell (the kit's `Cell` takes one title; two
 * titled parts in one column would need a nested sheet, which the kit does not have).
 */
function Part({ title, first, children, ...hooks }: { title: string; first?: boolean; children: ReactNode } & { [key: `data-${string}`]: string | undefined }) {
  const id = useId()
  return (
    <section aria-labelledby={id} className={first ? undefined : '-mx-(--card-pad) mt-(--card-pad) border-t border-line px-(--card-pad) pt-(--card-pad)'} {...hooks}>
      <h2 id={id} className="mb-3.5 flex min-h-6 items-center text-body font-semibold text-fg">
        {title}
      </h2>
      {children}
    </section>
  )
}

function NeedsYou({ d, onChangeInput }: { d: CompanyDetail; onChangeInput: () => void }) {
  const [flag, setFlag] = useState<FlagRow | null>(null)
  const [proposal, setProposal] = useState<ProposalRow | null>(null)
  const flags = d.flags.filter((f) => f.status === 'open')
  const proposals = d.proposals.filter((p) => p.status === 'open')
  const cur = d.company.currency
  return (
    <Part title="Needs you" first data-testid="decisions-block">
      {flags.length === 0 && proposals.length === 0 ? (
        <p className="text-body text-fg-2">Nothing needs you here.</p>
      ) : (
        <div className="flex flex-col gap-2">
          {flags.map((f) => (
            <Notice
              key={`f${f.id}`}
              tone="warn"
              action={
                <Button variant="secondary" size="sm" onClick={() => setFlag(f)} aria-label={`Resolve the thesis check: ${plain(f.label)}`}>
                  Resolve
                </Button>
              }
            >
              Thesis check: {plain(f.label)}. {plural(f.story_count, `${f.severity} story`, `${f.severity} stories`)}, {day(f.opened_at)}.
            </Notice>
          ))}
          {proposals.map((p) => (
            <Notice
              key={`p${p.id}`}
              tone="warn"
              action={
                <Button variant="secondary" size="sm" onClick={() => setProposal(p)} aria-label="Review the proposal">
                  Review
                </Button>
              }
            >
              <span className="block tabular-nums">{proposalLine(p, cur)}</span>
            </Notice>
          ))}
        </div>
      )}
      <ThesisCheckDialog open={flag !== null} onOpenChange={(o) => !o && setFlag(null)} flag={flag} symbol={d.company.symbol} onChangeInput={onChangeInput} />
      <ProposalDialog open={proposal !== null} onOpenChange={(o) => !o && setProposal(null)} proposal={proposal} currency={cur} symbol={d.company.symbol} />
    </Part>
  )
}

/** "at $24.00 or less: closed, no budget set" for a step not filled yet. */
function stepWords(level: number | null, no: number, next: { next: number | null; next_open: boolean; blocked_by: string | null } | undefined, currency: string): string {
  const words = `at ${price(level, currency)} or less`
  if (!next || next.next !== no) return words
  if (next.next_open) return `${words}: open now`
  const why = (next.blocked_by ?? 'price above the level').replace(/^tranche \d+ (is blocked: |needs )/i, (m) => (/needs/i.test(m) ? 'needs ' : ''))
  return `${words}: closed, ${reasonWords(why, currency)}`
}

function Checklist({ answers }: { answers: { item: number; answer: string }[] | null }) {
  return (
    <Disclosure title="Checklist at the last buy" className="mt-3">
      {answers && answers.length > 0 ? (
        <Facts
          items={answers.map((a) => ({
            label: `${a.item}. ${CHECKLIST[a.item - 1] ?? `Question ${a.item}`}`,
            value: a.answer === 'yes' ? 'Yes' : <Badge state="warning">{ANSWER_WORDS[a.answer] ?? plain(a.answer)}</Badge>,
          }))}
        />
      ) : (
        <p className="text-body text-fg-2">Not answered at the buy.</p>
      )}
    </Disclosure>
  )
}

function Position({ d }: { d: CompanyDetail }) {
  const hide = useHideAmounts()
  const holdings = useHoldings(d.held)
  const cur = d.company.currency
  const pos = d.position && d.position.status === 'open' ? d.position : null

  if (!pos) {
    const plan = d.plan_preview
    const facts: Fact[] = plan
      ? [
          { label: 'Planned position', value: <Eur value={plan.planned_position_eur} /> },
          {
            label: 'First step',
            value: (
              <>
                <Eur value={plan.tranche_eur} />
                {plan.quantity ? (
                  <>
                    , <Private reveal>{shares(plan.quantity)}</Private>
                  </>
                ) : null}
              </>
            ),
          },
          ...plan.tranche_levels.map((lvl, i) => ({ label: `Step ${i + 1}`, value: lvl === null ? null : i === 0 ? `at ${price(lvl, cur)}` : `at ${price(lvl, cur)} or less` })),
          { label: 'Stop', value: plan.stop === null ? null : price(plan.stop, cur) },
          {
            label: 'Worst case',
            value: (
              <>
                <Eur value={plan.worst_loss_eur} />, {pct(plan.worst_loss_pct_capital, { signed: false })} of capital
              </>
            ),
          },
          {
            label: 'Risk check',
            value: (
              <span data-testid="plan-decision" className="inline-flex flex-wrap items-center gap-x-2 gap-y-1">
                {!plan.has_budget ? (
                  'No budget set'
                ) : plan.decision.allowed ? (
                  hide(plain(levelsIn(plan.decision.words, cur), { currency: cur }))
                ) : (
                  <>
                    <Badge state="warning">Denied</Badge>
                    {hide(reasonWords(plan.decision.reason, cur))}
                  </>
                )}
              </span>
            ),
          },
        ]
      : []
    return (
      <Part title="Plan a buy" data-testid="position-block">
        {plan ? <Facts items={facts} /> : <p className="text-body text-fg-2">No plan: it needs a price and a fair value.</p>}
      </Part>
    )
  }

  const plan = pos.plan
  const row = holdings.data?.rows.find((r) => r.company.id === d.company.id)
  const levels = plan?.tranche_levels ?? []
  const facts: Fact[] = [
    {
      label: 'Holding',
      value: (
        <>
          <Private reveal>{shares(pos.quantity)}</Private>, <Eur value={pos.cost_eur} />
        </>
      ),
    },
    ...levels.map((lvl, i) => {
      const no = i + 1
      const fill = pos.fills.find((f) => f.tranche_no === no)
      const words = fill ? `filled ${day(fill.trade_date)} at ${price(fill.price, cur)}` : stepWords(lvl, no, row?.tranches, cur)
      return {
        label: `Step ${no}`,
        value: (
          <span className="block" data-testid={`tranche-${no}`}>
            {hide(words)}
          </span>
        ),
      }
    }),
    { label: 'Stop', value: price(plan?.stop ?? d.levels.stop, cur) },
  ]
  if (plan) {
    facts.push({
      label: 'Worst case',
      value: (
        <span className="inline-flex flex-wrap items-baseline gap-x-2">
          <Eur value={plan.worst_loss_eur} />
          <span className="text-meta text-fg-3">Plan version {plan.version_no ?? 1}</span>
        </span>
      ),
    })
  }
  return (
    <Part title="Position" data-testid="position-block">
      <Facts items={facts} />
      <Checklist answers={pos.last_checklist} />
    </Part>
  )
}

export function ThesisSection({ d, onChangeInput, onJournal }: { d: CompanyDetail; onChangeInput: () => void; onJournal: () => void }) {
  // On a phone the cells stack: what needs the owner comes first, above the long thesis
  const phone = useIsPhone()
  const waiting = d.flags.some((f) => f.status === 'open') || d.proposals.some((p) => p.status === 'open')
  const thesis = <ThesisCell key="thesis" d={d} onJournal={onJournal} />
  const side = (
    <Cell key="side" data-block="">
      <NeedsYou d={d} onChangeInput={onChangeInput} />
      <Position d={d} />
    </Cell>
  )
  return (
    <Sheet>
      <SheetGrid columns="7-5">{phone && waiting ? [side, thesis] : [thesis, side]}</SheetGrid>
    </Sheet>
  )
}
