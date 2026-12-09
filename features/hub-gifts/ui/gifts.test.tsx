import { ApiError, api, dismissToast } from '@homehub/sdk'
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Suspense } from 'react'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import type { CalendarDetail } from './api'
import { LONG_PRESS_MS } from './days'
import { AUTOSAVE_MS } from './door-editor'
import { GiftsApp } from './frame'
import HomePanel from './home-panel'
import giftsModule from './index'
import { addDays, swapDoors } from './lib'
import { NOW, calendarDetail, calendarOut, currentPath, doors, idea, line, mockApi, renderAt, todayOut } from './testing'

const LIST = '/api/gifts/calendars'
const CAL = '/api/gifts/calendars/7'
const SEEDS = [
  { text: 'Wool socks', group: 'Cosy' },
  { text: 'A scented candle', group: 'Cosy' },
  { text: 'Cinema tickets', group: 'Together' },
]

// Radix Select needs these, and jsdom does not have them.
beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false
  Element.prototype.releasePointerCapture ??= () => {}
  Element.prototype.scrollIntoView ??= () => {}
})
beforeEach(() => vi.useFakeTimers({ toFake: ['Date'], now: NOW }))
afterEach(() => {
  act(() => dismissToast()) // the kit keeps one toast for the whole app
  vi.useRealTimers()
  vi.restoreAllMocks()
})

const user = () => userEvent.setup()

function showPlanner(cal: CalendarDetail = calendarDetail(), writes = {}, extra: Record<string, unknown> = {}) {
  const spies = mockApi(
    {
      [CAL]: () => cal,
      [`${CAL}/ideas`]: [idea(2, 'They mentioned a tea pot'), idea(1, 'Blue mug', { used_day: 8 })],
      '/api/gifts/idea-seeds': SEEDS,
      [LIST]: [calendarOut()],
      ...extra,
    },
    writes,
  )
  renderAt('/gifts/7', [{ path: '/gifts/*', element: <GiftsApp /> }])
  return spies
}

async function openTab(name: RegExp) {
  await user().click(await screen.findByRole('tab', { name }))
}

/** A day's tile, found in the Days list (a Today row may start with "Day 5:" too). */
async function openDay(name: RegExp) {
  const grid = await screen.findByRole('list', { name: 'Days' })
  await user().click(within(grid).getByRole('button', { name }))
  return screen.findByRole('dialog', { name: /^Day/ })
}

describe('module', () => {
  it('declares the contract, with a lazy Home widget', () => {
    expect(giftsModule.id).toBe('gifts')
    expect(giftsModule.nav).toEqual([{ label: 'Gifts', path: '/gifts', icon: expect.stringMatching(/^(gift|heart)$/) }])
    expect(giftsModule.routes.map((r) => r.path)).toEqual(['/gifts/*'])
    expect(giftsModule.panels).toHaveLength(2)
    expect(giftsModule.panels![0]).toMatchObject({ id: 'gifts-today', title: 'Gifts', href: '/gifts' })
    expect(giftsModule.panels![1]).toMatchObject({ id: 'gifts-birthdays', title: 'Upcoming birthdays', href: '/gifts?tab=birthdays' })
    for (const panel of giftsModule.panels!) {
      expect((panel.component as { $$typeof?: symbol }).$$typeof).toBe(Symbol.for('react.lazy'))
    }
  })
})

describe('Gifts page', () => {
  it('shows a card per calendar with the day in one line', async () => {
    const before = todayOut(doors(), { phase: 'before', starts_in_days: 2, give: null, buy_now: [], prep: null })
    mockApi({
      [LIST]: [calendarOut(), calendarOut({ id: 8, title: 'Advent for Sam', recipient_name: 'Sam', budget_cents: null, today: before })],
    })
    renderAt('/gifts', [{ path: '/gifts/*', element: <GiftsApp /> }])
    const first = await screen.findByRole('link', { name: /Advent for Alex/ })
    expect(first).toHaveAttribute('href', '/gifts/7')
    expect(within(first).getByText('for Alex')).toBeInTheDocument()
    expect(within(first).getByText('Give today: Scarf (under the pillow)')).toBeInTheDocument()
    expect(first).toHaveTextContent('7 of 24 planned')
    expect(first).toHaveTextContent('3 to buy')
    expect(within(first).getByText('2 to buy now')).toHaveAttribute('data-state', 'waiting')
    expect(within(first).getByRole('meter', { name: 'Spent' })).toHaveAttribute('aria-valuetext', '€42.50 of €200 spent')
    const second = screen.getByRole('link', { name: /Advent for Sam/ })
    expect(within(second).getByText('Starts Tue 1 Dec, in 2 days')).toBeInTheDocument()
    expect(within(second).queryByText(/now$/)).not.toBeInTheDocument()
    // No budget: the money is a plain line, not a meter.
    expect(within(second).queryByRole('meter')).not.toBeInTheDocument()
    expect(second).toHaveTextContent('€42.50 spent')
  })

  it('has a calm empty state that says what a calendar is', async () => {
    mockApi({ [LIST]: [] })
    renderAt('/gifts', [{ path: '/gifts/*', element: <GiftsApp /> }])
    expect(await screen.findByText('No calendars yet')).toBeInTheDocument()
    expect(screen.getByText('A calendar holds one small gift for each day, with what to buy and by when.')).toBeInTheDocument()
    // One primary in the view: the header's. The empty state repeats it as a secondary.
    const buttons = screen.getAllByRole('button', { name: 'New calendar' })
    expect(buttons.map((b) => b.dataset.variant)).toEqual(['primary', 'secondary'])
  })

  it('says so when the calendars cannot be loaded, and tries again', async () => {
    const { get } = mockApi({})
    renderAt('/gifts', [{ path: '/gifts/*', element: <GiftsApp /> }])
    expect(await screen.findByText("Couldn't load your calendars")).toBeInTheDocument()
    const calls = get.mock.calls.length
    await user().click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(calls))
    expect(document.body.innerHTML).not.toMatch(/text-out|bg-out|ring-out/)
  })

  it('says when a calendar does not exist', async () => {
    mockApi({})
    vi.spyOn(api, 'get').mockRejectedValue(new ApiError(404, 'Not found'))
    renderAt('/gifts/999', [{ path: '/gifts/*', element: <GiftsApp /> }])
    expect(await screen.findByRole('heading', { level: 1, name: 'This calendar does not exist' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Show all calendars' })).toHaveAttribute('href', '/gifts')
  })

  it('creates a calendar and opens its planner', async () => {
    const cal = calendarDetail({ id: 9 })
    const { post } = mockApi({ [LIST]: [], '/api/gifts/calendars/9': cal }, { post: () => cal })
    renderAt('/gifts', [{ path: '/gifts/*', element: <GiftsApp /> }])
    const u = user()
    await u.click((await screen.findAllByRole('button', { name: 'New calendar' }))[0]!)
    const dialog = await screen.findByRole('dialog', { name: 'New calendar' })
    await u.click(within(dialog).getByRole('button', { name: 'Create calendar' }))
    expect(within(dialog).getByRole('alert')).toHaveTextContent('Give the calendar a title.')
    // The refused press sends focus to the field that needs it.
    expect(within(dialog).getByLabelText('Title')).toHaveFocus()
    expect(post).not.toHaveBeenCalled()
    expect(within(dialog).queryByText(/language/i)).not.toBeInTheDocument()

    await u.type(within(dialog).getByLabelText('Title'), 'Advent for Robin')
    await u.type(within(dialog).getByLabelText('Who is it for'), 'Robin')
    await u.type(within(dialog).getByLabelText('Budget in euros'), '150,50')
    await u.click(within(dialog).getByRole('button', { name: 'Create calendar' }))
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(LIST, { title: 'Advent for Robin', recipient_name: 'Robin', days: 24, budget_cents: 15050 }),
    )
    await waitFor(() => expect(currentPath()).toBe('/gifts/9'))
  })
})

describe('Today card', () => {
  it('says what to give, what to buy now and what tomorrow needs', async () => {
    showPlanner()
    const card = await screen.findByRole('region', { name: 'Today' })
    // The gift, then the first line of its note under it.
    expect(card).toHaveTextContent('Give today: Scarf')
    expect(within(card).getByText('under the pillow')).toBeInTheDocument()
    const buy = within(card).getByRole('list', { name: 'To buy now' })
    const [book, chocolate] = within(buy).getAllByRole('listitem')
    expect(book).toHaveTextContent('Day 6: Book')
    expect(book).toHaveTextContent('Bookshop')
    expect(within(book!).getByText('by 29 Nov')).toHaveAttribute('data-due')
    expect(chocolate).toHaveTextContent('Day 5: Chocolate')
    expect(chocolate).toHaveTextContent('Market')
    expect(within(chocolate!).getByText('by 3 Dec')).toHaveAttribute('data-due')
    expect(within(buy).getByRole('link', { name: /^Open the link for day 6: Book/ })).toHaveAttribute('href', 'https://books.example/1')
    expect(card).toHaveTextContent('For tomorrow: Candle is still ordered')
    // Amber, never red, and no guilt words.
    expect(card.querySelectorAll('[data-due]')).toHaveLength(2)
    expect(document.body.innerHTML).not.toMatch(/text-out|bg-out|ring-out/)
    expect(document.body.textContent).not.toMatch(/\b(overdue|late|missed|forgot|hurry)\b/i)
    expect(screen.getByText('for Alex. Only you see this.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Share|Preview/ })).not.toBeInTheDocument()
  })

  it("never shows today's gift as given: the server stores it at midnight, but it is not handed over yet", async () => {
    const { patch } = showPlanner()
    const card = await screen.findByRole('region', { name: 'Today' })
    expect(card).toHaveTextContent('Give today: Scarf')
    expect(card).not.toHaveTextContent(/given/i)
    expect(within(card).queryByRole('button', { name: 'Mark given' })).not.toBeInTheDocument()
    expect(patch).not.toHaveBeenCalled()
  })

  it('shows the given state, and a wrap button the evening before', async () => {
    const all = doors()
    all[3] = { ...all[3]!, status: 'arrived' }
    const today = todayOut(all, { prep: { ...line(all[3]!), action: 'wrap' }, buy_now: [], unplanned: [7] })
    const { patch } = showPlanner(calendarDetail({ doors: all, today }))
    const card = await screen.findByRole('region', { name: 'Today' })
    expect(card).not.toHaveTextContent(/given/i)
    expect(within(card).queryByRole('button', { name: 'Mark given' })).not.toBeInTheDocument()
    expect(within(card).queryByRole('list', { name: 'To buy now' })).not.toBeInTheDocument()
    expect(card).toHaveTextContent('Wrap tonight: Candle')
    await user().click(within(card).getByRole('button', { name: 'Mark wrapped' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith(`${CAL}/doors/4`, { status: 'wrapped' }))
    // A day without a gift is one tap away from its editor.
    await user().click(within(card).getByRole('button', { name: 'Day 7' }))
    expect(await screen.findByRole('dialog', { name: 'Day 7, Mon 7 Dec' })).toBeInTheDocument()
  })

  it('offers a day without a gift once: "Plan day 2" above, the later ones under "No gift yet"', async () => {
    const all = doors().map((d) => (d.day <= 4 ? { ...d, gift_name: null, status: 'idea' as const } : d))
    const today = todayOut(all, {
      local_date: '2026-12-02',
      give: { ...line(all[1]!), gift_name: null },
      prep: { ...line(all[2]!), gift_name: null, action: 'plan' },
      buy_now: [],
      unplanned: [2, 3, 4],
    })
    showPlanner(calendarDetail({ doors: all, today }))
    const card = await screen.findByRole('region', { name: 'Today' })
    expect(card).toHaveTextContent('Day 2 has no gift yet')
    expect(card).toHaveTextContent('Tomorrow, day 3, has no gift yet')
    expect(within(card).getByRole('button', { name: 'Plan day 2' })).toBeInTheDocument()
    expect(within(card).getByRole('button', { name: 'Plan day 3' })).toBeInTheDocument()
    expect(within(card).getByRole('button', { name: 'Day 4' })).toBeInTheDocument()
    expect(within(card).queryByRole('button', { name: 'Day 2' })).not.toBeInTheDocument()
    expect(within(card).queryByRole('button', { name: 'Day 3' })).not.toBeInTheDocument()
    await user().click(within(card).getByRole('button', { name: 'Plan day 2' }))
    expect(await screen.findByRole('dialog', { name: /^Day 2,/ })).toBeInTheDocument()
  })

  it('says when every day is done', async () => {
    const all = doors()
    const today = todayOut(all, { local_date: '2026-12-30', phase: 'after', give: null, prep: null, buy_now: [], unplanned: [] })
    showPlanner(calendarDetail({ doors: all, today }))
    const card = await screen.findByRole('region', { name: 'Today' })
    expect(card).toHaveTextContent('All days are done')
    expect(card).toHaveTextContent(/\d+ of 24 gifts given\./)
  })

  it('counts down before the start', async () => {
    const today = todayOut(doors(), { local_date: '2026-11-29', phase: 'before', starts_in_days: 2, give: null, prep: null })
    showPlanner(calendarDetail({ today }))
    const card = await screen.findByRole('region', { name: 'Today' })
    expect(card).toHaveTextContent('Starts Tue 1 Dec, in 2 days')
    expect(within(card).getByRole('list', { name: 'To buy now' })).toBeInTheDocument()
  })

  it('ticks a buy-now item one step forward', async () => {
    const { post } = showPlanner()
    const card = await screen.findByRole('region', { name: 'Today' })
    await user().click(within(card).getByRole('button', { name: 'Mark ordered, day 6: Book' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(`${CAL}/doors/6/advance`))
    expect(within(card).getByRole('button', { name: 'Mark bought, day 5: Chocolate' })).toBeInTheDocument()
  })
})

describe('Planner', () => {
  it('has a back link, the title in the browser tab, and Settings', async () => {
    showPlanner()
    expect(await screen.findByRole('heading', { level: 1, name: 'Advent for Alex' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to All calendars' })).toHaveAttribute('href', '/gifts')
    await waitFor(() => expect(document.title).toMatch(/^Advent for Alex/))
    await user().click(screen.getByRole('button', { name: 'Settings' }))
    expect(await screen.findByRole('dialog', { name: 'Settings' })).toBeInTheDocument()
  })

  it('keeps the tab in the address, and Days writes none', async () => {
    showPlanner()
    expect(await screen.findByRole('tab', { name: /^Days/ })).toHaveAttribute('aria-selected', 'true')
    await openTab(/^Budget/)
    await waitFor(() => expect(currentPath()).toBe('/gifts/7?tab=budget'))
    await openTab(/^Days/)
    await waitFor(() => expect(currentPath()).toBe('/gifts/7'))
  })

  it('opens on the tab the address names, and on Days for an unknown one', async () => {
    mockApi({ [CAL]: () => calendarDetail(), [`${CAL}/ideas`]: [], '/api/gifts/idea-seeds': SEEDS })
    const view = renderAt('/gifts/7?tab=shopping', [{ path: '/gifts/*', element: <GiftsApp /> }])
    expect(await screen.findByRole('tab', { name: /^Shopping/ })).toHaveAttribute('aria-selected', 'true')
    view.unmount()
    renderAt('/gifts/7?tab=nope', [{ path: '/gifts/*', element: <GiftsApp /> }])
    expect(await screen.findByRole('tab', { name: /^Days/ })).toHaveAttribute('aria-selected', 'true')
  })

  it('says so when the calendar cannot be loaded, with a way back', async () => {
    const get = vi.spyOn(api, 'get').mockRejectedValue(new ApiError(500, 'boom'))
    renderAt('/gifts/7', [{ path: '/gifts/*', element: <GiftsApp /> }])
    expect(await screen.findByText("Couldn't load this calendar")).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to All calendars' })).toBeInTheDocument()
    expect(document.body.textContent).not.toMatch(/boom/)
    const calls = get.mock.calls.length
    await user().click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(calls))
  })
})

describe('Days grid', () => {
  it('shows 24 tiles with status, buy-by chip and price', async () => {
    showPlanner()
    const grid = await screen.findByRole('list', { name: 'Days' })
    const tiles = within(grid).getAllByRole('button', { name: /^Day \d+:/ })
    expect(tiles).toHaveLength(24)
    expect(tiles[0]).toHaveAccessibleName('Day 1: Warm socks, Given, Tuesday 1 December')
    // Today's own day is not "given" yet: it says what to do.
    expect(tiles[2]).toHaveAccessibleName('Day 3: Scarf, give today, Thursday 3 December')
    expect(tiles[4]).toHaveAccessibleName('Day 5: Chocolate, To buy, Saturday 5 December, buy by 3 Dec')
    expect(tiles[23]).toHaveAccessibleName('Day 24: no gift yet, Thursday 24 December')
    expect(within(tiles[4]!).getByText('by 3 Dec')).toHaveAttribute('data-due', 'true')
    expect(within(tiles[7]!).getByText('by 6 Dec')).not.toHaveAttribute('data-due')
    expect(within(tiles[4]!).getByText('€4.50')).toBeInTheDocument()
    // Bought gifts carry no buy-by chip.
    expect(within(tiles[2]!).queryByText(/^by /)).not.toBeInTheDocument()
    // Today's tile says "Today" where the others say their status, never "Given".
    expect(tiles[2]).toHaveTextContent('Today')
    expect(tiles[2]).not.toHaveTextContent('Given')
    expect(tiles[2]!.closest('li')).toHaveAttribute('data-today')
    expect(tiles[0]).toHaveTextContent('Given')
  })

  /** What a week row holds, Monday first: the day number, or "-" for an empty slot. */
  const cells = (week: HTMLElement) => [...week.children].map((li) => (li as HTMLElement).dataset.day ?? '-')

  it('is a calendar: Monday-first weeks, day 1 under Tuesday, empty slots inert', async () => {
    showPlanner()
    await screen.findByRole('list', { name: 'Days' })
    const header = screen.getByTestId('weekdays')
    expect(header).toHaveTextContent('MonTueWedThuFriSatSun')
    expect(header).toHaveAttribute('aria-hidden', 'true') // each card says its own weekday
    const names = ['Week 1: 1–6 Dec', 'Week 2: 7–13 Dec', 'Week 3: 14–20 Dec', 'Week 4: 21–24 Dec']
    // The week names are headings: visible on a phone, read out on a wider screen.
    for (const name of names) expect(screen.getByRole('heading', { name, level: 3 })).toHaveClass('sm:sr-only')
    const weeks = names.map((name) => screen.getByRole('list', { name }))
    expect(cells(weeks[0]!)).toEqual(['-', '1', '2', '3', '4', '5', '6'])
    expect(cells(weeks[1]!)).toEqual(['7', '8', '9', '10', '11', '12', '13'])
    expect(cells(weeks[3]!)).toEqual(['21', '22', '23', '24', '-', '-', '-'])
    // An empty slot is only a faint outline: not read out, not focusable, nothing inside.
    expect(within(weeks[0]!).getAllByRole('listitem')).toHaveLength(6)
    const gaps = [...document.querySelectorAll<HTMLElement>('[data-empty]')]
    expect(gaps).toHaveLength(4)
    for (const gap of gaps) {
      expect(gap).toHaveAttribute('aria-hidden', 'true')
      expect(gap).toBeEmptyDOMElement()
      expect(gap).not.toHaveAttribute('tabindex')
      expect(gap).not.toHaveAttribute('data-day')
      expect(gap).toHaveClass('hidden', 'sm:block') // a phone shows the week groups without gaps
    }
    // Every card says its weekday next to the date; weekends are marked.
    const grid = screen.getByRole('list', { name: 'Days' })
    expect(within(grid).getByRole('button', { name: /^Day 1:/ })).toHaveTextContent(/^1Tue 1 Dec/)
    expect(within(grid).getByRole('button', { name: /^Day 5:/ })).toHaveTextContent(/^5Sat 5 Dec/)
    const weekend = [...document.querySelectorAll<HTMLElement>('[data-weekend]')].map((li) => Number(li.dataset.day))
    expect(weekend).toEqual([5, 6, 12, 13, 19, 20])
  })

  it('puts day 1 in its own weekday column for any start date', async () => {
    // A calendar that starts on Monday, Dec 1 2025: no empty slot before day 1, four after day 24.
    const all = doors().map((d, i) => ({ ...d, date: addDays('2025-12-01', i), buy_by: addDays('2025-12-01', i - 2) }))
    showPlanner(calendarDetail({ start_date: '2025-12-01', doors: all, today: todayOut(all, { local_date: '2025-12-03' }) }))
    expect(cells(await screen.findByRole('list', { name: 'Week 1: 1–7 Dec' }))).toEqual(['1', '2', '3', '4', '5', '6', '7'])
    expect(cells(screen.getByRole('list', { name: 'Week 4: 22–24 Dec' }))).toEqual(['22', '23', '24', '-', '-', '-', '-'])
    expect(within(screen.getByRole('list', { name: 'Days' })).getByRole('button', { name: /^Day 1:/ })).toHaveTextContent(/^1Mon 1 Dec/)
    const weekend = [...document.querySelectorAll<HTMLElement>('[data-weekend]')].map((li) => Number(li.dataset.day))
    expect(weekend).toEqual([6, 7, 13, 14, 20, 21])
  })

  it('opens the day editor without any "what they see" part', async () => {
    showPlanner()
    const sheet = await openDay(/^Day 3:/)
    expect(sheet).toHaveAccessibleName('Day 3, Thu 3 Dec')
    expect(within(sheet).getByLabelText('Gift')).toHaveValue('Scarf')
    expect(within(sheet).getByLabelText('Notes')).toHaveValue('under the pillow\nblue paper')
    expect(within(sheet).getByLabelText('Buy by')).toHaveValue('2026-12-01')
    expect(within(sheet).getByRole('radio', { name: 'In a shop' })).toBeChecked()
    // Day 3 has begun: it is given, and its status stays so.
    expect(within(sheet).getByRole('radio', { name: 'Given' })).toHaveAttribute('aria-checked', 'true')
    expect(within(sheet).getByRole('radio', { name: 'Wrapped' })).toHaveAttribute('aria-disabled', 'true')
    expect(within(sheet).getByRole('radiogroup', { name: 'Status' })).toHaveAccessibleDescription('Given by itself: this day has begun.')
    // Said once, in the planner's header.
    expect(within(sheet).queryByText(/Only you see this/)).not.toBeInTheDocument()
    expect(within(sheet).queryByText(/What they see|Riddle|Message|Opens at/)).not.toBeInTheDocument()
    // Opening a day does not put the cursor in the gift's name (nor select it); Tab reaches it first.
    expect(within(sheet).getByLabelText('Gift')).not.toHaveFocus()
    await user().tab()
    expect(within(sheet).getByLabelText('Gift')).toHaveFocus()
  })

  it('autosaves only the changed field after the pause', async () => {
    const cal = calendarDetail()
    const { patch } = showPlanner(cal, { patch: (_p: string, body: unknown) => ({ ...cal.doors[4]!, ...(body as object) }) })
    const sheet = await openDay(/^Day 5:/)
    const gift = within(sheet).getByLabelText('Gift')
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'], now: NOW })
    fireEvent.change(gift, { target: { value: 'Dark ' } })
    fireEvent.change(gift, { target: { value: 'Dark chocolate' } })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(AUTOSAVE_MS - 50)
    })
    expect(patch).not.toHaveBeenCalled()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(100)
    })
    vi.useRealTimers()
    await waitFor(() => expect(patch).toHaveBeenCalledTimes(1))
    expect(patch).toHaveBeenCalledWith(`${CAL}/doors/5`, { gift_name: 'Dark chocolate' })
    expect(await within(sheet).findByText('Saved')).toBeInTheDocument()
    expect(gift).toHaveValue('Dark chocolate')

    // A choice saves at once, again with only that field.
    await user().click(within(sheet).getByRole('radio', { name: 'Arrived' }))
    await waitFor(() => expect(patch).toHaveBeenLastCalledWith(`${CAL}/doors/5`, { status: 'arrived' }))
    // Blur saves what is waiting without the pause.
    const price = within(sheet).getByLabelText('Price in euros')
    fireEvent.change(price, { target: { value: '19,90' } })
    fireEvent.blur(price)
    await waitFor(() => expect(patch).toHaveBeenLastCalledWith(`${CAL}/doors/5`, { price_cents: 1990 }))
    expect(patch).toHaveBeenCalledTimes(3)
  })

  it('takes over the buy-by date the server works out for an online order', async () => {
    const cal = calendarDetail()
    const { patch } = showPlanner(cal, {
      patch: (_p: string, body: unknown) => ({ ...cal.doors[7]!, ...(body as object), buy_by: '2026-12-01' }),
    })
    const sheet = await openDay(/^Day 8:/)
    expect(within(sheet).getByLabelText('Buy by')).toHaveValue('2026-12-06')
    await user().click(within(sheet).getByRole('radio', { name: 'Online order' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith(`${CAL}/doors/8`, { source: 'online' }))
    await waitFor(() => expect(within(sheet).getByLabelText('Buy by')).toHaveValue('2026-12-01'))
    expect(patch).toHaveBeenCalledTimes(1) // the date it took over is not sent back as a change
  })

  it('keeps the draft and says what is wrong on the field when a save is refused', async () => {
    const { patch } = showPlanner(calendarDetail(), {
      patch: () => {
        throw new ApiError(422, 'link must start with http:// or https://')
      },
    })
    const sheet = await openDay(/^Day 5:/)
    const link = within(sheet).getByLabelText('Link')
    fireEvent.change(link, { target: { value: 'shop.example/x' } })
    fireEvent.blur(link)
    await waitFor(() => expect(patch).toHaveBeenCalledWith(`${CAL}/doors/5`, { link_url: 'shop.example/x' }))
    await waitFor(() => expect(link).toHaveAccessibleDescription(/Enter a link that starts with https:\/\//))
    expect(link).toHaveAttribute('aria-invalid', 'true')
    expect(within(sheet).queryByText(/must start with/)).not.toBeInTheDocument() // never the server's own words
    expect(link).toHaveValue('shop.example/x')
  })

  it('says a price it cannot read on the price field, and a lost connection in the save line', async () => {
    const { patch } = showPlanner(calendarDetail(), {
      patch: () => {
        throw new ApiError(0, 'Could not reach the server.')
      },
    })
    const sheet = await openDay(/^Day 5:/)
    const price = within(sheet).getByLabelText('Price in euros')
    fireEvent.change(price, { target: { value: 'twelve' } })
    fireEvent.blur(price)
    await waitFor(() => expect(price).toHaveAccessibleDescription(/Enter the price in euros, like 12\.50\./))
    expect(patch).not.toHaveBeenCalled()
    const gift = within(sheet).getByLabelText('Gift')
    fireEvent.change(gift, { target: { value: 'Truffles' } })
    fireEvent.blur(gift)
    expect(await within(sheet).findByText("Couldn't save. Check the connection and try again.")).toBeInTheDocument()
    expect(gift).toHaveValue('Truffles')
  })

  it('uploads a photo as soon as it is picked, and deletes it only after asking', async () => {
    const cal = calendarDetail()
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ id: 41, width: 10, height: 10, bytes: 100, mime: 'image/png' }), { status: 201 }),
    )
    const del = vi.spyOn(api, 'delete').mockResolvedValue(undefined as never)
    showPlanner(cal)
    const sheet = await openDay(/^Day 5:/)
    const field = within(sheet).getByLabelText('Photo of the item')
    expect(within(sheet).getByText(/Location data is removed/)).toBeInTheDocument()
    await user().upload(field as HTMLInputElement, new File(['x'], 'socks.png', { type: 'image/png' }))
    const img = await within(sheet).findByRole('img', { name: 'Photo for day 5' })
    expect(img).toHaveAttribute('src', `${CAL}/photos/41`)
    expect(fetchSpy).toHaveBeenCalledWith(`${CAL}/photos?day=5`, expect.objectContaining({ method: 'POST' }))

    await user().click(within(sheet).getByRole('button', { name: 'Delete photo' }))
    const ask = await screen.findByRole('alertdialog', { name: 'Delete this photo?' })
    expect(ask).toHaveAccessibleDescription('The photo of day 5 is deleted. The gift and its notes stay.')
    expect(within(ask).getByRole('button', { name: 'Cancel' })).toHaveFocus()
    expect(del).not.toHaveBeenCalled()
    await user().click(within(ask).getByRole('button', { name: 'Delete photo' }))
    await waitFor(() => expect(del).toHaveBeenCalledWith(`${CAL}/photos/41`))
    expect(await within(sheet).findByLabelText('Photo of the item')).toBeInTheDocument()
    expect(within(sheet).queryByRole('img', { name: 'Photo for day 5' })).not.toBeInTheDocument()
  })

  it('says a photo of the wrong kind on the field, and sends nothing', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch')
    showPlanner()
    const sheet = await openDay(/^Day 5:/)
    const field = within(sheet).getByLabelText('Photo of the item') as HTMLInputElement
    fireEvent.change(field, { target: { files: [new File(['x'], 'notes.txt', { type: 'text/plain' })] } })
    expect(await within(sheet).findByText('Use a JPG, PNG or WebP photo.')).toBeInTheDocument()
    expect(fetchSpy).not.toHaveBeenCalled()
  })
})

describe('Swap days', () => {
  const SWAP = `${CAL}/days/swap`

  /** The server's answer to a swap: the same trade on the fixture. */
  function swapping(cal: CalendarDetail = calendarDetail()) {
    let current = cal
    return {
      post: (path: string, body?: unknown) => {
        if (path !== SWAP) return {}
        const { a, b } = body as { a: number; b: number }
        current = { ...current, doors: swapDoors(current.doors, a, b, current.today.local_date) }
        return current
      },
    }
  }

  const grid = () => screen.findByRole('list', { name: 'Days' })
  const tileOf = (day: number) => within(screen.getByRole('list', { name: 'Days' })).getByRole('button', { name: new RegExp(`^Day ${day}:`) })
  const said = () => document.querySelector('[aria-live="assertive"]')?.textContent ?? ''

  it('offers a handle on every day, the ones that have begun too, and they still look done', async () => {
    showPlanner()
    await grid()
    expect(screen.getAllByRole('button', { name: /^Move day/ })).toHaveLength(24)
    for (const day of [1, 2, 3, 4]) {
      const handle = screen.getByRole('button', { name: `Move day ${day}` })
      expect(handle).toHaveAccessibleDescription(/Space to pick the day up.*arrow keys.*Escape to cancel/)
    }
    // No lock any more; a day that has begun says "Given" and never shows a buy-by date.
    expect(screen.queryByRole('img', { name: /has begun/ })).not.toBeInTheDocument()
    expect(tileOf(2)).toHaveAccessibleName('Day 2: Tea sampler, Given, Wednesday 2 December')
    expect(within(tileOf(2)).getByText('Given')).toBeInTheDocument()
    expect(tileOf(2).querySelector('[data-buy-by]')).toBeNull()
  })

  it('swaps a day that has begun with a later day: the gift moves and both statuses stay', async () => {
    const { post } = showPlanner(calendarDetail(), swapping())
    await grid()
    screen.getByRole('button', { name: 'Move day 2' }).focus()
    const u = user()
    await u.keyboard(' ')
    expect(said()).toMatch(/^Picked up day 2, Tea sampler\./)
    await u.keyboard('{ArrowRight}{ArrowRight}{ArrowRight}')
    expect(said()).toBe('Over day 5, Chocolate. Space or Enter swaps day 2 and day 5.')
    // Live preview: day 2 holds the chocolate and is still given; the tea waits on day 5 as "to buy".
    expect(tileOf(2)).toHaveAccessibleName('Day 2: Chocolate, Given, Wednesday 2 December')
    expect(tileOf(5)).toHaveAccessibleName(/^Day 5: Tea sampler, To buy, Saturday 5 December, buy by/)
    await u.keyboard('{Enter}')
    expect(post).toHaveBeenCalledWith(SWAP, { a: 2, b: 5 })
    expect(await screen.findByText('Swapped day 2 and day 5')).toBeInTheDocument()
    await waitFor(() => expect(tileOf(2)).toHaveAccessibleName('Day 2: Chocolate, Given, Wednesday 2 December'))
    expect(tileOf(2).querySelector('[data-buy-by]')).toBeNull()
    expect(tileOf(5)).toHaveAccessibleName(/^Day 5: Tea sampler, To buy/)
    // The editor of the begun day still keeps its status.
    await u.click(tileOf(2))
    const sheet = await screen.findByRole('dialog', { name: 'Day 2, Wed 2 Dec' })
    expect(within(sheet).getByLabelText('Gift')).toHaveValue('Chocolate')
    expect(within(sheet).getByRole('radio', { name: 'Given' })).toHaveAttribute('aria-checked', 'true')
    expect(within(sheet).getByRole('radiogroup', { name: 'Status' })).toHaveAccessibleDescription('Given by itself: this day has begun.')
  })

  it('swaps two days that have begun, and Undo puts them back', async () => {
    const { post } = showPlanner(calendarDetail(), swapping())
    await grid()
    screen.getByRole('button', { name: 'Move day 1' }).focus()
    const u = user()
    await u.keyboard(' {ArrowRight} ')
    expect(post).toHaveBeenCalledWith(SWAP, { a: 1, b: 2 })
    await waitFor(() => expect(tileOf(1)).toHaveAccessibleName(/^Day 1: Tea sampler, Given/))
    expect(tileOf(2)).toHaveAccessibleName(/^Day 2: Warm socks, Given/)
    const toast = await screen.findByText('Swapped day 1 and day 2')
    await u.click(within(toast.closest<HTMLElement>('[data-toast]')!).getByRole('button', { name: 'Undo' }))
    expect(await screen.findByText('Day 1 and day 2 are back')).toBeInTheDocument()
    await waitFor(() => expect(tileOf(1)).toHaveAccessibleName(/^Day 1: Warm socks, Given/))
    expect(post).toHaveBeenCalledTimes(2)
  })

  it('moves a day with the keyboard, shows the swap before the server answers, and offers Undo', async () => {
    let answer: (value: unknown) => void = () => {}
    const cal = calendarDetail()
    const { post } = showPlanner(cal, {
      post: (path: string) => (path === SWAP ? new Promise((resolve) => (answer = resolve)) : {}),
    })
    await grid()
    const handle = screen.getByRole('button', { name: 'Move day 5' })
    handle.focus()
    const u = user()
    await u.keyboard(' ')
    expect(said()).toMatch(/^Picked up day 5, Chocolate\. Arrow keys choose a day/)
    expect(handle).toHaveAttribute('aria-pressed', 'true')
    await u.keyboard('{ArrowRight}')
    expect(said()).toBe('Over day 6, Book. Space or Enter swaps day 5 and day 6.')
    // Live preview: day 6 shows the chocolate, day 5 the book.
    expect(tileOf(6)).toHaveAccessibleName(/^Day 6: Chocolate/)
    expect(tileOf(5)).toHaveAccessibleName(/^Day 5: Book/)
    expect(post).not.toHaveBeenCalled()
    await u.keyboard('{Enter}')
    expect(post).toHaveBeenCalledWith(SWAP, { a: 5, b: 6 })
    // Optimistic: swapped on screen while the server is still busy.
    expect(tileOf(6)).toHaveAccessibleName(/^Day 6: Chocolate, To buy/)
    expect(tileOf(5)).toHaveAccessibleName(/^Day 5: Book, Idea/)
    expect(screen.getByRole('button', { name: 'Move day 6' })).toHaveFocus()
    const toast = await screen.findByText('Swapped day 5 and day 6')
    answer({ ...cal, doors: swapDoors(cal.doors, 5, 6, cal.today.local_date) })
    await waitFor(() => expect(tileOf(6)).toHaveAccessibleName(/^Day 6: Chocolate/))

    await u.click(within(toast.closest<HTMLElement>('[data-toast]')!).getByRole('button', { name: 'Undo' }))
    expect(post).toHaveBeenLastCalledWith(SWAP, { a: 5, b: 6 })
    expect(post).toHaveBeenCalledTimes(2)
    expect(await screen.findByText('Day 5 and day 6 are back')).toBeInTheDocument()
    expect(tileOf(5)).toHaveAccessibleName(/^Day 5: Chocolate/)
  })

  it('cancels with Escape, and reaches the days that have begun', async () => {
    const { post } = showPlanner(calendarDetail(), swapping())
    await grid()
    screen.getByRole('button', { name: 'Move day 4' }).focus()
    const u = user()
    await u.keyboard('{Enter}')
    await u.keyboard('{ArrowLeft}') // day 3 has begun: it takes a swap all the same
    expect(said()).toBe('Over day 3, Scarf. Space or Enter swaps day 4 and day 3.')
    await u.keyboard('{Home}')
    expect(said()).toBe('Over day 1, Warm socks. Space or Enter swaps day 4 and day 1.')
    await u.keyboard('{ArrowRight}{ArrowRight}{ArrowRight}')
    expect(said()).toBe('Back on day 4.')
    await u.keyboard('{ArrowDown}') // a week down: Friday Dec 11
    expect(said()).toBe('Over day 11, no gift yet. Space or Enter swaps day 4 and day 11.')
    expect(tileOf(11)).toHaveAccessibleName(/^Day 11: Candle/)
    await u.keyboard('{Escape}')
    expect(said()).toBe('Cancelled. Day 4 stays as it was.')
    expect(tileOf(4)).toHaveAccessibleName(/^Day 4: Candle/)
    expect(tileOf(11)).toHaveAccessibleName('Day 11: no gift yet, Friday 11 December')
    expect(post).not.toHaveBeenCalled()
  })

  it('moves by the calendar grid: a day left and right, a week up and down', async () => {
    const { post } = showPlanner(calendarDetail(), swapping())
    await grid()
    screen.getByRole('button', { name: 'Move day 6' }).focus() // Sunday, Dec 6
    const u = user()
    await u.keyboard(' ')
    await u.keyboard('{ArrowRight}') // the next Monday, first in the next row
    expect(said()).toMatch(/^Over day 7,/)
    await u.keyboard('{ArrowDown}')
    expect(said()).toMatch(/^Over day 14,/)
    await u.keyboard('{ArrowDown}{ArrowDown}') // no fifth week: it stays on day 21
    expect(said()).toMatch(/^Over day 21,/)
    await u.keyboard('{ArrowUp}{ArrowLeft}')
    expect(said()).toMatch(/^Over day 13,/)
    await u.keyboard(' ')
    expect(post).toHaveBeenCalledWith(SWAP, { a: 6, b: 13 })
  })

  it('puts the days back with a calm note when the swap does not go through', async () => {
    const { post } = showPlanner(calendarDetail(), {
      post: (path: string) => {
        if (path === SWAP) throw new ApiError(500, 'Internal Server Error')
        return {}
      },
    })
    await grid()
    screen.getByRole('button', { name: 'Move day 5' }).focus()
    await user().keyboard(' {ArrowRight} ')
    await waitFor(() => expect(post).toHaveBeenCalledWith(SWAP, { a: 5, b: 6 }))
    // In our own words, never the server's.
    expect(await screen.findByText('Day 5 and day 6 stay as they were. Check the connection and try again.')).toBeInTheDocument()
    expect(screen.queryByText(/Internal Server Error/)).not.toBeInTheDocument()
    expect(tileOf(5)).toHaveAccessibleName(/^Day 5: Chocolate/)
    expect(tileOf(6)).toHaveAccessibleName(/^Day 6: Book/)
    expect(screen.queryByRole('button', { name: 'Undo' })).not.toBeInTheDocument()
    expect(document.body.innerHTML).not.toMatch(/text-out|bg-out|ring-out/)
  })

  it('keeps the note about a failed swap until the next swap, or for 10 seconds', async () => {
    let refuse = true
    showPlanner(calendarDetail(), {
      post: (path: string, body?: unknown) => {
        if (path !== SWAP) return {}
        if (refuse) throw new ApiError(500, 'Internal Server Error')
        const { a, b } = body as { a: number; b: number }
        return calendarDetail({ doors: swapDoors(calendarDetail().doors, a, b, '2026-12-03') })
      },
    })
    await grid()
    screen.getByRole('button', { name: 'Move day 5' }).focus()
    const u = user()
    await u.keyboard(' {ArrowRight} ')
    const note = await screen.findByText(/^Day 5 and day 6 stay as they were\./)
    // A calm note in the Days sheet, not a toast that goes by itself.
    expect(note.closest('[data-toast]')).toBeNull()
    refuse = false
    screen.getByRole('button', { name: 'Move day 7' }).focus()
    await u.keyboard(' {ArrowRight} ')
    await waitFor(() => expect(screen.queryByText(/stay as they were/)).not.toBeInTheDocument())

    refuse = true
    vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'], now: NOW })
    screen.getByRole('button', { name: 'Move day 9' }).focus()
    fireEvent.keyDown(document.activeElement!, { key: ' ' })
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowRight' })
    fireEvent.keyDown(document.activeElement!, { key: ' ' })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10)
    })
    expect(screen.getByText(/^Day 9 and day 10 stay as they were\./)).toBeInTheDocument()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000)
    })
    expect(screen.queryByText(/stay as they were/)).not.toBeInTheDocument()
  })

  it('swaps from the handle menu without dragging', async () => {
    const { post } = showPlanner(calendarDetail(), swapping())
    await grid()
    const u = user()
    await u.click(screen.getByRole('button', { name: 'Move day 8' }))
    const menu = screen.getByRole('menu', { name: 'Day 8' })
    expect(within(menu).getByRole('menuitem', { name: 'Open day 8' })).toHaveFocus()
    await u.keyboard('{ArrowDown}')
    expect(within(menu).getByRole('menuitem', { name: 'Swap with day…' })).toHaveFocus()
    await u.keyboard('{Enter}')
    const dialog = await screen.findByRole('dialog', { name: 'Swap day 8 with day…' })
    expect(dialog).toHaveAccessibleDescription(
      'Mug. The two days trade gift, notes, shop, link, price, status and photo. A day that has begun stays given.',
    )
    const choices = within(within(dialog).getByRole('list', { name: 'Days to swap with' })).getAllByRole('button')
    // Every day except day 8 itself, the ones that have begun too.
    expect(choices.map((b) => b.textContent?.match(/^Day (\d+)/)?.[1])).toEqual(
      Array.from({ length: 24 }, (_, i) => String(i + 1)).filter((day) => day !== '8'),
    )
    await u.click(within(dialog).getByRole('button', { name: /^Day 12/ }))
    expect(post).toHaveBeenCalledWith(SWAP, { a: 8, b: 12 })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(tileOf(12)).toHaveAccessibleName(/^Day 12: Mug/)
    expect(await screen.findByText('Swapped day 8 and day 12')).toBeInTheDocument()
  })

  it('swaps a day that has begun from its handle menu, and says that it stays given', async () => {
    const { post } = showPlanner(calendarDetail(), swapping())
    await grid()
    const u = user()
    await u.click(screen.getByRole('button', { name: 'Move day 3' }))
    await u.click(screen.getByRole('menuitem', { name: 'Swap with day…' }))
    const dialog = await screen.findByRole('dialog', { name: 'Swap day 3 with day…' })
    expect(dialog).toHaveAccessibleDescription(
      'Scarf. The two days trade gift, notes, shop, link, price and photo. Day 3 has begun, so it stays given.',
    )
    await u.click(within(dialog).getByRole('button', { name: /^Day 6/ }))
    expect(post).toHaveBeenCalledWith(SWAP, { a: 3, b: 6 })
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    // Day 3 is today: its tile says what to give now. The scarf waits on day 6 with that day's status.
    expect(tileOf(3)).toHaveAccessibleName(/^Day 3: Book, give today/)
    expect(tileOf(6)).toHaveAccessibleName(/^Day 6: Scarf, Idea/)
  })

  it('says so when a calendar of one day has nothing to swap with', async () => {
    const one = calendarDetail().doors.slice(0, 1)
    showPlanner(calendarDetail({ days: 1, doors: one, today: todayOut(doors(), { local_date: '2026-11-29', phase: 'before', give: null, buy_now: [], prep: null }) }))
    await grid()
    const u = user()
    await u.click(screen.getByRole('button', { name: 'Move day 1' }))
    await u.click(screen.getByRole('menuitem', { name: 'Swap with day…' }))
    const dialog = await screen.findByRole('dialog', { name: 'Swap day 1 with day…' })
    expect(dialog).toHaveAccessibleDescription('Warm socks. The two days trade gift, notes, shop, link, price, status and photo.')
    expect(within(dialog).getByText('This calendar has one day, so there is nothing to swap with.')).toBeInTheDocument()
  })

  it('opens the day from the handle menu, and Escape closes the menu', async () => {
    showPlanner()
    await grid()
    const u = user()
    const handle = screen.getByRole('button', { name: 'Move day 5' })
    await u.click(handle)
    await u.keyboard('{Escape}')
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
    expect(handle).toHaveFocus()
    await u.click(handle)
    await u.click(screen.getByRole('menuitem', { name: 'Open day 5' }))
    expect(await screen.findByRole('dialog', { name: 'Day 5, Sat 5 Dec' })).toBeInTheDocument()
  })

  describe('with a pointer', () => {
    /** jsdom has no layout: a point "is over" the tile of day `x / 100` (the Today rows carry a day too). */
    beforeEach(() => {
      document.elementFromPoint = ((x: number) =>
        document.querySelector(`[aria-label="Days"] [data-day="${Math.floor(x / 100)}"]`)) as never
    })
    afterEach(() => {
      delete (document as { elementFromPoint?: unknown }).elementFromPoint
    })

    const at = (day: number, extra: Record<string, unknown> = {}) => ({
      pointerId: 1,
      pointerType: 'mouse',
      button: 0,
      clientX: day * 100 + 50,
      clientY: 300,
      ...extra,
    })

    it('drags a card onto another day, with a lifted copy and a live preview', async () => {
      const { post } = showPlanner(calendarDetail(), swapping())
      await grid()
      fireEvent.pointerDown(tileOf(5), at(5))
      expect(screen.queryByTestId('drag-ghost')).not.toBeInTheDocument() // not before it moves
      fireEvent.pointerMove(window, at(5, { clientX: 560 }))
      expect(screen.getByTestId('drag-ghost')).toHaveTextContent('Chocolate')
      expect(said()).toBe('Picked up day 5, Chocolate.')
      fireEvent.pointerMove(window, at(9))
      expect(tileOf(9)).toHaveAccessibleName(/^Day 9: Chocolate/)
      expect(tileOf(5)).toHaveAccessibleName('Day 5: no gift yet, Saturday 5 December')
      expect(said()).toBe('Over day 9, no gift yet. Let go to swap.')
      fireEvent.pointerUp(window, at(9))
      // The click that ends a drag (it comes right after) does not open the day.
      fireEvent.click(tileOf(9))
      expect(screen.queryByTestId('drag-ghost')).not.toBeInTheDocument()
      await waitFor(() => expect(post).toHaveBeenCalledWith(SWAP, { a: 5, b: 9 }))
      expect(await screen.findByText('Swapped day 5 and day 9')).toBeInTheDocument()
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    })

    it('drops on a day that has begun, drags one too, and a plain click still opens the day', async () => {
      const { post } = showPlanner(calendarDetail(), swapping())
      await grid()
      // An open day onto a day that has begun: the book lands on day 2, which stays given.
      fireEvent.pointerDown(screen.getByRole('button', { name: 'Move day 6' }), at(6))
      fireEvent.pointerMove(window, at(6, { clientX: 660 })) // lifts it
      fireEvent.pointerMove(window, at(2))
      expect(said()).toBe('Over day 2, Tea sampler. Let go to swap.')
      expect(tileOf(2)).toHaveAccessibleName('Day 2: Book, Given, Wednesday 2 December')
      expect(tileOf(6)).toHaveAccessibleName(/^Day 6: Tea sampler, Idea/)
      fireEvent.pointerUp(window, at(2))
      await waitFor(() => expect(post).toHaveBeenCalledWith(SWAP, { a: 6, b: 2 }))
      expect(await screen.findByText('Swapped day 6 and day 2')).toBeInTheDocument()
      // A day that has begun is picked up by its card like any other.
      fireEvent.pointerDown(tileOf(1), at(1))
      fireEvent.pointerMove(window, at(1, { clientX: 160 }))
      expect(screen.getByTestId('drag-ghost')).toHaveTextContent('Warm socks')
      expect(screen.getByTestId('drag-ghost')).toHaveTextContent('Given')
      fireEvent.pointerMove(window, at(7))
      expect(tileOf(7)).toHaveAccessibleName(/^Day 7: Warm socks, Idea/)
      expect(tileOf(1)).toHaveAccessibleName('Day 1: no gift yet, Tuesday 1 December')
      fireEvent.pointerUp(window, at(7))
      await waitFor(() => expect(post).toHaveBeenLastCalledWith(SWAP, { a: 1, b: 7 }))
      await waitFor(() => expect(screen.queryByTestId('drag-ghost')).not.toBeInTheDocument())
      await user().click(tileOf(2))
      expect(await screen.findByRole('dialog', { name: 'Day 2, Wed 2 Dec' })).toBeInTheDocument()
    })

    it('takes no drop on an empty slot of a week', async () => {
      const { post } = showPlanner(calendarDetail(), swapping())
      await grid()
      fireEvent.pointerDown(tileOf(5), at(5))
      fireEvent.pointerMove(window, at(5, { clientX: 560 })) // lifts it
      fireEvent.pointerMove(window, at(9))
      expect(tileOf(9)).toHaveAccessibleName(/^Day 9: Chocolate/)
      const gap = document.querySelector('[data-empty]')
      document.elementFromPoint = (() => gap) as never
      fireEvent.pointerMove(window, at(0))
      expect(tileOf(9)).toHaveAccessibleName(/^Day 9: no gift yet/) // the preview is gone
      fireEvent.pointerUp(window, at(0))
      expect(post).not.toHaveBeenCalled()
      expect(said()).toBe('Cancelled. Day 5 stays as it was.')
    })

    it('cancels a drag with Escape', async () => {
      const { post } = showPlanner(calendarDetail(), swapping())
      await grid()
      fireEvent.pointerDown(tileOf(5), at(5))
      fireEvent.pointerMove(window, at(8))
      fireEvent.keyDown(window, { key: 'Escape' })
      expect(screen.queryByTestId('drag-ghost')).not.toBeInTheDocument()
      fireEvent.pointerUp(window, at(8))
      expect(post).not.toHaveBeenCalled()
      expect(tileOf(8)).toHaveAccessibleName(/^Day 8: Mug/)
    })

    it('on a phone, lifts a card after a short hold and lets a swipe scroll', async () => {
      const { post } = showPlanner(calendarDetail(), swapping())
      await grid()
      vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'], now: NOW })
      const touch = (day: number, extra: Record<string, unknown> = {}) => at(day, { pointerType: 'touch', ...extra })
      // A swipe: the finger moves before the hold is over, so nothing lifts.
      fireEvent.pointerDown(tileOf(5), touch(5))
      fireEvent.pointerMove(window, touch(5, { clientY: 320 }))
      act(() => vi.advanceTimersByTime(LONG_PRESS_MS + 50))
      expect(screen.queryByTestId('drag-ghost')).not.toBeInTheDocument()
      fireEvent.pointerUp(window, touch(5, { clientY: 320 }))
      // A hold: it lifts, and then the finger carries it.
      fireEvent.pointerDown(tileOf(5), touch(5, { pointerId: 2 }))
      act(() => vi.advanceTimersByTime(LONG_PRESS_MS - 20))
      expect(screen.queryByTestId('drag-ghost')).not.toBeInTheDocument()
      act(() => vi.advanceTimersByTime(40))
      expect(screen.getByTestId('drag-ghost')).toBeInTheDocument()
      fireEvent.pointerMove(window, touch(11, { pointerId: 2 }))
      fireEvent.pointerUp(window, touch(11, { pointerId: 2 }))
      vi.useRealTimers()
      await waitFor(() => expect(post).toHaveBeenCalledWith(SWAP, { a: 5, b: 11 }))
      expect(post).toHaveBeenCalledTimes(1)
    })

    it('on a phone, a hold lifts a day that has begun and drops it on an open day', async () => {
      const { post } = showPlanner(calendarDetail(), swapping())
      await grid()
      vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'], now: NOW })
      const touch = (day: number) => at(day, { pointerType: 'touch' })
      fireEvent.pointerDown(tileOf(2), touch(2))
      act(() => vi.advanceTimersByTime(LONG_PRESS_MS + 20))
      expect(screen.getByTestId('drag-ghost')).toHaveTextContent('Tea sampler')
      fireEvent.pointerMove(window, touch(5))
      expect(tileOf(2)).toHaveAccessibleName(/^Day 2: Chocolate, Given/)
      fireEvent.pointerUp(window, touch(5))
      vi.useRealTimers()
      await waitFor(() => expect(post).toHaveBeenCalledWith(SWAP, { a: 2, b: 5 }))
      expect(post).toHaveBeenCalledTimes(1)
    })
  })
})

describe('Shopping list', () => {
  it('groups what is not bought by shop and ticks an item', async () => {
    const { post } = showPlanner()
    expect(await screen.findByRole('tab', { name: /Shopping\s*3/ })).toBeInTheDocument()
    await openTab(/Shopping/)
    const bookshop = await screen.findByRole('region', { name: 'Bookshop' })
    const market = screen.getByRole('region', { name: 'Market' })
    expect(screen.getByRole('region', { name: 'No shop yet' })).toHaveTextContent('Day 8: Mug')
    expect(bookshop).toHaveTextContent('1 gift, €15.00')
    expect(bookshop).toHaveTextContent('For Sun 6 Dec, online order')
    expect(within(bookshop).getByText('by 29 Nov')).toHaveAttribute('data-due', 'true')
    expect(within(bookshop).getByRole('link', { name: /^Open the link for day 6: Book/ })).toHaveAttribute('target', '_blank')
    expect(market).toHaveTextContent('Day 5: Chocolate')
    expect(market).not.toHaveTextContent('Scarf') // wrapped: bought already

    await user().click(within(market).getByRole('button', { name: 'Mark bought, day 5: Chocolate' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(`${CAL}/doors/5/advance`))

    const way = screen.getByRole('region', { name: 'On the way' })
    await user().click(within(way).getByRole('button', { name: 'Mark arrived, day 4: Candle' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(`${CAL}/doors/4/advance`))
  })

  it('says so when there is nothing to buy', async () => {
    const all = doors().map((d) => (d.gift_name ? { ...d, status: 'wrapped' as const } : d))
    showPlanner(calendarDetail({ doors: all, today: todayOut(all, { buy_now: [] }) }))
    await openTab(/Shopping/)
    expect(await screen.findByText('Nothing to buy')).toBeInTheDocument()
    expect(screen.getByText('Every planned gift is bought.')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'On the way' })).not.toBeInTheDocument()
  })
})

describe('Idea bank', () => {
  it('adds an idea quickly', async () => {
    const { post } = showPlanner()
    await openTab(/Ideas/)
    const u = user()
    const field = await screen.findByLabelText('New idea')
    // An empty idea is not sent: the field says so and keeps the focus.
    await u.click(screen.getByRole('button', { name: 'Add idea' }))
    expect(field).toHaveAccessibleDescription('Write the idea first.')
    expect(field).toHaveFocus()
    expect(post).not.toHaveBeenCalled()
    await u.type(field, '  wants a red umbrella ')
    expect(field).not.toHaveAccessibleDescription('Write the idea first.')
    await u.click(screen.getByRole('button', { name: 'Add idea' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(`${CAL}/ideas`, { text: 'wants a red umbrella' }))
    await waitFor(() => expect(screen.getByLabelText('New idea')).toHaveValue(''))
  })

  it('uses an idea and a suggestion for the next day without a gift', async () => {
    const { post, patch, del } = showPlanner()
    await openTab(/Ideas/)
    const mine = await screen.findByRole('list', { name: 'Your ideas' })
    const [tea, mug] = within(mine).getAllByRole('listitem')
    expect(tea).toHaveTextContent('They mentioned a tea pot')
    expect(tea).not.toHaveTextContent('Used for')
    expect(mug).toHaveTextContent('Blue mug')
    expect(mug).toHaveTextContent('Used for day 8')
    // Today is day 3; the next day without a gift is day 7.
    expect(screen.getByRole('combobox', { name: 'Day to use ideas for' })).toHaveTextContent('Day 7, Mon 7 Dec')
    await user().click(within(mine).getByRole('button', { name: 'Use for day 7: They mentioned a tea pot' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(`${CAL}/ideas/2/use`, { day: 7 }))

    const cosy = screen.getByRole('list', { name: 'Cosy' })
    await user().click(within(cosy).getByRole('button', { name: 'Use for day 7: Wool socks' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith(`${CAL}/doors/7`, { gift_name: 'Wool socks' }))

    // Deleting asks first: a deleted idea cannot be put back as it was.
    await user().click(within(mine).getByRole('button', { name: 'Delete idea: Blue mug' }))
    const ask = await screen.findByRole('alertdialog', { name: 'Delete this idea?' })
    expect(ask).toHaveAccessibleDescription('“Blue mug” is deleted from your ideas. A day that already uses it keeps its gift.')
    expect(within(ask).getByRole('button', { name: 'Cancel' })).toHaveFocus()
    expect(del).not.toHaveBeenCalled()
    await user().click(within(ask).getByRole('button', { name: 'Delete idea' }))
    await waitFor(() => expect(del).toHaveBeenCalledWith(`${CAL}/ideas/1`))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
  })

  it('says when there are no ideas yet, and greys out suggestions already planned', async () => {
    showPlanner(calendarDetail(), {}, { [`${CAL}/ideas`]: [], '/api/gifts/idea-seeds': [...SEEDS, { text: 'Scarf', group: 'Cosy' }] })
    await openTab(/Ideas/)
    expect(await screen.findByText('No ideas yet')).toBeInTheDocument()
    expect(screen.getByText('Note things they mention here, then use them for a day.')).toBeInTheDocument()
    const cosy = screen.getByRole('list', { name: 'Cosy' })
    expect(within(cosy).getByRole('button', { name: 'Use for day 7: Scarf (already planned)' })).toBeDisabled()
    expect(within(cosy).getByRole('button', { name: 'Use for day 7: Wool socks' })).toBeEnabled()
  })

  it('lets the owner pick another day and says what it replaces', async () => {
    const { patch } = showPlanner()
    await openTab(/Ideas/)
    const u = user()
    await u.click(await screen.findByRole('combobox', { name: 'Day to use ideas for' }))
    await u.click(await screen.findByRole('option', { name: 'Day 8, Tue 8 Dec: Mug' }))
    expect(screen.getByRole('combobox', { name: 'Day to use ideas for' })).toHaveAccessibleDescription('Replaces Mug.')
    await u.click(screen.getByRole('button', { name: 'Use for day 8: Cinema tickets' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith(`${CAL}/doors/8`, { gift_name: 'Cinema tickets' }))
  })
})

describe('Budget', () => {
  it('shows spent, still planned and the budget, with no money counted twice', async () => {
    showPlanner()
    await openTab(/Budget/)
    const card = await screen.findByRole('region', { name: 'Budget' })
    expect(card).toHaveTextContent('Spent€42.50')
    expect(card).toHaveTextContent('Still planned€19.50')
    expect(card).toHaveTextContent('Budget€200')
    const meter = within(card).getByRole('meter', { name: 'Planned spending' })
    expect(meter).toHaveAttribute('aria-valuetext', '€62 of €200')
    expect(card).toHaveTextContent('€138 left after everything planned. 2 gifts have no price yet.')
    expect(within(card).queryByText('Over the budget')).not.toBeInTheDocument()
  })

  it('says in amber when the plan is over the budget, and offers to change it', async () => {
    showPlanner(calendarDetail({ budget_cents: 5000 }))
    await openTab(/Budget/)
    const card = await screen.findByRole('region', { name: 'Budget' })
    expect(within(card).getByText('Over the budget')).toBeInTheDocument()
    const notice = within(card).getByText('The plan is €12 over the budget.').closest('[data-tone]')
    expect(notice).toHaveAttribute('data-tone', 'warn')
    expect(card).not.toHaveTextContent('left after everything planned')
    await user().click(within(card).getByRole('button', { name: 'Change budget' }))
    expect(await screen.findByRole('dialog', { name: 'Settings' })).toBeInTheDocument()
    expect(currentPath()).toContain('tab=budget')
  })

  it('offers to set a budget when there is none, with no meter', async () => {
    showPlanner(calendarDetail({ budget_cents: null }))
    await openTab(/Budget/)
    const card = await screen.findByRole('region', { name: 'Budget' })
    expect(card).toHaveTextContent('BudgetNot set')
    expect(within(card).queryByRole('meter')).not.toBeInTheDocument()
    expect(card).toHaveTextContent('2 gifts have no price yet.')
    await user().click(within(card).getByRole('button', { name: 'Set a budget' }))
    expect(await screen.findByRole('dialog', { name: 'Settings' })).toBeInTheDocument()
  })
})

describe('Settings', () => {
  async function openSettings() {
    await user().click(await screen.findByRole('button', { name: 'Settings' }))
    return screen.findByRole('dialog', { name: 'Settings' })
  }

  it('saves only what changed, and archives', async () => {
    const cal = calendarDetail()
    const { patch } = showPlanner(cal, { patch: () => cal })
    const u = user()
    const dialog = await openSettings()
    expect(within(dialog).queryByText(/language|Intro|Finale|link/i)).not.toBeInTheDocument()
    // Opening it does not put the cursor in the filled Title field; Tab does.
    expect(within(dialog).getByLabelText('Title')).not.toHaveFocus()
    const budget = within(dialog).getByLabelText('Budget in euros')
    await u.clear(budget)
    await u.type(budget, '250')
    const archived = within(dialog).getByRole('checkbox', { name: 'Archived' })
    expect(archived).toHaveAccessibleDescription('Archived calendars are not shown on Home.')
    await u.click(archived)
    await u.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith(CAL, { budget_cents: 25000, status: 'archived' }))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Settings' })).not.toBeInTheDocument())
  })

  it('puts each error on its field and moves focus to the first one', async () => {
    const { patch } = showPlanner()
    const u = user()
    const dialog = await openSettings()
    await u.clear(within(dialog).getByLabelText('Title'))
    const zone = within(dialog).getByLabelText('Time zone')
    await u.clear(zone)
    await u.type(zone, 'Mars/Base')
    await u.click(within(dialog).getByRole('button', { name: 'Save' }))
    const title = within(dialog).getByLabelText('Title')
    expect(title).toHaveFocus()
    expect(title).toHaveAccessibleDescription(/Give the calendar a title\./)
    expect(zone).toHaveAccessibleDescription(/Enter a time zone, like Europe\/Vilnius\./)
    expect(patch).not.toHaveBeenCalled()
  })

  it('says on the Days field when later days still have gifts', async () => {
    showPlanner(calendarDetail(), {
      patch: () => {
        throw new ApiError(409, 'Days after day 10 have gifts. Clear them first.')
      },
    })
    const u = user()
    const dialog = await openSettings()
    const days = within(dialog).getByLabelText('Days')
    await u.clear(days)
    await u.type(days, '10')
    await u.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(days).toHaveFocus())
    expect(days).toHaveAccessibleDescription(/Days after day 10 have gifts\./)
    expect(dialog).not.toHaveTextContent("Couldn't save")
  })

  it('has no reminders: no Telegram switch, nothing about nudges', async () => {
    const { get } = showPlanner()
    const dialog = await openSettings()
    expect(within(dialog).getAllByRole('checkbox')).toHaveLength(1) // Archived
    expect(dialog).not.toHaveTextContent(/nudge|telegram|remind/i)
    expect(get).not.toHaveBeenCalledWith('/api/gifts/settings', expect.anything())
  })

  it('deletes only after it asks in its own dialog, with Keep it first', async () => {
    const { del } = showPlanner()
    const u = user()
    const dialog = await openSettings()
    await u.click(within(dialog).getByRole('button', { name: 'Delete calendar' }))
    const ask = await screen.findByRole('alertdialog', { name: 'Delete Advent for Alex?' })
    expect(ask).toHaveTextContent('This deletes Advent for Alex with all its days, ideas and photos. It cannot be undone.')
    expect(within(ask).getByRole('button', { name: 'Keep it' })).toHaveFocus()
    await u.click(within(ask).getByRole('button', { name: 'Keep it' }))
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(screen.getByRole('dialog', { name: 'Settings' })).toBeInTheDocument()
    expect(del).not.toHaveBeenCalled()
    await u.click(within(dialog).getByRole('button', { name: 'Delete calendar' }))
    const again = await screen.findByRole('alertdialog', { name: 'Delete Advent for Alex?' })
    await u.click(within(again).getByRole('button', { name: 'Delete for good' }))
    await waitFor(() => expect(del).toHaveBeenCalledWith(CAL))
    await waitFor(() => expect(currentPath()).toBe('/gifts'))
  })
})

describe('Home widget', () => {
  const panel = (
    <Suspense fallback={null}>
      <HomePanel />
    </Suspense>
  )

  it("shows today's gift, tonight's job and how many things to buy now", async () => {
    mockApi({ [LIST]: [calendarOut(), calendarOut({ id: 8, status: 'archived' })] })
    renderAt('/', [{ path: '/', element: panel }])
    const list = await screen.findByRole('list', { name: 'Gift calendars' })
    expect(within(list).getAllByRole('listitem')).toHaveLength(1)
    const link = within(list).getByRole('link', { name: /^Give today: Scarf \(under the pillow\)/ })
    expect(link).toHaveAttribute('href', '/gifts/7')
    // One calendar: no name in the sentence.
    expect(list).toHaveTextContent('For tomorrow: Candle is still ordered.')
    expect(list).not.toHaveTextContent('For Alex.')
    expect(within(list).getByText('2 to buy now')).toBeInTheDocument()
  })

  it('names each calendar when there are several, and says nothing when there is nothing to buy', async () => {
    const quiet = todayOut(doors(), { buy_now: [], prep: null })
    mockApi({ [LIST]: [calendarOut(), calendarOut({ id: 8, recipient_name: 'Sam', today: quiet })] })
    renderAt('/', [{ path: '/', element: panel }])
    const items = within(await screen.findByRole('list', { name: 'Gift calendars' })).getAllByRole('listitem')
    expect(items[0]).toHaveTextContent('For Alex. For tomorrow: Candle is still ordered.')
    expect(items[1]).toHaveTextContent('Give today: Scarf')
    expect(items[1]).toHaveTextContent('For Sam.')
    expect(items[1]).not.toHaveTextContent(/to buy now/)
  })

  it('shows four calendars at most, then Show all', async () => {
    mockApi({ [LIST]: [1, 2, 3, 4, 5].map((id) => calendarOut({ id, recipient_name: `Kid ${id}` })) })
    renderAt('/', [{ path: '/', element: panel }])
    const list = await screen.findByRole('list', { name: 'Gift calendars' })
    expect(within(list).getAllByRole('listitem')).toHaveLength(4)
    expect(screen.getByRole('link', { name: 'Show all' })).toHaveAttribute('href', '/gifts')
  })

  it('points to the planner when no calendar is running', async () => {
    mockApi({ [LIST]: [calendarOut({ today: todayOut(doors(), { phase: 'after', give: null }) })] })
    renderAt('/', [{ path: '/', element: panel }])
    expect(await screen.findByText('No calendar is running')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Plan a calendar' })).toHaveAttribute('href', '/gifts')
  })

  it('offers to try again when the calendars cannot be loaded', async () => {
    const get = vi.spyOn(api, 'get').mockRejectedValue(new ApiError(500, 'boom'))
    renderAt('/', [{ path: '/', element: panel }])
    expect(await screen.findByText("Couldn't load gifts")).toBeInTheDocument()
    const calls = get.mock.calls.length
    await user().click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(calls))
  })
})
