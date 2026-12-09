import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Suspense } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Today } from './api'
import { resetTwoMinutes } from './blocks'
import { EveningPage } from './evening'
import { MorningApp } from './frame'
import { HistoryPage } from './history'
import morningModule from './index'
import { SettingsPage } from './settings'
import { DATE, NOW, currentPath, draftKey, history, item, mit, mockApi, pickedDay, renderAt, settings, today } from './testing'
import { TodayPage } from './today'
import TodayPanel from './today-panel'

const TODAY = '/api/morning/today'
const HISTORY = '/api/morning/history'

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: NOW })
  resetTwoMinutes()
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

const user = () => userEvent.setup({ advanceTimers: vi.advanceTimersByTime })

function show(element: React.ReactNode, t: Today | (() => Today), writes = {}, extra: Record<string, unknown> = {}) {
  const spies = mockApi({ [TODAY]: typeof t === 'function' ? t : () => t, ...extra }, writes)
  renderAt('/morning', [{ path: '/morning', element }])
  return spies
}

const picked = (over: Partial<Today> = {}) =>
  today({
    day: pickedDay(),
    mits: [mit(1, { title: 'Write report' }), mit(2, { title: 'Email Robin', done: true }), mit(3, { title: 'Book dentist' })],
    inbox: [item(5, { title: 'Renew passport' })],
    later: [item(6, { title: 'Fix bike', state: 'later' })],
    showed_up: { month: 4, total: 30 },
    ...over,
  })

describe('module', () => {
  it('declares the contract', () => {
    expect(morningModule.id).toBe('morning')
    expect(morningModule.nav).toEqual([{ label: 'Morning', path: '/morning', icon: 'sun' }])
    expect(morningModule.routes.map((r) => r.path)).toEqual(['/morning/*'])
    expect(morningModule.panels).toEqual([expect.objectContaining({ id: 'morning-today', title: 'Today', href: '/morning', icon: 'sun' })])
  })

  it('describes the widget for the picker and loads it lazily', async () => {
    const [widget] = morningModule.panels!
    expect(widget!.description).toBeTruthy()
    const Widget = widget!.component
    show(
      <Suspense fallback={null}>
        <Widget />
      </Suspense>,
      picked(),
    )
    expect(await screen.findByText('Write report')).toBeInTheDocument()
  })

  it('has three tabs, and the old Insights address lands on History', async () => {
    mockApi({ [TODAY]: today(), [HISTORY]: history() })
    renderAt('/morning/insights', [{ path: '/morning/*', element: <MorningApp /> }])
    await waitFor(() => expect(currentPath()).toBe('/morning/history'))
    const tabs = within(await screen.findByRole('navigation', { name: 'Morning' })).getAllByRole('link')
    expect(tabs.map((tab) => tab.textContent)).toEqual(['Today', 'History', 'Settings'])
  })
})

describe('TodayPage', () => {
  it('shows the one thing big, its when, and the extras as small ticks', async () => {
    show(<TodayPage />, picked())
    const one = await screen.findByTestId('one-thing')
    expect(within(one).getByText('Write report')).toHaveClass('text-figure') // the biggest words on the page
    expect(within(one).getByText('After lunch')).toBeInTheDocument()
    const extras = screen.getByRole('list', { name: 'Also today' })
    expect(within(extras).getAllByRole('checkbox').map((box) => box.getAttribute('aria-label'))).toEqual(['Done: Email Robin', 'Done: Book dentist'])
    expect(within(extras).getByRole('checkbox', { name: 'Done: Email Robin' })).toBeChecked()
    expect(screen.getByText('Showed up 4 days this month')).toBeInTheDocument()
    // The old ritual is gone from the screen.
    expect(screen.queryByText(/timer|estimate|actual|priorit|streak|overdue|leftover|missed|carried/i)).not.toBeInTheDocument()
    expect(screen.queryByRole('spinbutton')).not.toBeInTheDocument()
  })

  it('ticks the one thing with a tap, says so, and Undo takes it back', async () => {
    let done = false
    const { patch } = show(<TodayPage />, () => picked({ mits: [mit(1, { title: 'Write report', done })] }), {
      patch: (_path: string, body: unknown) => {
        done = (body as { done: boolean }).done
      },
    })
    const tick = () => screen.getByRole('checkbox', { name: 'Done: Write report' })
    await user().click(await screen.findByRole('checkbox', { name: 'Done: Write report' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith('/api/morning/mits/1', { done: true }))
    await waitFor(() => expect(tick()).toBeChecked())
    expect(await screen.findByText('One thing done')).toBeInTheDocument()
    await user().click(screen.getByRole('button', { name: 'Undo' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith('/api/morning/mits/1', { done: false }))
    await waitFor(() => expect(tick()).not.toBeChecked())
  })

  it('flips the tick at once, before the save has answered', async () => {
    let answer: () => void = () => {}
    show(<TodayPage />, picked(), { patch: () => new Promise<void>((resolve) => (answer = resolve)) })
    const tick = await screen.findByRole('checkbox', { name: 'Done: Write report' })
    await user().click(tick)
    expect(tick).toBeChecked()
    await act(async () => answer())
  })

  it('ticks an extra, and unticking needs no toast', async () => {
    const { patch } = show(<TodayPage />, picked())
    await user().click(await screen.findByRole('checkbox', { name: 'Done: Email Robin' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith('/api/morning/mits/2', { done: false }))
    expect(screen.queryByRole('button', { name: 'Undo' })).not.toBeInTheDocument()
    await user().click(screen.getByRole('checkbox', { name: 'Done: Book dentist' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith('/api/morning/mits/3', { done: true }))
    expect(await screen.findByText('Done')).toBeInTheDocument()
  })

  it('starts a gentle two minutes that saves nothing', async () => {
    const { post, patch, put } = show(<TodayPage />, picked())
    await user().click(await screen.findByRole('button', { name: 'Start 2 minutes' }))
    expect(screen.getByRole('timer', { name: 'Time left' })).toHaveTextContent('2:00')
    expect(screen.getByText('Just begin. Stop whenever you like.')).toBeInTheDocument()
    vi.setSystemTime(new Date(NOW.getTime() + 18_000))
    await waitFor(() => expect(screen.getByRole('timer')).toHaveTextContent('1:42'))
    await user().click(screen.getByRole('button', { name: 'Stop' }))
    expect(screen.queryByRole('timer')).not.toBeInTheDocument()
    // Run to the end: one quiet line, and the button is there for another go.
    await user().click(screen.getByRole('button', { name: 'Start 2 minutes' }))
    vi.setSystemTime(new Date(NOW.getTime() + 18_000 + 121_000))
    expect(await screen.findByText('Two minutes in. Keep going if you like.')).toBeInTheDocument()
    expect(screen.queryByRole('timer')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Start 2 minutes' })).toBeInTheDocument()
    expect(post).not.toHaveBeenCalled()
    expect(patch).not.toHaveBeenCalled()
    expect(put).not.toHaveBeenCalled()
  })

  it('has no two-minute start once the one thing is done', async () => {
    show(<TodayPage />, picked({ mits: [mit(1, { title: 'Write report', done: true })] }))
    expect(await screen.findByRole('checkbox', { name: 'Done: Write report' })).toBeChecked()
    expect(screen.queryByRole('button', { name: 'Start 2 minutes' })).not.toBeInTheDocument()
  })

  it('quick-adds to the inbox', async () => {
    const { post } = show(<TodayPage />, picked({ mits: [mit(1, { title: 'Write report' })] }))
    await user().type(await screen.findByRole('textbox', { name: 'Add to inbox' }), 'Buy stamps{Enter}')
    await waitFor(() => expect(post).toHaveBeenCalledWith('/api/morning/items', { title: 'Buy stamps', state: 'inbox' }))
    expect(await screen.findByText('“Buy stamps” is in your inbox.')).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Add to inbox' })).toHaveValue('')
  })

  it('moves a backlog item to Later or onto today', async () => {
    const { post, patch } = show(<TodayPage />, picked({ mits: [mit(1, { title: 'Write report' })] }))
    await user().click(await screen.findByRole('button', { name: 'More for Renew passport' }))
    await user().click(await screen.findByRole('menuitem', { name: 'Move to Later' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith('/api/morning/items/5', { state: 'later' }))
    await user().click(screen.getByRole('button', { name: 'More for Renew passport' }))
    await user().click(await screen.findByRole('menuitem', { name: 'Add to today' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(`/api/morning/days/${DATE}/mits`, { item_id: 5 }))
  })

  it('drops a backlog item, and Undo puts it back on its list', async () => {
    const { patch } = show(<TodayPage />, picked({ inbox: [] }))
    await user().click(await screen.findByRole('button', { name: 'More for Fix bike' }))
    await user().click(await screen.findByRole('menuitem', { name: 'Drop' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith('/api/morning/items/6', { state: 'dropped' }))
    await user().click(await screen.findByRole('button', { name: 'Undo' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith('/api/morning/items/6', { state: 'later' }))
  })

  it('lets a backlog item become the one thing, and offers no more once the day is full', async () => {
    const { post } = show(<TodayPage />, today({ inbox: [item(5, { title: 'Renew passport' })] }))
    await user().click(await screen.findByRole('button', { name: 'More for Renew passport' }))
    await user().click(await screen.findByRole('menuitem', { name: 'Make it today’s one thing' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(`/api/morning/days/${DATE}/mits`, { item_id: 5 }))
  })

  it('does not offer "Add to today" on a full day', async () => {
    show(<TodayPage />, picked())
    await user().click(await screen.findByRole('button', { name: 'More for Renew passport' }))
    expect(await screen.findByRole('menuitem', { name: 'Move to Later' })).toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: 'Add to today' })).not.toBeInTheDocument()
  })

  it('opens the list that has something in it, and keeps both tabs when they are empty', async () => {
    show(<TodayPage />, picked({ inbox: [] }))
    expect(await screen.findByRole('tab', { name: /Later/ })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByText('Fix bike')).toBeInTheDocument()
    await user().click(screen.getByRole('tab', { name: /Inbox/ }))
    expect(await screen.findByText('Nothing in your inbox')).toBeInTheDocument()
  })

  it('offers to close the day in the evening only, as a quiet button', async () => {
    show(<TodayPage />, picked())
    await screen.findByTestId('one-thing')
    expect(screen.queryByRole('link', { name: 'Close the day' })).not.toBeInTheDocument()
  })

  it('offers to close the day from 17:00', async () => {
    vi.setSystemTime(new Date(2026, 10, 25, 20, 0))
    show(<TodayPage />, picked())
    const close = await screen.findByRole('link', { name: 'Close the day' })
    expect(close).toHaveAttribute('href', '/morning/evening')
    expect(close).toHaveAttribute('data-variant', 'secondary')
  })

  it('shows a closed day as a done-list, with its win, and nothing to change', async () => {
    vi.setSystemTime(new Date(2026, 10, 25, 22, 0))
    show(<TodayPage />, picked({ day: pickedDay({ evening_done_at: '2026-11-25T19:00:00', did_it: 'partly', win: 'A good first draft' }) }))
    expect(await screen.findByText('Day closed. Rest well.')).toBeInTheDocument()
    expect(screen.getByText('Today’s win: A good first draft')).toBeInTheDocument()
    // What got done stays, ticked. What did not is simply not there (it is back in the inbox).
    expect(screen.getAllByRole('checkbox').map((box) => box.getAttribute('aria-label'))).toEqual(['Done: Email Robin'])
    expect(screen.getByRole('checkbox', { name: 'Done: Email Robin' })).toBeChecked()
    expect(screen.queryByText('Write report')).not.toBeInTheDocument()
    expect(screen.queryByText('Book dentist')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Change' })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Close the day' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Start 2 minutes' })).not.toBeInTheDocument()
    expect(screen.queryByText(/not done|missed|unfinished|overdue|partly/i)).not.toBeInTheDocument()
  })

  it('keeps the one thing on a closed day when it was done', async () => {
    const day = pickedDay({ evening_done_at: '2026-11-25T19:00:00', did_it: 'yes' })
    show(<TodayPage />, picked({ day, mits: [mit(1, { title: 'Write report', done: true })] }))
    const one = await screen.findByTestId('one-thing')
    expect(within(one).getByRole('checkbox', { name: 'Done: Write report' })).toBeChecked()
    // Done is the filled tick and quieter words, never a struck-out headline.
    expect(within(one).getByText('Write report')).not.toHaveClass('line-through')
  })

  it('moves to the new day when the app comes back the next morning', async () => {
    const { get } = show(<TodayPage />, (q?: Record<string, unknown>) => today({ date: String(q?.date) }))
    await screen.findByRole('heading', { name: 'What’s today’s one thing?' })
    expect(get).toHaveBeenLastCalledWith(TODAY, expect.objectContaining({ query: { date: '2026-11-25' } }))
    vi.setSystemTime(new Date(2026, 10, 26, 7, 0))
    await act(async () => {
      window.dispatchEvent(new Event('focus'))
      document.dispatchEvent(new Event('visibilitychange'))
    })
    await waitFor(() => expect(get).toHaveBeenLastCalledWith(TODAY, expect.objectContaining({ query: { date: '2026-11-26' } })))
  })

  it('gives the quick-add text back when saving fails', async () => {
    show(<TodayPage />, picked(), { post: () => Promise.reject(new Error('No connection')) })
    const box = await screen.findByRole('textbox', { name: 'Add to inbox' })
    await user().type(box, 'Call the bank{Enter}')
    expect(await screen.findByText('No connection')).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Add to inbox' })).toHaveValue('Call the bank')
  })

  it('refreshes on demand only', async () => {
    vi.useRealTimers()
    vi.useFakeTimers({ now: NOW })
    const { get } = show(<TodayPage />, picked())
    await act(async () => {
      await vi.advanceTimersByTimeAsync(100)
    })
    const calls = get.mock.calls.length
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15 * 60_000)
    })
    expect(get.mock.calls.length).toBe(calls)
  })
})

describe('TodayPanel', () => {
  it('shows the one thing with its tick, the extras and the count', async () => {
    const { patch } = show(<TodayPanel />, picked())
    const one = await screen.findByTestId('one-thing')
    expect(within(one).getByText('Write report')).toHaveClass('text-heading')
    expect(screen.getByText('1 of 3 done')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Start 2 minutes' })).toBeInTheDocument()
    await user().click(screen.getByRole('checkbox', { name: 'Done: Write report' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith('/api/morning/mits/1', { done: true }))
  })

  it('asks the question on a day without a one thing', async () => {
    show(<TodayPanel />, today())
    expect(await screen.findByText('What’s today’s one thing?')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Pick it' })).toHaveAttribute('href', '/morning/plan')
  })

  it('offers to close the day in the evening, and rests once it is closed', async () => {
    vi.setSystemTime(new Date(2026, 10, 25, 20, 0))
    const first = show(<TodayPanel />, picked())
    expect(await screen.findByRole('link', { name: 'Close the day' })).toHaveAttribute('href', '/morning/evening')
    expect(screen.queryByRole('button', { name: 'Start 2 minutes' })).not.toBeInTheDocument()
    first.get.mockRestore()
    document.body.innerHTML = ''
    show(<TodayPanel />, picked({ day: pickedDay({ evening_done_at: '2026-11-25T18:00:00' }) }))
    expect(await screen.findByText('Day closed. Rest well.')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Close the day' })).not.toBeInTheDocument()
    // A done-list here too, and no "1 of 3".
    expect(screen.getAllByRole('checkbox').map((box) => box.getAttribute('aria-label'))).toEqual(['Done: Email Robin'])
    expect(screen.queryByText(/of 3 done/)).not.toBeInTheDocument()
  })
})

describe('EveningPage', () => {
  const EVENING = `/api/morning/days/${DATE}/evening`

  it('asks "Did you do it?" on one screen and closes the day with the answer and a win', async () => {
    const { post } = show(<EveningPage />, picked())
    expect(await screen.findByRole('heading', { name: 'Did you do it?', level: 1 })).toBeInTheDocument()
    expect(screen.getByText('Write report')).toBeInTheDocument()
    const answers = screen.getByRole('radiogroup', { name: 'Did you do it?' })
    expect(within(answers).getAllByRole('radio').map((r) => r.textContent)).toEqual(['1Yes', '2Partly', '3No'])
    expect(screen.queryByRole('button', { name: /Next|Skip/ })).not.toBeInTheDocument()
    await user().click(within(answers).getByRole('radio', { name: 'Partly' }))
    await user().type(screen.getByRole('textbox', { name: 'One win from today' }), 'A good first draft')
    await user().click(screen.getByRole('button', { name: 'Close the day' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(EVENING, { did_it: 'partly', win: 'A good first draft' }))
    expect(await screen.findByRole('heading', { name: 'Day closed', level: 1 })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to today' })).toHaveAttribute('href', '/morning')
    // No leftovers to sort and no word about what was not done.
    expect(screen.queryByText(/leftover|keep|drop|not done|missed|overdue/i)).not.toBeInTheDocument()
  })

  it('starts on Yes when the one thing is already ticked, and both answers are optional', async () => {
    const { post } = show(<EveningPage />, picked({ mits: [mit(1, { title: 'Write report', done: true })] }))
    expect(await screen.findByRole('radio', { name: 'Yes' })).toBeChecked()
    expect(screen.getByRole('textbox', { name: 'One win from today' })).toHaveAccessibleDescription('Optional')
    await user().click(screen.getByRole('button', { name: 'Close the day' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(EVENING, { did_it: 'yes', win: null }))
  })

  it('closes without an answer too', async () => {
    const { post } = show(<EveningPage />, picked({ mits: [mit(1, { title: 'Write report' })] }))
    await user().click(await screen.findByRole('button', { name: 'Close the day' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(EVENING, { did_it: null, win: null }))
  })

  it('lets the extras be ticked on the same screen', async () => {
    const { patch } = show(<EveningPage />, picked())
    await user().click(await screen.findByRole('checkbox', { name: 'Done: Book dentist' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith('/api/morning/mits/3', { done: true }))
  })

  it('on a day without a one thing it only offers the win, kept as a draft per person', async () => {
    const { post } = show(<EveningPage />, today())
    expect(await screen.findByRole('heading', { name: 'Close the day', level: 1 })).toBeInTheDocument()
    expect(screen.getByText('No one thing was picked today, and that’s fine.')).toBeInTheDocument()
    expect(screen.queryByRole('radiogroup')).not.toBeInTheDocument()
    const win = screen.getByRole('textbox', { name: 'One win from today' })
    expect(win).toHaveAttribute('id', 'good')
    await user().type(win, 'A walk')
    expect(localStorage.getItem(draftKey(`good:${DATE}`))).toBe('A walk')
    await user().click(screen.getByRole('button', { name: 'Close the day' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(EVENING, { did_it: null, win: 'A walk' }))
    await waitFor(() => expect(localStorage.getItem(draftKey(`good:${DATE}`))).toBeNull())
  })

  it('shows the closing screen when the evening is already done', async () => {
    show(<EveningPage />, picked({ day: pickedDay({ evening_done_at: '2026-11-25T19:00:00' }) }))
    expect(await screen.findByRole('heading', { name: 'Day closed' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close the day' })).not.toBeInTheDocument()
  })

  it('stays on the screen with the reason when closing fails', async () => {
    show(<EveningPage />, picked(), { post: () => Promise.reject(new Error('No connection')) })
    await user().click(await screen.findByRole('button', { name: 'Close the day' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('No connection')
    expect(screen.getByRole('heading', { name: 'Did you do it?' })).toBeInTheDocument()
  })
})

describe('HistoryPage', () => {
  const full = () =>
    history({
      showed_up: { month: 4, total: 30 },
      highlights_done: 21,
      days: [
        { date: '2026-11-25', title: 'Write report', done: false, did_it: null, extras_total: 2, extras_done: 1, win: null },
        { date: '2026-11-24', title: 'Call the bank', done: true, did_it: 'yes', extras_total: 0, extras_done: 0, win: 'Sorted in one call' },
        { date: '2026-11-23', title: 'Plan the trip', done: false, did_it: 'partly', extras_total: 0, extras_done: 0, win: null },
        { date: '2026-11-20', title: 'Fix the bike', done: false, did_it: 'no', extras_total: 0, extras_done: 0, win: null },
      ],
    })

  it('counts the days the person showed up and lists the one things, newest first', async () => {
    show(<HistoryPage />, today(), {}, { [HISTORY]: full() })
    expect(await screen.findByText('Days you showed up in November')).toBeInTheDocument()
    expect(screen.getByText('4')).toBeInTheDocument()
    expect(screen.getByText('30 in all')).toBeInTheDocument()
    expect(screen.getByText('21')).toBeInTheDocument()
    const rows = within(screen.getByRole('list', { name: 'Your one things' }))
      .getAllByRole('listitem')
      .filter((li) => li.parentElement?.getAttribute('aria-label') === 'Your one things')
    expect(rows.map((row) => within(row).getByText(/Write report|Call the bank|Plan the trip|Fix the bike/).textContent)).toEqual([
      'Write report',
      'Call the bank',
      'Plan the trip',
      'Fix the bike',
    ])
    expect(within(rows[0]!).getByText('1 extra done')).toBeInTheDocument()
    expect(screen.queryByText(/\d of \d/)).not.toBeInTheDocument()
    expect(within(rows[1]!).getByText('Done')).toBeInTheDocument()
    expect(within(rows[1]!).getByText('Win: Sorted in one call')).toBeInTheDocument()
    expect(within(rows[2]!).getByText('Partly')).toBeInTheDocument()
  })

  it('never shows a streak, a chart, a rate or a word for a day that did not work out', async () => {
    show(<HistoryPage />, today(), {}, { [HISTORY]: full() })
    await screen.findByText('Fix the bike')
    expect(screen.queryByText(/streak|in a row|missed|not done|failed|overdue|%|estimate|factor|sleep/i)).not.toBeInTheDocument()
    expect(document.querySelector('svg[role="img"], figure, table')).toBeNull()
    expect(document.querySelector('[class*="text-out"], [class*="bg-out"]')).toBeNull()
  })

  it('says what will show here before the first day', async () => {
    show(<HistoryPage />, today(), {}, { [HISTORY]: history() })
    expect(await screen.findByText('Nothing here yet')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Pick today’s one thing' })).toHaveAttribute('href', '/morning')
  })
})

describe('SettingsPage', () => {
  const SETTINGS = '/api/morning/settings'
  const off = () => today({ settings: { ...settings, nudge_morning: null, nudge_evening: null } })

  it('is two nudges and nothing else', async () => {
    show(<SettingsPage />, today())
    expect(await screen.findByRole('switch', { name: 'Morning nudge' })).toBeChecked()
    expect(screen.getByRole('switch', { name: 'Evening nudge' })).toBeChecked()
    expect(screen.getByLabelText('Morning nudge time')).toHaveValue('08:30')
    expect(screen.getByLabelText('Evening nudge time')).toHaveValue('21:00')
    expect(screen.getAllByRole('switch')).toHaveLength(2)
    expect(screen.queryByRole('button', { name: /Save/ })).not.toBeInTheDocument()
    expect(screen.queryByText(/work|peak|focus|buffer|tags|steps|wake/i)).not.toBeInTheDocument()
  })

  it('switches a nudge on with a sensible time, and off again, at once', async () => {
    let t = off()
    const { patch } = show(<SettingsPage />, () => t, {
      patch: (_path: string, body: unknown) => {
        t = today({ settings: { ...t.settings, ...(body as object) } })
      },
    })
    const morning = await screen.findByRole('switch', { name: 'Morning nudge' })
    expect(morning).not.toBeChecked()
    expect(screen.queryByLabelText('Morning nudge time')).not.toBeInTheDocument()
    await user().click(morning)
    await waitFor(() => expect(patch).toHaveBeenCalledWith(SETTINGS, { nudge_morning: '08:00' }))
    expect(await screen.findByLabelText('Morning nudge time')).toHaveValue('08:00')
    await user().click(screen.getByRole('switch', { name: 'Morning nudge' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith(SETTINGS, { nudge_morning: null }))
  })

  it('saves a new time when the person leaves the field', async () => {
    const { patch } = show(<SettingsPage />, today())
    const time = await screen.findByLabelText('Evening nudge time')
    await user().clear(time)
    await user().type(time, '20:15')
    expect(patch).not.toHaveBeenCalled()
    await user().tab()
    await waitFor(() => expect(patch).toHaveBeenCalledWith(SETTINGS, { nudge_evening: '20:15' }))
  })

  it('says which time zone the nudges use only when this device is somewhere else', async () => {
    const device = Intl.DateTimeFormat().resolvedOptions().timeZone
    const elsewhere = device === 'Pacific/Auckland' ? 'Europe/Vilnius' : 'Pacific/Auckland'
    const { patch } = show(<SettingsPage />, today({ settings: { ...settings, timezone: elsewhere } }))
    expect(await screen.findByText(`Nudge times are in ${elsewhere.replace('_', ' ')} time.`)).toBeInTheDocument()
    await user().click(screen.getByRole('button', { name: `Use ${device.replaceAll('_', ' ')}` }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith(SETTINGS, { timezone: device }))
  })

  it('says nothing about time zones when they match', async () => {
    const device = Intl.DateTimeFormat().resolvedOptions().timeZone
    show(<SettingsPage />, today({ settings: { ...settings, timezone: device } }))
    await screen.findByRole('switch', { name: 'Morning nudge' })
    expect(screen.queryByText(/Nudge times are in/)).not.toBeInTheDocument()
  })
})
