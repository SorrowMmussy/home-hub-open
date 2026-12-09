// The morning: one screen, one required answer. Rendered inside Today, where it lives.
import { ApiError } from '@homehub/sdk'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Today } from './api'
import { DATE, NOW, currentPath, draftKey, mit, mockApi, pickedDay, renderAt, suggestion, today } from './testing'
import { TodayPage } from './today'

const TODAY = '/api/morning/today'
const PLAN = `/api/morning/days/${DATE}/plan`

beforeEach(() => vi.useFakeTimers({ toFake: ['Date'], now: NOW }))
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

const user = () => userEvent.setup({ advanceTimers: vi.advanceTimersByTime })

function show(t: Today | (() => Today), writes = {}, path = '/morning') {
  const spies = mockApi({ [TODAY]: typeof t === 'function' ? t : () => t }, writes)
  renderAt(path, [
    { path: '/morning', element: <TodayPage /> },
    { path: '/morning/plan', element: <TodayPage plan /> },
  ])
  return spies
}

const oneThing = () => screen.findByRole('textbox', { name: 'Today’s one thing' })
const withPicks = () =>
  today({
    suggestions: [
      suggestion(7, 'Finish the report', 'yesterday'),
      suggestion(8, 'Call the bank'),
      suggestion(9, 'Fill in the form'),
      suggestion(10, 'Pick up the parcel'),
    ],
  })

describe('the one-screen morning', () => {
  it('asks one question, with the cursor in the field, and nothing else is required', async () => {
    show(today())
    expect(await screen.findByRole('heading', { name: 'What’s today’s one thing?' })).toBeInTheDocument()
    expect(await oneThing()).toHaveFocus()
    // No steps, no check-in, no estimates, no time blocks.
    expect(screen.queryByText(/Step \d of/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Next|Skip|Back/ })).not.toBeInTheDocument()
    expect(screen.queryByText(/estimate|sleep|energy|mood|priorit/i)).not.toBeInTheDocument()
    expect(screen.queryByRole('spinbutton')).not.toBeInTheDocument()
  })

  it('type it, press Enter, done: one request', async () => {
    let t = today()
    const { put } = show(() => t, {
      put: () => {
        t = today({ day: pickedDay({ when: null }), mits: [mit(1, { title: 'Write the report' })], showed_up: { month: 1, total: 1 } })
        return t
      },
    })
    await user().type(await oneThing(), 'Write the report{Enter}')
    await waitFor(() => expect(put).toHaveBeenCalledWith(PLAN, { highlight: { title: 'Write the report' }, extras: [], when: null }))
    expect(put).toHaveBeenCalledTimes(1)
    // The same place now shows the day: the one thing in big type with its tick.
    expect(await screen.findByRole('checkbox', { name: 'Done: Write the report' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'What’s today’s one thing?' })).not.toBeInTheDocument()
    expect(screen.getByText('Showed up 1 day this month')).toBeInTheDocument()
  })

  it('says what is missing instead of a dead button', async () => {
    const { put } = show(today())
    await oneThing()
    const start = screen.getByRole('button', { name: 'Start the day' })
    expect(start).toBeEnabled()
    await user().click(start)
    expect(await screen.findByRole('alert')).toHaveTextContent('Write one thing to go on.')
    expect(await oneThing()).toHaveFocus()
    expect(put).not.toHaveBeenCalled()
    await user().type(await oneThing(), 'A')
    expect(screen.queryByText('Write one thing to go on.')).not.toBeInTheDocument()
  })

  it('offers yesterday’s unfinished things and the inbox as one-tap picks', async () => {
    const { put } = show(withPicks())
    const yesterday = await screen.findByRole('group', { name: 'From yesterday' })
    const inbox = screen.getByRole('group', { name: 'From your inbox' })
    await user().click(within(yesterday).getByRole('button', { name: 'Finish the report' }))
    expect(await oneThing()).toHaveValue('Finish the report')
    expect(within(yesterday).getByRole('button', { name: 'Finish the report' })).toHaveAttribute('aria-pressed', 'true')
    // The next taps are extras; with three picked the rest waits, and says why.
    await user().click(within(inbox).getByRole('button', { name: 'Call the bank' }))
    await user().click(within(inbox).getByRole('button', { name: 'Fill in the form' }))
    expect(screen.getByRole('textbox', { name: 'Second thing for today' })).toHaveValue('Call the bank')
    expect(screen.getByRole('textbox', { name: 'Third thing for today' })).toHaveValue('Fill in the form')
    const parcel = within(inbox).getByRole('button', { name: 'Pick up the parcel' })
    expect(parcel).toHaveAttribute('aria-disabled', 'true')
    expect(parcel).toHaveAccessibleDescription('Three things is the most for one day.')
    expect(screen.queryByRole('button', { name: 'Add another' })).not.toBeInTheDocument()
    // A second tap takes one out again.
    await user().click(within(inbox).getByRole('button', { name: 'Fill in the form' }))
    expect(screen.queryByRole('textbox', { name: 'Third thing for today' })).not.toBeInTheDocument()

    await user().click(screen.getByRole('button', { name: 'Start the day' }))
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith(PLAN, {
        highlight: { item_id: 7, title: 'Finish the report' },
        extras: [{ item_id: 8, title: 'Call the bank' }],
        when: null,
      }),
    )
  })

  it('keeps the extras folded away until asked, two at most', async () => {
    const { put } = show(today())
    await user().type(await oneThing(), 'Main thing')
    expect(screen.queryByRole('textbox', { name: 'Second thing for today' })).not.toBeInTheDocument()
    await user().click(screen.getByRole('button', { name: 'Add another' }))
    const second = screen.getByRole('textbox', { name: 'Second thing for today' })
    await waitFor(() => expect(second).toHaveFocus())
    await user().type(second, 'Small one')
    await user().click(screen.getByRole('button', { name: 'Add another' }))
    await user().type(screen.getByRole('textbox', { name: 'Third thing for today' }), 'Another')
    expect(screen.queryByRole('button', { name: 'Add another' })).not.toBeInTheDocument()
    await user().click(screen.getByRole('button', { name: 'Remove Small one' }))
    expect(screen.getByRole('textbox', { name: 'Second thing for today' })).toHaveValue('Another')
    await user().click(screen.getByRole('button', { name: 'Start the day' }))
    await waitFor(() => expect(put).toHaveBeenCalledWith(PLAN, { highlight: { title: 'Main thing' }, extras: [{ title: 'Another' }], when: null }))
  })

  it('takes "when" as one tap', async () => {
    const { put } = show(today())
    await user().type(await oneThing(), 'Main thing')
    const picks = screen.getByRole('radiogroup', { name: 'When?' })
    expect(within(picks).getAllByRole('radio').map((chip) => chip.textContent)).toEqual(['Morning', 'After lunch', 'Evening', 'Other'])
    // No field to fill in until the person asks for one.
    expect(screen.queryByRole('textbox', { name: 'When, in your own words' })).not.toBeInTheDocument()
    await user().click(within(picks).getByRole('radio', { name: 'After lunch' }))
    await user().click(screen.getByRole('button', { name: 'Start the day' }))
    await waitFor(() => expect(put).toHaveBeenCalledWith(PLAN, { highlight: { title: 'Main thing' }, extras: [], when: 'After lunch' }))
  })

  it('takes "when" in the person’s own words after "Other", and a second tap takes it away', async () => {
    const { put } = show(today())
    await user().type(await oneThing(), 'Main thing')
    await user().click(screen.getByRole('radio', { name: 'Other' }))
    const own = screen.getByRole('textbox', { name: 'When, in your own words' })
    expect(own).toHaveFocus()
    await user().type(own, '9:00, at my desk')
    await user().click(screen.getByRole('button', { name: 'Start the day' }))
    await waitFor(() => expect(put).toHaveBeenCalledWith(PLAN, { highlight: { title: 'Main thing' }, extras: [], when: '9:00, at my desk' }))
    await user().click(screen.getByRole('radio', { name: 'Other' }))
    expect(screen.queryByRole('textbox', { name: 'When, in your own words' })).not.toBeInTheDocument()
    await user().click(screen.getByRole('button', { name: 'Start the day' }))
    await waitFor(() => expect(put).toHaveBeenLastCalledWith(PLAN, { highlight: { title: 'Main thing' }, extras: [], when: null }))
  })

  it('shows a saved "when" again: a chip as a chip, own words in the field', async () => {
    const day = { mits: [mit(1, { title: 'Write report' })] }
    const first = show(today({ ...day, day: pickedDay({ when: 'Evening' }) }), {}, '/morning/plan')
    expect(await screen.findByRole('radio', { name: 'Evening' })).toHaveAttribute('aria-checked', 'true')
    expect(screen.queryByRole('textbox', { name: 'When, in your own words' })).not.toBeInTheDocument()
    first.get.mockRestore()
    document.body.innerHTML = ''
    show(today({ ...day, day: pickedDay({ when: '9:00, at my desk' }) }), {}, '/morning/plan')
    expect(await screen.findByRole('textbox', { name: 'When, in your own words' })).toHaveValue('9:00, at my desk')
    expect(screen.getByRole('radio', { name: 'Other' })).toHaveAttribute('aria-checked', 'true')
    // Opening the form to change the plan keeps the cursor on the one thing.
    expect(screen.getByRole('textbox', { name: 'When, in your own words' })).not.toHaveFocus()
  })

  it('keeps what was typed when the save fails, with the reason in plain words', async () => {
    const { put } = show(today(), {
      put: () => {
        const detail = 'Three is the max for one day. The rest stays in the inbox.'
        throw new ApiError(409, detail, detail)
      },
    })
    await user().type(await oneThing(), 'Write the report{Enter}')
    expect(await screen.findByText('Three things is the most for one day. The rest stays in your inbox.')).toBeInTheDocument()
    expect(await oneThing()).toHaveValue('Write the report')
    expect(put).toHaveBeenCalledTimes(1)
  })

  it('keeps a half-typed one thing for the person until it is saved', async () => {
    const first = show(today())
    await user().type(await oneThing(), 'Half typed')
    expect(localStorage.getItem(draftKey(`one-thing:${DATE}`))).toBe('Half typed')
    first.get.mockRestore()
    document.body.innerHTML = ''
    const { put } = show(today())
    expect(await oneThing()).toHaveValue('Half typed')
    await user().click(screen.getByRole('button', { name: 'Start the day' }))
    await waitFor(() => expect(put).toHaveBeenCalled())
    await waitFor(() => expect(localStorage.getItem(draftKey(`one-thing:${DATE}`))).toBeNull())
  })

  it('changes a saved plan in the same form, and Cancel leaves it alone', async () => {
    const t = today({ day: pickedDay(), mits: [mit(1, { title: 'Write the report' }), mit(2, { title: 'Call Robin' })] })
    const { put } = show(t)
    await user().click(await screen.findByRole('button', { name: 'Change' }))
    expect(await oneThing()).toHaveValue('Write the report')
    expect(screen.getByRole('textbox', { name: 'Second thing for today' })).toHaveValue('Call Robin')
    expect(screen.getByRole('radio', { name: 'After lunch' })).toHaveAttribute('aria-checked', 'true')
    await user().click(screen.getByRole('button', { name: 'Cancel' }))
    expect(await screen.findByRole('checkbox', { name: 'Done: Write the report' })).toBeInTheDocument()
    expect(put).not.toHaveBeenCalled()

    await user().click(screen.getByRole('button', { name: 'Change' }))
    const box = await oneThing()
    await user().clear(box)
    await user().type(box, 'Write the short report')
    await user().click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith(PLAN, {
        highlight: { item_id: 101, title: 'Write the short report' },
        extras: [{ item_id: 102, title: 'Call Robin' }],
        when: 'After lunch',
      }),
    )
  })

  it('opens the form straight away at /morning/plan and goes back to Today after saving', async () => {
    const t = today({ day: pickedDay(), mits: [mit(1, { title: 'Write the report' })] })
    show(t, {}, '/morning/plan')
    expect(await oneThing()).toHaveValue('Write the report')
    await user().click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(currentPath()).toBe('/morning'))
  })
})
