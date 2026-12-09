import type { FeatureModule } from '@homehub/sdk'
import { TooltipProvider, Widget, setHubSession, useWidgetSpace } from '@homehub/sdk'
import { QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { lazy } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient } from '../App'
import { buildRegistry } from '../registry'
import Home from './Home'

const LAYOUT = '/api/home/layout'

/** Counts mounts per widget, so a test can prove a widget that is not on Home never rendered. */
const mounted: Record<string, number> = {}
function body(name: string) {
  return function WidgetBody() {
    mounted[name] = (mounted[name] ?? 0) + 1
    return <p>{name} body</p>
  }
}

const budget: FeatureModule = {
  id: 'budget',
  name: 'Budget',
  nav: [],
  routes: [],
  panels: [
    {
      id: 'budget-summary',
      title: 'Budget',
      description: 'This month: spent, left and the plan.',
      component: body('budget'),
      icon: 'wallet',
      href: '/budget',
      size: 'wide',
    },
    { id: 'subscriptions-summary', title: 'Subscriptions', component: body('subscriptions'), icon: 'receipt' },
  ],
}
const tasks: FeatureModule = {
  id: 'tasks',
  name: 'Tasks',
  nav: [],
  routes: [],
  panels: [{ id: 'tasks-summary', title: 'Agent tasks', component: body('tasks') }],
}
const modules = [budget, tasks]

const json = (status: number, payload: unknown) =>
  new Response(JSON.stringify(payload), { status, headers: { 'Content-Type': 'application/json' } })

type Server = {
  /** What the fake hub has stored for this user. */
  widgets: { id: string }[]
  /** Bodies of every PUT, in order. */
  puts: { id: string }[][]
  failPut: boolean
  failGet: boolean
  gets: number
}

/** What `/api/auth/me` answers; the space tests give a full `Me`. */
let meAnswer: unknown = { id: 1, username: 'alice' }

/** A fake hub that keeps the layout between requests, like the real one does between page loads. */
function fakeHub(initial: string[] = []): Server {
  const server: Server = { widgets: initial.map((id) => ({ id })), puts: [], failPut: false, failGet: false, gets: 0 }
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? 'GET'
      if (url === '/api/auth/me') return json(200, meAnswer)
      if (url === LAYOUT && method === 'GET') {
        server.gets += 1
        return server.failGet ? json(500, { detail: 'boom' }) : json(200, { widgets: server.widgets })
      }
      if (url === LAYOUT && method === 'PUT') {
        const sent = JSON.parse(String(init?.body)) as { widgets: { id: string }[] }
        server.puts.push(sent.widgets)
        if (server.failPut) return json(500, { detail: 'boom' })
        server.widgets = sent.widgets
        return json(200, sent)
      }
      return json(404, {})
    }),
  )
  return server
}

/** A fresh page load: new query cache, so the layout comes from the (fake) server again. */
function renderHome(mods: FeatureModule[] = modules) {
  return render(
    <QueryClientProvider client={makeQueryClient()}>
      <TooltipProvider>
        <MemoryRouter>
          <Home widgets={buildRegistry(mods).widgets} />
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
}

const titles = () => screen.getAllByTestId('home-widget').map((li) => within(li).getByRole('heading').textContent)
const ids = (widgets: { id: string }[] | undefined) => widgets?.map((w) => w.id)

beforeEach(() => {
  for (const key of Object.keys(mounted)) delete mounted[key]
})
afterEach(() => vi.unstubAllGlobals())

describe('Home: loading', () => {
  it('shows only a skeleton until the layout has loaded', async () => {
    let release: (r: Response) => void = () => undefined
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) =>
        url === LAYOUT ? new Promise<Response>((resolve) => (release = resolve)) : Promise.resolve(json(200, { id: 1, username: 'alice' })),
      ),
    )
    renderHome()
    expect(screen.getByRole('status', { name: 'Loading your Home' })).toBeInTheDocument()
    expect(screen.queryByText('Your Home is empty')).not.toBeInTheDocument()
    expect(screen.queryByTestId('home-widget')).not.toBeInTheDocument()

    release(json(200, { widgets: [{ id: 'tasks:tasks-summary' }] }))
    expect(await screen.findByText('tasks body')).toBeInTheDocument()
    expect(screen.queryByRole('status', { name: 'Loading your Home' })).not.toBeInTheDocument()
  })

  it('offers a retry when the layout cannot be loaded', async () => {
    const server = fakeHub(['tasks:tasks-summary'])
    server.failGet = true
    renderHome()
    expect(await screen.findByRole('alert')).toHaveTextContent('Your Home could not be loaded.')
    server.failGet = false
    await userEvent.setup().click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('tasks body')).toBeInTheDocument()
  })
})

describe('Home: empty state', () => {
  it('a new user sees an empty Home with one add action and no widget is mounted', async () => {
    fakeHub()
    renderHome()
    expect(await screen.findByRole('heading', { name: 'Your Home is empty' })).toBeInTheDocument()
    // Design v2: the header always has the Present mode switch; the one action is Add widget.
    expect(screen.getAllByRole('button').map((b) => b.getAttribute('aria-label') ?? b.textContent)).toEqual([
      'Present mode (hide amounts)',
      'Add widget',
    ])
    expect(screen.queryByTestId('home-widget')).not.toBeInTheDocument()
    expect(mounted).toEqual({})
  })

  it('says so when no installed feature offers a widget', async () => {
    fakeHub()
    renderHome([])
    expect(await screen.findByText(/There are no widgets yet/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add widget' })).not.toBeInTheDocument()
  })
})

describe('Home: add', () => {
  it('lists widgets by feature in the picker without mounting them, and adds the picked one', async () => {
    const server = fakeHub()
    renderHome()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Add widget' }))

    const picker = await screen.findByRole('dialog', { name: 'Add widget' })
    expect(within(picker).getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual(['Budget', 'Tasks'])
    expect(within(picker).getByText('This month: spent, left and the plan.')).toBeInTheDocument()
    expect(within(picker).getAllByTestId('picker-widget')).toHaveLength(3)
    expect(mounted).toEqual({}) // the picker shows names and icons only

    await user.click(within(picker).getByRole('button', { name: 'Add Budget' }))
    // Optimistic: on Home at once, marked as added in the picker, and saved.
    expect(await screen.findByText('budget body')).toBeInTheDocument()
    const row = within(picker).getAllByTestId('picker-widget')[0] as HTMLElement
    expect(within(row).getByText('Added')).toBeInTheDocument()
    expect(within(row).queryByRole('button', { name: 'Add Budget' })).not.toBeInTheDocument()
    await waitFor(() => expect(ids(server.puts.at(-1))).toEqual(['budget:budget-summary']))

    // The picker stays open for more; a second widget goes after the first.
    await user.click(within(picker).getByRole('button', { name: 'Add Agent tasks' }))
    await waitFor(() => expect(ids(server.puts.at(-1))).toEqual(['budget:budget-summary', 'tasks:tasks-summary']))
    await user.click(within(picker).getByRole('button', { name: 'Done' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(titles()).toEqual(['Budget', 'Agent tasks'])
    // The button that opened the picker is gone with the empty state; focus lands on Edit.
    await waitFor(() => expect(screen.getByRole('button', { name: 'Edit Home' })).toHaveFocus())
    expect(mounted.subscriptions).toBeUndefined() // never added, never mounted
    // Design v2: the widget's title is the link to its module (it was a corner "Open Budget" link).
    expect(screen.getByRole('link', { name: 'Budget' })).toHaveAttribute('href', '/budget')
    // A target of its own: 24px with a mouse, a 44px hit area on touch (WCAG 2.5.8).
    expect(screen.getByRole('link', { name: 'Budget' })).toHaveAttribute('data-hit-area')
    expect(screen.getByRole('link', { name: 'Budget' })).toHaveClass('min-h-6')
  })

  it('can undo an add from the picker', async () => {
    const server = fakeHub()
    renderHome()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Add widget' }))
    const picker = await screen.findByRole('dialog', { name: 'Add widget' })
    await user.click(within(picker).getByRole('button', { name: 'Add Subscriptions' }))
    await user.click(await within(picker).findByRole('button', { name: 'Remove Subscriptions' }))
    await waitFor(() => expect(server.puts).toHaveLength(2))
    expect(server.widgets).toEqual([])
    expect(within(picker).getByRole('button', { name: 'Add Subscriptions' })).toBeInTheDocument()
  })
})

describe('Home: persistence', () => {
  it('keeps the saved widgets and their order on the next page load', async () => {
    const server = fakeHub()
    const first = renderHome()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: 'Add widget' }))
    const picker = await screen.findByRole('dialog', { name: 'Add widget' })
    await user.click(within(picker).getByRole('button', { name: 'Add Agent tasks' }))
    await user.click(within(picker).getByRole('button', { name: 'Add Budget' }))
    await waitFor(() => expect(server.puts).toHaveLength(2))
    first.unmount()

    renderHome()
    expect(await screen.findByText('tasks body')).toBeInTheDocument()
    expect(titles()).toEqual(['Agent tasks', 'Budget'])
    expect(screen.queryByText('Your Home is empty')).not.toBeInTheDocument()
  })

  it('skips saved ids this build does not know and keeps them when saving', async () => {
    const server = fakeHub(['gone:old-widget', 'tasks:tasks-summary', 'budget:nope', 'budget:budget-summary'])
    renderHome()
    expect(await screen.findByText('tasks body')).toBeInTheDocument()
    expect(titles()).toEqual(['Agent tasks', 'Budget'])

    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Edit Home' }))
    await user.click(screen.getByRole('button', { name: 'Move Budget up' }))
    expect(titles()).toEqual(['Budget', 'Agent tasks'])
    await waitFor(() =>
      expect(ids(server.puts.at(-1))).toEqual(['gone:old-widget', 'budget:budget-summary', 'budget:nope', 'tasks:tasks-summary']),
    )
  })

  it('shows the empty state when every saved id is unknown', async () => {
    fakeHub(['gone:old-widget'])
    renderHome()
    expect(await screen.findByRole('heading', { name: 'Your Home is empty' })).toBeInTheDocument()
  })
})

describe('Home: edit mode', () => {
  const three = ['budget:budget-summary', 'tasks:tasks-summary', 'budget:subscriptions-summary']

  it('has no edit controls until Edit is pressed, and Done leaves edit mode', async () => {
    fakeHub(three)
    renderHome()
    const user = userEvent.setup()
    await screen.findByText('budget body')
    expect(screen.queryByRole('button', { name: /^Remove / })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add widget' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Edit Home' }))
    expect(screen.getByRole('button', { name: 'Add widget' })).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /^Remove / })).toHaveLength(3)
    expect(screen.queryByRole('link', { name: 'Budget' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Done' }))
    expect(screen.queryByRole('button', { name: /^Remove / })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Budget' })).toBeInTheDocument()
  })

  it('removes a widget and saves; removing the last one brings the empty state back', async () => {
    const server = fakeHub(['budget:budget-summary', 'tasks:tasks-summary'])
    renderHome()
    const user = userEvent.setup()
    await screen.findByText('budget body')
    await user.click(screen.getByRole('button', { name: 'Edit Home' }))

    await user.click(screen.getByRole('button', { name: 'Remove Budget' }))
    expect(titles()).toEqual(['Agent tasks'])
    expect(screen.queryByText('budget body')).not.toBeInTheDocument()
    await waitFor(() => expect(ids(server.puts.at(-1))).toEqual(['tasks:tasks-summary']))
    // Focus moves to the next widget's remove button, so removing several is one key each.
    expect(screen.getByRole('button', { name: 'Remove Agent tasks' })).toHaveFocus()
    expect(screen.getByRole('status')).toHaveTextContent('Budget removed from Home.')

    await user.keyboard('{Enter}')
    expect(await screen.findByRole('heading', { name: 'Your Home is empty' })).toBeInTheDocument()
    await waitFor(() => expect(server.widgets).toEqual([]))
    expect(screen.getByRole('button', { name: 'Add widget' })).toHaveFocus()
  })

  it('reorders with the arrow buttons, by mouse and by keyboard', async () => {
    const server = fakeHub(three)
    renderHome()
    const user = userEvent.setup()
    await screen.findByText('budget body')
    await user.click(screen.getByRole('button', { name: 'Edit Home' }))
    expect(titles()).toEqual(['Budget', 'Agent tasks', 'Subscriptions'])
    expect(screen.getByRole('button', { name: 'Move Budget up' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Move Subscriptions down' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'Move Subscriptions up' }))
    expect(titles()).toEqual(['Budget', 'Subscriptions', 'Agent tasks'])
    await waitFor(() =>
      expect(ids(server.puts.at(-1))).toEqual(['budget:budget-summary', 'budget:subscriptions-summary', 'tasks:tasks-summary']),
    )
    expect(screen.getByRole('status')).toHaveTextContent('Subscriptions moved to position 2 of 3.')

    // Keyboard: focus stays on the same button, so Enter again keeps moving the widget.
    expect(screen.getByRole('button', { name: 'Move Subscriptions up' })).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(titles()).toEqual(['Subscriptions', 'Budget', 'Agent tasks'])
    // At the top "up" is disabled, so focus goes to the same widget's "down".
    await waitFor(() => expect(screen.getByRole('button', { name: 'Move Subscriptions down' })).toHaveFocus())
    await user.keyboard(' ')
    expect(titles()).toEqual(['Budget', 'Subscriptions', 'Agent tasks'])
    await waitFor(() => expect(server.puts).toHaveLength(3))
    expect(ids(server.widgets)).toEqual(['budget:budget-summary', 'budget:subscriptions-summary', 'tasks:tasks-summary'])
  })

  it('reorders by drag and drop', async () => {
    const server = fakeHub(three)
    renderHome()
    await screen.findByText('budget body')
    await userEvent.setup().click(screen.getByRole('button', { name: 'Edit Home' }))
    const [first, , third] = screen.getAllByTestId('home-widget') as [HTMLElement, HTMLElement, HTMLElement]
    expect(third).toHaveAttribute('draggable', 'true')

    const dataTransfer = { setData: vi.fn(), effectAllowed: '', dropEffect: '' }
    fireEvent.dragStart(third, { dataTransfer })
    fireEvent.dragOver(first, { dataTransfer })
    fireEvent.drop(first, { dataTransfer })
    fireEvent.dragEnd(third, { dataTransfer })

    await waitFor(() => expect(titles()).toEqual(['Subscriptions', 'Budget', 'Agent tasks']))
    await waitFor(() =>
      expect(ids(server.puts.at(-1))).toEqual(['budget:subscriptions-summary', 'budget:budget-summary', 'tasks:tasks-summary']),
    )
  })

  it('widgets are not draggable outside edit mode', async () => {
    fakeHub(three)
    renderHome()
    await screen.findByText('budget body')
    for (const li of screen.getAllByTestId('home-widget')) expect(li).toHaveAttribute('draggable', 'false')
  })

  it('undoes the change and says so when saving fails', async () => {
    const server = fakeHub(['budget:budget-summary', 'tasks:tasks-summary'])
    server.failPut = true
    renderHome()
    const user = userEvent.setup()
    await screen.findByText('budget body')
    await user.click(screen.getByRole('button', { name: 'Edit Home' }))
    await user.click(screen.getByRole('button', { name: 'Remove Budget' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('could not be saved')
    expect(titles()).toEqual(['Budget', 'Agent tasks'])
    expect(ids(server.widgets)).toEqual(['budget:budget-summary', 'tasks:tasks-summary'])

    // The next change that saves clears the message.
    server.failPut = false
    await user.click(screen.getByRole('button', { name: 'Remove Budget' }))
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument())
    expect(titles()).toEqual(['Agent tasks'])
  })
})

describe('Home: widgets', () => {
  it('renders a lazy widget once it is on Home, and one crashing widget does not break the rest', async () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    const load = vi.fn(async () => ({ default: () => <p>lazy body</p> }))
    const demo: FeatureModule = {
      id: 'demo',
      name: 'Demo',
      nav: [],
      routes: [],
      panels: [
        { id: 'lazy', title: 'Lazy', component: lazy(load) },
        {
          id: 'broken',
          title: 'Broken',
          component: () => {
            throw new Error('widget bug')
          },
        },
        { id: 'unused', title: 'Unused', component: lazy(async () => ({ default: body('unused') })) },
      ],
    }
    fakeHub(['demo:broken', 'demo:lazy'])
    renderHome([demo])
    expect(await screen.findByText('lazy body')).toBeInTheDocument()
    expect(screen.getByText('This widget could not be shown.')).toBeInTheDocument()
    expect(load).toHaveBeenCalledTimes(1)
    expect(mounted.unused).toBeUndefined()
    error.mockRestore()
  })
})

describe('Home: widgets pinned to a shared space', () => {
  const spaced: FeatureModule = {
    id: 'budget',
    name: 'Budget',
    nav: [],
    routes: [],
    panels: [{ id: 'budget-summary', title: 'Budget', component: SpaceProbe, icon: 'wallet' }],
  }
  function SpaceProbe() {
    return <p data-testid="probe">space {String(useWidgetSpace())}</p>
  }
  const homeSpace = {
    id: 20,
    kind: 'shared' as const,
    name: 'Home',
    role: 'editor' as const,
    can_write: true,
    members: [],
  }
  const withSpaces = (spaces = [homeSpace]) => {
    meAnswer = {
      id: 1,
      username: 'alice',
      display_name: 'Alice',
      role: 'owner',
      spaces: [{ ...homeSpace, id: 10, kind: 'personal', name: '' }, ...spaces],
      modules: [
        { name: 'budget', spaces: 'shared' },
        { name: 'tasks', spaces: 'personal' },
      ],
      space_invites: [],
    }
  }
  afterEach(() => {
    meAnswer = { id: 1, username: 'alice' }
    setHubSession(null)
  })

  it('asks Private or a space for a shared module, and saves the space with the widget', async () => {
    withSpaces()
    const server = fakeHub()
    renderHome([spaced, tasks])
    const user = userEvent.setup()
    await screen.findByText(/Alice/)
    await user.click(await screen.findByRole('button', { name: 'Add widget' }))
    // A personal module adds in one step, as before.
    expect(screen.getByRole('button', { name: 'Add Agent tasks' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Add Budget: choose a space' }))
    const step = screen.getByTestId('picker-space-step')
    expect(within(step).getByText('Which space should it show?')).toBeInTheDocument()
    await user.click(within(step).getByRole('button', { name: 'Add Budget (Home)' }))
    await waitFor(() => expect(server.puts.at(-1)).toEqual([{ id: 'budget:budget-summary', space_id: 20 }]))
    expect(within(step).getByRole('button', { name: 'Remove Budget (Home)' })).toBeInTheDocument()
    await user.click(within(step).getByRole('button', { name: 'Add Budget (Private)' }))
    await waitFor(() =>
      expect(server.puts.at(-1)).toEqual([{ id: 'budget:budget-summary', space_id: 20 }, { id: 'budget:budget-summary' }]),
    )
    await user.click(within(step).getByRole('button', { name: 'All widgets' }))
    expect(within(screen.getByRole('dialog')).getAllByText('Added')).toHaveLength(1)
  })

  it('without a shared space the picker is as before', async () => {
    withSpaces([])
    fakeHub()
    renderHome([spaced])
    const user = userEvent.setup()
    await screen.findByText(/Alice/)
    await user.click(await screen.findByRole('button', { name: 'Add widget' }))
    expect(screen.getByRole('button', { name: 'Add Budget' })).toBeInTheDocument()
  })

  it('renders each card in its space, labels the shared one and skips a gone space', async () => {
    withSpaces()
    const server = fakeHub([])
    server.widgets = [
      { id: 'budget:budget-summary', space_id: 20 },
      { id: 'budget:budget-summary' },
      { id: 'budget:budget-summary', space_id: 99 },
    ] as { id: string }[]
    renderHome([spaced])
    await waitFor(() => expect(screen.getAllByTestId('home-widget')).toHaveLength(2))
    const [shared, own] = screen.getAllByTestId('home-widget') as [HTMLElement, HTMLElement]
    expect(within(shared).getByTestId('widget-space')).toHaveTextContent('Shared: Home')
    expect(within(shared).getByTestId('probe')).toHaveTextContent('space 20')
    expect(within(own).queryByTestId('widget-space')).not.toBeInTheDocument()
    expect(within(own).getByTestId('probe')).toHaveTextContent('space private')

    // Removing the shared card keeps the private one; the gone space's entry is not sent back.
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Edit Home' }))
    await user.click(screen.getByRole('button', { name: 'Remove Budget (Home)' }))
    await waitFor(() => expect(server.puts.at(-1)).toEqual([{ id: 'budget:budget-summary' }]))
  })
})

describe('Home: header', () => {
  afterEach(() => vi.useRealTimers())

  it('greets by name in plain text, dates in sentence case, and keeps Edit, then Present mode, last', async () => {
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 11, 2, 21, 15) })
    fakeHub(['tasks:tasks-summary'])
    renderHome()
    await screen.findByText('tasks body')
    expect(await screen.findByRole('heading', { level: 1, name: 'Good evening, alice' })).toBeInTheDocument()
    expect(screen.getByText('Wednesday 2 December')).toBeInTheDocument()
    // The clock is for the eye only.
    expect(screen.getByTestId('home-clock')).toHaveTextContent('21:15')
    expect(screen.getByTestId('home-clock')).toHaveAttribute('aria-hidden', 'true')
    const header = document.querySelector<HTMLElement>('[data-page-header]')!
    const buttons = within(header).getAllByRole('button')
    expect(buttons.map((b) => b.getAttribute('aria-label'))).toEqual(['Edit Home', 'Present mode (hide amounts)'])
    expect(buttons[0]).toHaveTextContent('Edit')
    expect(buttons[1]).toHaveAttribute('aria-pressed', 'false')
  })

  it('edit mode: Add widget and Done in the header, how to reorder under the title, focus follows the switch', async () => {
    fakeHub(['budget:budget-summary', 'tasks:tasks-summary'])
    renderHome()
    const user = userEvent.setup()
    await screen.findByText('budget body')
    await user.click(screen.getByRole('button', { name: 'Edit Home' }))

    const header = document.querySelector<HTMLElement>('[data-page-header]')!
    expect(within(header).getByRole('button', { name: 'Add widget' })).toHaveAttribute('data-variant', 'secondary')
    expect(within(header).getByRole('button', { name: 'Done' })).toHaveAttribute('data-variant', 'primary')
    expect(within(header).getByText('Drag a widget to reorder, or use its arrows.')).toBeInTheDocument()
    // Edit is gone from under the pointer: focus moves to Done, and back to Edit after it.
    expect(screen.getByRole('button', { name: 'Done' })).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(screen.getByRole('button', { name: 'Edit Home' })).toHaveFocus()
    expect(within(header).queryByText('Drag a widget to reorder, or use its arrows.')).not.toBeInTheDocument()
  })
})

describe('Home: the widget cell', () => {
  const needs: FeatureModule = {
    id: 'tasks',
    name: 'Tasks',
    nav: [],
    routes: [],
    panels: [
      {
        id: 'needs',
        title: 'Needs you',
        icon: 'inbox',
        href: '/tasks',
        component: () => (
          <Widget count={{ value: 3, label: '3 waiting for you' }} aside="4 agents working">
            <p>needs body</p>
          </Widget>
        ),
      },
      { id: 'pending', title: 'Pending', component: lazy(() => new Promise<never>(() => undefined)) },
    ],
  }

  it("draws the head from the panel entry and shows the kit Widget's count and aside in it", async () => {
    fakeHub(['tasks:needs'])
    renderHome([needs])
    const cell = (await screen.findAllByTestId('home-widget'))[0] as HTMLElement
    await within(cell).findByText('needs body')
    expect(within(cell).getByRole('heading', { name: 'Needs you' })).toBeInTheDocument()
    expect(within(cell).getByRole('link', { name: 'Needs you' })).toHaveAttribute('href', '/tasks')
    const count = await within(cell).findByRole('img', { name: '3 waiting for you' })
    // In the head beside the title, not printed above the body.
    expect(count.closest('[data-widget-head]')).not.toBeNull()
    expect(count.closest('[data-widget]')).toBeNull()
    expect(within(cell).getByText('4 agents working').closest('[data-widget-head]')).not.toBeNull()
  })

  it('shows the head and a skeleton while the widget code loads', async () => {
    fakeHub(['tasks:pending'])
    renderHome([needs])
    const cell = (await screen.findAllByTestId('home-widget'))[0] as HTMLElement
    expect(within(cell).getByRole('heading', { name: 'Pending' })).toBeInTheDocument()
    expect(within(cell).getByRole('status', { name: 'Loading Pending' })).toBeInTheDocument()
    expect(cell.querySelector('[data-skeleton]')).not.toBeNull()
  })

  it('a crashed widget says so in its own cell', async () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    const broken: FeatureModule = {
      id: 'demo',
      name: 'Demo',
      nav: [],
      routes: [],
      panels: [
        {
          id: 'broken',
          title: 'Broken',
          component: () => {
            throw new Error('widget bug')
          },
        },
      ],
    }
    fakeHub(['demo:broken'])
    renderHome([broken, ...modules])
    const cell = (await screen.findAllByTestId('home-widget'))[0] as HTMLElement
    expect(await within(cell).findByRole('alert')).toHaveTextContent('This widget could not be shown.')
    expect(within(cell).getByRole('heading', { name: 'Broken' })).toBeInTheDocument()
    error.mockRestore()
  })

  it('marks the dragged cell and the side of the target it would land on', async () => {
    fakeHub(['budget:budget-summary', 'tasks:tasks-summary', 'budget:subscriptions-summary'])
    renderHome()
    await screen.findByText('budget body')
    await userEvent.setup().click(screen.getByRole('button', { name: 'Edit Home' }))
    const [first, , third] = screen.getAllByTestId('home-widget') as [HTMLElement, HTMLElement, HTMLElement]
    const dataTransfer = { setData: vi.fn(), effectAllowed: '', dropEffect: '' }

    fireEvent.dragStart(third, { dataTransfer })
    fireEvent.dragOver(first, { dataTransfer })
    expect(third).toHaveAttribute('data-dragging')
    expect(first).toHaveAttribute('data-drop', 'before')
    fireEvent.dragEnd(third, { dataTransfer })
    expect(first).not.toHaveAttribute('data-drop')
    expect(third).not.toHaveAttribute('data-dragging')

    fireEvent.dragStart(first, { dataTransfer })
    fireEvent.dragOver(third, { dataTransfer })
    expect(third).toHaveAttribute('data-drop', 'after')
    fireEvent.dragEnd(first, { dataTransfer })
  })

  it('edit mode shows a drag handle in place of the icon and takes the title link away', async () => {
    fakeHub(['budget:budget-summary'])
    renderHome()
    await screen.findByText('budget body')
    await userEvent.setup().click(screen.getByRole('button', { name: 'Edit Home' }))
    const cell = screen.getByTestId('home-widget')
    expect(within(cell).queryByRole('link')).not.toBeInTheDocument()
    expect(within(cell).getByRole('heading', { name: 'Budget' })).toBeInTheDocument()
    for (const name of ['Move Budget up', 'Move Budget down', 'Remove Budget']) {
      expect(within(cell).getByRole('button', { name })).toBeInTheDocument()
    }
  })
})

describe('Home: the picker keeps the keyboard in place', () => {
  const spaced: FeatureModule = {
    id: 'budget',
    name: 'Budget',
    nav: [],
    routes: [],
    panels: [{ id: 'budget-summary', title: 'Budget', component: body('budget'), icon: 'wallet' }],
  }
  afterEach(() => {
    meAnswer = { id: 1, username: 'alice' }
    setHubSession(null)
  })

  it('focus goes into the space step and comes back to the button that opened it', async () => {
    const homeSpace = { id: 20, kind: 'shared' as const, name: 'Home', role: 'editor' as const, can_write: true, members: [] }
    meAnswer = {
      id: 1,
      username: 'alice',
      display_name: 'Alice',
      role: 'owner',
      spaces: [{ ...homeSpace, id: 10, kind: 'personal', name: '' }, homeSpace],
      modules: [{ name: 'budget', spaces: 'shared' }],
      space_invites: [],
    }
    fakeHub()
    renderHome([spaced])
    const user = userEvent.setup()
    await screen.findByText(/Alice/)
    await user.click(await screen.findByRole('button', { name: 'Add widget' }))
    await user.click(screen.getByRole('button', { name: 'Add Budget: choose a space' }))
    expect(screen.getByRole('button', { name: 'Add Budget (Private)' })).toHaveFocus()
    await user.click(screen.getByRole('button', { name: 'All widgets' }))
    expect(screen.getByRole('button', { name: 'Add Budget: choose a space' })).toHaveFocus()
  })
})
