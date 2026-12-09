// Small pieces of the Roadmaps tab: the status badges, the milestone bar (one segment per part) and
// the milestone row with its parts under it. Status is always in words.
import { Badge, Icon, Stat, Tooltip, cn, focusRing } from '@homehub/sdk'
import { useId, type ReactNode } from 'react'
import {
  LANE_LABEL,
  PART_LABEL,
  countLabel,
  milestoneChip,
  partLook,
  partSummary,
  progressStat,
  type LaneState,
  type Look,
  type Milestone,
  type Part,
} from './api'

/* --------------------------------------------------------------------- badges */

export function MilestoneBadge({ milestone }: { milestone: Pick<Milestone, 'status' | 'exit_met_at'> }) {
  const words = milestoneChip(milestone)
  if (milestone.status === 'exit_met' || milestone.status === 'done') return <Badge state="ok">{words}</Badge>
  if (milestone.status === 'in_progress') return <Badge tone="accent">{words}</Badge>
  return <Badge tone="neutral">{words}</Badge>
}

/** The part's state as the filter chips see it: Done, Blocked, Held back, else its own status. */
export function PartBadge({ part }: { part: Part }) {
  const look = partLook(part)
  if (look === 'done') return <Badge state="ok">{PART_LABEL.done}</Badge>
  if (look === 'blocked') return <Badge state="warning">{PART_LABEL.stuck}</Badge>
  if (look === 'held') return <Badge state="waiting">Held back</Badge>
  if (part.status === 'in_progress') return <Badge tone="accent">{PART_LABEL.in_progress}</Badge>
  return <Badge tone="neutral">{PART_LABEL[part.status]}</Badge>
}

/** What the agent on a part does. The lane's name is only in the part's accessible name. */
export function LaneBadge({ state }: { state: LaneState | null }) {
  if (state === 'running') return <Badge tone="accent">{LANE_LABEL.running}</Badge>
  if (state === 'queued') return <Badge state="waiting">{LANE_LABEL.queued}</Badge>
  if (state === 'checked') return <Badge state="ok">{LANE_LABEL.checked}</Badge>
  return null
}

/* ------------------------------------------------------------------------- bar */

// Done in `in`, ready or open in `accent`, blocked in `warn` (its whole track tinted, so a blocked part
// with nothing done still reads apart), held back an outline in `fg-3` with no fill.
const FILL: Record<Look, string> = { done: 'bg-in', open: 'bg-accent', blocked: 'bg-warn', held: '' }
const TRACK: Record<Look, string> = {
  done: 'bg-track',
  open: 'bg-track',
  blocked: 'bg-warn-soft',
  held: 'border border-fg-3',
}

function share(part: Part): number {
  const { done, total } = part.progress
  if (part.status === 'done') return 100
  return total > 0 ? Math.min(100, (done / total) * 100) : 0
}

function Segment({ part }: { part: Part }) {
  const look = partLook(part)
  return (
    <span data-look={look} className={cn('block h-2 w-full overflow-hidden rounded-sm', TRACK[look])}>
      {look === 'held' ? null : <span className={cn('block h-full', FILL[look])} style={{ width: `${share(part)}%` }} />}
    </span>
  )
}

/** "Statement import, 1 of 3 items" */
function segmentTip(part: Part): string {
  return `${part.name}, ${countLabel(part.progress)}`
}

/**
 * One milestone's bar: a segment per part, as wide as the part's items (at least 1), filled by its done
 * share. Each segment is a labelled button that opens its part; with one picked the others step back.
 */
export function MilestoneBar({
  milestone,
  selected,
  dimOthers,
  onSelect,
}: {
  milestone: Milestone
  /** The picked part, if it is in this milestone. */
  selected: string | null
  /** A part is picked somewhere on the page: the other segments step back. */
  dimOthers: boolean
  onSelect: (part: Part) => void
}) {
  const { parts } = milestone
  if (parts.length === 0) return <span aria-hidden="true" className="block h-2 w-full rounded-sm bg-track" />
  return (
    <div role="group" aria-label={`${milestone.name}, split by part`} className="flex w-full items-stretch gap-0.5">
      {parts.map((part) => {
        const active = selected === part.key
        return (
          <Tooltip key={part.key} content={segmentTip(part)}>
            <button
              type="button"
              aria-pressed={active}
              aria-label={partSummary(part)}
              data-part={part.key}
              onClick={() => onSelect(part)}
              style={{ flexGrow: Math.max(1, part.progress.total), flexShrink: 1, flexBasis: '0%' }}
              className={cn(
                // A tall hit area (44 on touch, 36 with a mouse) around a slim bar that never moves.
                'flex h-9 min-w-3 cursor-pointer items-center rounded-sm transition-opacity touch:h-11',
                dimOthers && !active && 'opacity-45 hover:opacity-80',
                focusRing,
              )}
            >
              <Segment part={part} />
            </button>
          </Tooltip>
        )
      })}
    </div>
  )
}

/* ----------------------------------------------------------------- milestone */

/**
 * A milestone: its code (quiet, outside the button), the name that opens its parts, "Done when: …", the
 * status, the bar and the numbers. Below 1024 the numbers sit beside the words and the bar runs under
 * both at full width (one grid; the reading order stays words, bar, numbers).
 */
export function MilestoneRow({
  milestone,
  open,
  onToggle,
  selected,
  dimOthers,
  onSelect,
  highlight,
  matches,
  children,
}: {
  milestone: Milestone
  open: boolean
  onToggle: () => void
  selected: string | null
  dimOthers: boolean
  onSelect: (part: Part) => void
  /** Set while a picked blocker holds parts of this milestone back: "2 held back by Statement import". */
  highlight?: string | null
  /** Under a filter: how many of its parts match ("2 blocked"). */
  matches?: string | null
  children?: ReactNode
}) {
  const panelId = useId()
  const stat = progressStat(milestone.progress, milestone.exit_met_at !== null)
  return (
    <li data-milestone={milestone.code} data-highlight={highlight ? 'true' : undefined} className="border-t border-line first:border-t-0">
      <div className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-2 py-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)_7.5rem] lg:items-center lg:gap-x-6">
        <div className="col-start-1 row-start-1 flex min-w-0 flex-col items-start gap-1">
          <div className="flex max-w-full items-baseline gap-2">
            <span className="shrink-0 text-meta text-fg-3">{milestone.code}</span>
            <h3 className="min-w-0 text-body font-medium text-fg">
              <button
                type="button"
                aria-expanded={open}
                aria-controls={open ? panelId : undefined}
                onClick={onToggle}
                className={cn('-mx-1 inline-flex min-h-6 cursor-pointer items-center gap-1.5 rounded-sm px-1 text-left wrap-break-word hover:text-accent-ink touch:min-h-11', focusRing)}
              >
                {milestone.name}
                <span className={cn('shrink-0 text-fg-3 transition-transform duration-(--dur-2)', open && 'rotate-90')}>
                  <Icon name="chevron-right" size={16} />
                </span>
              </button>
            </h3>
          </div>
          {milestone.exit ? <p className="text-meta wrap-break-word text-fg-2">Done when: {milestone.exit}</p> : null}
          <div className="mt-0.5 flex flex-wrap items-center gap-1.5">
            <MilestoneBadge milestone={milestone} />
            {matches ? <Badge tone="accent">{matches}</Badge> : null}
            {highlight ? <Badge state="waiting">{highlight}</Badge> : null}
          </div>
        </div>
        <div className="col-span-2 row-start-2 min-w-0 lg:col-span-1 lg:col-start-2 lg:row-start-1">
          <MilestoneBar milestone={milestone} selected={selected} dimOthers={dimOthers} onSelect={onSelect} />
        </div>
        <Stat
          size="sm"
          label="Done"
          labelHidden
          value={stat.big === '–' ? <span className="sr-only">None yet</span> : stat.big}
          note={stat.small}
          className="col-start-2 row-start-1 text-right lg:col-start-3"
        />
      </div>
      {open ? (
        <div id={panelId} className="pb-4">
          {children}
        </div>
      ) : null}
    </li>
  )
}
