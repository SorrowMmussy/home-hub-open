// Tasks page: Needs you and Roadmaps. Synthetic data only.
import { setHubSession, TooltipProvider } from '@homehub/sdk'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Suspense } from 'react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { forgetAnsweredHere } from '../asks'
import { CHATS_PATH } from '../chats/api'
import tasksModule from '../index'
import TasksApp from '../TasksFrame'
import { TASKS_PATH } from '../tasks'
import {
  DECISIONS_PATH,
  ROADMAPS_PATH,
  answeredLocally,
  countLabel,
  eventNames,
  keepPart,
  partLook,
  doneWhen,
  groupEvents,
  inboxRows,
  milestoneChip,
  partSummary,
  lastProject,
  pickProject,
  progressStat,
  safeLink,
  waitingFor,
  type Blocker,
  type Breakdown,
  type Decision,
  type Item,
  type Milestone,
  type Part,
  type Progress,
  widgetProject,
  type Project,
  type ProjectSummary,
  type RoadmapEvent,
} from './api'
import RoadmapSummary from './RoadmapSummary'
import { breakdownCaption, segments } from './Blockers'

const NOW = Date.parse('2026-11-27T12:00:00Z')

function progress(done: number, total: number, unit: Progress['unit'] = 'items'): Progress {
  const percent = total === 0 || done === 0 ? 0 : done >= total ? 100 : Math.min(99, Math.max(1, Math.round((done * 100) / total)))
  return { done, total, unit, percent }
}

function item(key: string, title: string, extra: Partial<Item> = {}): Item {
  return { key, title, status: 'open', link: null, done_at: null, done_by: null, ...extra }
}

function part(key: string, name: string, milestone: string, items: Item[], extra: Partial<Part> = {}): Part {
  const counted = items.filter((i) => i.status !== 'dropped')
  return {
    key,
    name,
    milestone,
    status: 'idle',
    needs_proof: false,
    waiting_on: null,
    note: null,
    lane: null,
    lane_state: null,
    done_at: null,
    proof: { text: null, images: [] },
    progress: progress(counted.filter((i) => i.status === 'done').length, counted.length),
    items,
    ...extra,
  }
}

const API = part(
  'api',
  'API',
  'M0',
  [
    item('AC-01', 'Health check', {
      status: 'done',
      done_at: '2026-11-20T09:30:00',
      done_by: 'lane t1',
      link: 'https://example.com/pull/7',
    }),
    item('AC-02', 'Login', { status: 'done', done_at: '2026-11-21T12:00:00', done_by: 'alice', link: 'commit abc123' }),
  ],
  {
    status: 'done',
    proof: {
      text: '58 tests pass',
      images: [
        { id: 1, label: 'dark', url: `${ROADMAPS_PATH}/proof-images/1`, created_at: '2026-11-21T10:00:00', expires_at: '2026-12-21T10:00:00', expired: false },
        { id: 2, label: 'light', url: null, created_at: '2026-10-01T10:00:00', expires_at: '2026-10-31T10:00:00', expired: true },
      ],
    },
  },
)
const WEB = part(
  'web',
  'Web app',
  'M0',
  [
    item('AC-03', 'Home page', { status: 'done', done_at: '2026-11-22T08:00:00', done_by: 'lane t2' }),
    item('AC-04', 'Settings page'),
    item('AC-05', 'Old idea', { status: 'dropped' }),
    item('AC-06', 'Profile page'),
  ],
  { status: 'stuck', waiting_on: 'the design review', lane: 't2', lane_state: 'running' },
)
const DOCS = part('docs', 'Docs', 'M1', [], { progress: progress(0, 1, 'parts') })

const M0: Milestone = {
  code: 'M0',
  name: 'Platform',
  exit: 'Deploys on push',
  status: 'exit_met',
  exit_met_at: '2026-11-16T12:00:00',
  proof: { text: '3 deploys in a row', images: [] },
  progress: progress(3, 5),
  parts: [API, WEB],
}
const M1: Milestone = {
  code: 'M1',
  name: 'Launch',
  exit: 'First user signs up',
  status: 'not_started',
  exit_met_at: null,
  proof: { text: null, images: [] },
  progress: progress(0, 1, 'parts'),
  parts: [DOCS],
}

function decision(id: number, key: string, extra: Partial<Decision> = {}): Decision {
  return {
    id,
    project: 'demo',
    key,
    question: 'Go live this week?',
    context: 'All checks pass on the test site.',
    options: ['Yes', 'Stay in test'],
    default: 1,
    meanwhile: 'Agents keep testing.',
    asked_by: 'planner',
    created_at: '2026-11-26T10:00:00',
    answered_at: null,
    answer: null,
    answer_option: null,
    answered_by: null,
    seen_at: null,
    ...extra,
  }
}

function event(id: number, kind: string, ref: string, extra: Partial<RoadmapEvent> = {}): RoadmapEvent {
  return { id, at: '2026-11-27T10:00:00', by: 'lane t1', kind, ref_kind: 'item', ref, detail: null, ...extra }
}

const SUMMARY: ProjectSummary = {
  slug: 'demo',
  name: 'Demo project',
  description: 'A synthetic roadmap',
  repo: 'https://example.com/demo',
  next: 'Lane t2: finish the settings page',
  archived: false,
  updated_at: '2026-11-27T10:00:00',
  progress: progress(3, 6),
  needs_you: 1,
}
const OTHER: ProjectSummary = { ...SUMMARY, slug: 'other', name: 'Other project', progress: progress(0, 4), needs_you: 1, next: null }

// Open questions across roadmaps: Other's is older, so it comes first. The archived roadmap is not
// in the list, so its question stays out of the inbox (as it does from the chips' counts).
const GO_LIVE = decision(1, 'go-live')
const PICK_DB = decision(4, 'pick-db', {
  project: 'other',
  question: 'Which database?',
  context: null,
  options: ['SQLite', 'Postgres', 'Both, SQLite first'],
  default: 0,
  meanwhile: null,
  created_at: '2026-11-25T08:00:00',
})
const ARCHIVED_ASK = decision(5, 'old', { project: 'archived', question: 'Archived question?', created_at: '2026-11-01T08:00:00' })
const OPEN = [PICK_DB, GO_LIVE, ARCHIVED_ASK]
const OPEN_PATH = `${DECISIONS_PATH}?answered=no`

const DEMO: Project = {
  ...SUMMARY,
  milestones: [M0, M1],
  decisions: {
    open: [decision(1, 'go-live')],
    answered: [
      decision(2, 'colour', { question: 'Which colour?', answered_at: '2026-11-25T10:00:00', answer: 'Blue', answer_option: 0, answered_by: 'alice' }),
      decision(3, 'font', { question: 'Which font?', answered_at: '2026-11-24T10:00:00', answer: 'Serif only', seen_at: '2026-11-24T11:00:00' }),
    ],
  },
  events: [
    event(5, 'item_done', 'AC-03', { by: 'lane t2' }),
    event(4, 'item_done', 'AC-02'),
    event(3, 'item_done', 'AC-01'),
    event(2, 'part_status', 'web', { ref_kind: 'part', detail: 'stuck: waiting on the design review', at: '2026-11-26T09:00:00' }),
    event(1, 'project_created', 'demo', { ref_kind: 'project', detail: '2 milestones, 3 parts, 5 items', at: '2026-11-20T09:00:00' }),
  ],
}
const EMPTY: Project = { ...OTHER, milestones: [], decisions: { open: [PICK_DB], answered: [] }, events: [] }

type Handler = unknown | ((init: RequestInit | undefined) => Response)

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

/**
 * Answers `fetch` by path; an unknown path is a 404 like the real API. A handler may return a
 * promise to hold the answer back. Returns the mock for assertions.
 */
function mockApi(routes: Record<string, Handler>) {
  const fn = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const handler = routes[String(input)]
    if (handler === undefined) return Promise.resolve(json({ detail: 'roadmap not found' }, 404))
    return Promise.resolve(
      typeof handler === 'function' ? (handler as (i: RequestInit | undefined) => Response | Promise<Response>)(init) : json(handler),
    )
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

const DEFAULT_ROUTES = {
  [ROADMAPS_PATH]: [SUMMARY, OTHER],
  [`${ROADMAPS_PATH}/demo`]: DEMO,
  [`${ROADMAPS_PATH}/other`]: EMPTY,
  [OPEN_PATH]: OPEN,
  [CHATS_PATH]: [],
}

/** Routes where answering works like the server: the question leaves the open list. */
function answeringRoutes(extra: Record<string, Handler> = {}) {
  let open = [...OPEN]
  const posts: { path: string; body: unknown }[] = []
  const answer = (key: string, project: string) => (init: RequestInit | undefined) => {
    const body = JSON.parse(String(init?.body)) as { option?: number; text?: string; action?: 'not_needed' | 'done' }
    posts.push({ path: `${project}/${key}`, body })
    const found = [...OPEN, SIGN_IN].find((d) => d.key === key)!
    open = open.filter((d) => d.key !== key)
    const choice = body.action ? { action: body.action } : body.option !== undefined ? { option: body.option } : { text: body.text ?? '' }
    return json(answeredLocally(found, choice))
  }
  const snooze = (key: string, project: string) => (init: RequestInit | undefined) => {
    posts.push({ path: `${project}/${key}/snooze`, body: init?.body ?? null })
    open = open.map((d) => (d.key === key ? { ...d, snoozed_until: '2026-11-28T12:00:00' } : d))
    return json(open.find((d) => d.key === key))
  }
  const routes: Record<string, Handler> = {
    ...DEFAULT_ROUTES,
    [OPEN_PATH]: () => json(open),
    [`${ROADMAPS_PATH}/demo/decisions/go-live/answer`]: answer('go-live', 'demo'),
    [`${ROADMAPS_PATH}/demo/decisions/sign-in/answer`]: answer('sign-in', 'demo'),
    [`${ROADMAPS_PATH}/other/decisions/pick-db/answer`]: answer('pick-db', 'other'),
    [`${ROADMAPS_PATH}/other/decisions/pick-db/snooze`]: snooze('pick-db', 'other'),
    ...extra,
  }
  return { routes, posts }
}

function Where() {
  const { pathname } = useLocation()
  return <output data-testid="where">{pathname}</output>
}

function renderApp(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/tasks/*" element={<TasksApp />} />
            <Route path="/" element={<RoadmapSummary />} />
          </Routes>
          <Where />
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
}

const user = () => userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
const milestoneRow = async (code: string) => {
  const list = await screen.findByRole('list', { name: 'Milestones' })
  const row = within(list)
    .getAllByRole('listitem')
    .find((li) => li.getAttribute('data-milestone') === code)
  if (!row) throw new Error(`no milestone ${code}`)
  return row
}
const partsCard = () => screen.getByTestId('parts-M0')
/** Opens a milestone's parts under its row (the accordion). */
const openMilestone = async (code: string) => {
  const row = await milestoneRow(code)
  const toggle = row.querySelector<HTMLElement>('h3 button[aria-expanded]')!
  if (toggle.getAttribute('aria-expanded') !== 'true') await user().click(toggle)
  return row
}
// The picks are kept per signed-in person: `hub:u<id>:tasks:<name>`.
const PAGE_KEY = 'hub:u1:tasks:roadmap'
const WIDGET_KEY = 'hub:u1:tasks:roadmap.widget'
const signIn = (userId: number) =>
  setHubSession({ userId, role: userId === 1 ? 'owner' : 'adult', displayName: `P${userId}`, spaces: [], modules: [{ name: 'tasks', spaces: 'none' }] })

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: NOW })
  window.localStorage.clear()
  signIn(1)
})
afterEach(() => {
  vi.useRealTimers()
  setHubSession(null)
  vi.unstubAllGlobals()
  forgetAnsweredHere()
})

describe('module', () => {
  it('one menu item, one route tree, two widgets', () => {
    expect(tasksModule.nav).toEqual([expect.objectContaining({ label: 'Tasks', path: '/tasks', icon: 'list' })])
    expect(tasksModule.routes.map((r) => r.path)).toEqual(['/tasks/*'])
    expect(tasksModule.panels?.map((p) => p.id)).toEqual(['tasks-summary', 'roadmap-summary'])
    const widget = tasksModule.panels?.[1]
    expect(widget).toEqual(expect.objectContaining({ title: 'Roadmaps', href: '/tasks/roadmaps', size: 'normal' }))
    expect(widget?.description).toBeTruthy()
  })
})

describe('wording', () => {
  it('the two lines right of a milestone bar', () => {
    expect(progressStat(progress(5, 5, 'parts'))).toEqual({ big: 'Done', small: '5 of 5 parts' })
    expect(progressStat(progress(159, 280))).toEqual({ big: '57%', small: '159 of 280 items' })
    expect(progressStat(progress(0, 5))).toEqual({ big: '–', small: '0 of 5 items' })
    expect(progressStat(progress(0, 0))).toEqual({ big: '–', small: 'Nothing to count yet' })
    // Met while work remains: "N items left".
    expect(progressStat(progress(90, 160), true)).toEqual({ big: '56%', small: '70 items left' })
    expect(progressStat(progress(1, 2), true).small).toBe('1 item left')
    expect(countLabel(progress(0, 1, 'parts'))).toBe('0 of 1 part')
  })

  it('names chips and segments in words', () => {
    expect(milestoneChip(M0)).toBe('Met on 16 Nov')
    expect(milestoneChip(M1)).toBe('Not started')
    expect(milestoneChip({ status: 'done', exit_met_at: null })).toBe('Done')
    expect(partSummary(WEB)).toBe('Web app: 1 of 3 items done, blocked, waiting for the design review')
    expect(partSummary(DOCS)).toBe('Docs: 0 of 1 part done, not started')
    expect(waitingFor('The bank’s test key')).toBe('Waiting for the bank’s test key')
    expect(waitingFor('Sam to sign')).toBe('Waiting for Sam to sign')
    expect(waitingFor('Waiting on the vendor')).toBe('Waiting on the vendor')
  })

  it('only makes http(s) links clickable', () => {
    expect(safeLink('https://example.com/pull/7')).toBe('https://example.com/pull/7')
    expect(safeLink('javascript:alert(1)')).toBeNull()
    expect(safeLink('commit abc123')).toBeNull()
    expect(safeLink(null)).toBeNull()
  })

  it('shows a day for file dates and a time for live ticks', () => {
    expect(doneWhen('2026-11-21T12:00:00', NOW)).toBe('21 Nov')
    expect(doneWhen('2026-11-20T09:30:00Z', NOW)).toMatch(/^20 Nov, \d\d:\d\d$/)
    expect(doneWhen('2025-03-02T12:00:00', NOW)).toBe('2 Mar 2025')
  })

  it('groups item events one call wrote together, in names', () => {
    expect(groupEvents(DEMO.events, eventNames(DEMO)).map((g) => [g.by, g.text])).toEqual([
      ['lane t2', 'Home page done'],
      ['lane t1', 'Health check and Login done'],
      ['lane t1', 'Web app: blocked, waiting for the design review'],
      ['lane t1', 'Roadmap created (2 milestones, 3 parts, 5 items)'],
    ])
    // Three or more items of one part read as a count; questions read by their words.
    const three = [event(9, 'item_done', 'AC-03'), event(8, 'item_done', 'AC-04'), event(7, 'item_done', 'AC-06')]
    expect(groupEvents(three, eventNames(DEMO))[0]?.text).toBe('3 items in Web app done')
    const answered = [
      event(6, 'decision_answered', 'colour', { ref_kind: 'decision', detail: 'Blue' }),
      event(5, 'decision_seen', 'gone', { ref_kind: 'decision', detail: 'Blue' }),
      event(4, 'milestone_exit_met', 'M0', { ref_kind: 'milestone', detail: 'Deploys on push' }),
    ]
    expect(groupEvents(answered, eventNames(DEMO)).map((g) => g.text)).toEqual([
      'Answered \u201cWhich colour?\u201d: Blue',
      'Agents read your answer to a question',
      'Platform: done when met',
    ])
  })

  it('inbox rows are every listed roadmap\'s open questions, oldest first, with answers given here', () => {
    const rows = inboxRows(OPEN, {}, [SUMMARY, OTHER])
    expect(rows.map((r) => [r.decision.key, r.project.name])).toEqual([
      ['pick-db', 'Other project'],
      ['go-live', 'Demo project'],
    ])
    // Answered here: it stays in place, with the answer, even once the server's open list drops it.
    const answered = answeredLocally(GO_LIVE, { option: 0 }, NOW)
    expect(answered).toEqual(expect.objectContaining({ answer: 'Yes', answer_option: 0, seen_at: null }))
    expect(answeredLocally(GO_LIVE, { text: 'Later' }, NOW)).toEqual(expect.objectContaining({ answer: 'Later', answer_option: null }))
    const later = inboxRows([PICK_DB], { [GO_LIVE.id]: answered }, [SUMMARY, OTHER])
    expect(later.map((r) => [r.decision.key, r.decision.answer])).toEqual([
      ['pick-db', null],
      ['go-live', 'Yes'],
    ])
  })

  it('picks the remembered project, else the first', () => {
    expect(pickProject([SUMMARY, OTHER], 'other')).toBe('other')
    expect(pickProject([SUMMARY, OTHER], 'gone')).toBe('demo')
    expect(pickProject([SUMMARY, OTHER], null)).toBe('demo')
    expect(pickProject([], 'demo')).toBeNull()
  })
})

describe('Tasks page', () => {
  it('/tasks is Needs you, with two tabs and the open-ask count on Needs you', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks')
    expect(screen.getByRole('heading', { level: 1, name: 'Tasks' })).toBeInTheDocument()
    const tabs = screen.getByRole('navigation', { name: 'Tasks' })
    const needsYou = within(tabs).getByRole('link', { name: /Needs you/ })
    expect(needsYou).toHaveAttribute('aria-current', 'page')
    expect(await within(needsYou).findByRole('img', { name: '2 waiting for you' })).toBeInTheDocument()
    expect(within(tabs).getByRole('link', { name: /Roadmaps/ })).toHaveAttribute('href', '/tasks/roadmaps')
    expect(screen.getByTestId('where')).toHaveTextContent(/^\/tasks$/)
    expect(await screen.findByTestId('ask-detail')).toBeInTheDocument()
  })

  it('sends unknown paths under /tasks back to Needs you', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks/nope')
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent(/^\/tasks$/))
  })
})

/** A phone-width window with touch (under 768): the kit's media queries answer as a phone. */
function phoneWidth() {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('< 48rem') || query.includes('coarse'),
    media: query,
    onchange: null,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    addListener: () => undefined,
    removeListener: () => undefined,
    dispatchEvent: () => false,
  }))
}

const SIGN_IN = decision(6, 'sign-in', {
  question: 'Sign in to the bank once',
  context: null,
  meanwhile: null,
  options: [],
  default: 0,
  kind: 'do_it',
  steps: ['Open the bank app', 'Approve the access'],
  created_at: '2026-11-26T12:00:00',
})

describe('Needs you', () => {
  const list = () => screen.findByTestId('ask-list')
  const rows = (pane: HTMLElement) => [...pane.querySelectorAll<HTMLElement>('[data-split-item]')]
  const detail = () => screen.findByTestId('ask-detail')
  const tabCount = () => within(screen.getByRole('navigation', { name: 'Tasks' })).getByRole('link', { name: /Needs you/ })

  it('every open question across roadmaps, oldest first, archived ones left out; the first one is open', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks')
    const pane = await list()
    await waitFor(() => expect(rows(pane).map((r) => r.getAttribute('data-decision'))).toEqual(['pick-db', 'go-live']))
    expect(within(pane).getByText('Waiting for you')).toBeInTheDocument()
    expect(within(pane).getByText('Oldest first')).toBeInTheDocument()
    expect(screen.queryByText('Archived question?')).not.toBeInTheDocument()
    const [pickDb, goLive] = rows(pane) as [HTMLElement, HTMLElement]
    expect(pickDb).toHaveAttribute('aria-current', 'true')
    expect(goLive).toHaveTextContent('Demo project')
    expect(goLive).toHaveTextContent('yesterday')

    const open = await detail()
    expect(open).toHaveAttribute('data-ask', 'q:4')
    expect(within(open).getByRole('heading', { level: 2, name: 'Which database?' })).toBeInTheDocument()
    expect(within(open).getByRole('link', { name: 'Other project' })).toHaveAttribute('href', '/tasks/roadmaps/other')
    expect(open).toHaveTextContent('Asked 2 days ago')
    expect(open).toHaveTextContent('1 of 2')
    expect(open).not.toHaveTextContent('Until you answer')

    await user().click(goLive)
    const second = await detail()
    expect(second).toHaveAttribute('data-ask', 'q:1')
    expect(within(second).getByText('All checks pass on the test site.')).toBeInTheDocument()
    expect(within(second).getByRole('status')).toHaveTextContent('Until you answer: Agents keep testing.')
    expect(screen.getByTestId('where')).toHaveTextContent(/^\/tasks$/)
  })

  it('options are radios in "Your answer"; the Recommended one is chosen at start; an own answer is always there', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks?ask=q:1')
    const open = await detail()
    const group = within(open).getByRole('radiogroup', { name: 'Your answer' })
    const radios = within(group).getAllByRole('radio')
    expect(radios.map((r) => r.getAttribute('aria-checked'))).toEqual(['false', 'true'])
    expect(within(radios[1]!).getByText('Recommended')).toBeInTheDocument()
    expect(within(group).getByRole('radio', { name: 'Stay in test' })).toHaveAccessibleDescription('Recommended')
    expect(within(open).getByLabelText('Or write your own answer')).toHaveAttribute('placeholder', 'Write it in your own words')
    expect(within(open).getByRole('button', { name: 'Send answer' })).toBeEnabled()
  })

  it('picking and sending answers at once, moves on to the next ask and drops the count', async () => {
    const { routes, posts } = answeringRoutes()
    let release: () => void = () => undefined
    const held = routes[`${ROADMAPS_PATH}/other/decisions/pick-db/answer`] as (i: RequestInit | undefined) => Response
    routes[`${ROADMAPS_PATH}/other/decisions/pick-db/answer`] = (init: RequestInit | undefined) =>
      new Promise<Response>((resolve) => {
        release = () => resolve(held(init))
      })
    mockApi(routes)
    renderApp('/tasks')
    const open = await detail()
    const actor = user()
    await actor.click(within(open).getByRole('radio', { name: 'Postgres' }))
    await actor.click(within(open).getByRole('button', { name: 'Send answer' }))

    // Before the server answers: the ask sits under Answered and the next one is open, its title focused.
    const next = await detail()
    expect(next).toHaveAttribute('data-ask', 'q:1')
    await waitFor(() => expect(within(next).getByRole('heading', { level: 2 })).toHaveFocus())
    expect(within(tabCount()).getByRole('img', { name: '1 waiting for you' })).toBeInTheDocument()
    const pane = await list()
    const answered = within(pane).getByRole('button', { name: /Answered/ })
    expect(answered).toHaveAttribute('aria-expanded', 'true')
    expect(pane.querySelector('[data-decision="pick-db"]')).toHaveTextContent('You said “Postgres”. The agent has not read it yet.')

    await act(async () => release())
    await waitFor(() => expect(posts).toEqual([{ path: 'other/pick-db', body: { option: 1 } }]))
    // The open list is read again; the answered question stays under Answered for this visit.
    await waitFor(() => expect(pane.querySelector('[data-decision="pick-db"]')).toHaveTextContent('Postgres'))
  })

  it('an own answer goes as text; Ctrl+Enter sends it from the text box', async () => {
    const { routes, posts } = answeringRoutes()
    mockApi(routes)
    renderApp('/tasks?ask=q:1')
    const open = await detail()
    const actor = user()
    const box = within(open).getByLabelText('Or write your own answer')
    await actor.type(box, 'Wait for the audit')
    // Writing your own answer clears the Recommended pick the agent made.
    expect(within(open).getByRole('radio', { name: 'Stay in test' })).toHaveAttribute('aria-checked', 'false')
    await actor.type(box, '{Enter}')
    expect(posts).toEqual([])
    await actor.type(box, '{Control>}{Enter}{/Control}')
    await waitFor(() => expect(posts).toEqual([{ path: 'demo/go-live', body: { text: 'Wait for the audit' } }]))
  })

  it('an option you pick yourself keeps, and the text goes with it as a note', async () => {
    const { routes, posts } = answeringRoutes()
    mockApi(routes)
    renderApp('/tasks?ask=q:1')
    const open = await detail()
    const actor = user()
    await actor.click(within(open).getByRole('radio', { name: 'Yes' }))
    await actor.type(within(open).getByLabelText('Or write your own answer'), 'after the audit')
    expect(within(open).getByRole('radio', { name: 'Yes' })).toHaveAttribute('aria-checked', 'true')
    await actor.click(within(open).getByRole('button', { name: 'Send answer' }))
    await waitFor(() => expect(posts).toEqual([{ path: 'demo/go-live', body: { text: 'Yes: after the audit' } }]))
  })

  it('keys work only inside the inbox: 1 to 9 pick in the ask, Enter on the chosen answer sends', async () => {
    const { routes, posts } = answeringRoutes()
    mockApi(routes)
    renderApp('/tasks?ask=q:4')
    const open = await detail()
    const actor = user()
    // Nothing listens on the page itself.
    await actor.keyboard('2')
    expect(within(open).getByRole('radio', { name: 'SQLite' })).toHaveAttribute('aria-checked', 'true')
    within(open).getByRole('heading', { level: 2 }).focus()
    await actor.keyboard('2')
    const postgres = within(open).getByRole('radio', { name: 'Postgres' })
    expect(postgres).toHaveAttribute('aria-checked', 'true')
    expect(postgres).toHaveFocus()
    await actor.keyboard('{Enter}')
    await waitFor(() => expect(posts).toEqual([{ path: 'other/pick-db', body: { option: 1 } }]))
  })

  it('J and K move through the list while focus is in it', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks')
    const pane = await list()
    await waitFor(() => expect(rows(pane)).toHaveLength(2))
    const [first, second] = rows(pane) as [HTMLElement, HTMLElement]
    first.focus()
    await user().keyboard('j')
    expect(second).toHaveFocus()
    await user().keyboard('k')
    expect(first).toHaveFocus()
  })

  it('Snooze 1 day takes the ask out of the count; the snoozed ones can be shown and answered', async () => {
    const { routes, posts } = answeringRoutes()
    mockApi(routes)
    renderApp('/tasks')
    const open = await detail()
    await user().click(within(open).getByRole('button', { name: 'Snooze 1 day' }))
    await waitFor(() => expect(posts).toEqual([{ path: 'other/pick-db/snooze', body: null }]))
    expect(await detail()).toHaveAttribute('data-ask', 'q:1')
    expect(within(tabCount()).getByRole('img', { name: '1 waiting for you' })).toBeInTheDocument()
    const pane = await list()
    expect(pane).toHaveTextContent('1 snoozed until tomorrow')
    await user().click(within(pane).getByRole('button', { name: 'Show' }))
    const snoozed = within(pane).getByRole('group', { name: 'Snoozed' })
    expect(snoozed.querySelector('[data-decision="pick-db"]')).toHaveTextContent(/Until \w{3} \d+ Nov/)
  })

  it('Not needed is an answer of its own', async () => {
    const { routes, posts } = answeringRoutes()
    mockApi(routes)
    renderApp('/tasks?ask=q:1')
    await user().click(within(await detail()).getByRole('button', { name: 'Not needed' }))
    await waitFor(() => expect(posts).toEqual([{ path: 'demo/go-live', body: { action: 'not_needed' } }]))
  })

  it('a do-it ask lists its steps to tick and ends with Done', async () => {
    const { routes, posts } = answeringRoutes({ [OPEN_PATH]: () => json([...OPEN, SIGN_IN]) })
    mockApi(routes)
    renderApp('/tasks')
    const pane = await list()
    await waitFor(() => expect(pane.querySelector('[data-decision="sign-in"]')).toHaveTextContent('Only you can do this'))
    await user().click(pane.querySelector<HTMLElement>('[data-decision="sign-in"]')!)
    const open = await detail()
    expect(open).toHaveAttribute('data-ask', 'q:6')
    expect(within(open).getByText('0 of 2 ticked')).toBeInTheDocument()
    await user().click(within(open).getByRole('checkbox', { name: 'Open the bank app' }))
    expect(within(open).getByText('1 of 2 ticked')).toBeInTheDocument()
    expect(within(open).queryByRole('button', { name: 'Send answer' })).toBeNull()
    await user().click(within(open).getByRole('button', { name: 'Done' }))
    await waitFor(() => expect(posts).toEqual([{ path: 'demo/sign-in', body: { action: 'done' } }]))
  })

  it('an answer that is not saved comes back, open, and says so', async () => {
    const { routes } = answeringRoutes({ [`${ROADMAPS_PATH}/demo/decisions/go-live/answer`]: () => json({ detail: 'boom' }, 500) })
    mockApi(routes)
    renderApp('/tasks?ask=q:1')
    await user().click(within(await detail()).getByRole('button', { name: 'Send answer' }))
    // The next ask opened at once; the failed one comes back with the error.
    await waitFor(() => expect(screen.getByTestId('ask-detail')).toHaveAttribute('data-ask', 'q:1'))
    const back = screen.getByTestId('ask-detail')
    expect(await within(back).findByRole('alert')).toHaveTextContent("Couldn't send the answer. Check the connection and try again.")
    expect(within(back).getByRole('radiogroup', { name: 'Your answer' })).toBeInTheDocument()
    expect(within(tabCount()).getByRole('img', { name: '2 waiting for you' })).toBeInTheDocument()
  })

  it('an answer given here can change until agents read it; a late change says why it cannot', async () => {
    const { routes, posts } = answeringRoutes()
    let calls = 0
    const first = routes[`${ROADMAPS_PATH}/demo/decisions/go-live/answer`] as (i: RequestInit | undefined) => Response
    routes[`${ROADMAPS_PATH}/demo/decisions/go-live/answer`] = (init: RequestInit | undefined) =>
      (calls += 1) === 1 ? first(init) : json({ detail: 'agents have already read this answer; it cannot change' }, 409)
    mockApi(routes)
    renderApp('/tasks?ask=q:1')
    const actor = user()
    await actor.click(within(await detail()).getByRole('radio', { name: 'Yes' }))
    await actor.click(within(await detail()).getByRole('button', { name: 'Send answer' }))
    await waitFor(() => expect(posts).toHaveLength(1))
    // Open it again from Answered: the answer is chosen, "Change answer" waits for another pick.
    const pane = await list()
    await actor.click(pane.querySelector<HTMLElement>('[data-decision="go-live"]')!)
    const answered = await detail()
    await waitFor(() => expect(answered).toHaveAttribute('data-ask', 'q:1'))
    expect(answered).toHaveTextContent('You answered “Yes”.')
    const change = within(answered).getByRole('button', { name: 'Change answer' })
    expect(change).toBeDisabled()
    await actor.click(within(answered).getByRole('radio', { name: 'Stay in test' }))
    await actor.click(change)
    expect(await within(await detail()).findByRole('alert')).toHaveTextContent("Agents have already read your answer, so it can't change.")
    expect(await detail()).toHaveTextContent('You answered “Yes”.')
  })

  it('with nothing open it says so, and the tab shows no count', async () => {
    mockApi({ ...DEFAULT_ROUTES, [OPEN_PATH]: [] })
    renderApp('/tasks')
    const inbox = await screen.findByTestId('needs-you')
    expect(await within(inbox).findByText('Nothing needs you')).toBeInTheDocument()
    expect(within(tabCount()).queryByRole('img')).toBeNull()
  })

  it('when one source fails it says which and keeps the other; when both fail, Try again', async () => {
    mockApi({ ...DEFAULT_ROUTES, [OPEN_PATH]: () => json({}, 500), [CHATS_PATH]: [{ id: 'chat_1', title: 'Budget import', waiting_on: 'Pick the bank format', next: null, chat_url: null, updated_at: '2026-11-27T09:00:00', media: null }] })
    const first = renderApp('/tasks')
    expect(await screen.findByText("Couldn't load the questions. The chats are here.")).toBeInTheDocument()
    expect((await list()).querySelector('[data-chat="chat_1"]')).toBeInTheDocument()
    first.unmount()

    mockApi({ ...DEFAULT_ROUTES, [OPEN_PATH]: () => json({}, 500), [CHATS_PATH]: () => json({}, 500) })
    renderApp('/tasks')
    expect(await screen.findByText("Couldn't load what needs you")).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })

  it('phone: the list first; a row opens the ask full screen with Back', async () => {
    phoneWidth()
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks')
    const pane = await list()
    await waitFor(() => expect(rows(pane)).toHaveLength(2))
    expect(screen.queryByTestId('ask-detail')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Refresh' })).toBeInTheDocument()
    await user().click(rows(pane)[1]!)
    const open = await detail()
    expect(open).toHaveAttribute('data-ask', 'q:1')
    expect(screen.getByTestId('ask-list').closest('[hidden]')).not.toBeNull()
    await user().click(screen.getByRole('button', { name: 'All 2' }))
    await waitFor(() => expect(screen.queryByTestId('ask-detail')).not.toBeInTheDocument())
    expect(screen.getByTestId('where')).toHaveTextContent(/^\/tasks$/)
  })
})

describe('RoadmapsPage', () => {
  it('lists projects with their percent, opens the first and remembers the pick', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks/roadmaps')
    const picker = await screen.findByRole('navigation', { name: 'Roadmaps' })
    // Each row is named by the words it shows.
    const links = within(picker).getAllByRole('link')
    expect(links).toEqual([
      within(picker).getByRole('link', { name: 'Demo project 50% done 1 question' }),
      within(picker).getByRole('link', { name: 'Other project 0% done 1 question' }),
    ])
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/tasks/roadmaps/demo'))
    expect(await screen.findByRole('heading', { name: 'Demo project' })).toBeInTheDocument()
    expect(within(picker).getByRole('link', { name: /Demo project/ })).toHaveAttribute('aria-current', 'page')
    expect(links[0]).toHaveTextContent('50% done')

    await user().click(within(picker).getByRole('link', { name: /Other project/ }))
    expect(await screen.findByText(/No milestones yet/)).toBeInTheDocument()
    expect(window.localStorage.getItem(PAGE_KEY)).toBe('other')
  })

  it('the list folds archived projects under "Archived"', async () => {
    const OLD: ProjectSummary = { ...SUMMARY, slug: 'old', name: 'Old project', archived: true, needs_you: 0 }
    mockApi({ ...DEFAULT_ROUTES, [ROADMAPS_PATH]: [SUMMARY, OTHER, OLD] })
    renderApp('/tasks/roadmaps/demo')
    const rail = await screen.findByRole('navigation', { name: 'Roadmaps' })
    expect(within(rail).getAllByRole('link')).toHaveLength(2)
    const archived = within(rail).getByRole('button', { name: /^Archived\s*1$/ })
    expect(archived).toHaveAttribute('aria-expanded', 'false')
    await user().click(archived)
    expect(archived).toHaveAttribute('aria-expanded', 'true')
    expect(within(rail).getByRole('link', { name: 'Old project 50% done' })).toBeInTheDocument()
  })

  it('phone: the list first; a project opens full screen', async () => {
    phoneWidth()
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks/roadmaps')
    const picker = await screen.findByRole('navigation', { name: 'Roadmaps' })
    // No jump to a project: the phone starts on the list.
    expect(screen.getByTestId('where')).toHaveTextContent(/^\/tasks\/roadmaps$/)
    await user().click(within(picker).getByRole('link', { name: /Other project/ }))
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/tasks/roadmaps/other'))
    expect(await screen.findByText(/No milestones yet/)).toBeInTheDocument()
  })

  it('comes back to the project viewed last', async () => {
    window.localStorage.setItem(PAGE_KEY, 'other')
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks/roadmaps')
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/tasks/roadmaps/other'))
  })

  it('shows the project header with repo link, overall progress and the Next line', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks/roadmaps/demo')
    expect(await screen.findByRole('heading', { level: 2, name: 'Demo project' })).toBeInTheDocument()
    expect(screen.getByText('A synthetic roadmap')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /^Repository/ })).toHaveAttribute('href', 'https://example.com/demo')
    expect(screen.getByText('3 of 6 items')).toBeInTheDocument()
    expect(screen.getByText('Lane t2: finish the settings page')).toBeInTheDocument()
  })

  it('a milestone row has code, name, exit, chip, a segment per part and the numbers', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks/roadmaps/demo')
    const m0 = await milestoneRow('M0')
    expect(within(m0).getByText('M0')).toBeInTheDocument()
    expect(within(m0).getByRole('heading', { name: 'Platform' })).toBeInTheDocument()
    expect(within(m0).getByText('Done when: Deploys on push')).toBeInTheDocument()
    expect(within(m0).getByText('Met on 16 Nov')).toBeInTheDocument()
    expect(within(m0).getByText('60%')).toBeInTheDocument()
    expect(within(m0).getByText('2 items left')).toBeInTheDocument()
    // The name opens the parts; one button per bar segment.
    expect(within(m0).getAllByRole('button')).toHaveLength(3)

    const m1 = await milestoneRow('M1')
    // The milestone's badge, and its one part (open below it) has not started either.
    expect(within(m1).getAllByText('Not started')).toHaveLength(2)
    expect(within(m1).getByText('0 of 1 part')).toBeInTheDocument()
  })

  it('milestones are an accordion: the next one opens first, one at a time; a segment opens its part', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks/roadmaps/demo')
    const m0 = await milestoneRow('M0')
    const m1 = await milestoneRow('M1')
    const toggle0 = within(m0).getByRole('button', { name: 'Platform' })
    const toggle1 = within(m1).getByRole('button', { name: 'Launch' })
    // M0 met its exit, so the first milestone not started is open.
    expect(toggle0).toHaveAttribute('aria-expanded', 'false')
    expect(toggle1).toHaveAttribute('aria-expanded', 'true')
    expect(screen.queryByTestId('parts-M0')).not.toBeInTheDocument()
    expect(screen.getByTestId('parts-M1')).toBeInTheDocument()

    const actor = user()
    await actor.click(toggle0)
    expect(toggle0).toHaveAttribute('aria-expanded', 'true')
    expect(toggle1).toHaveAttribute('aria-expanded', 'false')
    expect(within(partsCard()).getAllByRole('listitem').filter((li) => li.hasAttribute('data-part'))).toHaveLength(2)

    const group = within(m0).getByRole('group', { name: 'Platform, split by part' })
    const api = within(group).getByRole('button', { name: 'API: 2 of 2 items done, done' })
    const web = within(group).getByRole('button', { name: 'Web app: 1 of 3 items done, blocked, waiting for the design review' })
    expect(api).toHaveAttribute('aria-pressed', 'false')
    // Width follows the part's share of the work: 2 items against 3.
    expect(api.style.flexGrow).toBe('2')
    expect(web.style.flexGrow).toBe('3')

    // A segment picks its part and opens it, so its items are right there; again clears it.
    await actor.click(web)
    expect(web).toHaveAttribute('aria-pressed', 'true')
    expect(within(partsCard()).getByRole('list', { name: 'Web app items' })).toBeInTheDocument()
    web.focus()
    await actor.keyboard('{Enter}')
    expect(web).toHaveAttribute('aria-pressed', 'false')

    // A segment of a closed milestone opens that milestone.
    await actor.click(toggle1)
    expect(screen.queryByTestId('parts-M0')).not.toBeInTheDocument()
    await actor.click(api)
    expect(toggle0).toHaveAttribute('aria-expanded', 'true')
    expect(partsCard()).toHaveTextContent('58 tests pass')
  })

  it('filters parts by status, with counts; the header counts blocked parts', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks/roadmaps/demo')
    await openMilestone('M0')
    expect(screen.getByText('1 blocked')).toBeInTheDocument()
    const filters = screen.getByRole('group', { name: 'Show parts' })
    const names = ['All 3', 'In progress 1', 'Blocked 1', 'Held back 0', 'Done 1']
    expect(within(filters).getAllByRole('button')).toEqual(names.map((name) => within(filters).getByRole('button', { name })))
    await user().click(within(filters).getByRole('button', { name: /Blocked/ }))
    expect(within(filters).getByRole('button', { name: /Blocked/ })).toHaveAttribute('aria-pressed', 'true')
    const rows = within(partsCard()).getAllByRole('listitem').filter((li) => li.hasAttribute('data-part'))
    expect(rows.map((r) => r.getAttribute('data-part'))).toEqual(['web'])
    // "In progress" counts started parts, blocked ones too: it matches the milestone's chip.
    await user().click(within(filters).getByRole('button', { name: /In progress/ }))
    expect(within(partsCard()).getAllByRole('listitem').filter((li) => li.hasAttribute('data-part')).map((r) => r.getAttribute('data-part'))).toEqual(['web'])
    // A chip with nothing behind it can't be used, and says why.
    const held = within(filters).getByRole('button', { name: /Held back/ })
    expect(held).toHaveAttribute('aria-disabled', 'true')
    expect(held).toHaveAccessibleDescription('No held back parts')
  })

  it('a chip filters the whole milestone list and opens the matches, even a closed one; All restores', async () => {
    const BLOCKED_DOCS = { ...DOCS, status: 'stuck' as const, waiting_on: 'a domain name' }
    const project = { ...DEMO, milestones: [M0, { ...M1, parts: [BLOCKED_DOCS] }] }
    mockApi({ ...DEFAULT_ROUTES, [`${ROADMAPS_PATH}/demo`]: project })
    renderApp('/tasks/roadmaps/demo')
    const m1 = await milestoneRow('M1')
    const filters = screen.getByRole('group', { name: 'Show parts' })
    const toggleOf = (row: HTMLElement) => row.querySelector<HTMLElement>('h3 button[aria-expanded]')!
    const before = toggleOf(m1).getAttribute('aria-expanded')
    await user().click(within(filters).getByRole('button', { name: /Blocked/ }))
    // Both milestones have a blocked part: both open, only blocked parts show, with their reason.
    expect(toggleOf(await milestoneRow('M1'))).toHaveAttribute('aria-expanded', 'true')
    const docs = within(screen.getByTestId('parts-M1')).getAllByRole('listitem').filter((li) => li.hasAttribute('data-part'))
    expect(docs.map((r) => r.getAttribute('data-part'))).toEqual(['docs'])
    expect(within(screen.getByTestId('parts-M1')).getByText('Waiting for a domain name')).toBeInTheDocument()
    expect(within(await milestoneRow('M1')).getByText('1 blocked')).toBeInTheDocument()
    // Done: only M0 has a done part, M1 hides behind one quiet line.
    await user().click(within(filters).getByRole('button', { name: /Done/ }))
    expect(() => within(screen.getByRole('list', { name: 'Milestones' })).getByText('Launch')).toThrow()
    expect(screen.getByTestId('hidden-by-filter')).toHaveTextContent('1 milestone hidden by the filter.')
    await user().click(within(screen.getByTestId('hidden-by-filter')).getByRole('button', { name: 'Show all' }))
    expect(toggleOf(await milestoneRow('M1'))).toHaveAttribute('aria-expanded', before)
  })

  it('keeps the filter in the URL', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks/roadmaps/demo?show=stuck')
    const filters = await screen.findByRole('group', { name: 'Show parts' })
    expect(within(filters).getByRole('button', { name: /Blocked/ })).toHaveAttribute('aria-pressed', 'true')
    await user().click(within(filters).getByRole('button', { name: /^All/ }))
    expect(within(filters).getByRole('button', { name: /Blocked/ })).toHaveAttribute('aria-pressed', 'false')
  })

  it('a roadmap folds its answers into "Answered"; unread ones say so and can change', async () => {
    let body: unknown = null
    mockApi({
      ...DEFAULT_ROUTES,
      [`${ROADMAPS_PATH}/demo/decisions/colour/answer`]: (init: RequestInit | undefined) => {
        body = JSON.parse(String(init?.body))
        return json(decision(2, 'colour', { question: 'Which colour?', answered_at: '2026-11-27T11:00:00', answer: 'Stay in test', answer_option: 1 }))
      },
    })
    renderApp('/tasks/roadmaps/demo')
    const card = await screen.findByTestId('answered')
    const toggle = within(card).getByRole('button', { name: /^Answered\s*2$/ })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(within(card).queryByRole('list')).not.toBeInTheDocument()
    // Open questions live in Needs you only, not again in the roadmap.
    expect(within(card).queryByText('Go live this week?')).not.toBeInTheDocument()

    const actor = user()
    await actor.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    const [colour, font] = within(within(card).getByRole('list', { name: 'Answered questions' })).getAllByRole('listitem')
    expect(colour).toHaveTextContent('Which colour?')
    expect(colour).toHaveTextContent('Blue')
    expect(within(colour!).getByText('Not read yet')).toBeInTheDocument()
    expect(within(card).getAllByText('Agents have not read it yet, so you can still change it.')).toHaveLength(1)
    expect(font).toHaveTextContent('Serif only')
    expect(font).not.toHaveTextContent('Not read yet')
    expect(within(font!).queryByRole('button', { name: /Change/ })).not.toBeInTheDocument()

    await actor.click(within(colour!).getByRole('button', { name: 'Change your answer to: Which colour?' }))
    const options = within(colour!).getByRole('radiogroup', { name: 'Your answer to: Which colour?' })
    expect(within(options).getByRole('radio', { name: 'Yes' })).toHaveAttribute('aria-checked', 'true')
    const change = within(colour!).getByRole('button', { name: 'Change answer' })
    expect(change).toBeDisabled()
    expect(within(colour!).getByRole('button', { name: 'Keep answer' })).toBeInTheDocument()
    await actor.click(within(options).getByRole('radio', { name: 'Stay in test' }))
    await actor.click(change)
    expect(colour).toHaveTextContent('Stay in test')
    await waitFor(() => expect(body).toEqual({ option: 1 }))
  })

  it('a roadmap without answers has no "Answered" section', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks/roadmaps/other')
    expect(await screen.findByText(/No milestones yet/)).toBeInTheDocument()
    expect(screen.queryByTestId('answered')).not.toBeInTheDocument()
  })

  it('the parts list shows status, waiting for, lane, counts, proof and items', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks/roadmaps/demo')
    await openMilestone('M0')
    const section = within(partsCard().parentElement!).getByRole('region', { name: 'M0 Platform parts' })
    expect(section).toHaveTextContent('How it was met: 3 deploys in a row') // the exit proof
    const rows = within(section).getAllByRole('listitem').filter((li) => li.hasAttribute('data-part'))
    const [api, web] = rows
    expect(within(api!).getByText('Done')).toBeInTheDocument()
    expect(within(api!).getByText('2 of 2 items')).toBeInTheDocument()
    expect(within(web!).getByText('Blocked')).toBeInTheDocument()
    expect(within(web!).getByText('Waiting for the design review')).toBeInTheDocument()
    expect(within(web!).getByText('Agent working')).toBeInTheDocument()
    // The lane's name is not on screen, so it is the button's description; the name is what it shows.
    expect(within(web!).getByRole('button', { name: /^Web app/ })).toHaveAccessibleDescription('Lane t2, running')
    expect(within(web!).getByText('1 of 3 items')).toBeInTheDocument()

    const toggle = within(api!).getByRole('button', { name: /^API/ })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await user().click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(api).toHaveTextContent('How it was checked: 58 tests pass')
    expect(within(api!).getByRole('img', { name: 'Proof screenshot (dark)' })).toHaveAttribute('src', `${ROADMAPS_PATH}/proof-images/1`)
    expect(within(api!).getByText('Expired 31 Oct')).toBeInTheDocument()
    const items = [...within(api!).getByRole('list', { name: 'API items' }).querySelectorAll<HTMLElement>(':scope > li')]
    expect(items.map((li) => within(li).getByRole('button').getAttribute('aria-label'))).toEqual([
      'AC-01: Health check, done, 20 Nov, by lane t1',
      'AC-02: Login, done, 21 Nov, by alice',
    ])
    expect(within(items[0]!).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['AC-01', '20 Nov', 'lane t1'])

    // A part without items or proof has nothing to open.
    await openMilestone('M1')
    const docs = screen.getByRole('region', { name: 'M1 Launch parts' })
    expect(within(docs).queryByRole('button')).not.toBeInTheDocument()
    expect(within(docs).getByText('Not started')).toBeInTheDocument()
  })

  it('item detail shows link, who and when, and the owner can reopen', async () => {
    let body: unknown = null
    mockApi({
      ...DEFAULT_ROUTES,
      [`${ROADMAPS_PATH}/demo/items:reopen`]: (init: RequestInit | undefined) => {
        body = JSON.parse(String(init?.body))
        return json({ changed: ['AC-01'], unchanged: [] })
      },
    })
    renderApp('/tasks/roadmaps/demo')
    await openMilestone('M0')
    const actor = user()
    await actor.click(within(partsCard()).getByRole('button', { name: /^API/ }))
    await actor.click(screen.getByRole('button', { name: /^AC-01/ }))

    const dialog = await screen.findByRole('dialog', { name: 'Health check' })
    expect(dialog).toHaveTextContent('AC-01')
    expect(within(dialog).getByText('Platform')).toBeInTheDocument()
    expect(within(dialog).getByText('lane t1')).toBeInTheDocument()
    expect(within(dialog).getByText(/^20 Nov, \d\d:\d\d$/)).toBeInTheDocument()
    expect(within(dialog).getByRole('link', { name: /^https:\/\/example\.com\/pull\/7/ })).toHaveAttribute('href', 'https://example.com/pull/7')
    expect(within(dialog).getByRole('list', { name: 'History' })).toHaveTextContent('Health check done')

    await actor.click(within(dialog).getByRole('button', { name: 'Reopen' }))
    await waitFor(() => expect(body).toEqual({ keys: ['AC-01'] }))
  })

  it('an open item can be marked done; a non-http link is plain text', async () => {
    let path = ''
    const fetchMock = mockApi({
      ...DEFAULT_ROUTES,
      [`${ROADMAPS_PATH}/demo/items:done`]: () => json({ changed: ['AC-04'], unchanged: [] }),
    })
    renderApp('/tasks/roadmaps/demo')
    await openMilestone('M0')
    const actor = user()
    await actor.click(within(partsCard()).getByRole('button', { name: /^Web app/ }))
    await actor.click(screen.getByRole('button', { name: /^AC-04/ }))
    let dialog = await screen.findByRole('dialog', { name: 'Settings page' })
    await actor.click(within(dialog).getByRole('button', { name: 'Mark done' }))
    await waitFor(() => {
      path = String(fetchMock.mock.calls.find(([, init]) => init?.method === 'POST')?.[0])
      expect(path).toBe(`${ROADMAPS_PATH}/demo/items:done`)
    })
    await actor.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    // A dropped item has no action; a link that is not http(s) is never a link.
    await actor.click(screen.getByRole('button', { name: /^AC-05/ }))
    dialog = await screen.findByRole('dialog', { name: 'Old idea' })
    expect(within(dialog).getAllByText('Dropped').length).toBeGreaterThan(0)
    expect(within(dialog).queryByRole('button', { name: /Mark done|Reopen/ })).not.toBeInTheDocument()
    await actor.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await actor.click(within(partsCard()).getByRole('button', { name: /^API/ }))
    await actor.click(screen.getByRole('button', { name: /^AC-02/ }))
    dialog = await screen.findByRole('dialog', { name: 'Login' })
    expect(within(dialog).getByText('commit abc123')).toBeInTheDocument()
    expect(within(dialog).queryByRole('link')).not.toBeInTheDocument()
  })

  it('shows recent changes, grouped, in names', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks/roadmaps/demo')
    const list = await screen.findByRole('list', { name: 'Recent changes' })
    const lines = [...list.querySelectorAll<HTMLElement>(':scope > li')]
    expect(lines).toHaveLength(4)
    expect(lines[1]).toHaveTextContent('lane t1')
    expect(lines[1]).toHaveTextContent('Health check and Login done')
  })

  it('loading, then an error with a way out', async () => {
    const fetchMock = mockApi({ [ROADMAPS_PATH]: () => json({}, 500) })
    renderApp('/tasks/roadmaps')
    expect(screen.getByRole('status', { name: 'Loading roadmap' })).toBeInTheDocument()
    expect(await screen.findByText("Couldn't load the roadmaps")).toBeInTheDocument()
    const calls = fetchMock.mock.calls.length
    await user().click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(fetchMock.mock.calls.length).toBeGreaterThan(calls))
    expect(screen.getByRole('button', { name: 'Refresh' })).toBeEnabled()
  })

  it('no projects explains how to add one; Needs you still works', async () => {
    mockApi({ [ROADMAPS_PATH]: [], [OPEN_PATH]: [], [CHATS_PATH]: [], [TASKS_PATH]: [] })
    renderApp('/tasks/roadmaps')
    expect(await screen.findByText('No roadmaps yet')).toBeInTheDocument()
    expect(screen.getByText('python -m homehub_tasks roadmap sync roadmap.yaml')).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Roadmaps' })).not.toBeInTheDocument()
    // Chats can wait on the owner without any roadmap: the Needs you tab is still there.
    await user().click(within(screen.getByRole('navigation', { name: 'Tasks' })).getByRole('link', { name: /Needs you/ }))
    expect(await within(await screen.findByTestId('needs-you')).findByText('Nothing needs you')).toBeInTheDocument()
  })

  it('an unknown project says so and keeps the list', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks/roadmaps/gone')
    expect(await screen.findByText('This roadmap does not exist')).toBeInTheDocument()
    expect(screen.getByText('It may have been renamed or archived. Pick another one from the list.')).toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'Roadmaps' })).toBeInTheDocument()
    expect(window.localStorage.getItem(PAGE_KEY)).toBeNull()
  })

  it('a project that fails to load says so', async () => {
    mockApi({ ...DEFAULT_ROUTES, [`${ROADMAPS_PATH}/demo`]: () => json({}, 500) })
    renderApp('/tasks/roadmaps/demo')
    expect(await screen.findByText("Couldn't load this roadmap")).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })

  it('nothing polls; Refresh reads the list, the questions, the chats and the roadmap once', async () => {
    const fetchMock = mockApi(DEFAULT_ROUTES)
    renderApp('/tasks/roadmaps/demo')
    await milestoneRow('M0')
    const tabs = screen.getByRole('navigation', { name: 'Tasks' })
    await within(tabs).findByRole('img', { name: '2 waiting for you' })
    expect(fetchMock).toHaveBeenCalledTimes(4)
    await vi.advanceTimersByTimeAsync(300_000)
    expect(fetchMock).toHaveBeenCalledTimes(4)

    await user().click(screen.getByRole('button', { name: 'Refresh' }))
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(8))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Refresh' })).toBeEnabled())
  })
})

describe('RoadmapSummary (Home widget)', () => {
  const rows = () => screen.findByRole('list', { name: 'Roadmaps' }).then((list) => [...list.querySelectorAll<HTMLElement>(':scope > li')])

  it('loads lazily and shows the projects not finished, most left first: name, how far, Next', async () => {
    mockApi(DEFAULT_ROUTES)
    const Panel = tasksModule.panels![1]!.component
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <Suspense fallback={null}>
            <Panel />
          </Suspense>
        </MemoryRouter>
      </QueryClientProvider>,
    )
    const lines = await rows()
    expect(lines.map((li) => li.getAttribute('data-project'))).toEqual(['other', 'demo'])
    const [other, demo] = lines as [HTMLElement, HTMLElement]
    expect(within(demo).getByRole('link', { name: 'Demo project' })).toHaveAttribute('href', '/tasks/roadmaps/demo')
    expect(demo).toHaveTextContent('3 of 6')
    expect(within(demo).getByRole('meter', { name: 'Demo project' })).toHaveAttribute('aria-valuetext', '3 of 6 items')
    expect(demo).toHaveTextContent('Next: Lane t2: finish the settings page')
    expect(other).not.toHaveTextContent('Next:')
    expect(screen.getByText('2 active')).toBeInTheDocument()
    // The questions live in the Needs you widget now.
    expect(screen.queryByText(/question/)).not.toBeInTheDocument()
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument()
  })

  it('the project seen last on the page comes first; an older widget pick still wins', async () => {
    window.localStorage.setItem(PAGE_KEY, 'demo')
    mockApi(DEFAULT_ROUTES)
    const first = renderApp('/')
    expect((await rows()).map((li) => li.getAttribute('data-project'))).toEqual(['demo', 'other'])
    first.unmount()

    window.localStorage.setItem(WIDGET_KEY, 'other')
    renderApp('/')
    expect((await rows()).map((li) => li.getAttribute('data-project'))).toEqual(['other', 'demo'])
  })

  it('FAM-69: the remembered projects are per person; the old shared keys are not read', async () => {
    window.localStorage.setItem('hub.tasks.roadmap.widget', 'other')
    window.localStorage.setItem('hub.tasks.roadmap', 'other')
    expect([widgetProject.get(), lastProject.get()]).toEqual([null, null])
    window.localStorage.setItem('hub.tasks.roadmap', 'demo')
    mockApi(DEFAULT_ROUTES)
    renderApp('/')
    // Not read: Other (most left) comes first, not the old shared pick.
    expect((await rows())[0]).toHaveAttribute('data-project', 'other')

    widgetProject.set('other')
    lastProject.set('demo')
    expect(window.localStorage.getItem(WIDGET_KEY)).toBe('other')
    signIn(2)
    expect([widgetProject.get(), lastProject.get()]).toEqual([null, null])
    widgetProject.set('demo')
    expect(window.localStorage.getItem('hub:u2:tasks:roadmap.widget')).toBe('demo')
    signIn(1)
    expect(widgetProject.get()).toBe('other')
    setHubSession(null)
    widgetProject.set('demo')
    expect([widgetProject.get(), window.localStorage.getItem(WIDGET_KEY)]).toEqual([null, 'other'])
  })

  it('finished and archived ones stay out; none says so; an error says so', async () => {
    const FINISHED: ProjectSummary = { ...OTHER, slug: 'done', name: 'Finished project', progress: progress(4, 4) }
    const OLD: ProjectSummary = { ...OTHER, slug: 'old', name: 'Old project', archived: true }
    mockApi({ [ROADMAPS_PATH]: [SUMMARY, FINISHED, OLD] })
    const first = renderApp('/')
    expect((await rows()).map((li) => li.getAttribute('data-project'))).toEqual(['demo'])
    expect(screen.getByText('1 active')).toBeInTheDocument()
    first.unmount()

    mockApi({ [ROADMAPS_PATH]: [FINISHED] })
    const done = renderApp('/')
    expect(await screen.findByText('Every roadmap is done.')).toBeInTheDocument()
    done.unmount()

    mockApi({ [ROADMAPS_PATH]: [] })
    const none = renderApp('/')
    expect(await screen.findByText('No roadmaps yet.')).toBeInTheDocument()
    none.unmount()

    mockApi({ [ROADMAPS_PATH]: () => json({}, 500) })
    renderApp('/')
    expect(await screen.findByText("Couldn't load the roadmaps")).toBeInTheDocument()
  })
})

/* ---------------------------------------------------------------- blockers */

const BREAKDOWN: Breakdown = {
  total: 6, done: 3, blocked: 2, held_back: 1, free: 0,
  done_percent: 50, blocked_percent: 33, held_back_percent: 17, free_percent: 0,
}
const WEB_BLOCKER: Blocker = {
  part: 'web', name: 'Web app', milestone: 'M0', reason: 'Go live this week?', decision: 'go-live', decision_id: 1,
  held_parts: ['docs'], held_milestones: ['M1'], held_items: 1, held_percent: 17,
}
const SMALL_BLOCKER: Blocker = {
  ...WEB_BLOCKER, part: 'api', name: 'API', reason: 'the vendor', decision: null, decision_id: null,
  held_parts: [], held_milestones: [], held_items: 0, held_percent: 0,
}
const BLOCKED: Project = {
  ...DEMO,
  breakdown: BREAKDOWN,
  blockers: [WEB_BLOCKER, SMALL_BLOCKER],
  milestones: [
    { ...M0, parts: [API, { ...WEB, blocked: true }] },
    { ...M1, needs: ['M0'], parts: [{ ...DOCS, held_back_by: ['web'] }] },
  ],
}

describe('blockers', () => {
  it('draws done, blocked, held back and plain parts apart', () => {
    expect(partLook(API)).toBe('done')
    expect(partLook({ ...WEB, status: 'in_progress', blocked: true })).toBe('blocked')
    expect(partLook({ ...DOCS, held_back_by: ['web'] })).toBe('held')
    expect(partLook(DOCS)).toBe('open')
    expect(keepPart({ ...DOCS, held_back_by: ['web'] }, 'held')).toBe(true)
    expect(keepPart({ ...DOCS, progress: progress(1, 3) }, 'in_progress')).toBe(true)
  })

  it('stacked bar: segments in order, empty ones left out; the caption says it in words', () => {
    expect(segments(BREAKDOWN).map((s) => s.key)).toEqual(['done', 'blocked', 'held_back'])
    expect(breakdownCaption(BREAKDOWN)).toBe('3 of 6 items done. 2 are blocked and 1 wait for them.')
    expect(breakdownCaption({ ...BREAKDOWN, blocked: 0, held_back: 0 })).toBe('3 of 6 items done.')
  })

  it('header shows the bar and the blockers in server order; picking one highlights what it holds back', async () => {
    mockApi({ ...DEFAULT_ROUTES, [`${ROADMAPS_PATH}/demo`]: BLOCKED })
    renderApp('/tasks/roadmaps/demo')
    const bar = await screen.findByRole('img', { name: 'Items: 50% Done, 33% Blocked, 17% Held back' })
    expect(bar.querySelectorAll('[data-segment]')).toHaveLength(3)
    expect(screen.getByTestId('breakdown')).toHaveTextContent('3 of 6 items done. 2 are blocked and 1 wait for them.')
    const list = screen.getByTestId('blockers')
    const rows = [...list.querySelectorAll<HTMLElement>('[data-blocker]')]
    expect(rows.map((r) => r.getAttribute('data-blocker'))).toEqual(['web', 'api'])
    expect(rows[0]!).toHaveTextContent('Holds back 17%')
    expect(rows[0]!).toHaveTextContent('Asks you: Go live this week?')
    expect(rows[1]!).toHaveTextContent('Holds nothing else back')
    expect(rows[1]!).toHaveTextContent('Waiting for the vendor')
    expect(within(rows[1]!).queryByRole('link', { name: 'Answer' })).toBeNull()

    await user().click(within(rows[0]!).getByRole('button', { expanded: false }))
    expect(rows[0]!).toHaveTextContent('Launch')
    expect(rows[0]!).toHaveTextContent('1 part')
    const m1 = await milestoneRow('M1')
    expect(m1).toHaveAttribute('data-highlight', 'true')
    expect(m1).toHaveTextContent('1 held back by Web app')
    const docs = within(screen.getByTestId('parts-M1')).getAllByRole('listitem').find((li) => li.getAttribute('data-part') === 'docs')!
    expect(docs).toHaveAttribute('data-highlight', 'true')
    expect(within(docs).getByTestId('held-by')).toHaveTextContent(/Held back by:\s*Web app/)
    // Its badge says what the Held back chip says, and the blocked part above says Blocked.
    expect(within(docs).getByText('Held back')).toBeInTheDocument()
    // The bar segment of a held-back part is drawn apart from a blocked one.
    expect(m1.querySelector('[data-look="held"]')).not.toBeNull()
    expect((await milestoneRow('M0')).querySelector('[data-look="blocked"]')).not.toBeNull()

    // "Held back by" jumps to the blocker's milestone.
    await user().click(within(docs).getByRole('button', { name: 'Web app' }))
    expect(screen.getByTestId('parts-M0')).toBeInTheDocument()
  })

  it('"Answer" opens the question in Needs you', async () => {
    mockApi({ ...DEFAULT_ROUTES, [`${ROADMAPS_PATH}/demo`]: BLOCKED })
    renderApp('/tasks/roadmaps/demo')
    const list = await screen.findByTestId('blockers')
    const answer = within(list).getByRole('link', { name: 'Answer' })
    expect(answer).toHaveAttribute('href', '/tasks?ask=q:1')
    await user().click(answer)
    await waitFor(() => expect(screen.getByTestId('ask-detail')).toHaveAttribute('data-ask', 'q:1'))
    expect(screen.getByTestId('where')).toHaveTextContent(/^\/tasks$/)
  })

  it('a roadmap without needs shows no blockers list', async () => {
    mockApi(DEFAULT_ROUTES)
    renderApp('/tasks/roadmaps/demo')
    await milestoneRow('M0')
    expect(screen.queryByTestId('blockers')).toBeNull()
    expect(screen.queryByTestId('breakdown')).toBeNull()
  })
})
