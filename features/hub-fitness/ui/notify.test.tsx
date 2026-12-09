// Profile › Notifications and remembered swaps: every change optimistic with
// rollback, the full address never shown back and never in the group card, the
// same parts of the email row in every state (e2e measures the height), the owner's approvals.
import { ApiError, api, userStorage } from '@homehub/sdk'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { FAMILY_KEY, GroupCard } from './group'
import { NotifyCard, TIMES, channelWords, notifyError, zoneWords } from './notify'
import { fitnessApi, fx, mockGet, renderFitness, renderUi } from './testing'
import type { EmailState, Notify, NotifyEmail, OwnPrice } from './types'

const NOW = new Date('2026-11-30T07:30:00Z')
const linked: Notify = { ...fx.notify, telegram: { linked: true, can_dm: true } }
const SCREEN: Record<EmailState, string> = { none: 'none', asked: 'waiting for approval', approved: 'enter the code', active: 'active', stopped: 'stopped' }

function withEmail(state: EmailState, n: Notify = linked): Notify {
  return { ...n, email: { state, label: SCREEN[state], masked: state === 'none' ? null : 'a•••@e•••.com' } }
}

const emailOn: NotifyEmail = { ...fx.notifyEmail, available: true }

function deferred<T>() {
  let resolve!: (v: T) => void
  let reject!: (e: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

/** The server's state: a write in a test changes it, so the refetch after it reads the new one. */
const server: { n: Notify; email: NotifyEmail } = { n: fx.notify, email: emailOn }

function answer(n: Notify, email: NotifyEmail = emailOn) {
  server.n = n
  server.email = { ...email, ...n.email }
  return mockGet({ '/api/fitness/notify': () => server.n, '/api/fitness/notify/email': () => server.email })
}

function serverEmail(e: Notify['email']) {
  server.n = { ...server.n, email: e }
  server.email = { ...server.email, ...e }
  return e
}

// design v2: the kit Select is a Radix select; it uses pointer capture, which jsdom does not have.
beforeAll(() => {
  Element.prototype.hasPointerCapture = () => false
  Element.prototype.setPointerCapture = () => {}
  Element.prototype.releasePointerCapture = () => {}
})

/** design v2: opens a kit Select by its label and picks the option by its name. */
async function pick(scope: HTMLElement, label: string, option: string) {
  await userEvent.click(within(scope).getByRole('combobox', { name: label }))
  await userEvent.click(await screen.findByRole('option', { name: option }))
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(NOW)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  userStorage('fitness').remove(FAMILY_KEY)
})

describe('words', () => {
  it('says the channel, the time and the zone in words', () => {
    expect(channelWords({ preview: 'off', preview_time: '18:00' })).toBe('Off')
    expect(channelWords({ preview: 'both', preview_time: '19:30' })).toBe('In Telegram and by email at 19:30')
    expect(zoneWords(null, 'Europe/Vilnius')).toBe('Vilnius time')
    expect(zoneWords('America/New_York', 'Europe/Vilnius')).toBe('New York time')
    expect(TIMES[0]).toBe('06:00')
    expect(TIMES.at(-1)).toBe('22:00')
    expect(TIMES).toHaveLength(65)
    expect(notifyError(new ApiError(422, 'x', { code: 'far_zone' }))).toBe('Only zones near Vilnius for now. Changed back.')
    expect(notifyError(new ApiError(500, 'x'))).toBe("Couldn't save. Changed back.")
  })
})

describe('the Notifications card', () => {
  it('sits on Profile above the Telegram group card', async () => {
    fitnessApi()
    renderFitness('/fitness/profile')
    const notify = await screen.findByTestId('card-notify')
    const group = screen.getByTestId('card-group')
    expect(notify.compareDocumentPosition(group) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(await within(notify).findByTestId('notify-channel')).toHaveTextContent('Off')
    expect(within(notify).getByText('Link your Telegram (below) to get it there.')).toBeInTheDocument()
    // Without Telegram the two Telegram switches are off and disabled.
    for (const s of within(notify).getAllByRole('switch')) expect(s).toBeDisabled()
  })

  it('a saved choice shows at once and comes back with its reason when the server refuses', async () => {
    answer(linked)
    const put = deferred<Notify>()
    const spy = vi.spyOn(api, 'put').mockReturnValue(put.promise as never)
    renderUi(NotifyCard)
    const card = await screen.findByTestId('card-notify')
    await userEvent.click(await within(card).findByRole('button', { name: 'Edit' }))
    const dialog = await screen.findByRole('dialog', { name: "Tomorrow's workout" })
    // Email needs a proved address: its two options are off.
    expect(within(dialog).getByRole('radio', { name: /^Email/ })).toBeDisabled()
    await userEvent.click(within(dialog).getByRole('radio', { name: 'Telegram' }))
    // design v2: open the kit Select and pick the option by role.
    await pick(dialog, 'At', '19:30')
    await pick(dialog, 'Time zone', 'Helsinki')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(spy).toHaveBeenCalledWith('/api/fitness/notify', { preview: 'telegram', preview_time: '19:30', tz: 'Europe/Helsinki' })
    // Before the server answers.
    expect(within(card).getByTestId('notify-channel')).toHaveTextContent('In Telegram at 19:30')
    expect(card).toHaveTextContent('Helsinki time')
    put.reject(new ApiError(422, 'far', { code: 'far_zone', message: 'Only zones near Vilnius for now' }))
    expect(await within(card).findByRole('alert')).toHaveTextContent('Only zones near Vilnius for now. Changed back.')
    expect(within(card).getByTestId('notify-channel')).toHaveTextContent('Off')
    expect(card).toHaveTextContent('Vilnius time')
    await waitFor(() => expect(within(card).getByRole('button', { name: 'Edit' })).toHaveFocus())
  })

  it('the Telegram switches are optimistic too', async () => {
    answer(linked)
    const put = deferred<Notify>()
    vi.spyOn(api, 'put').mockReturnValue(put.promise as never)
    renderUi(NotifyCard)
    const recap = await screen.findByRole('switch', { name: /Monday recap/ })
    await userEvent.click(recap)
    expect(recap).toBeChecked()
    put.reject(new ApiError(500, 'x'))
    await waitFor(() => expect(recap).not.toBeChecked())
    expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't save. Changed back.")
  })

  it('"Use this device\'s" picks the browser\'s zone', async () => {
    vi.spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions').mockReturnValue({ timeZone: 'Europe/Riga' } as Intl.ResolvedDateTimeFormatOptions)
    answer(linked)
    const spy = vi.spyOn(api, 'put').mockResolvedValue(linked)
    renderUi(NotifyCard)
    await userEvent.click(await screen.findByRole('button', { name: 'Edit' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(within(dialog).getByRole('button', { name: "Use this device's (Europe/Riga)" }))
    // design v2: the kit Select is a button that shows the chosen zone's name, not a native select.
    expect(within(dialog).getByRole('combobox', { name: 'Time zone' })).toHaveTextContent('Riga')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(spy).toHaveBeenCalledWith('/api/fitness/notify', { tz: 'Europe/Riga' })
  })
})

describe('the email row', () => {
  it.each<EmailState>(['none', 'asked', 'approved', 'active', 'stopped'])('the %s state has the address line, one help line, the actions and the alert line', async (state) => {
    answer(withEmail(state))
    renderUi(NotifyCard)
    const row = await screen.findByTestId('notify-email')
    const line = await within(row).findByTestId('email-line')
    expect(line).toHaveTextContent(state === 'none' ? 'No address' : 'a•••@e•••.com')
    if (state !== 'none') expect(line).toHaveTextContent(new RegExp(SCREEN[state], 'i'))
    // design v2 keeps no reserved heights on Profile but the group's. The help and actions
    // keep their height in all five states; the alert line is empty and takes no room until it shows.
    for (const part of ['email-help', 'email-actions']) expect(within(row).getByTestId(part).className).toMatch(/min-h-/)
    expect(within(row).getByTestId('email-alert')).toBeEmptyDOMElement()
    expect(line.className).toMatch(/min-h-/)
    const buttons = within(within(row).getByTestId('email-actions')).queryAllByRole('button').map((b) => b.textContent)
    const expected: Record<EmailState, string[]> = {
      none: ['Add an address'],
      asked: ['Remove my address'],
      approved: ['Enter the code', 'Remove my address'],
      active: ['Remove my address'],
      stopped: ['New address', 'Remove my address'],
    }
    expect(buttons).toEqual(expected[state])
  })

  it('no address is asked for while the bot has no mail, or without Telegram', async () => {
    answer(withEmail('none'), fx.notifyEmail)
    renderUi(NotifyCard)
    const row = await screen.findByTestId('notify-email')
    expect(await within(row).findByText('Email is not switched on for this bot yet.')).toBeInTheDocument()
    expect(within(row).queryAllByRole('button')).toHaveLength(0)
  })

  it('after saving, the card shows only the masked address; the typed one is gone', async () => {
    answer(withEmail('none'))
    const spy = vi.spyOn(api, 'put').mockImplementation(() => Promise.resolve(serverEmail({ state: 'asked', label: 'waiting for approval', masked: 'a•••@e•••.com' }) as never))
    renderUi(NotifyCard)
    await userEvent.click(await screen.findByRole('button', { name: 'Add an address' }))
    const dialog = await screen.findByRole('dialog', { name: "Tomorrow's workout by email" })
    expect(within(dialog).getByTestId('email-consent')).toHaveTextContent('The owner approves you first')
    await userEvent.type(within(dialog).getByLabelText('Email address'), 'ann@example.com')
    await userEvent.click(within(dialog).getByRole('button', { name: 'I agree, save it' }))
    expect(spy).toHaveBeenCalledWith('/api/fitness/notify/email', { address: 'ann@example.com', consent: true, consent_version: '2026-12c' })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(await screen.findByTestId('email-line')).toHaveTextContent('a•••@e•••.com')
    expect(screen.getByTestId('email-line')).toHaveTextContent(/waiting for approval/i)
    expect(document.body.textContent).not.toContain('ann@example.com')
    expect([...document.querySelectorAll('input')].map((i) => i.value)).not.toContain('ann@example.com')
  })

  it('a refused address stays in the field with the reason (M12)', async () => {
    answer(withEmail('none'))
    vi.spyOn(api, 'put').mockRejectedValue(new ApiError(409, 'in use', { code: 'in_use', message: 'That address is in use' }))
    renderUi(NotifyCard)
    await userEvent.click(await screen.findByRole('button', { name: 'Add an address' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.type(within(dialog).getByLabelText('Email address'), 'ann@example.com')
    await userEvent.click(within(dialog).getByRole('button', { name: 'I agree, save it' }))
    expect(await within(dialog).findByText('That address is in use.')).toBeInTheDocument()
    expect(within(dialog).getByLabelText('Email address')).toHaveValue('ann@example.com')
  })

  it('the code from the mail makes it active', async () => {
    answer(withEmail('approved'))
    const spy = vi.spyOn(api, 'post').mockImplementation(() => Promise.resolve(serverEmail({ state: 'active', label: 'active', masked: 'a•••@e•••.com' }) as never))
    renderUi(NotifyCard)
    await userEvent.click(await screen.findByRole('button', { name: 'Enter the code' }))
    const dialog = await screen.findByRole('dialog', { name: 'Enter the code' })
    await userEvent.type(within(dialog).getByLabelText('Code'), '482 913')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Confirm' }))
    expect(spy).toHaveBeenCalledWith('/api/fitness/notify/email/confirm', { code: '482913' })
    await waitFor(() => expect(screen.getByTestId('email-line')).toHaveTextContent(/Active/))
  })

  it('"Remove my address" asks in a dialog, clears the row at once and rolls back on error', async () => {
    answer(withEmail('active', { ...linked, preview: 'both' }))
    const del = deferred<unknown>()
    vi.spyOn(api, 'delete').mockReturnValue(del.promise as never)
    renderUi(NotifyCard)
    await userEvent.click(await screen.findByRole('button', { name: 'Remove my address' }))
    // design v2: "Remove" is in the dialog "Remove your email address?", not a second step in the row.
    const confirm = await screen.findByRole('dialog', { name: 'Remove your email address?' })
    await userEvent.click(within(confirm).getByRole('button', { name: 'Remove' }))
    expect(screen.getByTestId('email-line')).toHaveTextContent('No address')
    expect(screen.getByTestId('notify-channel')).toHaveTextContent('In Telegram at 18:00') // both → Telegram, as the server does
    del.reject(new ApiError(500, 'x'))
    await waitFor(() => expect(screen.getByTestId('email-line')).toHaveTextContent('a•••@e•••.com'))
    expect(screen.getByTestId('notify-channel')).toHaveTextContent('In Telegram and by email at 18:00')
    expect(within(screen.getByTestId('notify-email')).getByRole('alert')).toHaveTextContent("Couldn't save. Changed back.")
  })
})

describe('remembered swaps', () => {
  it('Training lists them; Forget is optimistic and rolls back', async () => {
    fitnessApi()
    const del = deferred<unknown>()
    const spy = vi.spyOn(api, 'delete').mockReturnValue(del.promise as never)
    renderFitness('/fitness/profile')
    const training = await screen.findByTestId('card-training')
    await userEvent.click(await within(training).findByRole('button', { name: 'Remembered swaps: 1' }))
    const dialog = await screen.findByRole('dialog', { name: 'Remembered swaps' })
    const list = within(dialog).getByTestId('swaps-list')
    expect(list).toHaveTextContent('Chest-supported dumbbell row')
    // design v2: a comma, no dot join.
    expect(list).toHaveTextContent('Instead of barbell bent-over row, since 30 Nov')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Forget: Barbell bent-over row for Chest-supported dumbbell row' }))
    expect(spy).toHaveBeenCalledWith('/api/fitness/exercise-swaps/barbell-row')
    expect(within(dialog).getByText('No remembered swaps.')).toBeInTheDocument()
    del.reject(new ApiError(500, 'x'))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent("Couldn't save. Changed back.")
    expect(within(dialog).getByTestId('swaps-list')).toHaveTextContent('Chest-supported dumbbell row')
  })

  it('none: one line in the card', async () => {
    fitnessApi({ '/api/fitness/exercise-swaps': { items: [] } })
    renderFitness('/fitness/profile')
    const training = await screen.findByTestId('card-training')
    expect(await within(training).findByText('No remembered swaps: a swap “From now on” adds one.')).toBeInTheDocument()
  })
})

// design v2: a removal that can be undone happens at once with Undo in a toast.
describe('your prices', () => {
  const own: OwnPrice = { ingredient_id: 'white-cabbage', name_lt: 'Baltagūžis kopūstas', name_en: 'White cabbage', shop_id: 'lidl', price_eur: 0.89, amount: 1000, unit: 'g', unit_price_eur: 0.89, observed_on: '2026-11-24' }

  it('Remove takes the price away at once; Undo puts the same price, amount, shop and date back', async () => {
    let items: OwnPrice[] = [own]
    fitnessApi({ '/api/fitness/prices': () => ({ items }) })
    const del = vi.spyOn(api, 'delete').mockImplementation(() => {
      items = []
      return Promise.resolve({}) as never
    })
    const put = vi.spyOn(api, 'put').mockImplementation(() => {
      items = [own]
      return Promise.resolve(own) as never
    })
    renderFitness('/fitness/profile')
    const shops = await screen.findByTestId('card-shops')
    await userEvent.click(await within(shops).findByRole('button', { name: 'Your prices: 1' }))
    const dialog = await screen.findByRole('dialog', { name: 'Your prices' })
    await userEvent.click(await within(dialog).findByRole('button', { name: 'Remove your price for White cabbage' }))
    expect(del).toHaveBeenCalledWith('/api/fitness/prices/white-cabbage', { query: { shop_id: 'lidl' } })
    // Gone at once, no question first.
    expect(within(dialog).queryByRole('button', { name: 'Remove your price for White cabbage' })).toBeNull()
    expect(await screen.findByText('Your price for white cabbage removed')).toBeInTheDocument()
    // The toast is outside the dialog: close it, then Undo.
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await userEvent.click(screen.getByRole('button', { name: 'Undo' }))
    expect(put).toHaveBeenCalledWith('/api/fitness/prices/white-cabbage', { shop_id: 'lidl', price_eur: 0.89, amount: 1000, unit: 'g', observed_on: '2026-11-24' })
    expect(await within(shops).findByRole('button', { name: 'Your prices: 1' })).toBeInTheDocument()
  })
})

describe("the owner's email approvals", () => {
  const group = { ...fx.group, email_requests: fx.emailRequests }

  it('names and masked addresses only; Approve and Decline are optimistic with focus moving on', async () => {
    mockGet({ '/api/fitness/group/me': fx.groupMeOwner as unknown as Record<string, unknown>, '/api/fitness/group': group as unknown as Record<string, unknown> })
    const post = deferred<unknown>()
    const spy = vi.spyOn(api, 'post').mockReturnValue(post.promise as never)
    renderUi(GroupCard)
    const section = await screen.findByTestId('group-email')
    // design v2: the heading "Email requests" with a Count of 2, no dot join.
    expect(within(section).getByRole('heading', { name: /^Email requests/ })).toHaveTextContent(/^Email requests\s*2$/)
    expect(within(section).getByRole('img', { name: '2 requests' })).toHaveTextContent('2')
    expect(section).toHaveTextContent('t•••@g•••.com')
    expect(section.textContent).not.toMatch(/[a-z]+@[a-z]+\.[a-z]+/) // nothing but the masked form
    await userEvent.click(within(section).getByRole('button', { name: 'Approve email for Tomas' }))
    expect(spy).toHaveBeenCalledWith('/api/fitness/group/members/2/email/approve', { stamp: 91442013553001 })
    expect(within(screen.getByTestId('group-email')).queryByText('Tomas')).toBeNull()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Approve email for Rūta' })).toHaveFocus())
    post.reject(new ApiError(500, 'x'))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Approve email for Tomas' })).toHaveFocus())
    expect(screen.getByTestId('group-owner')).toHaveTextContent("Couldn't save. Changed back.")
  })
})
