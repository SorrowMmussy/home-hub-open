import { api, ApiError } from '@homehub/sdk'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Suspense, type ComponentType } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mockMatchMedia } from './vitest.setup'
import feature, {
  ago,
  counts,
  groups,
  type State,
  type StatusComponent,
  type StatusResponse,
} from './index'

const NOW = new Date('2026-11-24T23:20:00Z')
const minAgo = (n: number) => new Date(NOW.getTime() - n * 60_000).toISOString()

function comp(id: string, over: Partial<StatusComponent> = {}): StatusComponent {
  return {
    id,
    group: 'Infrastructure',
    name: id.toUpperCase(),
    state: 'operational',
    summary: `${id} summary`,
    metrics: [],
    checked_at: minAgo(1),
    ...over,
  }
}

function response(over: Partial<StatusResponse> = {}): StatusResponse {
  return {
    overall: 'degraded',
    message: null,
    reported_at: minAgo(3),
    source: 'collector',
    components: [
      comp('server', { summary: 'Up 2 days', metrics: [{ label: 'RAM', value: '2.5 / 8 GB' }] }),
      comp('vpn', { group: 'Network', name: 'VPN', state: 'degraded', summary: '1 of 3 peers' }),
      comp('hub', { group: 'Services', name: 'Home Hub', checked_at: NOW.toISOString() }),
    ],
    ...over,
  }
}

const EMPTY: StatusResponse = {
  overall: 'unknown',
  message: 'No report has arrived yet. Reports usually come every few minutes.',
  reported_at: null,
  source: null,
  components: [comp('hub', { group: 'Services', name: 'Home Hub' })],
}

function renderUi(Component: ComponentType) {
  const client = new QueryClient()
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Suspense fallback={null}>
          <Component />
        </Suspense>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const Page = feature.routes[0]!.component
/** The words of the kit badges inside an element (a badge always carries its state's name). */
const badges = (el: HTMLElement) => [...el.querySelectorAll('[data-state]')].map((b) => b.textContent)
const Panel = feature.panels![0]!.component

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(NOW)
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('module definition', () => {
  it('declares id, nav, route and panel', () => {
    expect(feature.id).toBe('status')
    expect(feature.nav).toEqual([expect.objectContaining({ label: 'Status', path: '/status' })])
    expect(feature.routes[0]!.path).toBe('/status')
    expect(feature.panels![0]).toMatchObject({
      id: 'status-summary',
      title: 'System status',
      href: '/status',
      icon: 'heart-pulse',
      description: expect.any(String),
    })
    expect(feature.nav[0]).toMatchObject({ icon: 'heart-pulse', useCount: expect.any(Function) })
  })
})

describe('helpers', () => {
  it('formats relative times', () => {
    const now = NOW.getTime()
    expect(ago(minAgo(0.5), now)).toBe('just now')
    expect(ago(minAgo(7), now)).toBe('7 min ago')
    expect(ago(minAgo(125), now)).toBe('2 hours ago')
    expect(ago(minAgo(60 * 72), now)).toBe('3 days ago')
    expect(ago(new Date(now + 60_000).toISOString(), now)).toBe('just now')
    expect(ago('nonsense', now)).toBe('at an unknown time')
  })

  it('counts working systems, and says so plainly when all of them work', () => {
    const list = [
      ...Array.from({ length: 9 }, (_, i) => comp(`c${i}`)),
      comp('d', { state: 'degraded' }),
    ]
    expect(counts(list)).toBe('9 of 10 working')
    expect(counts([comp('a', { state: 'unknown' }), comp('b', { state: 'outage' })])).toBe('0 of 2 working')
    expect(counts([comp('a'), comp('b')])).toBe('All 2 systems are working')
    expect(counts([comp('hub', { name: 'Home Hub' })])).toBe('Home Hub is working')
  })

  it('groups in first-seen order without reordering rows', () => {
    const g = groups([
      comp('a', { group: 'Infra' }),
      comp('b', { group: 'Net', state: 'outage' }),
      comp('c', { group: 'Infra', state: 'degraded' }),
    ])
    expect(g.map(([name, list]) => [name, list.map((c) => c.id)])).toEqual([
      ['Infra', ['a', 'c']],
      ['Net', ['b']],
    ])
  })
})

describe('status page', () => {
  it('shows a skeleton while loading', () => {
    vi.spyOn(api, 'get').mockReturnValue(new Promise(() => {}))
    renderUi(Page)
    expect(screen.getByRole('status', { name: 'Loading status' })).toBeInTheDocument()
  })

  it('says all is working in a plain line, with no notice', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(
      response({ overall: 'operational', components: [comp('a'), comp('b'), comp('c')] }),
    )
    renderUi(Page)
    expect(await screen.findByTestId('status-ok')).toHaveTextContent('All 3 systems are working')
    expect(screen.queryByTestId('status-attention')).not.toBeInTheDocument()
    const banner = screen.getByTestId('status-banner')
    expect(banner).toHaveAttribute('role', 'status')
    expect(banner).toHaveAttribute('aria-live', 'polite')
    expect(within(banner).queryByTestId('state-icon')).not.toBeInTheDocument()
  })

  it.each<[State, string, string]>([
    ['degraded', 'warn', 'Warning'],
    ['outage', 'out', 'Down'],
    ['unknown', 'warn', 'No report'],
  ])('a system in state %s puts a %s notice first, with its word', async (state, tone, word) => {
    vi.spyOn(api, 'get').mockResolvedValue(
      response({ overall: state, components: [comp('a'), comp('x', { state })] }),
    )
    renderUi(Page)
    const notice = await screen.findByTestId('status-attention')
    expect(notice).toHaveAttribute('data-tone', tone)
    expect(notice).toHaveAttribute('role', 'status')
    expect(notice).toHaveTextContent('1 system needs attention')
    expect(within(notice).getByTestId('state-pill')).toHaveTextContent(word)
    expect(screen.queryByTestId('status-ok')).not.toBeInTheDocument()
    expect(within(screen.getByTestId('status-banner')).queryByTestId('state-icon')).not.toBeInTheDocument()
  })

  it('subtitle shows the working count and the check time; the source is the last line', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(response())
    renderUi(Page)
    const banner = await screen.findByTestId('status-banner')
    expect(within(banner).getByTestId('status-healthy')).toHaveTextContent('2 of 3 working')
    expect(banner).toHaveTextContent('2 of 3 working. Checked 3 min ago.')
    expect(within(banner).getByText('3 min ago')).toHaveAttribute('datetime', minAgo(3))
    expect(banner).not.toHaveTextContent('collector')
    expect(screen.getByText('Reported by collector.')).toBeInTheDocument()
    expect(document.title).toContain('Status')
  })

  it('renders groups in report order as tiles with name, summary and key metrics', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(response())
    renderUi(Page)
    await screen.findByTestId('component-server')
    // Gauge cells have titles of their own; the group headings are the others.
    const gaugeTitles = within(screen.getByRole('region', { name: 'Key resources' })).queryAllByRole('heading')
    const groupNames = screen
      .getAllByRole('heading', { level: 2 })
      .filter((h) => !gaugeTitles.includes(h))
      .map((h) => h.textContent)
    expect(groupNames).toEqual(['Infrastructure', 'Network', 'Services'])
    const server = screen.getByTestId('component-server')
    const toggle = within(server).getByRole('button')
    expect(toggle).toHaveTextContent('SERVER')
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(within(server).getByTestId('tile-summary')).toHaveTextContent('Up 2 days')
    expect(within(server).getByTestId('tile-metrics')).toHaveTextContent('RAM2.5 of 8 GB')
  })

  it('shows a dot, not a pill, on healthy tiles and a pill on the others', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(response())
    renderUi(Page)
    const server = await screen.findByTestId('component-server')
    expect(within(server).queryByTestId('state-pill')).not.toBeInTheDocument()
    expect(within(server).getByTestId('state-dot')).toHaveTextContent('Working')
    expect(within(server).getByRole('button')).toHaveAccessibleName(expect.stringContaining('Working'))
    expect(within(screen.getByTestId('component-vpn')).getByTestId('state-pill')).toHaveTextContent('Warning')
  })

  it('opens a row in place to show all metrics and the check time, by click or keyboard', async () => {
    const server = comp('server', {
      name: 'SERVER',
      summary: 'up 2 days',
      metrics: [
        { label: 'RAM used', value: '2.5 / 12.4 GB' },
        { label: 'Swap used', value: '1.5 GB' },
        { label: 'Load 1/5/15', value: '0.32 / 0.28 / 0.32' },
      ],
    })
    vi.spyOn(api, 'get').mockResolvedValue(response({ overall: 'operational', components: [server] }))
    const user = userEvent.setup()
    renderUi(Page)
    const tile = await screen.findByTestId('component-server')
    const toggle = within(tile).getByRole('button')
    // Closed content is not in the page.
    expect(within(tile).queryByTestId('tile-details')).not.toBeInTheDocument()
    // Only two key metrics on the face.
    expect(within(tile).getByTestId('tile-metrics')).not.toHaveTextContent('Load')

    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    const details = within(tile).getByTestId('tile-details')
    expect(document.getElementById(toggle.getAttribute('aria-controls')!)).toContainElement(details)
    expect(details).toHaveTextContent('Load 1/5/150.32 / 0.28 / 0.32')
    expect(details).toHaveTextContent('2.5 of 12.4 GB20% used')
    expect(details).toHaveTextContent('Checked 1 min ago')

    toggle.focus()
    await user.keyboard('{Enter}')
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await user.keyboard(' ')
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
  })

  it('humanises sizes, RAID arrays and long timer lists', async () => {
    const list = [
      comp('vm', { name: 'Virtual machine', summary: 'up', metrics: [{ label: 'RAM', value: '1536/5120MiB' }] }),
      comp('storage', {
        name: 'Storage',
        summary: 'RAID healthy',
        metrics: [{ label: 'Arrays', value: 'md0:[UU] md1:[UU] md2:[UU] md3:[UU]' }],
      }),
      comp('jobs', {
        name: 'Scheduled jobs',
        summary: 'on schedule',
        metrics: [
          { label: 'backup', value: 'active' },
          { label: 'digest', value: 'active' },
          { label: 'cleanup', value: 'inactive' },
        ],
      }),
    ]
    vi.spyOn(api, 'get').mockResolvedValue(response({ overall: 'operational', components: list }))
    renderUi(Page)
    expect(within(await screen.findByTestId('component-vm')).getByTestId('tile-metrics')).toHaveTextContent(
      'RAM1.5 of 5 GB',
    )
    expect(within(screen.getByTestId('component-storage')).getByTestId('tile-metrics')).toHaveTextContent(
      'Arrays4 healthy',
    )
    const jobs = screen.getByTestId('component-jobs')
    expect(within(jobs).getByTestId('tile-metrics')).toHaveTextContent('Active2 of 3')
    await userEvent.click(within(jobs).getByRole('button'))
    expect(within(jobs).getByTestId('tile-details')).toHaveTextContent('cleanup: inactive')
  })

  it('from 1024 px puts key metrics and the state in fixed columns on the row', async () => {
    mockMatchMedia((query) => query.includes('64rem'))
    vi.spyOn(api, 'get').mockResolvedValue(response())
    renderUi(Page)
    const server = await screen.findByTestId('component-server')
    const toggle = within(server).getByRole('button')
    expect(within(toggle).getByTestId('tile-metrics')).toHaveTextContent('RAM2.5 of 8 GB')
    expect(within(toggle).getByTestId('state-dot')).toHaveTextContent('Working')
    expect(toggle).toHaveAccessibleName(expect.stringContaining('SERVER'))
    // The name stands alone on its line; the state sits in its own column.
    expect(within(toggle).getByText('SERVER').parentElement).not.toContainElement(within(toggle).getByTestId('state-dot'))
  })

  it.each<[State, string]>([
    ['degraded', 'Warning'],
    ['outage', 'Down'],
    ['unknown', 'No report'],
  ])('badge for %s has the word "%s" and a hidden icon', async (state, text) => {
    vi.spyOn(api, 'get').mockResolvedValue(response({ components: [comp('x', { state })] }))
    renderUi(Page)
    const pill = within(await screen.findByTestId('component-x')).getByTestId('state-pill')
    expect(pill).toHaveTextContent(text)
    expect(pill.querySelector('svg[aria-hidden="true"]')).not.toBeNull()
  })

  it('renders a stale component as No report with its last metrics', async () => {
    const stale = comp('vpn', {
      state: 'unknown',
      summary: 'No report for 20 min',
      metrics: [{ label: 'Peers', value: '2 / 3' }],
      checked_at: minAgo(20),
    })
    vi.spyOn(api, 'get').mockResolvedValue(response({ overall: 'unknown', components: [stale] }))
    renderUi(Page)
    const row = await screen.findByTestId('component-vpn')
    expect(within(row).getByTestId('state-pill')).toHaveTextContent('No report')
    expect(row).toHaveTextContent('No report for 20 min')
    expect(row).toHaveTextContent('Peers2 / 3')
    await userEvent.click(within(row).getByRole('button'))
    expect(row).toHaveTextContent('Checked 20 min ago')
    expect(screen.getByTestId('status-attention')).toHaveTextContent('VPN')
  })

  it('lists problems worst first in the attention notice and opens a row from it', async () => {
    const list = [
      comp('server', { name: 'SERVER' }),
      comp('vpn', { name: 'VPN', state: 'degraded', summary: '1 of 3 peers' }),
      comp('backup', { name: 'Backups', state: 'outage', summary: 'Last backup 3 days ago' }),
    ]
    vi.spyOn(api, 'get').mockResolvedValue(response({ overall: 'outage', components: list }))
    const user = userEvent.setup()
    renderUi(Page)
    const strip = await screen.findByTestId('status-attention')
    expect(strip).toHaveTextContent('2 systems need attention')
    expect(within(strip).queryByRole('heading')).not.toBeInTheDocument()
    const items = within(strip).getAllByRole('button')
    expect(items.map((b) => b.textContent?.trim())).toEqual([
      'DownBackupsLast backup 3 days ago',
      'WarningVPN1 of 3 peers',
    ])
    expect(strip).not.toHaveTextContent('SERVER')

    await user.click(items[1]!)
    const toggle = within(screen.getByTestId('component-vpn')).getByRole('button')
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await waitFor(() => expect(toggle).toHaveFocus())
  })

  it('hides the attention notice when everything is working', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(response({ overall: 'operational', components: [comp('a')] }))
    renderUi(Page)
    await screen.findByTestId('component-a')
    expect(screen.queryByTestId('status-attention')).not.toBeInTheDocument()
  })

  it('shows key gauges with meters, and the text when a value cannot be parsed', async () => {
    const list = [
      comp('server', { name: 'SERVER', metrics: [{ label: 'RAM used', value: '2.5 / 12.4 GB' }] }),
      comp('storage', { name: 'Storage', metrics: [{ label: 'Disk', value: '2.9T / 3.0T' }] }),
      comp('vm', {
        name: 'Virtual machine',
        metrics: [
          { label: 'RAM', value: '1536/5120MiB' },
          { label: 'Disk /', value: 'unreadable' },
        ],
      }),
      comp('quota', {
        name: 'Quota',
        state: 'degraded',
        metrics: [
          { label: 'All', value: '43% · resets Mon 09:00' },
          { label: 'Premium', value: '82% · resets Mon 09:00' },
        ],
      }),
    ]
    vi.spyOn(api, 'get').mockResolvedValue(response({ components: list }))
    renderUi(Page)
    const ram = await screen.findByRole('meter', { name: 'Server memory' })
    expect(ram).toHaveAttribute('aria-valuenow', '20')
    expect(screen.getByTestId('gauge-server-ram')).toHaveTextContent('2.5 of 12.4 GB')
    const disk = screen.getByTestId('gauge-server-disk')
    expect(disk).toHaveTextContent('97%')
    expect(disk).toHaveTextContent('Critical')
    expect(disk).toHaveTextContent('2.9 of 3 TB')
    const vm = screen.getByTestId('gauge-vm')
    expect(vm).toHaveTextContent('Diskunreadable')
    expect(within(vm).getAllByRole('meter')).toHaveLength(1)
    const quota = screen.getByTestId('gauge-quota')
    expect(within(quota).getByRole('meter', { name: 'Weekly quota, Premium' })).toBeInTheDocument()
    for (const text of ['Premium', '82%', 'High', 'resets Mon 09:00']) expect(quota).toHaveTextContent(text)
    // One badge: the level word says more than the system's own "Warning".
    expect(badges(quota)).toEqual(['High'])
  })

  it.each<[string, number, State, string[]]>([
    ['a working quota under 80%', 43, 'operational', []],
    ['a warning under 80%', 43, 'degraded', ['Warning']],
    ['a quota at 95%', 96, 'degraded', ['Almost used up']],
    ['an old number', 96, 'unknown', ['No report']],
  ])('gauge badges for %s', async (_, pct, state, words) => {
    const quota = comp('quota', {
      name: 'Quota',
      state,
      metrics: [
        { label: 'All', value: `${pct}% · resets Mon 09:00` },
        { label: 'Premium', value: '12% · resets Mon 09:00' },
      ],
    })
    vi.spyOn(api, 'get').mockResolvedValue(response({ components: [quota] }))
    renderUi(Page)
    const gauge = await screen.findByTestId('gauge-quota')
    expect(badges(gauge)).toEqual(words)
    expect(gauge).not.toHaveTextContent('Critical')
    const all = within(gauge).getByRole('meter', { name: 'Weekly quota, All' })
    expect(all).toHaveAttribute('aria-valuenow', String(pct))
    expect(all).toHaveAttribute('aria-valuetext', 'resets Mon 09:00')
  })

  it.each([
    ['a desktop', false, true],
    ['a phone', true, false],
  ])("puts a gauge's badge beside its title on %s only", async (_, phone, beside) => {
    mockMatchMedia((query) => (phone ? query.includes('48rem') : query.includes('64rem')))
    const quota = comp('quota', { state: 'unknown', metrics: [{ label: 'All', value: '96% · resets Mon 09:00' }] })
    vi.spyOn(api, 'get').mockResolvedValue(response({ components: [quota] }))
    renderUi(Page)
    const gauge = await screen.findByTestId('gauge-quota')
    const head = within(gauge).getByRole('heading', { name: 'Weekly quota' }).parentElement!
    expect(badges(gauge)).toEqual(['No report'])
    expect(badges(head)).toEqual(beside ? ['No report'] : [])
  })

  it('marks a disk at 95% as Critical, with no second badge for the system', async () => {
    const storage = comp('storage', { state: 'outage', metrics: [{ label: 'Disk', value: '2.9T / 3.0T' }] })
    vi.spyOn(api, 'get').mockResolvedValue(response({ components: [storage] }))
    renderUi(Page)
    expect(badges(await screen.findByTestId('gauge-server-disk'))).toEqual(['Critical'])
  })

  it('shows only the gauges whose metrics are reported', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(response())
    renderUi(Page)
    await screen.findByTestId('component-server')
    // The fixture server has "RAM", which matches the Server memory gauge; nothing else does.
    expect(screen.getAllByRole('meter')).toHaveLength(1)
    expect(screen.queryByTestId('gauge-vm')).not.toBeInTheDocument()
  })

  it('shows the waiting message before the first report', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(EMPTY)
    renderUi(Page)
    const banner = await screen.findByTestId('status-banner')
    expect(banner).toHaveTextContent('No report yet.')
    expect(banner).not.toHaveTextContent('working')
    expect(screen.getByText(EMPTY.message!)).toBeInTheDocument()
    expect(screen.queryByTestId('status-attention')).not.toBeInTheDocument()
    expect(screen.queryByRole('meter')).not.toBeInTheDocument()
    expect(screen.getByTestId('component-hub')).toBeInTheDocument()
  })

  it('shows an empty state when there are no components at all', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({ ...EMPTY, components: [] })
    renderUi(Page)
    expect(await screen.findByText('No systems yet')).toBeInTheDocument()
  })

  it('updates relative times each minute', async () => {
    vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] })
    vi.setSystemTime(NOW)
    const get = vi.spyOn(api, 'get').mockResolvedValue(response())
    renderUi(Page)
    const banner = await screen.findByTestId('status-banner')
    expect(banner).toHaveTextContent('Checked 3 min ago')
    act(() => {
      vi.advanceTimersByTime(2 * 60_000) // moves the clock too
    })
    expect(screen.getByTestId('status-banner')).toHaveTextContent('Checked 5 min ago')
    // The auto refetch runs at most once a minute.
    expect(get.mock.calls.length).toBeLessThanOrEqual(3)
  })

  it('refresh triggers exactly one more request', async () => {
    const get = vi.spyOn(api, 'get').mockResolvedValue(response())
    renderUi(Page)
    await screen.findByTestId('component-server')
    expect(get).toHaveBeenCalledTimes(1)
    const worse = response()
    worse.components[1] = { ...worse.components[1]!, state: 'outage' }
    get.mockResolvedValue({ ...worse, overall: 'outage' })
    await userEvent.click(screen.getByRole('button', { name: 'Refresh' }))
    await waitFor(() => expect(screen.getByTestId('status-attention')).toHaveTextContent('Down'))
    expect(get).toHaveBeenCalledTimes(2)
  })

  it('shows a request failure with a working Refresh button', async () => {
    vi.spyOn(api, 'get').mockRejectedValue(new ApiError(0, 'Could not reach the server.'))
    renderUi(Page)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent("Couldn't load the status")
    expect(alert).not.toHaveTextContent('Could not reach the server.')
    expect(screen.getByRole('button', { name: 'Refresh' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeEnabled()
  })
})

describe('home panel', () => {
  it('shows the state line, the check time and the systems that need attention', async () => {
    const list = [
      ...Array.from({ length: 9 }, (_, i) => comp(`c${i}`)),
      comp('server', { name: 'SERVER', state: 'degraded' }),
    ]
    vi.spyOn(api, 'get').mockResolvedValue(response({ components: list }))
    renderUi(Panel)
    expect(await screen.findByTestId('status-counts')).toHaveTextContent('9 of 10 working')
    const bad = screen.getByRole('list', { name: 'Needs attention' })
    expect(within(bad).getAllByRole('listitem')).toHaveLength(1)
    expect(bad).toHaveTextContent('Warning')
    expect(bad).toHaveTextContent('SERVER')
    expect(screen.getByText('3 min ago')).toBeInTheDocument()
  })

  it('has no problem list when everything is working', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(
      response({ overall: 'operational', components: [comp('a'), comp('b')] }),
    )
    renderUi(Panel)
    expect(await screen.findByTestId('status-counts')).toHaveTextContent('All 2 systems are working')
    expect(screen.queryByRole('list', { name: 'Needs attention' })).not.toBeInTheDocument()
  })

  it('shows the waiting message before the first report', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(EMPTY)
    renderUi(Panel)
    expect(await screen.findByText('No report yet')).toBeInTheDocument()
    expect(screen.getByText(EMPTY.message!)).toBeInTheDocument()
    expect(screen.queryByTestId('status-counts')).not.toBeInTheDocument()
  })

  it('says what failed and offers Try again when the request fails', async () => {
    vi.spyOn(api, 'get').mockRejectedValue(new ApiError(500, 'boom'))
    renderUi(Panel)
    expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't load the status")
    expect(screen.getByRole('button', { name: 'Try again' })).toBeEnabled()
    expect(screen.queryByText('boom')).not.toBeInTheDocument()
  })

  it('lists at most three problems, worst first, and links to the rest', async () => {
    const list = [
      comp('a', { name: 'Alpha', state: 'degraded' }),
      comp('b', { name: 'Bravo', state: 'unknown' }),
      comp('c', { name: 'Charlie', state: 'outage' }),
      comp('d', { name: 'Delta', state: 'degraded' }),
      comp('e', { name: 'Echo' }),
    ]
    vi.spyOn(api, 'get').mockResolvedValue(response({ overall: 'outage', components: list }))
    renderUi(Panel)
    const rows = within(await screen.findByRole('list', { name: 'Needs attention' })).getAllByRole('listitem')
    expect(rows.map((r) => r.textContent)).toEqual([
      expect.stringContaining('Charlie'),
      expect.stringContaining('Alpha'),
      expect.stringContaining('Delta'),
    ])
    expect(screen.getByTestId('status-counts')).toHaveTextContent('1 of 5 working')
    expect(screen.getByRole('link', { name: 'Show all 4' })).toHaveAttribute('href', '/status')
  })
})

describe('menu count', () => {
  function Count() {
    const count = feature.nav[0]!.useCount!()
    return <p data-testid="count">{count ? `${count.value}|${count.label}|${count.tone}` : 'none'}</p>
  }

  it('counts the systems that are down, and nothing else', async () => {
    const list = [comp('a', { state: 'outage' }), comp('b', { state: 'degraded' }), comp('c', { state: 'outage' })]
    vi.spyOn(api, 'get').mockResolvedValue(response({ overall: 'outage', components: list }))
    renderUi(Count)
    await waitFor(() => expect(screen.getByTestId('count')).toHaveTextContent('2|2 systems down|out'))
  })

  it('shows nothing when none is down', async () => {
    vi.spyOn(api, 'get').mockResolvedValue(response())
    renderUi(Count)
    await waitFor(() => expect(api.get).toHaveBeenCalled())
    expect(screen.getByTestId('count')).toHaveTextContent('none')
  })
})
