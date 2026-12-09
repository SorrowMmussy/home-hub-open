// The Roadmaps tab: the project list on the left and the open
// roadmap on the right (one at a time on a phone). The roadmap: header with Done, the breakdown and
// Next; Blockers; Milestones with a filter, their parts inline; Recent changes; Answered.
import {
  Badge,
  Button,
  ChipGroup,
  Chip,
  Code,
  Dialog,
  DialogActions,
  DialogContent,
  Disclosure,
  EmptyState,
  ErrorState,
  Facts,
  Icon,
  MetaList,
  Notice,
  Row,
  Rows,
  Sheet,
  SheetSection,
  Skeleton,
  SkeletonRows,
  SkeletonStat,
  Split,
  SplitItem,
  Stat,
  TextLink,
  cn,
  focusRing,
  isApiError,
  toast,
  useIsDesktop,
  usePageTitle,
} from '@homehub/sdk'
import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'
import { Navigate, useParams, useSearchParams } from 'react-router-dom'
import { TasksPage } from '../TasksPage'
import {
  ITEM_LABEL,
  countLabel,
  dateTime,
  doneWhen,
  eventNames,
  groupEvents,
  keepPart,
  lastProject,
  partLook,
  pickProject,
  questions,
  safeLink,
  shortDate,
  useRoadmap,
  useRoadmaps,
  useTickItems,
  waitingFor,
  type Blocker,
  type EventNames,
  type Item,
  type Milestone,
  type Part,
  type PartFilter,
  type Project,
  type ProjectSummary,
  type Proof,
  type RoadmapEvent,
} from './api'
import { AnsweredDecisions } from './Answered'
import { LaneBadge, MilestoneRow, PartBadge } from './bits'
import { BlockersSection, BreakdownChart } from './Blockers'

/* ------------------------------------------------------------------------ page */

export default function RoadmapsPage() {
  const { slug } = useParams<{ slug: string }>()
  const list = useRoadmaps()
  const roadmap = useRoadmap(slug ?? null)
  const desktop = useIsDesktop()
  const missing = isApiError(roadmap.error) && roadmap.error.status === 404
  usePageTitle(...(slug ? [missing ? 'Not found' : roadmap.data?.name, 'Roadmaps', 'Tasks'] : ['Roadmaps', 'Tasks']))

  useEffect(() => {
    if (slug && roadmap.data) lastProject.set(slug)
  }, [slug, roadmap.data])

  // Desktop shows a roadmap at once: the one seen last, else the first. A phone starts on the list.
  if (!slug && desktop && list.data) {
    const pick = pickProject(list.data, lastProject.get())
    if (pick) return <Navigate to={`/tasks/roadmaps/${pick}`} replace />
  }

  let body: ReactNode
  if (list.isError) {
    body = (
      <Sheet>
        <SheetSection>
          <ErrorState title="Couldn't load the roadmaps" onRetry={() => void list.refetch()} />
        </SheetSection>
      </Sheet>
    )
  } else if (list.data && list.data.length === 0) {
    body = (
      <Sheet>
        <SheetSection>
          <EmptyState title="No roadmaps yet" body="A project shows up here once its agent sends its roadmap." />
          <Disclosure title="How a roadmap gets here" defaultOpen className="mt-3">
            <p className="text-body text-fg-2">
              An agent writes the project&apos;s <Code>roadmap.yaml</Code> and sends it with <Code>python -m homehub_tasks roadmap sync roadmap.yaml</Code>.
            </p>
          </Disclosure>
        </SheetSection>
      </Sheet>
    )
  } else {
    body = (
      <Sheet>
        <Split
          list={<ProjectList list={list.data} current={slug ?? null} />}
          detail={
            !slug ? (
              <RoadmapSkeleton />
            ) : roadmap.isPending ? (
              <RoadmapSkeleton />
            ) : missing ? (
              <div className="p-(--card-pad)">
                <EmptyState title="This roadmap does not exist" body="It may have been renamed or archived. Pick another one from the list." />
              </div>
            ) : roadmap.isError ? (
              <div className="p-(--card-pad)">
                <ErrorState title="Couldn't load this roadmap" onRetry={() => void roadmap.refetch()} />
              </div>
            ) : (
              <Roadmap key={roadmap.data.slug} project={roadmap.data} />
            )
          }
          selected={slug ? itemId(slug) : null}
          backLabel="Roadmaps"
          backTo="/tasks/roadmaps"
        />
      </Sheet>
    )
  }
  return <TasksPage>{body}</TasksPage>
}

function RoadmapSkeleton() {
  return (
    <div role="status" aria-busy="true" aria-label="Loading roadmap" className="flex flex-col gap-4 p-(--card-pad)">
      <Skeleton className="h-8 w-1/2" />
      <SkeletonStat />
      <Skeleton className="h-2 w-full rounded-sm" />
      <SkeletonRows count={3} />
    </div>
  )
}

/* ------------------------------------------------------------------------ list */

/** The list item's id, which `Split selected` names. */
function itemId(slug: string): string {
  return `roadmap-${slug}`
}

function ProjectItem({ project }: { project: ProjectSummary }) {
  const blocked = project.blocked ?? 0
  return (
    <SplitItem
      id={itemId(project.slug)}
      to={`/tasks/roadmaps/${project.slug}`}
      // Named by its own words ("Family dashboard 48% done 3 blocked 2 questions"): a separate label
      // would have to repeat every one of them (WCAG 2.5.3).
      title={project.name}
      meta={[`${project.progress.percent}% done`, blocked > 0 ? `${blocked} blocked` : null, project.needs_you > 0 ? questions(project.needs_you) : null]}
    />
  )
}

/** The projects, with archived ones folded under "Archived" (open when the one shown is archived). */
function ProjectList({ list, current }: { list: ProjectSummary[] | undefined; current: string | null }) {
  if (!list) {
    return (
      <div className="px-(--card-pad) pt-2">
        <SkeletonRows count={4} />
      </div>
    )
  }
  const live = list.filter((p) => !p.archived)
  const archived = list.filter((p) => p.archived)
  return (
    <nav aria-label="Roadmaps">
      {live.map((p) => (
        <ProjectItem key={p.slug} project={p} />
      ))}
      {archived.length > 0 ? (
        <Disclosure
          title="Archived"
          count={archived.length}
          defaultOpen={archived.some((p) => p.slug === current)}
          className="border-t border-line"
          buttonProps={{ className: 'mx-0 w-full rounded-none px-(--card-pad)' }}
        >
          <div className="-mb-3 -ml-7">
            {archived.map((p) => (
              <ProjectItem key={p.slug} project={p} />
            ))}
          </div>
        </Disclosure>
      ) : null}
    </nav>
  )
}

/* --------------------------------------------------------------------- project */

const FILTERS: { key: PartFilter; label: string; word: string }[] = [
  { key: 'all', label: 'All', word: '' },
  { key: 'in_progress', label: 'In progress', word: 'in progress' },
  { key: 'blocked', label: 'Blocked', word: 'blocked' },
  { key: 'held', label: 'Held back', word: 'held back' },
  { key: 'done', label: 'Done', word: 'done' },
]

/** Reads `?show=`; the old `stuck` still means Blocked. */
function readFilter(value: string | null): PartFilter | null {
  if (value === 'stuck') return 'blocked'
  return FILTERS.find((f) => f.key === value)?.key ?? null
}

/** Why a blocked part waits for the person, and the open question to answer. */
type Reason = { text: string; decisionId: number }

function blockReasons(project: Project): Record<string, Reason> {
  const out: Record<string, Reason> = {}
  for (const d of project.decisions.open) {
    if (d.part && d.answered_at === null) out[d.part] = { text: `Waiting for your answer: ${d.question}`, decisionId: d.id }
  }
  for (const b of project.blockers ?? []) {
    if (out[b.part] || b.decision_id === null) continue
    out[b.part] = { text: `Waiting for your answer: ${b.reason}`, decisionId: b.decision_id }
  }
  return out
}

/** The milestone open at first: the one in progress, else the first not started, else the first. */
function firstOpen(milestones: Milestone[]): string | null {
  const pick = milestones.find((m) => m.status === 'in_progress') ?? milestones.find((m) => m.status === 'not_started') ?? milestones[0]
  return pick?.code ?? null
}

function reducedMotion(): boolean {
  return Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)
}

function scrollToPart(key: string) {
  // After the milestone opens: the part row is drawn on the next frame.
  requestAnimationFrame(() => {
    const row = document.querySelector<HTMLElement>(`li[data-part="${CSS.escape(key)}"]`)
    row?.scrollIntoView?.({ behavior: reducedMotion() ? 'auto' : 'smooth', block: 'center' })
    row?.querySelector<HTMLElement>('button')?.focus({ preventScroll: true })
  })
}

/** Up to this many matching milestones open together when a chip is picked; past it only the first. */
const OPEN_ALL_UP_TO = 3

function matching(milestones: Milestone[], filter: PartFilter): { milestone: Milestone; n: number }[] {
  return milestones
    .map((milestone) => ({ milestone, n: milestone.parts.filter((p) => keepPart(p, filter)).length }))
    .filter(({ n }) => filter === 'all' || n > 0)
}

function opensFor(milestones: Milestone[], filter: PartFilter): string[] {
  if (filter === 'all') {
    const first = firstOpen(milestones)
    return first ? [first] : []
  }
  const hits = matching(milestones, filter).map(({ milestone }) => milestone.code)
  return hits.length <= OPEN_ALL_UP_TO ? hits : hits.slice(0, 1)
}

function Roadmap({ project }: { project: Project }) {
  const parts = useMemo(() => project.milestones.flatMap((m) => m.parts), [project.milestones])
  const count = (f: PartFilter) => parts.filter((p) => keepPart(p, f)).length
  // The filter lives in the URL (`?show=blocked`), so a reload and Back keep it. A chip at 0 can't be on.
  const [params, setParams] = useSearchParams()
  const known = readFilter(params.get('show'))
  const filter: PartFilter = known && known !== 'all' && count(known) > 0 ? known : 'all'
  const [openCodes, setOpenCodes] = useState<string[]>(() => opensFor(project.milestones, filter))
  // What was open under "All", put back when the filter is cleared.
  const savedOpen = useRef<string[] | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [openItem, setOpenItem] = useState<string | null>(null)
  const [focusBlocker, setFocusBlocker] = useState<string | null>(null)
  const picked = selected !== null && parts.some((p) => p.key === selected) ? selected : null
  const item = useMemo(() => findItem(project, openItem), [project, openItem])
  const blockers = project.blockers ?? []
  const active = blockers.find((b) => b.part === focusBlocker) ?? null
  const partNames = useMemo(() => Object.fromEntries(parts.map((p) => [p.key, p.name])), [parts])
  const names = useMemo(() => eventNames(project), [project])
  const reasons = useMemo(() => blockReasons(project), [project])
  const shown = matching(project.milestones, filter)
  const hidden = project.milestones.length - shown.length
  const word = FILTERS.find((f) => f.key === filter)?.word ?? ''

  const writeFilter = (f: PartFilter) =>
    setParams(
      (now) => {
        const next = new URLSearchParams(now)
        if (f === 'all') next.delete('show')
        else next.set('show', f)
        return next
      },
      { replace: true },
    )
  const changeFilter = (f: PartFilter) => {
    // Pressing the chip that is on clears it.
    const to = f === filter ? 'all' : f
    if (to === filter) return
    if (filter === 'all') savedOpen.current = openCodes
    setOpenCodes(to === 'all' ? (savedOpen.current ?? opensFor(project.milestones, 'all')) : opensFor(project.milestones, to))
    if (to === 'all') savedOpen.current = null
    setSelected(null)
    writeFilter(to)
  }
  /** Jumps elsewhere drop the filter and open just this milestone. */
  const showAllAt = (code: string) => {
    savedOpen.current = null
    if (filter !== 'all') writeFilter('all')
    setOpenCodes([code])
  }
  const toggle = (code: string) => setOpenCodes((now) => (now.includes(code) ? now.filter((c) => c !== code) : filter === 'all' ? [code] : [...now, code]))

  const pickBlocker = (b: Blocker | null) => {
    if (!b) {
      setFocusBlocker(null)
      return
    }
    setFocusBlocker(b.part)
    setSelected(null)
    showAllAt(b.held_milestones[0] ?? b.milestone)
    if (b.held_parts[0]) scrollToPart(b.held_parts[0])
  }
  const goToPart = (key: string) => {
    const owner = parts.find((p) => p.key === key)
    if (!owner) return
    showAllAt(owner.milestone)
    scrollToPart(key)
  }

  return (
    <div className="flex flex-col divide-y divide-line">
      <ProjectHeader project={project} blocked={count('blocked')} />
      <BlockersSection blockers={blockers} milestones={project.milestones} active={focusBlocker} onPick={pickBlocker} />

      <SheetSection title="Milestones">
        {project.milestones.length === 0 ? (
          <p className="text-body text-fg-2">No milestones yet. They appear when the roadmap lists them.</p>
        ) : (
          <>
            {parts.length > 0 ? (
              <ChipGroup label="Show parts" className="mb-2 max-md:-mx-(--card-pad) max-md:flex-nowrap max-md:overflow-x-auto max-md:px-(--card-pad) max-md:pb-1">
                {FILTERS.map((f) => {
                  const n = count(f.key)
                  return (
                    <Chip
                      key={f.key}
                      pressed={filter === f.key}
                      onPressedChange={() => changeFilter(f.key)}
                      count={n}
                      reason={f.key !== 'all' && n === 0 ? `No ${f.word} parts` : undefined}
                    >
                      {f.label}
                    </Chip>
                  )
                })}
              </ChipGroup>
            ) : null}
            <ul aria-label="Milestones">
              {shown.map(({ milestone, n }) => (
                <MilestoneRow
                  key={milestone.code}
                  milestone={milestone}
                  open={openCodes.includes(milestone.code)}
                  onToggle={() => toggle(milestone.code)}
                  selected={picked}
                  dimOthers={picked !== null}
                  matches={filter === 'all' ? null : `${n} ${word}`}
                  highlight={
                    active && active.held_milestones.includes(milestone.code)
                      ? `${active.held_parts.filter((k) => milestone.parts.some((p) => p.key === k)).length} held back by ${active.name}`
                      : null
                  }
                  onSelect={(part) => {
                    if (!keepPart(part, filter)) showAllAt(milestone.code)
                    else setOpenCodes((now) => (now.includes(milestone.code) ? now : [...now, milestone.code]))
                    setSelected((now) => (now === part.key ? null : part.key))
                  }}
                >
                  <MilestoneParts
                    milestone={milestone}
                    filter={filter}
                    selected={picked}
                    onOpenItem={setOpenItem}
                    names={partNames}
                    highlighted={active?.held_parts ?? []}
                    onGoTo={goToPart}
                    reasons={reasons}
                  />
                </MilestoneRow>
              ))}
            </ul>
            {hidden > 0 ? (
              <p data-testid="hidden-by-filter" className="mt-2 flex flex-wrap items-center gap-x-2 border-t border-line pt-3 text-meta text-fg-3">
                {hidden} {hidden === 1 ? 'milestone' : 'milestones'} hidden by the filter.
                <Button variant="ghost" size="sm" onClick={() => changeFilter('all')}>
                  Show all
                </Button>
              </p>
            ) : null}
          </>
        )}
      </SheetSection>

      <Changes events={project.events} names={names} />
      <AnsweredDecisions answered={project.decisions.answered} />

      <Dialog open={item !== null} onOpenChange={(open) => !open && setOpenItem(null)}>
        {item ? <ItemDetail project={project} found={item} names={names} /> : null}
      </Dialog>
    </div>
  )
}

function ProjectHeader({ project, blocked }: { project: Project; blocked: number }) {
  const repo = safeLink(project.repo)
  return (
    <SheetSection>
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-1.5">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <h2 className="min-w-0 text-title wrap-break-word text-fg">{project.name}</h2>
            {blocked > 0 ? <Badge state="warning">{blocked} blocked</Badge> : null}
            {project.archived ? <Badge tone="neutral">Archived</Badge> : null}
          </div>
          {project.description ? <p className="max-w-2xl text-body wrap-break-word text-fg-2">{project.description}</p> : null}
          {repo ? (
            <p>
              <TextLink href={repo} external standalone>
                Repository
              </TextLink>
            </p>
          ) : null}
        </div>
        <div className="flex flex-col gap-5 md:flex-row md:items-start md:gap-8">
          <Stat label="Done" value={`${project.progress.percent}%`} note={countLabel(project.progress)} size="md" className="shrink-0" />
          {project.breakdown ? <BreakdownChart breakdown={project.breakdown} /> : null}
        </div>
        {project.next ? (
          <p className="max-w-2xl text-body wrap-break-word text-fg">
            Next: <span>{project.next}</span>
          </p>
        ) : null}
      </div>
    </SheetSection>
  )
}

/* ----------------------------------------------------------------------- parts */

function MilestoneParts({
  milestone,
  filter,
  selected,
  onOpenItem,
  names,
  highlighted,
  onGoTo,
  reasons,
}: {
  milestone: Milestone
  filter: PartFilter
  selected: string | null
  onOpenItem: (key: string) => void
  names: Record<string, string>
  highlighted: string[]
  onGoTo: (key: string) => void
  reasons: Record<string, Reason>
}) {
  const hasProof = milestone.proof.text !== null || milestone.proof.images.length > 0
  const parts = milestone.parts.filter((p) => keepPart(p, filter))
  return (
    <section aria-label={`${milestone.code} ${milestone.name} parts`} data-testid={`parts-${milestone.code}`} className="flex flex-col gap-3">
      {hasProof ? <ProofBlock proof={milestone.proof} label="How it was met" /> : null}
      {milestone.parts.length === 0 ? (
        <p className="text-body text-fg-2">No parts yet.</p>
      ) : parts.length === 0 ? (
        <p className="text-body text-fg-2">No parts match this filter.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-line rounded-lg border border-line px-3">
          {parts.map((part) => (
            // Remount on pick, so the picked part opens (and closes again after).
            <PartRow
              key={`${part.key}:${selected === part.key}`}
              part={part}
              startOpen={selected === part.key}
              onOpenItem={onOpenItem}
              names={names}
              highlighted={highlighted.includes(part.key)}
              onGoTo={onGoTo}
              reason={reasons[part.key]}
            />
          ))}
        </ul>
      )}
    </section>
  )
}

/** "Waiting for your answer: …", "Waiting for …", the proof hint, or the agent's note. */
function partReason(part: Part, reason: Reason | undefined): string | null {
  if (reason && partLook(part) === 'blocked') return reason.text
  if (part.status === 'stuck' && part.waiting_on) return waitingFor(part.waiting_on)
  if (part.needs_proof) return 'All items done. It counts once an agent adds how it was checked.'
  return part.note
}

function PartRow({
  part,
  startOpen,
  onOpenItem,
  names,
  highlighted,
  onGoTo,
  reason,
}: {
  part: Part
  startOpen: boolean
  onOpenItem: (key: string) => void
  names: Record<string, string>
  highlighted: boolean
  onGoTo: (key: string) => void
  reason?: Reason
}) {
  const heldBy = part.status === 'done' ? [] : (part.held_back_by ?? [])
  const [open, setOpen] = useState(startOpen)
  const hasProof = part.proof.text !== null || part.proof.images.length > 0
  const hasBody = part.items.length > 0 || hasProof
  const ask = reason && partLook(part) === 'blocked' ? reason : null
  const line = partReason(part, reason)
  const value = part.progress.unit === 'items' ? countLabel(part.progress) : undefined
  const badges = (
    <span className="flex flex-wrap items-center gap-1.5">
      <PartBadge part={part} />
      <LaneBadge state={part.lane ? part.lane_state : null} />
    </span>
  )
  const action = ask ? (
    <Button size="sm" variant="secondary" to={`/tasks?ask=q:${ask.decisionId}`}>
      Answer
    </Button>
  ) : undefined
  const heldLine =
    heldBy.length > 0 ? (
      <p data-testid="held-by" className="flex flex-wrap items-center gap-x-1 pb-2 pl-7 text-meta text-fg-2">
        Held back by:
        {heldBy.map((key) => (
          <Button key={key} variant="ghost" size="sm" onClick={() => onGoTo(key)}>
            {names[key] ?? key}
          </Button>
        ))}
      </p>
    ) : null
  // The lane's name is not on screen ("Agent working" is): the button's description carries it, so its
  // name stays the words it shows (WCAG 2.5.3).
  const laneId = useId()
  const lane = part.lane ? `Lane ${part.lane}${part.lane_state ? `, ${part.lane_state}` : ''}` : null

  if (!hasBody) {
    return (
      <Row
        data-part={part.key}
        data-highlight={highlighted ? 'true' : undefined}
        className={highlighted ? 'bg-warn-soft' : undefined}
        leading={<span className="block w-4" />}
        title={part.name}
        description={line ?? undefined}
        value={value}
        below={
          <span className="flex flex-col items-start gap-1">
            {badges}
            {heldLine}
          </span>
        }
        action={action}
      />
    )
  }
  return (
    <li data-part={part.key} data-highlight={highlighted ? 'true' : undefined} className={highlighted ? 'bg-warn-soft' : undefined}>
      <Disclosure
        open={open}
        onOpenChange={setOpen}
        title={part.name}
        description={line ?? undefined}
        value={value}
        below={badges}
        action={action}
        buttonProps={lane ? { 'aria-describedby': laneId } : undefined}
      >
        <div className="flex flex-col gap-3">
          {hasProof ? <ProofBlock proof={part.proof} label="How it was checked" /> : null}
          {part.items.length > 0 ? (
            <Rows aria-label={`${part.name} items`}>
              {part.items.map((item) => (
                <ItemRow key={item.key} item={item} onOpen={() => onOpenItem(item.key)} />
              ))}
            </Rows>
          ) : null}
        </div>
      </Disclosure>
      {heldLine}
      {lane ? (
        <span id={laneId} className="sr-only">
          {lane}
        </span>
      ) : null}
    </li>
  )
}

const ITEM_ICON: Record<Item['status'], { name: string; className: string }> = {
  done: { name: 'circle-check', className: 'text-in' },
  open: { name: 'circle', className: 'text-fg-3' },
  dropped: { name: 'minus', className: 'text-fg-3' },
}

function itemName(item: Item): string {
  const when = item.status === 'done' && item.done_at ? `, ${shortDate(item.done_at)}${item.done_by ? `, by ${item.done_by}` : ''}` : ''
  return `${item.key}: ${item.title}, ${ITEM_LABEL[item.status].toLowerCase()}${when}`
}

function ItemRow({ item, onOpen }: { item: Item; onOpen: () => void }) {
  const icon = ITEM_ICON[item.status]
  return (
    <Row
      data-item={item.key}
      aria-label={itemName(item)}
      onClick={onOpen}
      leading={
        <span className={icon.className}>
          <Icon name={icon.name} size={16} />
        </span>
      }
      title={item.status === 'dropped' ? <span className="font-normal text-fg-3 line-through">{item.title}</span> : item.title}
      below={
        item.status === 'dropped' ? (
          <span className="flex flex-wrap items-center gap-2">
            <Badge tone="neutral">Dropped</Badge>
            <MetaList items={[item.key]} />
          </span>
        ) : (
          <MetaList items={[item.key, item.status === 'done' && item.done_at ? shortDate(item.done_at) : null, item.status === 'done' ? item.done_by : null]} />
        )
      }
    />
  )
}

function ProofBlock({ proof, label }: { proof: Proof; label: string }) {
  return (
    <div className="flex flex-col gap-2">
      {proof.text ? (
        <p className="text-body wrap-break-word text-fg-2">
          <span className="font-medium text-fg">{label}:</span> {proof.text}
        </p>
      ) : null}
      {proof.images.length > 0 ? (
        <ul aria-label="Screenshots" className="flex flex-wrap gap-3">
          {proof.images.map((image) => (
            <li key={image.id} className="flex w-32 flex-col gap-1">
              {image.url && !image.expired ? (
                <a href={image.url} target="_blank" rel="noreferrer noopener" className={cn('group block rounded-md', focusRing)}>
                  <img
                    src={image.url}
                    alt={`Proof screenshot${image.label ? ` (${image.label})` : ''}`}
                    loading="lazy"
                    className="h-20 w-32 rounded-md border border-line bg-surface-2 object-cover object-top group-hover:border-line-strong"
                  />
                  <span className="sr-only"> (opens in a new tab)</span>
                </a>
              ) : (
                <span className="flex h-20 w-32 items-center justify-center rounded-md border border-dashed border-line-strong px-2 text-center text-meta text-fg-3">
                  Expired {shortDate(image.expires_at)}
                </span>
              )}
              <span className="text-meta text-fg-2">{image.label ?? 'Screenshot'}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}

/* ----------------------------------------------------------------- item detail */

type Found = { item: Item; part: Part; milestone: Milestone }

function findItem(project: Project, key: string | null): Found | null {
  if (key === null) return null
  for (const milestone of project.milestones) {
    for (const part of milestone.parts) {
      const item = part.items.find((candidate) => candidate.key === key)
      if (item) return { item, part, milestone }
    }
  }
  return null
}

function ItemDetail({ project, found, names }: { project: Project; found: Found; names: EventNames }) {
  const { item, part, milestone } = found
  const tick = useTickItems(project.slug)
  const link = safeLink(item.link)
  const history = groupEvents(
    project.events.filter((e) => e.ref_kind === 'item' && e.ref === item.key),
    names,
  )
  const done = item.status === 'done'
  return (
    <DialogContent title={item.title} size="md" description={<MetaList items={[item.key, ITEM_LABEL[item.status], milestone.code]} />}>
      <Facts
        items={[
          { label: 'Status', value: ITEM_LABEL[item.status] },
          { label: 'Part', value: part.name },
          { label: 'Milestone', value: milestone.name },
          ...(item.done_at ? [{ label: 'Done', value: <time dateTime={item.done_at}>{doneWhen(item.done_at)}</time> }] : []),
          ...(item.done_by ? [{ label: 'By', value: item.done_by }] : []),
          ...(item.link
            ? [
                {
                  label: 'Link',
                  value: link ? (
                    <TextLink href={link} external className="break-all">
                      {link}
                    </TextLink>
                  ) : (
                    <span className="break-all">{item.link}</span>
                  ),
                },
              ]
            : []),
        ]}
      />
      {history.length > 0 ? (
        <div className="mt-5">
          <h3 className="text-body font-semibold text-fg">History</h3>
          <Rows aria-label="History">
            {history.map((entry) => (
              <Row key={entry.id} title={entry.text} description={<MetaList items={[<time key="at" dateTime={entry.at}>{dateTime(entry.at)}</time>, `by ${entry.by}`]} />} />
            ))}
          </Rows>
        </div>
      ) : null}
      {tick.isError ? (
        <Notice tone="out" className="mt-4">
          Couldn&apos;t save. Try again.
        </Notice>
      ) : null}
      {item.status !== 'dropped' ? (
        <DialogActions>
          <Button
            variant={done ? 'secondary' : 'primary'}
            loading={tick.isPending}
            onClick={() =>
              tick.mutate(
                { keys: [item.key], action: done ? 'reopen' : 'done' },
                { onSuccess: () => toast(done ? 'Reopened' : 'Marked done') },
              )
            }
          >
            {done ? 'Reopen' : 'Mark done'}
          </Button>
        </DialogActions>
      ) : null}
    </DialogContent>
  )
}

/* --------------------------------------------------------------------- changes */

const CHANGES_SHOWN = 5

function Changes({ events, names }: { events: RoadmapEvent[]; names: EventNames }) {
  const [all, setAll] = useState(false)
  const groups = useMemo(() => groupEvents(events, names), [events, names])
  if (groups.length === 0) return null
  const shown = all ? groups : groups.slice(0, CHANGES_SHOWN)
  return (
    <SheetSection
      title="Recent changes"
      data-testid="changes"
      action={
        groups.length > CHANGES_SHOWN ? (
          <Button variant="ghost" size="sm" aria-expanded={all} onClick={() => setAll((value) => !value)}>
            {all ? 'Show fewer' : 'Show all'}
          </Button>
        ) : undefined
      }
    >
      <Rows aria-label="Recent changes">
        {shown.map((entry) => (
          <Row
            key={entry.id}
            title={<span className="font-normal">{entry.text}</span>}
            description={<MetaList items={[<time key="at" dateTime={entry.at}>{dateTime(entry.at)}</time>, entry.by]} />}
          />
        ))}
      </Rows>
    </SheetSection>
  )
}
