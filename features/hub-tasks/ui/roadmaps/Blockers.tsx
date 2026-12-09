// What holds a roadmap back: the breakdown of all items (done, ready, blocked, held back) as the kit's
// stacked bar with its legend, caption and table twin, and the blockers in the server's order.
import { Badge, Button, ChartFrame, Disclosure, Icon, MetaList, SheetSection, StackedBar, type StackedPart } from '@homehub/sdk'
import { waitingFor, type Blocker, type Breakdown, type Milestone } from './api'

type SegmentKey = 'done' | 'free' | 'blocked' | 'held_back'
type Segment = { key: SegmentKey; label: string; value: number; percent: number }

/** The four parts in drawing order; empty ones are left out. */
export function segments(b: Breakdown): Segment[] {
  const all: Segment[] = [
    { key: 'done', label: 'Done', value: b.done, percent: b.done_percent },
    { key: 'free', label: 'Ready to work on', value: b.free, percent: b.free_percent },
    { key: 'blocked', label: 'Blocked', value: b.blocked, percent: b.blocked_percent },
    { key: 'held_back', label: 'Held back', value: b.held_back, percent: b.held_back_percent },
  ]
  return all.filter((s) => s.value > 0)
}

const LOOK: Record<SegmentKey, Pick<StackedPart, 'state' | 'tone' | 'outline'>> = {
  done: { state: 'ok' },
  free: { tone: 'accent' },
  blocked: { state: 'warning' },
  held_back: { tone: 'neutral', outline: true },
}

function items(n: number): string {
  return `${n} ${n === 1 ? 'item' : 'items'}`
}

/** "16 of 33 items done. 6 are blocked and 7 wait for them." */
export function breakdownCaption(b: Breakdown): string {
  const first = `${b.done} of ${items(b.total)} done.`
  if (b.blocked === 0) return first
  const blocked = `${b.blocked} ${b.blocked === 1 ? 'is' : 'are'} blocked`
  return b.held_back > 0 ? `${first} ${blocked} and ${b.held_back} wait for them.` : `${first} ${blocked}.`
}

/** The items of the whole roadmap by state: a stacked bar whose legend gives each share in words. */
export function BreakdownChart({ breakdown }: { breakdown: Breakdown }) {
  if (breakdown.total === 0) return null
  const shown = segments(breakdown)
  return (
    <ChartFrame
      data-testid="breakdown"
      title="Where the items are"
      caption={breakdownCaption(breakdown)}
      table={{
        caption: 'Items by state',
        columns: ['State', { label: 'Items', numeric: true }, { label: 'Share', numeric: true }],
        rows: shown.map((s) => [s.label, s.value, `${s.percent}%`]),
      }}
      className="min-w-0 flex-1"
    >
      <StackedBar label="Items" parts={shown.map((s) => ({ id: s.key, label: s.label, value: s.value, valueText: `${s.percent}%`, ...LOOK[s.key] }))} />
    </ChartFrame>
  )
}

/** "Launch", "Goals", "3 parts" */
function heldItems(blocker: Blocker, milestones: readonly Milestone[]): string[] {
  const names = blocker.held_milestones.map((code) => milestones.find((m) => m.code === code)?.name ?? code)
  const parts = blocker.held_parts.length
  return [...names, `${parts} ${parts === 1 ? 'part' : 'parts'}`]
}

/**
 * The parts that block others, in the server's order. Opening one picks it (what it holds back lights
 * up below); one is open at a time. A blocker that waits for a question links to it in Needs you.
 */
export function BlockersSection({
  blockers,
  milestones,
  active,
  onPick,
}: {
  blockers: Blocker[]
  milestones: Milestone[]
  active: string | null
  onPick: (blocker: Blocker | null) => void
}) {
  if (blockers.length === 0) return null
  return (
    <SheetSection title="Blockers" data-testid="blockers">
      <ul className="flex flex-col divide-y divide-line">
        {blockers.map((b) => (
          <li key={b.part} data-blocker={b.part}>
            <Disclosure
              open={active === b.part}
              onOpenChange={(open) => onPick(open ? b : null)}
              leading={
                <span className="text-warn">
                  <Icon name="triangle-exclamation-point" size={16} />
                </span>
              }
              title={b.name}
              description={b.decision_id !== null ? `Asks you: ${b.reason}` : waitingFor(b.reason)}
              below={b.held_percent > 0 ? <Badge state="waiting">Holds back {b.held_percent}%</Badge> : 'Holds nothing else back'}
              action={
                b.decision_id !== null ? (
                  <Button size="sm" variant="secondary" to={`/tasks?ask=q:${b.decision_id}`}>
                    Answer
                  </Button>
                ) : undefined
              }
            >
              {b.held_parts.length > 0 ? (
                <div className="flex flex-col gap-1">
                  <p className="text-meta text-fg-2">Waiting for it:</p>
                  <MetaList items={heldItems(b, milestones)} />
                </div>
              ) : (
                <p className="text-meta text-fg-2">Nothing else waits for it.</p>
              )}
            </Disclosure>
          </li>
        ))}
      </ul>
    </SheetSection>
  )
}
