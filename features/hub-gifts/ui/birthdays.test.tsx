// The Birthdays tab, the person dialog, the settings and the Home widget. Synthetic people only.
import { ApiError, api, dismissToast } from '@homehub/sdk'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Suspense } from 'react'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import type { BirthdaysOut, PersonOut } from './api'
import { SAVE_ERROR } from './api'
import { NO_GROUPS } from './birthday-settings'
import BirthdaysPanel from './birthdays-panel'
import { GiftsApp } from './frame'
import { NOW, birthdaysOut, calendarOut, currentPath, mockApi, people, person, renderAt } from './testing'

const CALENDARS = '/api/gifts/calendars'
const BIRTHDAYS = '/api/gifts/birthdays'
const PEOPLE = '/api/gifts/people'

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

type Writes = Parameters<typeof mockApi>[1]

/** The Gifts page on the Birthdays tab. `state.data` is what the server answers; a test may change it. */
function showBirthdays(data: BirthdaysOut = birthdaysOut(), writes: Writes = {}, path = '/gifts?tab=birthdays') {
  const state = { data }
  const spies = mockApi({ [CALENDARS]: [calendarOut()], [BIRTHDAYS]: () => state.data }, writes)
  renderAt(path, [{ path: '/gifts/*', element: <GiftsApp /> }])
  return { ...spies, state }
}

/** The rows of a list of birthdays: its own items, not the facts listed inside each row. */
const rowsIn = (list: HTMLElement) => [...list.querySelectorAll<HTMLElement>(':scope > li')]
const rows = async () => rowsIn(await screen.findByRole('list', { name: 'Birthdays' }))
const rowOf = async (name: string) => (await rows()).find((row) => row.textContent?.startsWith(name))!
const tickOf = (name: string) => screen.getByRole('checkbox', { name: `Gift for ${name} bought` })
/** A person's star, whichever way it is: "Star Mila" or "Unstar Mila". */
const starOf = (name: string, inside: HTMLElement = document.body) =>
  within(inside).getByRole('button', { name: new RegExp(`^(Star|Unstar) ${name}$`) })
const toastBox = async (title: string) => (await screen.findByText(title)).closest<HTMLElement>('[data-toast]')!
/** The list as the server has it once one person's star is `starred`. */
const withStar = (id: number, starred: boolean, over: Partial<PersonOut> = {}) =>
  people().map((p) => (p.id === id ? { ...p, starred, ...over } : p))

async function choose(dialog: HTMLElement, field: string, option: string) {
  const u = user()
  await u.click(within(dialog).getByRole('combobox', { name: field }))
  await u.click(await screen.findByRole('option', { name: option }))
}

describe('Gifts page tabs', () => {
  it('opens on Calendars, and keeps the Birthdays tab in the address', async () => {
    showBirthdays(birthdaysOut(), {}, '/gifts')
    expect(await screen.findByRole('link', { name: /Advent for Alex/ })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Calendars' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('button', { name: 'New calendar' })).toHaveAttribute('data-variant', 'primary')
    expect(screen.queryByRole('list', { name: 'Birthdays' })).not.toBeInTheDocument()

    // The tab says how many gifts are to buy soon, in words for a screen reader.
    const tab = await screen.findByRole('tab', { name: 'Birthdays 2 to buy soon' })
    await user().click(tab)
    expect(await screen.findByRole('list', { name: 'Birthdays' })).toBeInTheDocument()
    expect(currentPath()).toBe('/gifts?tab=birthdays')
    expect(document.title).toBe('Birthdays · Gifts · Home Hub')
    // One primary per view: now it adds a person.
    const primaries = screen.getAllByRole('button').filter((b) => b.dataset.variant === 'primary')
    expect(primaries.map((b) => b.textContent)).toEqual(['Add person'])

    await user().click(screen.getByRole('tab', { name: 'Calendars' }))
    expect(currentPath()).toBe('/gifts')
    expect(document.title).toBe('Gifts · Home Hub')
  })

  it('opens the Birthdays tab straight from its address, and an unknown tab is Calendars', async () => {
    showBirthdays()
    expect(await screen.findByRole('tab', { name: /^Birthdays/ })).toHaveAttribute('aria-selected', 'true')
    expect(await screen.findByRole('list', { name: 'Birthdays' })).toBeInTheDocument()
  })

  it('shows no count on the tab when nothing is to buy soon', async () => {
    showBirthdays(birthdaysOut([person(1, 'Robin')]), {}, '/gifts?tab=nope')
    expect(await screen.findByRole('link', { name: /Advent for Alex/ })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Calendars' })).toHaveAttribute('aria-selected', 'true')
    await waitFor(() => expect(screen.getByRole('tab', { name: 'Birthdays' })).toBeInTheDocument())
  })
})

describe('Birthdays list', () => {
  it('lists everyone in the order the server gives, with when it is and what is known', async () => {
    showBirthdays()
    const list = await rows()
    expect(list.map((row) => row.dataset.person)).toEqual(['1', '2', '3', '4', '5'])

    // Passed with no gift bought: still on the list, amber, never red.
    const robin = list[0]!
    expect(within(robin).getByText('2 days ago')).toHaveAttribute('data-state', 'waiting')
    expect(robin).toHaveTextContent('Tue 1 Dec')
    expect(tickOf('Robin')).not.toBeChecked()

    // Today is marked on the row itself and in words.
    const mila = list[1]!
    expect(mila).toHaveAttribute('data-today', 'true')
    expect(within(mila).getByText('Today')).toHaveAttribute('data-state', 'waiting')
    expect(mila).toHaveTextContent('turns 9')
    expect(mila).toHaveTextContent('Brick set')
    // The star is a button on the row, pressed for a starred person, and named by what a tap does.
    expect(starOf('Mila', mila)).toHaveAccessibleName('Unstar Mila')
    expect(starOf('Mila', mila)).toHaveAttribute('aria-pressed', 'true')
    expect(starOf('Robin', robin)).toHaveAccessibleName('Star Robin')
    expect(starOf('Robin', robin)).toHaveAttribute('aria-pressed', 'false')
    // "Last time" is for the person's own dialog, not the row.
    expect(mila).not.toHaveTextContent('A kite')

    // Bought: ticked, and no amber.
    const sam = list[2]!
    expect(tickOf('Sam')).toBeChecked()
    expect(within(sam).getByText('in 12 days')).not.toHaveAttribute('data-state')
    expect(sam).toHaveTextContent('Friends')
    expect(sam).not.toHaveAttribute('data-today')

    // No gift planned: the date shows, with no box to tick.
    const kim = list[3]!
    expect(within(kim).queryByRole('checkbox')).not.toBeInTheDocument()
    expect(kim).toHaveTextContent('in 38 days')
    expect(kim).toHaveTextContent('Sun 10 Jan')
    expect(kim).not.toHaveTextContent('turns')

    // 29 February in a plain year: shown on the 28th, with the real day beside it.
    const ted = list[4]!
    expect(ted).toHaveTextContent('Sun 28 Feb (29 Feb)')
    expect(ted).toHaveTextContent('in 2 mo')
    expect(ted).toHaveTextContent('turns 83')

    expect(document.body.innerHTML).not.toMatch(/text-out|bg-out|ring-out|border-out/)
    expect(document.body).not.toHaveTextContent(/late|overdue|missed/i)
  })

  it('marks a birthday today that needs nothing more with a calm badge', async () => {
    showBirthdays(birthdaysOut([person(1, 'Robin', { birthday: { date: '2026-12-03', days: 0, bought: true } })]))
    const row = await rowOf('Robin')
    expect(within(row).getByText('Today')).toHaveAttribute('data-tone', 'accent')
    expect(row).toHaveAttribute('data-today', 'true')
  })

  it('filters by group and by the star', async () => {
    showBirthdays()
    await rows()
    const u = user()
    const names = async () => (await rows()).map((row) => row.dataset.person)
    const show = screen.getByRole('radiogroup', { name: 'Show' })
    expect(within(show).getByRole('radio', { name: 'All' })).toBeChecked()
    await u.click(within(show).getByRole('radio', { name: 'Family' }))
    expect(await names()).toEqual(['1', '2', '5'])
    await u.click(within(show).getByRole('radio', { name: 'Friends' }))
    expect(await names()).toEqual(['3'])
    await u.click(within(show).getByRole('radio', { name: 'Other' }))
    expect(await names()).toEqual(['4'])
    await u.click(within(show).getByRole('radio', { name: 'Starred' }))
    expect(await names()).toEqual(['2', '5'])
    await u.click(within(show).getByRole('radio', { name: 'All' }))
    expect(await names()).toHaveLength(5)
  })

  it('says so when a filter leaves nobody', async () => {
    showBirthdays(birthdaysOut([person(1, 'Robin')]))
    await rows()
    await user().click(screen.getByRole('radio', { name: 'Friends' }))
    expect(await screen.findByText('Nobody in Friends yet')).toBeInTheDocument()
    await user().click(screen.getByRole('radio', { name: 'Starred' }))
    expect(await screen.findByText('Nobody is starred yet')).toBeInTheDocument()
  })

  it('ticks a gift at once, on the year of the row', async () => {
    const view = showBirthdays()
    await rows()
    view.patch.mockImplementation(() => new Promise(() => {})) // the server has not answered yet
    const sam = tickOf('Sam')
    await user().click(sam)
    expect(sam).not.toBeChecked()
    expect(view.patch).toHaveBeenCalledWith(`${PEOPLE}/3/years/2026`, { bought: false })
  })

  it('moves on to the next birthday when a passed one is ticked, and Undo brings it back', async () => {
    const next = person(1, 'Robin', { birth_day: 1, birthday: { date: '2027-12-01', year: 2027, days: 363 } })
    // The server: a tick on 2026 closes that year, and the list then has Robin last; the untick undoes it.
    const view = showBirthdays(birthdaysOut(), {
      patch: (_path, body) => {
        const bought = (body as { bought?: boolean }).bought
        view.state.data = bought ? birthdaysOut([...people().slice(1), next]) : birthdaysOut()
        return bought ? next : people()[0]
      },
    })
    await rows()
    const u = user()
    await u.click(tickOf('Robin'))
    await waitFor(() => expect(view.patch).toHaveBeenCalledWith(`${PEOPLE}/1/years/2026`, { bought: true }))
    const toast = await screen.findByText('Gift for Robin bought')
    const box = toast.closest<HTMLElement>('[data-toast]')!
    expect(box).toHaveTextContent('The list now shows the 2027 birthday.')
    expect(await rowOf('Robin')).toHaveTextContent('in 12 mo')
    // Undo unticks the same year: 2026, not the one the row shows now.
    await u.click(within(box).getByRole('button', { name: 'Undo' }))
    await waitFor(() => expect(view.patch).toHaveBeenLastCalledWith(`${PEOPLE}/1/years/2026`, { bought: false }))
    expect(await screen.findByText('2 days ago')).toBeInTheDocument()
  })

  it('puts the tick back and says so when it cannot be saved', async () => {
    showBirthdays(birthdaysOut(), {
      patch: () => {
        throw new ApiError(500, 'boom')
      },
    })
    await rows()
    await user().click(tickOf('Robin'))
    expect(await screen.findByText(SAVE_ERROR)).toBeInTheDocument()
    expect(tickOf('Robin')).not.toBeChecked()
    expect(screen.queryByText('boom')).not.toBeInTheDocument()
  })

  it('stars a person with one tap, at once, without ticking or opening them', async () => {
    const view = showBirthdays()
    await rows()
    view.patch.mockImplementation(() => new Promise(() => {})) // the server has not answered yet
    const star = starOf('Robin')
    await user().click(star)
    expect(star).toHaveAttribute('aria-pressed', 'true')
    expect(star).toHaveAccessibleName('Unstar Robin')
    expect(star.closest('[data-star]')).toHaveAttribute('data-star', 'on')
    // One call, the person's own: the tick's year is not touched and nothing opens.
    expect(view.patch).toHaveBeenCalledTimes(1)
    expect(view.patch).toHaveBeenCalledWith(`${PEOPLE}/1`, { starred: true })
    expect(tickOf('Robin')).not.toBeChecked()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('takes a star off the same way, and keeps what the server answers', async () => {
    const view = showBirthdays(birthdaysOut(), {
      patch: () => {
        view.state.data = birthdaysOut(withStar(2, false))
        return view.state.data.people[1]
      },
    })
    await rows()
    await user().click(starOf('Mila'))
    await waitFor(() => expect(view.patch).toHaveBeenCalledWith(`${PEOPLE}/2`, { starred: false }))
    await waitFor(() => expect(view.get.mock.calls.filter(([path]) => path === BIRTHDAYS).length).toBeGreaterThan(1))
    expect(starOf('Mila')).toHaveAttribute('aria-pressed', 'false')
    expect(starOf('Mila').closest('[data-star]')).toHaveAttribute('data-star', 'off')
    // In the full list the row stays where it is, so there is nothing to say.
    expect(document.querySelector('[data-toast]')).not.toBeInTheDocument()
  })

  it('puts the star back and says so in a toast when it cannot be saved, and tries again from there', async () => {
    let down = true
    const view = showBirthdays(birthdaysOut(), {
      patch: () => {
        if (down) throw new ApiError(500, 'boom')
        view.state.data = birthdaysOut(withStar(1, true))
        return view.state.data.people[0]
      },
    })
    await rows()
    const u = user()
    await u.click(starOf('Robin'))
    const box = await toastBox("Couldn't star Robin")
    expect(box).toHaveTextContent('Check the connection.')
    expect(starOf('Robin')).toHaveAttribute('aria-pressed', 'false')
    expect(screen.queryByText('boom')).not.toBeInTheDocument()
    expect(document.body.innerHTML).not.toMatch(/text-out|bg-out|ring-out|border-out/)

    down = false
    await u.click(within(box).getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(starOf('Robin')).toHaveAttribute('aria-pressed', 'true'))
    expect(view.patch).toHaveBeenCalledTimes(2)
    expect(view.patch).toHaveBeenLastCalledWith(`${PEOPLE}/1`, { starred: true })
  })

  it('lets only the last of several quick taps count', async () => {
    const answers: ((p: PersonOut) => void)[] = []
    const view = showBirthdays()
    await rows()
    view.patch.mockImplementation(() => new Promise((resolve) => answers.push(resolve as (p: PersonOut) => void)) as never)
    const u = user()
    await u.click(starOf('Robin'))
    await u.click(starOf('Robin'))
    expect(view.patch.mock.calls.map(([, body]) => body)).toEqual([{ starred: true }, { starred: false }])
    expect(starOf('Robin')).toHaveAttribute('aria-pressed', 'false')
    // The first answer comes late: it must not put the star back on.
    await act(async () => answers[0]!({ ...people()[0]!, starred: true }))
    expect(starOf('Robin')).toHaveAttribute('aria-pressed', 'false')
    await act(async () => answers[1]!({ ...people()[0]!, starred: false }))
    expect(starOf('Robin')).toHaveAttribute('aria-pressed', 'false')
  })

  it('takes an unstarred person off the Starred filter, and Undo brings them back', async () => {
    const view = showBirthdays(birthdaysOut(), {
      patch: (_path, body) => {
        const { starred } = body as { starred: boolean }
        view.state.data = birthdaysOut(withStar(2, starred))
        return view.state.data.people[1]
      },
    })
    await rows()
    const u = user()
    const shown = async () => (await rows()).map((row) => row.dataset.person)
    await u.click(screen.getByRole('radio', { name: 'Starred' }))
    expect(await shown()).toEqual(['2', '5'])
    await u.click(starOf('Mila'))
    expect(await shown()).toEqual(['5'])
    const box = await toastBox('Mila unstarred')
    await u.click(within(box).getByRole('button', { name: 'Undo' }))
    await waitFor(() => expect(view.patch).toHaveBeenLastCalledWith(`${PEOPLE}/2`, { starred: true }))
    await waitFor(async () => expect(await shown()).toEqual(['2', '5']))
    expect(starOf('Mila')).toHaveAttribute('aria-pressed', 'true')
  })

  it('has an empty state that says what the list is for, with one primary in the view', async () => {
    showBirthdays(birthdaysOut([]))
    expect(await screen.findByText('No birthdays yet')).toBeInTheDocument()
    expect(screen.getByText('Add the people you buy a birthday gift for. Tick a gift when it is bought.')).toBeInTheDocument()
    const buttons = screen.getAllByRole('button', { name: 'Add person' })
    expect(buttons.map((b) => b.dataset.variant)).toEqual(['primary', 'secondary'])
    expect(screen.queryByRole('radiogroup', { name: 'Show' })).not.toBeInTheDocument()
    await user().click(buttons[1]!)
    expect(await screen.findByRole('dialog', { name: 'Add person' })).toBeInTheDocument()
  })

  it('says so when the birthdays cannot be loaded, and tries again', async () => {
    const get = vi.spyOn(api, 'get').mockRejectedValue(new ApiError(500, 'boom'))
    renderAt('/gifts?tab=birthdays', [{ path: '/gifts/*', element: <GiftsApp /> }])
    expect(await screen.findByText("Couldn't load the birthdays")).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add person' })).toBeDisabled()
    const calls = get.mock.calls.length
    await user().click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(calls))
    expect(document.body.innerHTML).not.toMatch(/text-out|bg-out|ring-out/)
  })
})

describe('Person dialog', () => {
  it('refuses an empty form on its fields, then adds the person and their gift', async () => {
    const created = person(9, 'Robin B.', { group: 'friends', birth_day: 5, birth_month: 3, birthday: { date: '2027-03-05', year: 2027, days: 92 } })
    const view = showBirthdays(birthdaysOut(), { post: () => created, patch: () => created })
    await rows()
    const u = user()
    await u.click(screen.getByRole('button', { name: 'Add person' }))
    const dialog = await screen.findByRole('dialog', { name: 'Add person' })
    const name = within(dialog).getByLabelText('Name')
    expect(name).toHaveFocus()

    await u.click(within(dialog).getByRole('button', { name: 'Add person' }))
    expect(within(dialog).getAllByRole('alert').map((a) => a.textContent)).toEqual(['Enter a name.', 'Pick the day.', 'Pick the month.'])
    expect(name).toHaveFocus()
    expect(view.post).not.toHaveBeenCalled()

    await u.type(name, 'Robin B.')
    expect(within(dialog).queryByText('Enter a name.')).not.toBeInTheDocument()
    await u.click(within(dialog).getByRole('radio', { name: 'Friends' }))
    await choose(dialog, 'Day', '5')
    await choose(dialog, 'Month', 'March')
    expect(within(dialog).queryAllByRole('alert')).toHaveLength(0)
    // The star sits beside the name and is off; the old "Starred" checkbox is gone.
    expect(starOf('Robin B.', dialog)).toHaveAttribute('aria-pressed', 'false')
    expect(name).toHaveAccessibleDescription('Star to show on Home 6 months ahead, not 30 days.')
    expect(within(dialog).queryByRole('checkbox', { name: 'Starred' })).not.toBeInTheDocument()
    expect(within(dialog).getByRole('checkbox', { name: 'Plan a gift' })).toBeChecked()
    await u.type(within(dialog).getByLabelText('Gift for the next birthday'), 'A plant')
    await u.type(within(dialog).getByLabelText('Ideas'), 'Likes ferns')
    await u.click(within(dialog).getByRole('button', { name: 'Add person' }))

    await waitFor(() =>
      expect(view.post).toHaveBeenCalledWith(PEOPLE, {
        name: 'Robin B.',
        group: 'friends',
        birth_day: 5,
        birth_month: 3,
        birth_year: null,
        starred: false,
        gift_on: true,
        ideas: 'Likes ferns',
      }),
    )
    // The gift goes on the year of the birthday the server says the row is about.
    await waitFor(() => expect(view.patch).toHaveBeenCalledWith(`${PEOPLE}/9/years/2027`, { gift: 'A plant' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    // The longest walk through the form, and the first to open a Select: on a busy machine it runs past
    // the default 5 seconds.
  }, 15_000)

  it('stars a new person before they are saved, and sends the star with the rest', async () => {
    const created = person(9, 'Kit', { starred: true })
    const view = showBirthdays(birthdaysOut(), { post: () => created })
    await rows()
    const u = user()
    await u.click(screen.getByRole('button', { name: 'Add person' }))
    const dialog = await screen.findByRole('dialog', { name: 'Add person' })
    // Nobody to name yet.
    const star = within(dialog).getByRole('button', { name: 'Star this person' })
    await u.click(star)
    expect(star).toHaveAttribute('aria-pressed', 'true')
    expect(within(dialog).getByLabelText('Name')).toHaveAccessibleDescription('Starred: on Home 6 months ahead, not 30 days.')
    await u.type(within(dialog).getByLabelText('Name'), 'Kit')
    expect(star).toHaveAccessibleName('Unstar Kit')
    await choose(dialog, 'Day', '20')
    await choose(dialog, 'Month', 'December')
    // Nothing is sent until the form is.
    expect(view.post).not.toHaveBeenCalled()
    expect(view.patch).not.toHaveBeenCalled()
    await u.click(within(dialog).getByRole('button', { name: 'Add person' }))
    await waitFor(() => expect(view.post).toHaveBeenCalledWith(PEOPLE, expect.objectContaining({ name: 'Kit', starred: true })))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('checks the day against its month, and a 29 February against the year', async () => {
    const view = showBirthdays()
    await rows()
    const u = user()
    await u.click(screen.getByRole('button', { name: 'Add person' }))
    const dialog = await screen.findByRole('dialog', { name: 'Add person' })
    await u.type(within(dialog).getByLabelText('Name'), 'Robin')
    await choose(dialog, 'Day', '31')
    await choose(dialog, 'Month', 'April')
    await u.click(within(dialog).getByRole('button', { name: 'Add person' }))
    expect(within(dialog).getByRole('alert')).toHaveTextContent('April has 30 days.')
    expect(within(dialog).getByRole('combobox', { name: 'Day' })).toHaveFocus()

    await choose(dialog, 'Day', '29')
    await choose(dialog, 'Month', 'February')
    await u.type(within(dialog).getByLabelText('Year'), '1993')
    await u.click(within(dialog).getByRole('button', { name: 'Add person' }))
    expect(within(dialog).getByRole('alert')).toHaveTextContent('1993 had no 29 February.')
    expect(within(dialog).getByLabelText('Year')).toHaveFocus()
    expect(view.post).not.toHaveBeenCalled()
  })

  it('saves and stays open for the next person, in the same group', async () => {
    const created = person(9, 'Kit', { group: 'friends' })
    const view = showBirthdays(birthdaysOut(), { post: () => created })
    await rows()
    const u = user()
    await u.click(screen.getByRole('button', { name: 'Add person' }))
    const dialog = await screen.findByRole('dialog', { name: 'Add person' })
    await u.type(within(dialog).getByLabelText('Name'), 'Kit')
    await u.click(within(dialog).getByRole('radio', { name: 'Friends' }))
    await choose(dialog, 'Day', '20')
    await choose(dialog, 'Month', 'December')
    await u.click(within(dialog).getByRole('button', { name: 'Save and add another' }))
    await waitFor(() => expect(view.post).toHaveBeenCalledTimes(1))
    expect(await screen.findByText('Kit added')).toBeInTheDocument()
    // No gift was typed, so no year row is written.
    expect(view.patch).not.toHaveBeenCalled()
    expect(screen.getByRole('dialog', { name: 'Add person' })).toBeInTheDocument()
    const name = within(dialog).getByLabelText('Name')
    await waitFor(() => expect(name).toHaveValue(''))
    expect(name).toHaveFocus()
    expect(within(dialog).getByRole('radio', { name: 'Friends' })).toBeChecked()
    expect(within(dialog).getByRole('combobox', { name: 'Day' })).toHaveTextContent('Day')
  })

  it('opens a person with what is known, "Last time" included, and sends only what changed', async () => {
    const mila = people()[1]!
    const saved: PersonOut = { ...mila, starred: false }
    const view = showBirthdays(birthdaysOut(), { patch: () => saved })
    await rows()
    const u = user()
    await u.click(screen.getByRole('button', { name: 'Edit Mila' }))
    const dialog = await screen.findByRole('dialog', { name: 'Mila' })
    // Not into the filled Name field: a phone would raise its keyboard just to look.
    expect(dialog).toHaveFocus()
    expect(within(dialog).getByLabelText('Name')).toHaveValue('Mila')
    expect(within(dialog).getByRole('combobox', { name: 'Day' })).toHaveTextContent('3')
    expect(within(dialog).getByRole('combobox', { name: 'Month' })).toHaveTextContent('December')
    expect(within(dialog).getByLabelText('Year')).toHaveValue('2017')
    const gift = within(dialog).getByLabelText('Gift for 3 Dec 2026')
    expect(gift).toHaveValue('Brick set')
    expect(gift).toHaveAccessibleDescription(expect.stringContaining('Last time: A kite (2025)'))
    expect(within(dialog).getByLabelText('Ideas')).toHaveValue('Likes dinosaurs')
    expect(within(dialog).queryByRole('button', { name: 'Save and add another' })).not.toBeInTheDocument()

    // In the dialog the star is part of the form: it goes with Save, not before.
    const star = starOf('Mila', dialog)
    expect(star).toHaveAttribute('aria-pressed', 'true')
    await u.click(star)
    expect(star).toHaveAttribute('aria-pressed', 'false')
    expect(view.patch).not.toHaveBeenCalled()
    await u.clear(gift)
    await u.type(gift, 'Dinosaur  book')
    await u.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(view.patch).toHaveBeenCalledWith(`${PEOPLE}/2`, { starred: false }))
    await waitFor(() => expect(view.patch).toHaveBeenCalledWith(`${PEOPLE}/2/years/2026`, { gift: 'Dinosaur book' }))
    expect(view.patch).toHaveBeenCalledTimes(2)
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('closes without a call when nothing changed', async () => {
    const view = showBirthdays()
    await rows()
    await user().click(screen.getByRole('button', { name: 'Edit Sam' }))
    const dialog = await screen.findByRole('dialog', { name: 'Sam' })
    await user().click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(view.patch).not.toHaveBeenCalled()
  })

  it('hides the gift field when no gift is planned, and leaves the year row alone', async () => {
    const kim = people()[3]!
    const view = showBirthdays(birthdaysOut(), { patch: () => ({ ...kim, name: 'Kim L.' }) })
    await rows()
    const u = user()
    await u.click(screen.getByRole('button', { name: 'Edit Kim' }))
    const dialog = await screen.findByRole('dialog', { name: 'Kim' })
    expect(within(dialog).getByRole('checkbox', { name: 'Plan a gift' })).not.toBeChecked()
    expect(within(dialog).queryByLabelText(/^Gift for/)).not.toBeInTheDocument()
    await u.type(within(dialog).getByLabelText('Name'), ' L.')
    await u.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(view.patch).toHaveBeenCalledWith(`${PEOPLE}/4`, { name: 'Kim L.' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(view.patch).toHaveBeenCalledTimes(1)
  })

  it('keeps the form and says so when saving fails', async () => {
    showBirthdays(birthdaysOut(), {
      patch: () => {
        throw new ApiError(500, 'boom')
      },
    })
    await rows()
    const u = user()
    await u.click(screen.getByRole('button', { name: 'Edit Sam' }))
    const dialog = await screen.findByRole('dialog', { name: 'Sam' })
    await u.type(within(dialog).getByLabelText('Name'), 'my')
    await u.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(await within(dialog).findByText(SAVE_ERROR)).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Name')).toHaveValue('Sammy')
    expect(screen.queryByText('boom')).not.toBeInTheDocument()
  })

  it('asks before deleting a person, and says what goes with them', async () => {
    const view = showBirthdays()
    await rows()
    const u = user()
    await u.click(screen.getByRole('button', { name: 'Edit Sam' }))
    const dialog = await screen.findByRole('dialog', { name: 'Sam' })
    await u.click(within(dialog).getByRole('button', { name: 'Delete person' }))
    const ask = await screen.findByRole('alertdialog', { name: 'Delete Sam?' })
    expect(ask).toHaveAccessibleDescription('This deletes Sam with the ideas note and every year of gifts. It cannot be undone.')
    // The harmless answer has the focus, and it changes nothing.
    await waitFor(() => expect(within(ask).getByRole('button', { name: 'Keep' })).toHaveFocus())
    await u.click(within(ask).getByRole('button', { name: 'Keep' }))
    expect(view.del).not.toHaveBeenCalled()
    expect(screen.getByRole('dialog', { name: 'Sam' })).toBeInTheDocument()

    await u.click(within(dialog).getByRole('button', { name: 'Delete person' }))
    const again = await screen.findByRole('alertdialog', { name: 'Delete Sam?' })
    const confirm = within(again).getByRole('button', { name: 'Delete for good' })
    expect(confirm).toHaveAttribute('data-variant', 'danger')
    view.state.data = birthdaysOut(people().filter((p) => p.id !== 3))
    await u.click(confirm)
    await waitFor(() => expect(view.del).toHaveBeenCalledWith(`${PEOPLE}/3`))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(await screen.findByText('Sam deleted')).toBeInTheDocument()
    await waitFor(async () => expect(await rows()).toHaveLength(4))
  })
})

describe('Birthday settings', () => {
  it('shows the windows and the groups on Home, and saves only what changed', async () => {
    const view = showBirthdays()
    await rows()
    const u = user()
    await u.click(screen.getByRole('button', { name: 'Settings' }))
    const dialog = await screen.findByRole('dialog', { name: 'Birthday settings' })
    expect(dialog).toHaveAccessibleDescription('What the Upcoming birthdays widget on Home shows.')
    expect(within(dialog).getByRole('combobox', { name: 'Show a birthday' })).toHaveTextContent('30 days ahead')
    expect(within(dialog).getByRole('combobox', { name: 'Show a starred person' })).toHaveTextContent('6 months ahead')
    const groups = within(dialog).getByRole('group', { name: 'Groups on Home' })
    expect(within(groups).getAllByRole('button', { pressed: true }).map((b) => b.textContent)).toEqual(['Family', 'Friends', 'Other'])

    await choose(dialog, 'Show a birthday', '2 months ahead')
    await u.click(within(groups).getByRole('button', { name: 'Other' }))
    await u.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() =>
      expect(view.patch).toHaveBeenCalledWith(`${BIRTHDAYS}/settings`, { window_days: 60, home_groups: ['family', 'friends'] }),
    )
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('wants at least one group, and closes without a call when nothing changed', async () => {
    const view = showBirthdays(birthdaysOut(people(), { settings: { ...birthdaysOut().settings, home_groups: ['family'] } }))
    await rows()
    const u = user()
    await u.click(screen.getByRole('button', { name: 'Settings' }))
    const dialog = await screen.findByRole('dialog', { name: 'Birthday settings' })
    await u.click(within(dialog).getByRole('button', { name: 'Family' }))
    await u.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(within(dialog).getByRole('alert')).toHaveTextContent(NO_GROUPS)
    expect(view.patch).not.toHaveBeenCalled()
    await u.click(within(dialog).getByRole('button', { name: 'Family' }))
    expect(within(dialog).queryByRole('alert')).not.toBeInTheDocument()
    await u.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(view.patch).not.toHaveBeenCalled()
  })
})

describe('Upcoming birthdays widget', () => {
  const panel = (
    <Suspense fallback={null}>
      <BirthdaysPanel />
    </Suspense>
  )

  /** `state.data` is what the server answers; a test may change it. */
  function showWidget(data: BirthdaysOut, writes: Writes = {}) {
    const state = { data }
    const spies = mockApi({ [BIRTHDAYS]: () => state.data }, writes)
    renderAt('/', [{ path: '/', element: panel }])
    return { ...spies, state }
  }

  it('shows the birthdays inside the Home window, each with its tick, and no edit button', async () => {
    showWidget(birthdaysOut())
    const list = await screen.findByRole('list', { name: 'Upcoming birthdays' })
    const items = rowsIn(list)
    // Kim is outside the window (`on_home` is the server's word).
    expect(items.map((item) => item.dataset.person)).toEqual(['1', '2', '3', '5'])
    expect(items[1]).toHaveAttribute('data-today', 'true')
    expect(items[1]).toHaveTextContent('Thu 3 Dec')
    expect(items[1]).toHaveTextContent('turns 9')
    // Home keeps a row short: no group, no gift text.
    expect(items[1]).not.toHaveTextContent('Brick set')
    expect(items[1]).not.toHaveTextContent('Family')
    expect(within(list).queryByRole('button', { name: /^Edit/ })).not.toBeInTheDocument()
    expect(within(list).getAllByRole('checkbox')).toHaveLength(4)
    // Every row has its star, filled for the starred.
    const stars = within(list).getAllByRole('button', { name: /^(Star|Unstar) / })
    expect(stars.map((star) => `${star.getAttribute('aria-label')}: ${star.getAttribute('aria-pressed')}`)).toEqual([
      'Star Robin: false',
      'Unstar Mila: true',
      'Star Sam: false',
      'Unstar Grandpa Ted: true',
    ])
    // One person is not shown, so the list is one tap away.
    expect(screen.getByRole('link', { name: 'Show all' })).toHaveAttribute('href', '/gifts?tab=birthdays')
    expect(document.body.innerHTML).not.toMatch(/text-out|bg-out|ring-out/)
  })

  it('ticks from Home with the same call as the list', async () => {
    const { patch } = showWidget(birthdaysOut(), { patch: () => ({ ...people()[0]!, birthday: { ...people()[0]!.birthday, bought: true, due: false } }) })
    await screen.findByRole('list', { name: 'Upcoming birthdays' })
    await user().click(screen.getByRole('checkbox', { name: 'Gift for Robin bought' }))
    await waitFor(() => expect(patch).toHaveBeenCalledWith(`${PEOPLE}/1/years/2026`, { bought: true }))
  })

  it('stars from Home with the same call as the list, and the row stays', async () => {
    const view = showWidget(birthdaysOut(), {
      patch: () => {
        view.state.data = birthdaysOut(withStar(1, true))
        return view.state.data.people[0]
      },
    })
    const list = await screen.findByRole('list', { name: 'Upcoming birthdays' })
    await user().click(starOf('Robin', list))
    expect(starOf('Robin', list)).toHaveAttribute('aria-pressed', 'true')
    await waitFor(() => expect(view.patch).toHaveBeenCalledWith(`${PEOPLE}/1`, { starred: true }))
    expect(view.patch).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('checkbox', { name: 'Gift for Robin bought' })).not.toBeChecked()
    await waitFor(() => expect(view.get.mock.calls.length).toBeGreaterThan(1))
    expect(rowsIn(list)).toHaveLength(4)
    expect(document.querySelector('[data-toast]')).not.toBeInTheDocument()
  })

  it('says so when a star taken off takes the person off Home, and Undo brings them back', async () => {
    // Grandpa Ted is 87 days away: on Home only because of his star.
    const view = showWidget(birthdaysOut(), {
      patch: (_path, body) => {
        const { starred } = body as { starred: boolean }
        view.state.data = birthdaysOut(withStar(5, starred, { on_home: starred }))
        return view.state.data.people[4]
      },
    })
    const list = await screen.findByRole('list', { name: 'Upcoming birthdays' })
    const shown = () => rowsIn(list).map((row) => row.dataset.person)
    const u = user()
    await u.click(starOf('Grandpa Ted', list))
    await waitFor(() => expect(shown()).toEqual(['1', '2', '3']))
    const box = await toastBox('Grandpa Ted unstarred')
    await u.click(within(box).getByRole('button', { name: 'Undo' }))
    await waitFor(() => expect(view.patch).toHaveBeenLastCalledWith(`${PEOPLE}/5`, { starred: true }))
    await waitFor(() => expect(shown()).toEqual(['1', '2', '3', '5']))
  })

  it('shows four rows at most', async () => {
    const many = [1, 2, 3, 4, 5, 6].map((id) => person(id, `Person ${id}`, { birthday: { days: id } }))
    showWidget(birthdaysOut(many))
    const list = await screen.findByRole('list', { name: 'Upcoming birthdays' })
    expect(rowsIn(list)).toHaveLength(4)
    expect(screen.getByRole('link', { name: 'Show all' })).toBeInTheDocument()
  })

  it('has no Show all when the widget already shows everyone', async () => {
    showWidget(birthdaysOut([person(1, 'Robin')]))
    await screen.findByRole('list', { name: 'Upcoming birthdays' })
    expect(screen.queryByRole('link', { name: 'Show all' })).not.toBeInTheDocument()
  })

  it('says the real window when nothing is coming, and offers to add people', async () => {
    showWidget(birthdaysOut([], { settings: { ...birthdaysOut().settings, window_days: 45 } }))
    expect(await screen.findByText('No birthdays in the next 45 days')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Add people' })).toHaveAttribute('href', '/gifts?tab=birthdays')
  })

  it('points to the list when people exist but none is in the window', async () => {
    showWidget(birthdaysOut([person(4, 'Kim', { on_home: false, birthday: { days: 200 } })]))
    expect(await screen.findByText('No birthdays in the next 30 days')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Show all' })).toHaveAttribute('href', '/gifts?tab=birthdays')
    expect(screen.queryByRole('link', { name: 'Add people' })).not.toBeInTheDocument()
  })

  it('offers to try again when the birthdays cannot be loaded', async () => {
    const get = vi.spyOn(api, 'get').mockRejectedValue(new ApiError(500, 'boom'))
    renderAt('/', [{ path: '/', element: panel }])
    expect(await screen.findByText("Couldn't load birthdays")).toBeInTheDocument()
    const calls = get.mock.calls.length
    await user().click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(get.mock.calls.length).toBeGreaterThan(calls))
  })
})
