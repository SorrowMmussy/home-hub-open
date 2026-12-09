// Chats in the Needs you inbox, "Working now" and the Home widget. Synthetic data only.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { forgetAnsweredHere, inboxAsks } from '../asks'
import { DECISIONS_PATH, ROADMAPS_PATH, type Decision, type ProjectSummary } from '../roadmaps/api'
import TasksApp from '../TasksFrame'
import TasksSummary from '../TasksSummary'
import { TASKS_PATH, type Task } from '../tasks'
import { CHATS_PATH, chatLink, earlierChats, workingChats, type Chat, type Media } from './api'

const NOW = Date.parse('2026-11-29T12:00:00Z')
const URL = 'https://claude.ai/code/session_1'
const IMAGE: Media = { url: '/api/tasks/chats/chat_a/media?v=1', kind: 'image', content_type: 'image/png', created_at: '2026-11-29T10:00:00', expires_at: '2026-12-29T10:00:00' }
const VIDEO: Media = { ...IMAGE, url: '/api/tasks/chats/chat_b/media?v=1', kind: 'video', content_type: 'video/mp4' }

function chat(id: string, extra: Partial<Chat> = {}): Chat {
  return { id, title: `Chat ${id}`, waiting_on: null, next: 'Keep going', chat_url: URL, updated_at: '2026-11-29T11:40:00', media: null, ...extra }
}

const CHATS = [
  chat('chat_b', { title: 'Budget import', waiting_on: 'Pick the bank format', media: VIDEO, updated_at: '2026-11-29T11:30:00' }),
  chat('chat_a', { title: 'Garden plan', waiting_on: 'Approve the layout', media: IMAGE, updated_at: '2026-11-29T10:00:00' }),
  chat('chat_c', { title: 'Recipe list' }),
  chat('chat_d', { title: 'Nightly backup', next: null, chat_url: null }),
  chat('chat_e', { title: 'Status page' }),
]

// Waiting on nobody, but quiet: exactly an hour, and three days.
const STALE = [
  chat('chat_g', { title: 'Hour-old sync', updated_at: '2026-11-29T11:00:00' }),
  chat('chat_h', { title: 'Old import', chat_url: null, updated_at: '2026-11-26T09:00:00' }),
]

const PROJECT: ProjectSummary = {
  slug: 'demo', name: 'Demo', description: null, repo: null, next: null, archived: false,
  updated_at: '2026-11-29T10:00:00', progress: { done: 0, total: 0, unit: 'items', percent: 0 }, needs_you: 1,
}
const QUESTION: Decision = {
  id: 1, project: 'demo', key: 'go', question: 'Go live?', context: null, options: ['Yes', 'No'], default: 1,
  meanwhile: null, asked_by: 'agent', created_at: '2026-11-29T09:00:00', answered_at: null, answer: null,
  answer_option: null, answered_by: null, seen_at: null, chat_url: URL, media: { ...IMAGE, url: '/q.png' },
}

function task(id: number, status: Task['status'], minutesAgo: number): Task {
  const at = new Date(NOW - minutesAgo * 60_000).toISOString().replace('Z', '')
  return { id, title: `Task ${id}`, status, source: 'agent', detail: null, created_at: at, updated_at: at }
}

function mockApi(routes: Record<string, unknown>) {
  const fn = vi.fn((input: RequestInfo | URL) => {
    const body = routes[String(input)]
    return Promise.resolve(
      new Response(JSON.stringify(body ?? { detail: 'not found' }), {
        status: body === undefined ? 404 : 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

const ROUTES = {
  [ROADMAPS_PATH]: [PROJECT],
  [`${ROADMAPS_PATH}/demo`]: { ...PROJECT, milestones: [], decisions: { open: [QUESTION], answered: [] }, events: [] },
  [`${DECISIONS_PATH}?answered=no`]: [QUESTION],
  [CHATS_PATH]: CHATS,
  [TASKS_PATH]: [],
}

function renderAt(path: string, ui = <TasksApp />) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/tasks/*" element={ui} />
          <Route path="/" element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => vi.useFakeTimers({ toFake: ['Date'], now: NOW }))
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  forgetAnsweredHere()
})

const askList = () => screen.findByTestId('ask-list')
const items = (list: HTMLElement) => [...list.querySelectorAll<HTMLElement>('[data-split-item]')]

describe('Needs you: chats', () => {
  it('lists chats that ask something with the questions, oldest first; the tab counts them', async () => {
    mockApi(ROUTES)
    renderAt('/tasks')
    const list = await askList()
    await waitFor(() => expect(items(list).map((i) => i.id)).toEqual(['q:1', 'chat:chat_a', 'chat:chat_b']))
    // A legacy chat (only `waiting_on`): that is its ask, shown under its title.
    const budget = list.querySelector<HTMLElement>('[data-chat="chat_b"]')!
    expect(budget).toHaveTextContent('Budget import')
    expect(budget).toHaveTextContent('Pick the bank format')
    expect(budget).toHaveTextContent('Chat')
    const tabs = screen.getByRole('navigation', { name: 'Tasks' })
    expect(within(tabs).getByRole('link', { name: /Needs you/ })).toContainElement(within(tabs).getByRole('img', { name: '3 waiting for you' }))
  })

  it('a legacy chat opens with its ask, a "Your answer" field and the same actions', async () => {
    mockApi(ROUTES)
    renderAt('/tasks?ask=chat:chat_b')
    const detail = await screen.findByTestId('ask-detail')
    expect(detail).toHaveAttribute('data-ask', 'chat:chat_b')
    expect(within(detail).getByRole('heading', { level: 2, name: 'Budget import' })).toBeInTheDocument()
    expect(within(detail).getByText('Pick the bank format')).toBeInTheDocument()
    expect(within(detail).queryByRole('radiogroup')).toBeNull()
    expect(within(detail).getByLabelText('Your answer')).toBeInTheDocument()
    expect(within(detail).getByRole('button', { name: 'Send answer' })).toBeDisabled()
    expect(within(detail).getByRole('button', { name: 'Snooze 1 day' })).toBeInTheDocument()
    expect(within(detail).getByRole('button', { name: 'Not needed' })).toBeInTheDocument()
    // Chats take a picture or video with the answer; questions don't.
    expect(within(detail).getByRole('button', { name: 'Attach a picture or video' })).toBeInTheDocument()
    // The video plays inline, muted, with its controls.
    const player = detail.querySelector('video')!
    expect(player.muted).toBe(true)
    expect(player.hasAttribute('controls')).toBe(true)
    expect(player.hasAttribute('playsinline')).toBe(true)
    const open = within(detail).getByRole('link', { name: /^Open chat/ })
    expect(open).toHaveAttribute('href', URL)
    expect(open).toHaveAttribute('target', '_blank')
  })

  it('opens a picture large', async () => {
    mockApi(ROUTES)
    renderAt('/tasks?ask=chat:chat_a')
    await userEvent.setup().click(await screen.findByRole('button', { name: 'Enlarge picture: Garden plan' }))
    const dialog = await screen.findByRole('dialog', { name: 'Garden plan' })
    expect(within(dialog).getByRole('img', { name: 'Garden plan' })).toHaveAttribute('src', IMAGE.url)
  })

  it("shows a question's picture and its chat link; no attach button on a question", async () => {
    mockApi(ROUTES)
    renderAt('/tasks?ask=q:1')
    const detail = await screen.findByTestId('ask-detail')
    expect(within(detail).getByRole('link', { name: /^Open chat/ })).toHaveAttribute('href', URL)
    expect(within(detail).getByRole('button', { name: 'Enlarge picture: Go live?' })).toBeInTheDocument()
    expect(within(detail).queryByRole('button', { name: 'Attach a picture or video' })).toBeNull()
  })

  it('"Working now" lists the chats of the last hour that wait on nobody, with Next and Open chat', async () => {
    mockApi(ROUTES)
    renderAt('/tasks')
    const section = await screen.findByTestId('chats-in-progress')
    expect(within(section).getByRole('heading', { name: 'Working now' })).toBeInTheDocument()
    expect(section).toHaveTextContent('3 chats active in the last hour, none needs you')
    expect(within(section).queryByRole('button', { name: /Earlier chats/ })).toBeNull()
    const table = within(section).getByRole('table', { name: 'Chats active in the last hour' })
    const rows = within(table).getAllByRole('row').slice(1)
    expect(rows).toHaveLength(3)
    expect(within(table).getAllByText('Keep going')).toHaveLength(2)
    expect(within(table).getByText('Not set')).toBeInTheDocument()
    // Only claude.ai links open; a chat without one has none.
    expect(within(table).getByRole('link', { name: /^Open chat: Recipe list/ })).toHaveAttribute('href', URL)
    expect(within(table).getAllByRole('link')).toHaveLength(2)
  })

  it('chats quiet for an hour or more fold under "Earlier chats" and leave the count', async () => {
    mockApi({ ...ROUTES, [CHATS_PATH]: [...CHATS, ...STALE] })
    renderAt('/tasks')
    const section = await screen.findByTestId('chats-in-progress')
    expect(section).toHaveTextContent('3 chats active in the last hour, none needs you')
    expect(within(within(section).getByRole('table')).getAllByRole('row').slice(1)).toHaveLength(3)
    // Folded away: named with its count, closed at first, and every chat still there with its link.
    const fold = within(section).getByRole('button', { name: /^Earlier chats\s*2$/ })
    expect(fold).toHaveAttribute('aria-expanded', 'false')
    expect(within(section).queryByText('Old import')).toBeNull()
    await userEvent.setup().click(fold)
    const rows = within(within(section).getByRole('list', { name: 'Earlier chats' })).getAllByRole('listitem')
    expect(rows.map((r) => r.textContent)).toEqual([expect.stringContaining('Hour-old sync'), expect.stringContaining('Old import')])
    expect(rows[0]).toHaveTextContent('Next: Keep going')
    expect(within(rows[0]!).getByRole('link')).toHaveAttribute('href', URL)
    expect(within(rows[1]!).queryByRole('link')).toBeNull()
  })

  it('says that no chat is active when all of them went quiet', async () => {
    mockApi({ ...ROUTES, [CHATS_PATH]: STALE })
    renderAt('/tasks')
    const section = await screen.findByTestId('chats-in-progress')
    expect(section).toHaveTextContent('No chat active in the last hour')
    expect(section).not.toHaveTextContent('needs you')
    expect(within(section).queryByRole('table')).toBeNull()
    expect(within(section).getByRole('button', { name: /^Earlier chats\s*2$/ })).toBeInTheDocument()
  })

  it('one chat reads in the singular', async () => {
    mockApi({ ...ROUTES, [CHATS_PATH]: [chat('chat_c', { title: 'Recipe list' }), ...STALE] })
    renderAt('/tasks')
    expect(await screen.findByTestId('chats-in-progress')).toHaveTextContent('1 chat active in the last hour, it does not need you')
  })

  it('the agent task log sits under "Working now": running first, then the finished ones', async () => {
    mockApi({ ...ROUTES, [CHATS_PATH]: [], [TASKS_PATH]: [task(2, 'done', 5), task(3, 'failed', 10), task(1, 'doing', 50)] })
    renderAt('/tasks')
    const section = await screen.findByTestId('chats-in-progress')
    // No chats at all: nothing is said about them.
    expect(section).not.toHaveTextContent('last hour')
    await userEvent.setup().click(within(section).getByRole('button', { name: /Agent task log/ }))
    const log = within(section).getByRole('list', { name: 'Agent task log' })
    const rows = within(log).getAllByRole('listitem')
    expect(rows.map((r) => r.textContent?.slice(0, 6))).toEqual(['Task 1', 'Task 2', 'Task 3'])
    expect(rows[0]).toHaveTextContent('Running')
    expect(rows[2]).toHaveTextContent('Failed')
  })

  it('is calm with nothing waiting', async () => {
    mockApi({ ...ROUTES, [CHATS_PATH]: [], [`${DECISIONS_PATH}?answered=no`]: [] })
    renderAt('/tasks')
    expect(await within(await screen.findByTestId('needs-you')).findByText('Nothing needs you')).toBeInTheDocument()
    expect(screen.queryByTestId('ask-list')).not.toBeInTheDocument()
    expect(screen.queryByTestId('chats-in-progress')).not.toBeInTheDocument()
  })
})

describe('Home widget: Needs you', () => {
  it('counts chats and questions and shows the oldest three, each with Answer', async () => {
    const more = [...CHATS, ...STALE, chat('chat_f', { title: 'Photo album', waiting_on: 'Sign off', updated_at: '2026-11-29T11:45:00' })]
    mockApi({ ...ROUTES, [CHATS_PATH]: more })
    renderAt('/', <TasksSummary />)
    const body = await screen.findByTestId('widget-waiting')
    expect(screen.getByRole('img', { name: '4 waiting for you' })).toBeInTheDocument()
    // Only the chats of the last hour; the two quiet ones are not "active".
    expect(screen.getByText('3 chats active in the last hour')).toBeInTheDocument()
    const rows = [...body.querySelectorAll<HTMLElement>(':scope > li')]
    expect(rows.map((r) => within(r).getByRole('link').getAttribute('href'))).toEqual(['/tasks?ask=q%3A1', '/tasks?ask=chat%3Achat_a', '/tasks?ask=chat%3Achat_b'])
    expect(rows[0]).toHaveTextContent('Go live?')
    expect(rows[0]).toHaveTextContent('Demo')
    expect(rows[1]).toHaveTextContent('Chat')
    expect(within(rows[1]!).getByRole('link', { name: 'Answer: Garden plan' })).toBeInTheDocument()
    // No thumbnails and no chat links any more: one figure and one action.
    expect(body.querySelector('img, video')).toBeNull()
    expect(screen.getByRole('link', { name: 'Show all 4' })).toHaveAttribute('href', '/tasks')
  })

  it('says so when nothing waits', async () => {
    mockApi({ ...ROUTES, [CHATS_PATH]: [], [`${DECISIONS_PATH}?answered=no`]: [] })
    renderAt('/', <TasksSummary />)
    expect(await screen.findByText('Nothing needs you.')).toBeInTheDocument()
    expect(screen.queryByTestId('widget-waiting')).not.toBeInTheDocument()
  })

  it('says so when nothing loads', async () => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response('{}', { status: 500 }))))
    renderAt('/', <TasksSummary />)
    expect(await screen.findByText("Couldn't load what needs you")).toBeInTheDocument()
  })
})

describe('helpers', () => {
  it('a chat is working for an hour after its last report, then it is an earlier one', () => {
    const at = (minutesAgo: number) => new Date(NOW - minutesAgo * 60_000).toISOString().replace('Z', '')
    const all = [
      chat('now', { updated_at: at(0) }),
      chat('late', { updated_at: at(59) }),
      chat('hour', { updated_at: at(60) }),
      chat('days', { updated_at: at(3 * 24 * 60) }),
      chat('undated', { updated_at: 'not a date' }),
      chat('asks', { waiting_on: 'Q', updated_at: at(5) }),
      chat('old-ask', { waiting_on: 'Q', updated_at: at(3 * 24 * 60) }),
    ]
    expect(workingChats(all, NOW).map((c) => c.id)).toEqual(['now', 'late'])
    // Every chat that waits on nobody is in one list or the other; an ask is in neither, whatever its age.
    expect(earlierChats(all, NOW).map((c) => c.id)).toEqual(['hour', 'days', 'undated'])
  })

  it('only opens claude.ai links', () => {
    expect(chatLink(URL)).toBe(URL)
    expect(chatLink('https://claude.ai.evil.com/x')).toBeNull()
    expect(chatLink('javascript:alert(1)')).toBeNull()
    expect(chatLink(null)).toBeNull()
  })

  it('keeps chat answers until an agent takes them, and delivered ones for a day', () => {
    const answer = (answered_at: string, delivered_at: string | null) => ({
      action: 'answer' as const, option_key: null, option_label: null, text: 'Yes', answered_at, answered_by: 'owner', delivered_at,
    })
    const asks = inboxAsks(
      [
        chat('fresh', { waiting_on: 'Q', answer: answer('2026-11-29T11:00:00', null) }),
        chat('asleep', { waiting_on: 'Q', answer: answer('2026-11-27T09:00:00', null) }),
        chat('read', { waiting_on: 'Q', answer: answer('2026-11-29T08:00:00', '2026-11-29T08:05:00') }),
        chat('old', { waiting_on: 'Q', answer: answer('2026-11-27T08:00:00', '2026-11-27T08:05:00') }),
        chat('snoozed', { waiting_on: 'Q', snoozed_until: '2026-11-30T09:00:00' }),
      ],
      [],
      NOW,
    )
    expect(asks.answered.map((a) => [a.id, a.status, a.asleep])).toEqual([
      ['chat:fresh', 'sent', false],
      ['chat:read', 'seen', false],
      ['chat:asleep', 'sent', true],
    ])
    expect(asks.open).toEqual([])
    expect(asks.snoozed.map((a) => a.id)).toEqual(['chat:snoozed'])
  })
})
