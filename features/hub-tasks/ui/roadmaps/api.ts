// Roadmaps: types of `/api/agent/tasks/roadmaps`, the queries and writes, and the wording rules.
// Nothing polls: data refreshes on mount, on Refresh and after a write.
import { api, formatDate, formatTime, useApi, userStorage, type ApiError, type RequestOptions } from '@homehub/sdk'
import { useMutation, useQueryClient, type QueryKey } from '@tanstack/react-query'
import type { Media } from '../chats/api'
import { parseUtc } from '../tasks'

export const ROADMAPS_PATH = '/api/agent/tasks/roadmaps'

export type Unit = 'items' | 'parts'
export type Progress = { done: number; total: number; unit: Unit; percent: number }
export type ItemStatus = 'open' | 'done' | 'dropped'
export type PartStatus = 'idle' | 'in_progress' | 'stuck' | 'done'
export type MilestoneStatus = 'not_started' | 'in_progress' | 'exit_met' | 'done'
export type LaneState = 'checked' | 'running' | 'queued'

export type ProofImage = {
  id: number
  label: string | null
  url: string | null
  created_at: string
  expires_at: string
  expired: boolean
}
export type Proof = { text: string | null; images: ProofImage[] }

export type Item = {
  key: string
  title: string
  status: ItemStatus
  link: string | null
  done_at: string | null
  done_by: string | null
}

export type Part = {
  key: string
  name: string
  milestone: string
  status: PartStatus
  needs_proof: boolean
  waiting_on: string | null
  note: string | null
  lane: string | null
  lane_state: LaneState | null
  done_at: string | null
  proof: Proof
  progress: Progress
  items: Item[]
  /** Keys of the parts that must be done first (from roadmap.yaml `needs`). */
  needs?: string[]
  /** Stuck, or waiting on an open question. */
  blocked?: boolean
  /** Keys of the blocked parts this one waits for, through its needs. */
  held_back_by?: string[]
}

export type Milestone = {
  code: string
  name: string
  exit: string | null
  status: MilestoneStatus
  exit_met_at: string | null
  proof: Proof
  progress: Progress
  parts: Part[]
  needs?: string[]
  breakdown?: Breakdown | null
}

/** Items by state; the four add up to `total` and the percents to 100. */
export type Breakdown = {
  total: number
  done: number
  blocked: number
  held_back: number
  free: number
  done_percent: number
  blocked_percent: number
  held_back_percent: number
  free_percent: number
}

/** A blocked part and what waits for it, most held back first. */
export type Blocker = {
  part: string
  name: string
  milestone: string
  reason: string
  decision: string | null
  decision_id: number | null
  held_parts: string[]
  held_milestones: string[]
  held_items: number
  held_percent: number
}

export type Decision = {
  id: number
  project: string
  key: string
  question: string
  context: string | null
  options: string[]
  default: number
  meanwhile: string | null
  asked_by: string
  created_at: string
  answered_at: string | null
  answer: string | null
  answer_option: number | null
  answered_by: string | null
  seen_at: string | null
  /** The chat that asked, and a picture or short video that makes the question clear. */
  chat_url?: string | null
  media?: Media | null
  /** The part that waits for the answer. */
  part?: string | null
  /** Structured ask: kind, a trade-off and price per option, steps, a price line, snooze. */
  kind?: 'choice' | 'do_it' | 'free'
  option_details?: { detail: string | null; price: string | null }[]
  steps?: string[]
  price?: string | null
  snoozed_until?: string | null
  /** How much of the roadmap waits for this answer (the blocker of its part), while it is open. */
  held_percent?: number | null
}

export type RoadmapEvent = {
  id: number
  at: string
  by: string
  kind: string
  ref_kind: string
  ref: string
  detail: string | null
}

export type ProjectSummary = {
  slug: string
  name: string
  description: string | null
  repo: string | null
  next: string | null
  archived: boolean
  updated_at: string
  progress: Progress
  needs_you: number
  /** Parts that are stuck or wait for an open question. */
  blocked?: number
}

export type Project = ProjectSummary & {
  milestones: Milestone[]
  decisions: { open: Decision[]; answered: Decision[] }
  events: RoadmapEvent[]
  breakdown?: Breakdown
  blockers?: Blocker[]
}

/* ---------------------------------------------------------------------- queries */

/** The project list. The page and the Home widget share this one cache entry. */
export function useRoadmaps(space?: RequestOptions['space']) {
  return useApi<ProjectSummary[]>(ROADMAPS_PATH, { space })
}

export const DECISIONS_PATH = `${ROADMAPS_PATH}/decisions`

/** Every open question across all roadmaps, oldest first (the server's order): the "Needs you" inbox. */
export function useOpenDecisions(space?: RequestOptions['space']) {
  return useApi<Decision[]>(DECISIONS_PATH, { query: { answered: 'no' }, space })
}

export function roadmapPath(slug: string): string {
  return `${ROADMAPS_PATH}/${encodeURIComponent(slug)}`
}

export function useRoadmap(slug: string | null) {
  return useApi<Project>(roadmapPath(slug ?? '-'), { enabled: slug !== null, retry: false })
}

/** After a write: mark every roadmap query stale so the list, the page and the widget agree. */
export function useRefreshRoadmaps() {
  const client = useQueryClient()
  return () =>
    client.invalidateQueries({
      predicate: (query) => {
        const head = query.queryKey[0]
        return typeof head === 'string' && head.startsWith(ROADMAPS_PATH)
      },
    })
}

/** One of the options (by index), the owner's own text, or "Not needed" / "Done" as an action. */
export type AnswerChoice = { option: number } | { text: string } | { action: 'not_needed' | 'done' }
export type AnswerBody = AnswerChoice & { project: string; key: string }

/** The owner's answer to a decision of any roadmap. Every roadmap query is read again afterwards. */
export function useAnswerDecision() {
  const refresh = useRefreshRoadmaps()
  return useMutation<Decision, ApiError, AnswerBody>({
    mutationFn: ({ project, key, ...choice }) =>
      api.post<Decision>(`${roadmapPath(project)}/decisions/${encodeURIComponent(key)}/answer`, choice),
    // Read the lists again whatever happened: a 409 means an agent took the answer, so the page must show that.
    onSettled: () => refresh(),
  })
}

type OpenSnapshot = [QueryKey, Decision[] | undefined][]

/** "Snooze 1 day" on a decision (Hub login): it leaves the count at once and comes back if the server says no. */
export function useSnoozeDecision() {
  const client = useQueryClient()
  const refresh = useRefreshRoadmaps()
  return useMutation<Decision, ApiError, { project: string; key: string }, OpenSnapshot>({
    mutationFn: ({ project, key }) => api.post<Decision>(`${roadmapPath(project)}/decisions/${encodeURIComponent(key)}/snooze`),
    onMutate: async ({ project, key }) => {
      await client.cancelQueries({ queryKey: [DECISIONS_PATH] })
      const before = client.getQueriesData<Decision[]>({ queryKey: [DECISIONS_PATH] })
      const until = new Date(Date.now() + 24 * 3600 * 1000).toISOString()
      client.setQueriesData<Decision[]>({ queryKey: [DECISIONS_PATH] }, (open) =>
        open?.map((d) => (d.project === project && d.key === key ? { ...d, snoozed_until: until } : d)),
      )
      return before
    },
    onError: (_error, _body, before) => {
      for (const [k, data] of before ?? []) client.setQueryData(k, data)
    },
    onSettled: () => refresh(),
  })
}

export const ACTION_WORDS = { not_needed: 'Not needed', done: 'Done' } as const

/** The decision as it reads once answered, before the server confirms it (optimistic update). */
export function answeredLocally(decision: Decision, choice: AnswerChoice, now: number = Date.now()): Decision {
  const answered = { ...decision, answered_at: new Date(now).toISOString(), seen_at: null, snoozed_until: null }
  if ('option' in choice) return { ...answered, answer: decision.options[choice.option] ?? '', answer_option: choice.option }
  if ('action' in choice) return { ...answered, answer: ACTION_WORDS[choice.action], answer_option: null }
  return { ...answered, answer: choice.text, answer_option: null }
}

/** Why an answer did not save, in words. 409: agents read the earlier answer, so it is final. */
export function answerError(error: ApiError | null): string {
  if (!error) return ''
  return error.status === 409
    ? "Agents have already read your answer, so it can't change."
    : "Couldn't send the answer. Check the connection and try again."
}

export type TickBody = { keys: string[]; action: 'done' | 'reopen' }

export function useTickItems(slug: string) {
  const refresh = useRefreshRoadmaps()
  return useMutation<{ changed: string[]; unchanged: string[] }, ApiError, TickBody>({
    mutationFn: ({ keys, action }) => api.post(`${roadmapPath(slug)}/items:${action}`, { keys }),
    onSuccess: () => refresh(),
  })
}

/* ------------------------------------------------------------- remembered picks */

// Per signed-in person through the SDK (keys `hub:u<id>:tasks:<name>`), so a second person on the
// same device never sees the owner's pick. The old shared keys (`hub.tasks.roadmap…`) are not read.
const picks = userStorage('tasks')
const PAGE = 'roadmap'
const WIDGET = 'roadmap.widget'

export const lastProject = {
  get: () => picks.get(PAGE),
  set: (slug: string) => picks.set(PAGE, slug),
}
export const widgetProject = {
  get: () => picks.get(WIDGET),
  set: (slug: string) => picks.set(WIDGET, slug),
}

/** The remembered project if it still exists, else the first one. Null with no projects. */
export function pickProject(projects: readonly ProjectSummary[], remembered: string | null): string | null {
  if (remembered && projects.some((p) => p.slug === remembered)) return remembered
  return projects[0]?.slug ?? null
}

/* --------------------------------------------------------------------- wording */

/** "16 Nov", with the year only when it is not this year. */
export function shortDate(value: string, now: number = Date.now()): string {
  return formatDate(parseUtc(value), 'short', { now })
}

/** "16 Nov, 14:02" */
export function dateTime(value: string, now: number = Date.now()): string {
  return `${shortDate(value, now)}, ${formatTime(parseUtc(value))}`
}

/**
 * When an item was done. A date that came from a roadmap file has no time of day (the server keeps
 * it as noon UTC), so only the day is shown for it.
 */
export function doneWhen(value: string, now: number = Date.now()): string {
  return /T12:00:00(\.0+)?(Z|[+-]00:?00)?$/.test(value) ? shortDate(value, now) : dateTime(value, now)
}

export const MILESTONE_LABEL: Record<MilestoneStatus, string> = {
  not_started: 'Not started',
  in_progress: 'In progress',
  exit_met: 'Met',
  done: 'Done',
}

/** The milestone's status in words: "Met on 20 Nov", "In progress". */
export function milestoneChip(milestone: Pick<Milestone, 'status' | 'exit_met_at'>): string {
  if (milestone.status === 'exit_met' && milestone.exit_met_at) {
    return `Met on ${shortDate(milestone.exit_met_at)}`
  }
  return MILESTONE_LABEL[milestone.status]
}

export const PART_LABEL: Record<PartStatus, string> = {
  idle: 'Not started',
  in_progress: 'In progress',
  stuck: 'Blocked',
  done: 'Done',
}

/** What the agent on a part is doing; the lane's name is only in the part's accessible name. */
export const LANE_LABEL: Record<LaneState, string> = {
  checked: 'Checked by an agent',
  running: 'Agent working',
  queued: 'Waiting for an agent',
}

export const ITEM_LABEL: Record<ItemStatus, string> = { open: 'Open', done: 'Done', dropped: 'Dropped' }

function unitWord(unit: Unit, count: number): string {
  return count === 1 ? unit.slice(0, -1) : unit
}

/** "3 of 7 items", "1 of 1 part" */
export function countLabel({ done, total, unit }: Progress): string {
  return `${done} of ${total} ${unitWord(unit, total)}`
}

/**
 * The two lines on the right of a milestone row: a big "Done", "56%" or "–" (nothing done), and the
 * count below. A milestone that is met while work remains reads "N items left".
 */
export function progressStat(progress: Progress, exitMet = false): { big: string; small: string } {
  const { done, total, unit, percent } = progress
  if (total === 0) return { big: '–', small: 'Nothing to count yet' }
  if (done >= total) return { big: 'Done', small: countLabel(progress) }
  if (done === 0) return { big: '–', small: countLabel(progress) }
  if (exitMet) {
    const left = total - done
    return { big: `${percent}%`, small: `${left} ${unitWord(unit, left)} left` }
  }
  return { big: `${percent}%`, small: countLabel(progress) }
}

/** "Waiting for the design review"; an agent's text that already starts with "Waiting" stays as written. */
export function waitingFor(what: string): string {
  if (/^waiting\b/i.test(what)) return what
  // "The bank's test key" reads "Waiting for the bank's test key"; names keep their capital.
  const words = what.replace(/^(The|A|An|Your|Our|This|That|These|Those|My)\b/, (w) => w.toLowerCase())
  return `Waiting for ${words}`
}

/** What a screen reader hears for one bar segment or part row. */
export function partSummary(part: Part): string {
  const state = part.status === 'stuck' && part.waiting_on ? `Blocked, ${lowerFirst(waitingFor(part.waiting_on))}` : PART_LABEL[part.status]
  return `${part.name}: ${countLabel(part.progress)} done, ${lowerFirst(state)}`
}

function lowerFirst(text: string): string {
  return `${text.charAt(0).toLowerCase()}${text.slice(1)}`
}

/** Only http(s) links are clickable; anything else an agent wrote is shown as plain text. */
export function safeLink(link: string | null): string | null {
  return link && /^https?:\/\//i.test(link) ? link : null
}

/** "1 question", "3 questions" */
export function questions(count: number): string {
  return `${count} ${count === 1 ? 'question' : 'questions'}`
}

/* ----------------------------------------------------------------------- inbox */

export type InboxRow = { decision: Decision; project: ProjectSummary }

/**
 * The inbox rows: the open questions plus the ones answered on this visit (so the owner sees the
 * confirmation and can change it), oldest first. A local answer wins over a stale open copy.
 * Questions of a roadmap that is not listed (archived) are left out, as in the chips' counts.
 */
export function inboxRows(
  open: readonly Decision[],
  answeredHere: Readonly<Record<number, Decision>>,
  projects: readonly ProjectSummary[],
): InboxRow[] {
  const bySlug = new Map(projects.map((p) => [p.slug, p]))
  const byId = new Map<number, Decision>()
  for (const decision of open) byId.set(decision.id, answeredHere[decision.id] ?? decision)
  for (const decision of Object.values(answeredHere)) byId.set(decision.id, decision)
  const rows: InboxRow[] = []
  for (const decision of byId.values()) {
    const project = bySlug.get(decision.project)
    if (project) rows.push({ decision, project })
  }
  return rows.sort(
    (a, b) =>
      parseUtc(a.decision.created_at).getTime() - parseUtc(b.decision.created_at).getTime() ||
      a.decision.id - b.decision.id,
  )
}

/* --------------------------------------------------------------------- history */

export type EventGroup = { id: number; at: string; by: string; text: string }

/** Names for the keys events carry, from the roadmap they belong to. */
export type EventNames = {
  parts: ReadonlyMap<string, string>
  milestones: ReadonlyMap<string, string>
  /** Item key to its title and the name of its part. */
  items: ReadonlyMap<string, { title: string; part: string }>
  /** Decision key to its question. */
  decisions: ReadonlyMap<string, string>
}

const NO_NAMES: EventNames = { parts: new Map(), milestones: new Map(), items: new Map(), decisions: new Map() }

export function eventNames(project: Pick<Project, 'milestones' | 'decisions'>): EventNames {
  const parts = new Map<string, string>()
  const milestones = new Map<string, string>()
  const items = new Map<string, { title: string; part: string }>()
  for (const m of project.milestones) {
    milestones.set(m.code, m.name)
    for (const p of m.parts) {
      parts.set(p.key, p.name)
      for (const i of p.items) items.set(i.key, { title: i.title, part: p.name })
    }
  }
  const decisions = new Map([...project.decisions.open, ...project.decisions.answered].map((d) => [d.key, d.question]))
  return { parts, milestones, items, decisions }
}

const ITEM_VERB: Record<string, string> = {
  item_done: 'done',
  item_reopened: 'reopened',
  item_added: 'added',
  item_dropped: 'dropped',
  item_restored: 'back in the roadmap',
}

/** A part or milestone status as the server logs it: "in_progress", "stuck: waiting on X", "automatic". */
function statusWords(detail: string | null): string {
  if (!detail || detail === 'automatic') return 'status back to automatic'
  const stuck = /^stuck: waiting on (.+)$/.exec(detail)
  if (stuck?.[1]) return `blocked, ${lowerFirst(waitingFor(stuck[1]))}`
  const words: Record<string, string> = { idle: 'not started', stuck: 'blocked', not_started: 'not started', exit_met: 'met' }
  return words[detail] ?? detail.replaceAll('_', ' ')
}

function quoted(text: string): string {
  return `\u201c${text}\u201d`
}

function sentence(event: RoadmapEvent, names: EventNames): string {
  const { kind, ref, detail } = event
  const part = names.parts.get(ref) ?? ref
  const milestone = names.milestones.get(ref) ?? ref
  const question = names.decisions.get(ref)
  switch (kind) {
    case 'part_status':
      return `${part}: ${statusWords(detail)}`
    case 'part_proof':
      return `Added how ${part} was checked`
    case 'part_added':
      return `Part added: ${detail ?? part}`
    case 'part_removed':
      return `Part removed: ${detail ?? part}`
    case 'part_restored':
      return `Part back: ${detail ?? part}`
    case 'milestone_exit_met':
      return `${milestone}: done when met`
    case 'milestone_exit_cleared':
      return `${milestone}: done when no longer met`
    case 'milestone_status':
      return `${milestone}: ${statusWords(detail)}`
    case 'milestone_proof':
      return `Added how ${milestone} was met`
    case 'milestone_added':
      return `Milestone added: ${names.milestones.get(ref) ?? detail ?? ref}`
    case 'milestone_removed':
      return `Milestone removed: ${names.milestones.get(ref) ?? detail ?? ref}`
    case 'milestone_restored':
      return `Milestone back: ${names.milestones.get(ref) ?? detail ?? ref}`
    case 'decision_asked':
      return `Asked you: ${detail ?? question ?? 'a question'}`
    case 'decision_answered':
      return `Answered ${question ? quoted(question) : 'a question'}: ${detail ?? ''}`.trim()
    case 'decision_seen':
      return `Agents read your answer to ${question ? quoted(question) : 'a question'}`
    case 'next_set':
      return detail ? `Next: ${detail}` : 'Next cleared'
    case 'project_created':
      return detail ? `Roadmap created (${detail})` : 'Roadmap created'
    case 'project_archived':
      return 'Roadmap archived'
    case 'project_restored':
      return 'Roadmap restored'
    default:
      return `${kind.replaceAll('_', ' ')}: ${ref}`
  }
}

/** "Import CSV and Map columns done", "Health check, Login and Home page done"; 3 or more in one part: "3 items in Statement import done". */
function itemsSentence(refs: readonly { key: string; title: string | null }[], verb: string, names: EventNames): string {
  const found = refs.map((r) => names.items.get(r.key))
  const titles = refs.map((r, i) => found[i]?.title ?? r.title ?? r.key)
  if (titles.length >= 3) {
    const parts = new Set(found.map((f) => f?.part ?? null))
    const [only] = [...parts]
    return parts.size === 1 && only ? `${titles.length} items in ${only} ${verb}` : `${titles.length} items ${verb}`
  }
  return `${titles.join(' and ')} ${verb}`
}

/**
 * Newest first. Item events that one call wrote together (same time, person and kind) become one
 * line: "Health check and Login done". Keys turn into names through `names`.
 */
export function groupEvents(events: readonly RoadmapEvent[], names: EventNames = NO_NAMES): EventGroup[] {
  const groups: EventGroup[] = []
  let run: { kind: string; at: string; by: string; refs: { key: string; title: string | null }[]; index: number } | null = null
  for (const event of events) {
    const verb = ITEM_VERB[event.kind]
    if (!verb) {
      run = null
      groups.push({ id: event.id, at: event.at, by: event.by, text: sentence(event, names) })
      continue
    }
    const ref = { key: event.ref, title: event.detail }
    if (run && run.kind === event.kind && run.at === event.at && run.by === event.by) {
      run.refs.unshift(ref) // events arrive newest first; items read better in written order
      const group = groups[run.index]
      if (group) group.text = itemsSentence(run.refs, verb, names)
      continue
    }
    run = { kind: event.kind, at: event.at, by: event.by, refs: [ref], index: groups.length }
    groups.push({ id: event.id, at: event.at, by: event.by, text: itemsSentence([ref], verb, names) })
  }
  return groups
}

/* -------------------------------------------------------------------- blockers */

export type Look = 'done' | 'blocked' | 'held' | 'open'

/** How a part is drawn: done, blocked, held back (an outline) or plain. */
export function partLook(part: Part): Look {
  if (part.status === 'done') return 'done'
  if (part.blocked || part.status === 'stuck') return 'blocked'
  if ((part.held_back_by ?? []).length > 0) return 'held'
  return 'open'
}

export type PartFilter = 'all' | 'in_progress' | 'blocked' | 'held' | 'done'

/**
 * Which parts a filter chip shows; the chip count is the same function, so they always agree.
 * "In progress" is every part that has started and is not done (stuck parts too), as the
 * milestone chip counts them.
 */
export function keepPart(part: Part, filter: PartFilter): boolean {
  switch (filter) {
    case 'all':
      return true
    case 'done':
      return part.status === 'done'
    case 'blocked':
      return partLook(part) === 'blocked'
    case 'held':
      return partLook(part) === 'held'
    case 'in_progress':
      return part.status === 'in_progress' || part.status === 'stuck' || (part.status !== 'done' && part.progress.done > 0)
  }
}

/** "Goals, Statement drop, 4 parts" */
export function heldSummary(blocker: Blocker, milestones: readonly Milestone[]): string {
  const names = blocker.held_milestones.map((code) => milestones.find((m) => m.code === code)?.name ?? code)
  const parts = blocker.held_parts.length
  return [...names, `${parts} ${parts === 1 ? 'part' : 'parts'}`].join(', ')
}
