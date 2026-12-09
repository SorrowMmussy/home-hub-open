// Review a proposal: what changed and why (the story or filing, linked), the
// sentence "Lower sell point proposed: $88.00 to $79.20, 10% lower.", an editable value and a note;
// Cancel, "Reject proposal" and "Accept proposal". Both send the valuation version the owner was
// shown, so a version written meanwhile answers 409. Only the owner's answer changes the number.
import { Button, Field, Input, MetaList, Row, Rows, Textarea } from '@homehub/sdk'
import { useRef, useState } from 'react'
import { useWrite } from '../api'
import { useAnnounce } from '../blocks'
import { day, price, weight } from '../format'
import type { ProposalRow } from '../types'
import { plain } from '../words'
import { CancelButton, FormDialog, SaveButton, focusFirstError, parseNumber, saveError, useOpenKey } from './form'

type Body = { value?: number | null; note: string; version_no: number | null }

const TOUCH = ['/companies', '/proposals', '/flags', '/holdings', '/summary', '/candidates', '/watchlist']

const KIND_WORDS: Record<string, string> = {
  risk_discount: 'A risk discount on the sell point',
  remove_discount: 'The risk discount taken off again',
  model_target: "The model's sell point in place of yours",
  guidance: 'New guidance',
}

/** "Lower sell point proposed: $88.00 to $79.20, 10% lower." */
export function proposalLine(p: Pick<ProposalRow, 'current_value' | 'proposed_value'>, currency: string): string {
  const from = price(p.current_value, currency)
  const to = price(p.proposed_value, currency)
  if (p.proposed_value === null) return `Sell point proposed: ${from}, no new value.`
  if (!p.current_value) return `Sell point proposed: ${to}.`
  const change = p.proposed_value / p.current_value - 1
  if (Math.abs(change) < 0.0005) return `Sell point proposed: ${to}, the same as now.`
  const size = weight(Math.abs(change))
  return change < 0 ? `Lower sell point proposed: ${from} to ${to}, ${size} lower.` : `Higher sell point proposed: ${from} to ${to}, ${size} higher.`
}

type Props = {
  open: boolean
  onOpenChange: (open: boolean) => void
  proposal: ProposalRow | null
  currency: string
  symbol: string
}

function Proposal({ open, onOpenChange, proposal, currency, symbol }: Props) {
  const root = useRef<HTMLDivElement | null>(null)
  const [text, setText] = useState(proposal?.proposed_value != null ? proposal.proposed_value.toFixed(2) : '')
  const [note, setNote] = useState('')
  const [tried, setTried] = useState(false)
  const id = proposal?.id ?? 0
  const accept = useWrite<Body>('POST', `/proposals/${id}/accept`, TOUCH)
  const reject = useWrite<Body>('POST', `/proposals/${id}/reject`, TOUCH)
  const announce = useAnnounce()

  const value = parseNumber(text)
  const valueError = tried && (value === null || value <= 0) ? 'Type the new value, above 0.' : null
  const basis = proposal?.basis ?? {}
  const title = typeof basis.title === 'string' ? basis.title : null
  const url = typeof basis.url === 'string' ? basis.url : null
  const label = typeof basis.label === 'string' ? plain(basis.label) : null
  const failed = accept.error ?? reject.error
  const busy = accept.isPending || reject.isPending

  const done = (words: string) => {
    announce(words)
    onOpenChange(false)
  }
  const onAccept = () => {
    setTried(true)
    if (!proposal || value === null || value <= 0) {
      focusFirstError(root)
      return
    }
    reject.reset()
    accept.mutate({ value, note: note.trim(), version_no: proposal.valuation_version_no }, { onSuccess: () => done('Proposal accepted') })
  }
  const onReject = () => {
    if (!proposal) return
    accept.reset()
    reject.mutate({ note: note.trim(), version_no: proposal.valuation_version_no }, { onSuccess: () => done('Proposal rejected') })
  }

  return (
    <FormDialog
      open={open && proposal !== null}
      onOpenChange={onOpenChange}
      title={`Review the proposal: ${symbol}`}
      onSubmit={onAccept}
      testId="proposal-dialog"
      error={failed ? saveError(failed) : null}
      actions={
        <>
          <CancelButton />
          <Button variant="secondary" onClick={busy ? undefined : onReject} loading={reject.isPending} data-testid="proposal-reject">
            Reject proposal
          </Button>
          <SaveButton saving={accept.isPending} testId="proposal-accept">
            Accept proposal
          </SaveButton>
        </>
      }
    >
      <div ref={root} className="flex flex-col gap-4">
        {proposal ? (
          <div className="flex flex-col gap-2">
            <MetaList
              items={[
                KIND_WORDS[proposal.kind] ?? 'A change to the sell point',
                label ? `After: ${label}` : null,
                proposal.created_at ? `Proposed ${day(proposal.created_at)}` : null,
              ]}
            />
            {title ? (
              url ? (
                <Rows>
                  <Row href={url} external title={title} />
                </Rows>
              ) : (
                <p className="text-body text-fg">{title}</p>
              )
            ) : null}
            <p className="text-body font-semibold tabular-nums text-fg" data-testid="proposal-line">
              {proposalLine(proposal, currency)}
            </p>
            {proposal.expires_at ? <p className="text-meta text-fg-2">It expires on {day(proposal.expires_at)} if you decide nothing.</p> : null}
          </div>
        ) : null}
        <Field label={`New sell point (${currency})`} error={valueError} hint="Accepting takes this value. You can change it first.">
          <Input inputMode="decimal" autoComplete="off" value={text} onChange={(e) => setText(e.target.value)} />
        </Field>
        <Field label="Note" optional>
          <Textarea value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
      </div>
    </FormDialog>
  )
}

/** Review a proposed sell point: accept it (as proposed or changed) or reject it. */
export function ProposalDialog(props: Props) {
  const key = useOpenKey(props.open, props.proposal?.id)
  return <Proposal key={key} {...props} />
}
