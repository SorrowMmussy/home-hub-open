// Profile › Telegram group: the four states, no health
// values, optimistic approve, decline and remove with rollback, icon + word,
// (one height per state family, the owner panel's measured per device), the link-code dialog
// and its focus rules.
import { ApiError, api, userStorage } from '@homehub/sdk'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { FAMILY_KEY, GroupCard, readMemory } from './group'
import { fitnessApi, fx, mockGet, renderFitness, renderUi, setWidth } from './testing'
import type { GroupMe, GroupOut } from './types'

/** The tests/api clock the fixtures were made on: 2026-11-30 07:30 UTC (09:30 in Vilnius). */
const NOW = new Date('2026-11-30T07:30:00Z')
const ME = '/api/fitness/group/me'
const GROUP = '/api/fitness/group'

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(NOW)
  userStorage('fitness').remove(FAMILY_KEY)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  userStorage('fitness').remove(FAMILY_KEY)
})

/** A promise to settle by hand, for "the card changed before the server answered". */
function deferred<T>() {
  let resolve!: (v: T) => void
  let reject!: (e: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

function answer(me: GroupMe, group: GroupOut | (() => unknown) = fx.group) {
  return mockGet({ [ME]: me as unknown as Record<string, unknown>, [GROUP]: group as unknown as Record<string, unknown> })
}

async function card() {
  return screen.findByTestId('card-group')
}

async function owner() {
  return within(await card()).findByTestId('group-owner')
}

// SDK icon name -> the lucide class it renders (an unknown name would draw the neutral circle).
// design v2: the kit's state icons (ok, warning, waiting) and the plain minus and ban.
const LUCIDE: Record<string, string> = { ok: 'circle-check', warning: 'triangle-alert', waiting: 'hourglass', minus: 'minus', ban: 'ban', x: 'x', refresh: 'refresh-cw' }

function iconsIn(el: Element): string[] {
  return [...el.querySelectorAll('svg')].flatMap((s) => (s.getAttribute('class') ?? '').split(' ').filter((c) => c.startsWith('lucide-')))
}

function expectIcon(el: Element, icon: string) {
  expect(iconsIn(el), `${icon} icon`).toContain(`lucide-${LUCIDE[icon]}`)
}

describe('the four states', () => {
  it('not configured: one sentence, no action', async () => {
    answer(fx.groupMeNoBot)
    renderUi(GroupCard)
    const state = await within(await card()).findByTestId('group-state')
    expect(state).toHaveTextContent(/^The Telegram bot is not switched on yet\.$/)
    expect(within(state).queryAllByRole('button')).toHaveLength(0)
  })

  it('not linked: one sentence and "Link my Telegram"', async () => {
    answer(fx.groupMeUnlinked)
    renderUi(GroupCard)
    const state = await within(await card()).findByTestId('group-state')
    expect(state).toHaveTextContent('Link your Telegram to use @example_fit_bot.')
    expect(within(state).getAllByRole('button').map((b) => b.textContent)).toEqual(['Link my Telegram'])
  })

  it('linked but not the owner: one sentence, and the owner panel is never asked for', async () => {
    const get = answer(fx.groupMeMember)
    renderUi(GroupCard)
    const state = await within(await card()).findByTestId('group-state')
    expect(state).toHaveTextContent(/^Your Telegram is linked: talk to @example_fit_bot in Telegram\.$/)
    expect(within(state).queryAllByRole('button')).toHaveLength(0)
    expect(get.mock.calls.map((c) => c[0])).toEqual([ME])
  })

  it('a 403 from the panel (the owner changed meanwhile) shows the not-owner sentence', async () => {
    answer(fx.groupMeOwner, () => Promise.reject(new ApiError(403, 'not_owner')))
    renderUi(GroupCard)
    const state = await within(await card()).findByTestId('group-state')
    expect(state).toHaveTextContent('Your Telegram is linked')
    // design v2: no reserved height; the short states' one shape (an action row one control high).
    expect(state.querySelector('[data-action-row]')).toHaveClass('min-h-11')
    expect((await card()).style.minHeight).toBe('')
  })

  it('owner: bot status, waiting approvals on top, members, chats and the AI line', async () => {
    answer(fx.groupMeOwner)
    renderUi(GroupCard)
    const panel = await owner()
    const sections = [...panel.querySelectorAll('[data-testid]')].map((e) => e.getAttribute('data-testid'))
    expect(sections).toEqual(['bot-status', 'group-waiting', 'group-members', 'group-chats', 'ai-line'])
    // design v2: a Running badge and "checked …", no dot join.
    expect(within(panel).getByTestId('bot-status')).toHaveTextContent(/^Running\s*checked just now$/)
    // The bot's name sits in the card's title row.
    expect(within(await card()).getByRole('heading', { name: 'Telegram group' }).parentElement).toHaveTextContent('@example_fit_bot')
    const waiting = within(panel).getByTestId('group-waiting')
    // design v2: the name is the row title's [data-name] (the kit Row wraps it in spans of its own).
    expect(within(waiting).getAllByRole('listitem').map((li) => li.querySelector('[data-name]')?.textContent)).toEqual(['Lina', 'Paulius'])
    expect(waiting).toHaveTextContent('Asked 27 Nov')
    // The owner first, then by id; nobody waiting is in the member list.
    // design v2: rows by [data-row] (each row's MetaList is a list of its own); the name is [data-name].
    const rows = [...within(panel).getByTestId('group-members').querySelectorAll<HTMLElement>('[data-row]')]
    expect(rows.map((li) => li.querySelector('[data-name]')?.textContent)).toEqual(['Rasa (you)', 'Tomas', 'Ieva', 'Marius', 'Jonas'])
    // design v2: the details are MetaList parts, no dot joins.
    const meta = (li: HTMLElement) => within(li.querySelector('ul')!).getAllByRole('listitem').map((x) => x.textContent)
    expect(meta(rows[0]!)).toEqual(['Owner', 'Since 20 Nov', 'Seen today'])
    expect(meta(rows[2]!)).toEqual(['Since 22 Nov', 'Seen 29 Nov', 'No setup yet'])
    // Left and removed: the deletion date instead of "seen".
    expect(meta(rows[3]!)).toEqual(['Since 23 Nov', 'Data goes 27 Dec'])
    expect(rows[3]).toHaveTextContent(/^Marius@marius_exampleSince 23 NovData goes 27 DecLeft$/)
    // Remove only for active and left members, never for the owner or a removed one.
    expect(within(panel).getAllByRole('button', { name: /^Remove / }).map((b) => b.getAttribute('aria-label'))).toEqual(['Remove Tomas', 'Remove Ieva', 'Remove Marius'])
    const chats = within(panel).getByTestId('group-chats')
    expect(within(chats).getAllByRole('switch').map((s) => (s as HTMLInputElement).checked)).toEqual([true, false])
    expect(chats).toHaveTextContent('Gym friendsAnswering')
    expect(chats).toHaveTextContent('Running clubWaiting for /here')
    expect(within(panel).getByTestId('ai-line')).toHaveTextContent('AI reading: off')
  })

  it('owner without a group or anyone waiting: one sentence for chats, no waiting block', async () => {
    answer(fx.groupMeOwner, { ...fx.group, chats: [], members: fx.group.members.filter((m) => m.status !== 'pending') })
    renderUi(GroupCard)
    const panel = await owner()
    expect(within(panel).queryByTestId('group-waiting')).toBeNull()
    expect(within(panel).getByTestId('group-chats')).toHaveTextContent('Add the bot to your group, then send /here there.')
  })

  it('more than 7 members: 7 rows, then "All 9 members" shows the rest in place', async () => {
    const extra = [1000007, 1000008, 1000009, 1000010].map((id) => ({ ...fx.group.members[1]!, id, name: `Friend ${id}`, username: null }))
    answer(fx.groupMeOwner, { ...fx.group, members: [...fx.group.members, ...extra] })
    renderUi(GroupCard)
    const members = within(await owner()).getByTestId('group-members')
    // design v2: rows by [data-row] (each row's MetaList is a nested list).
    expect(members.querySelectorAll('[data-row]')).toHaveLength(7)
    await userEvent.setup().click(within(members).getByRole('button', { name: 'All 9 members' }))
    expect(members.querySelectorAll('[data-row]')).toHaveLength(9)
    expect(within(members).getByRole('button', { name: 'Show fewer' })).toHaveAttribute('aria-expanded', 'true')
  })

  it('the bot line: "checked" counts from the load; a stale heartbeat says since when; Check again reloads', async () => {
    const get = answer(fx.groupMeOwner)
    renderUi(GroupCard)
    const line = within(await owner()).getByTestId('bot-status')
    vi.setSystemTime(new Date(NOW.getTime() + 12_000))
    await waitFor(() => expect(line).toHaveTextContent('checked 12 s ago'), { timeout: 2500 })
    await userEvent.setup().click(within(line).getByRole('button', { name: 'Check again' }))
    await waitFor(() => expect(line).toHaveTextContent('checked just now'))
    expect(get.mock.calls.filter((c) => c[0] === GROUP)).toHaveLength(2)
  })

  it('not running: since 09:20 today, since 28 Nov on another day, "yet" without a heartbeat', async () => {
    for (const [last_seen_at, words] of [
      ['2026-11-30T07:20:00', 'Not running since 09:20'],
      ['2026-11-28T12:02:00', 'Not running since 28 Nov, 14:02'],
      [null, 'Not running yet'],
    ] as const) {
      answer(fx.groupMeOwner, { ...fx.group, bot: { ...fx.group.bot, running: false, last_seen_at } })
      const view = renderUi(GroupCard)
      const line = within(await owner()).getByTestId('bot-status')
      expect(line).toHaveTextContent(words)
      expect(line).not.toHaveTextContent('checked')
      // design v2: the kit's warning state icon.
      expectIcon(line, 'warning')
      view.unmount()
      vi.restoreAllMocks()
    }
  })

  it('AI on: the month cost against the cap', async () => {
    answer(fx.groupMeOwner, { ...fx.group, llm: { mode: 'read', month_cost_eur: 0.4, cap_eur: 5 } })
    renderUi(GroupCard)
    const ai = within(await owner()).getByTestId('ai-line')
    // design v2: "AI reading: on", then the cost sentence (no dot join).
    expect(ai).toHaveTextContent(/^AI reading: on\s*€0\.40 of €5 used this month\.$/)
    expectIcon(ai, 'ok')
  })

  it('a failed first load: "Couldn\'t load the Telegram group." and Try again', async () => {
    mockGet({ [ME]: () => Promise.reject(new ApiError(500, 'x')) })
    renderUi(GroupCard)
    expect(await within(await card()).findByRole('alert')).toHaveTextContent("Couldn't load the Telegram group.")
    expect(within(await card()).getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })
})

describe('no member health data', () => {
  it('shows names, status and dates only, even if the API sent more, and asks only /group', async () => {
    // As if a later API leaked numbers: none of them may reach the card.
    const leaky = { ...fx.group, members: fx.group.members.map((m) => ({ ...m, weight_kg: 77.7, kcal: 2345, last_lift: 'Bench 102.5 kg × 5', journal: 'secret note', photos: 3 })) }
    const get = answer(fx.groupMeOwner, leaky as GroupOut)
    renderUi(GroupCard)
    const text = (await owner()).textContent ?? ''
    for (const bad of ['77.7', '2345', '2,345', 'kcal', 'kg', 'Bench', 'secret', 'journal', 'photo']) expect(text, bad).not.toContain(bad)
    expect(new Set(get.mock.calls.map((c) => c[0]))).toEqual(new Set([ME, GROUP]))
  })
})

describe('approve, decline and remove are optimistic and roll back', () => {
  it('approve: the row moves to the members at once; focus goes to the next waiting row', async () => {
    // The refetch after the save sees what the server saved.
    let current: GroupOut = fx.group
    answer(fx.groupMeOwner, () => current)
    const post = deferred<unknown>()
    const spy = vi.spyOn(api, 'post').mockReturnValue(post.promise as never)
    renderUi(GroupCard)
    const panel = await owner()
    const user = userEvent.setup()
    await user.click(within(panel).getByRole('button', { name: 'Approve Lina' }))
    expect(spy).toHaveBeenCalledWith('/api/fitness/group/members/1000005/approve', {})
    const members = within(panel).getByTestId('group-members')
    await waitFor(() => expect(members).toHaveTextContent('Lina'))
    expect(within(panel).getByTestId('group-waiting')).not.toHaveTextContent('Lina')
    expect(document.activeElement).toBe(within(panel).getByRole('button', { name: 'Approve Paulius' }))
    const saved = { ...fx.group.members.find((m) => m.id === 1000005)!, status: 'active' as const, approved_at: '2026-11-30T07:30:00' }
    current = { ...fx.group, members: fx.group.members.map((m) => (m.id === saved.id ? saved : m)) }
    post.resolve(saved)
    await waitFor(() => expect(within(members).getByText('Lina').closest('li')).toHaveTextContent('Active'))
  })

  it('approve fails: the row comes back, "Couldn\'t save. Changed back." and focus on its Approve', async () => {
    answer(fx.groupMeOwner)
    const post = deferred<unknown>()
    vi.spyOn(api, 'post').mockReturnValue(post.promise as never)
    renderUi(GroupCard)
    const panel = await owner()
    await userEvent.setup().click(within(panel).getByRole('button', { name: 'Approve Lina' }))
    await waitFor(() => expect(within(panel).getByTestId('group-members')).toHaveTextContent('Lina'))
    post.reject(new ApiError(500, 'x'))
    const back = await within(panel).findByRole('button', { name: 'Approve Lina' })
    expect(within(panel).getByRole('alert')).toHaveTextContent("Couldn't save. Changed back.")
    expect(within(panel).getByTestId('group-members')).not.toHaveTextContent('Lina')
    await waitFor(() => expect(document.activeElement).toBe(back))
  })

  it('decline the last waiting one: the block goes, focus on the Members heading; a failure brings it back', async () => {
    answer(fx.groupMeOwner, { ...fx.group, members: fx.group.members.filter((m) => m.id !== 1000006) })
    const post = deferred<unknown>()
    const spy = vi.spyOn(api, 'post').mockReturnValue(post.promise as never)
    renderUi(GroupCard)
    const panel = await owner()
    await userEvent.setup().click(within(panel).getByRole('button', { name: 'Decline Lina' }))
    expect(spy).toHaveBeenCalledWith('/api/fitness/group/members/1000005/decline', {})
    await waitFor(() => expect(within(panel).queryByTestId('group-waiting')).toBeNull())
    expect(within(panel).getByTestId('group-members')).not.toHaveTextContent('Lina')
    expect(document.activeElement).toBe(within(panel).getByRole('heading', { name: 'Members' }))
    post.reject(new ApiError(500, 'x'))
    const back = await within(panel).findByRole('button', { name: 'Decline Lina' })
    expect(within(panel).getByRole('alert')).toHaveTextContent("Couldn't save. Changed back.")
    await waitFor(() => expect(document.activeElement).toBe(back))
  })

  it('remove asks first; Cancel sends nothing; Remove changes the row at once and rolls back on error', async () => {
    answer(fx.groupMeOwner)
    const post = deferred<unknown>()
    const spy = vi.spyOn(api, 'post').mockReturnValue(post.promise as never)
    renderUi(GroupCard)
    const panel = await owner()
    const user = userEvent.setup()
    const trigger = within(panel).getByRole('button', { name: 'Remove Tomas' })
    await user.click(trigger)
    let dialog = await screen.findByRole('dialog', { name: 'Remove Tomas?' })
    expect(dialog).toHaveTextContent("Tomas can't use the bot any more. Their data is deleted after 30 days.")
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(document.activeElement).toBe(trigger))
    expect(spy).not.toHaveBeenCalled()

    await user.click(trigger)
    dialog = await screen.findByRole('dialog', { name: 'Remove Tomas?' })
    await user.click(within(dialog).getByRole('button', { name: 'Remove' }))
    expect(spy).toHaveBeenCalledWith('/api/fitness/group/members/1000001/remove', {})
    const row = panel.querySelector<HTMLElement>('[data-row="1000001"]')!
    await waitFor(() => expect(row).toHaveTextContent('Removed'))
    expect(within(row).queryByRole('button')).toBeNull()
    await waitFor(() => expect(document.activeElement).toBe(row))
    post.reject(new ApiError(500, 'x'))
    const back = await within(panel).findByRole('button', { name: 'Remove Tomas' })
    expect(panel.querySelector('[data-row="1000001"]')).toHaveTextContent('Active')
    expect(within(panel).getByRole('alert')).toHaveTextContent("Couldn't save. Changed back.")
    await waitFor(() => expect(document.activeElement).toBe(back))
  })

  it('the chat switches are optimistic too', async () => {
    answer(fx.groupMeOwner)
    const put = deferred<unknown>()
    const spy = vi.spyOn(api, 'put').mockReturnValue(put.promise as never)
    renderUi(GroupCard)
    const chats = within(await owner()).getByTestId('group-chats')
    const weekly = within(chats).getByRole('switch', { name: 'Weekly summary' })
    await userEvent.setup().click(weekly)
    expect(spy).toHaveBeenCalledWith('/api/fitness/group/chats/-1001234567890', { weekly_summary: true })
    await waitFor(() => expect(weekly).toBeChecked())
    put.reject(new ApiError(500, 'x'))
    await waitFor(() => expect(weekly).not.toBeChecked())
    expect(within(chats.parentElement!).getByRole('alert')).toHaveTextContent("Couldn't save. Changed back.")
  })
})

describe('every status is an icon and a word', () => {
  it('bot, waiting, active, left, removed, chats and AI', async () => {
    answer(fx.groupMeOwner, { ...fx.group, chats: [...fx.group.chats, { ...fx.group.chats[1]!, chat_id: -100555, title: 'Old group', left_at: '2026-11-29T10:00:00' }] })
    renderUi(GroupCard)
    const panel = await owner()
    const status = within(panel).getByTestId('bot-status')
    expect(status).toHaveTextContent('Running')
    expectIcon(status, 'ok')
    // design v2: the heading has no icon (SectionHeader); each waiting row has a Waiting badge.
    const waiting = within(panel).getByTestId('group-waiting')
    for (const li of waiting.querySelectorAll('[data-member]')) {
      expect(li).toHaveTextContent('Waiting')
      expectIcon(li, 'waiting')
    }
    const row = (id: number) => panel.querySelector<HTMLElement>(`[data-row="${id}"]`)!
    for (const [id, word, icon] of [
      // design v2: the kit's ok icon for Active, minus for Left, ban for Removed.
      [1000001, 'Active', 'ok'],
      [1000003, 'Left', 'minus'],
      [1000004, 'Removed', 'ban'],
    ] as const) {
      expect(row(id)).toHaveTextContent(word)
      expectIcon(row(id), icon)
    }
    const chat = (id: number) => panel.querySelector<HTMLElement>(`[data-chat="${id}"]`)!
    for (const [id, word, icon] of [
      // design v2: the kit's ok and waiting icons; ban for Bot removed.
      [-1001234567890, 'Answering', 'ok'],
      [-1009876543210, 'Waiting for /here', 'waiting'],
      [-100555, 'Bot removed', 'ban'],
    ] as const) {
      expect(chat(id)).toHaveTextContent(word)
      expectIcon(chat(id), icon)
    }
    expectIcon(within(panel).getByTestId('ai-line'), 'minus')
  })
})

// design v2: no reserved-height constant (GROUP_H goes): the three short states share
// one EmptyState shape with an action row one control high; the owner panel's skeleton takes the height
// last measured on this device, and the loaded panel holds its measured height until the next load.
describe('one height per state family', () => {
  const minHeight = async () => (await card()).style.minHeight
  /** jsdom lays nothing out: the card measures `h()` px, everything else 0. */
  function measure(h: () => number) {
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      return { height: this.matches('[data-testid="card-group"]') ? h() : 0, width: 0, top: 0, left: 0, right: 0, bottom: 0, x: 0, y: 0, toJSON: () => ({}) } as DOMRect
    })
  }

  for (const [width, key] of [
    [390, 'phone'],
    [1024, 'wide'],
    [1440, 'wide'],
  ] as const) {
    it(`at ${width}: the three short states share one shape; the owner panel's height is measured for ${key}`, async () => {
      setWidth(width)
      for (const me of [fx.groupMeNoBot, fx.groupMeUnlinked, fx.groupMeMember]) {
        answer(me)
        const view = renderUi(GroupCard)
        const state = await within(await card()).findByTestId('group-state')
        // One sentence and an action row one control high, with or without its button.
        expect(state.querySelector('[data-action-row]')).toHaveClass('min-h-11')
        expect(await minHeight()).toBe('')
        view.unmount()
        vi.restoreAllMocks()
      }
      measure(() => 640)
      answer(fx.groupMeOwner)
      renderUi(GroupCard)
      await owner()
      await waitFor(async () => expect(await minHeight()).toBe('640px'))
      expect(readMemory()).toEqual({ family: 'owner', [key]: 640 })
    })
  }

  it('the first-load skeleton has the shape of the family this device showed last', async () => {
    setWidth(1440)
    const me = deferred<unknown>()
    mockGet({ [ME]: () => me.promise, [GROUP]: fx.group as unknown as Record<string, unknown> })
    const first = renderUi(GroupCard)
    expect((await card()).querySelector('[data-family]')).toHaveAttribute('data-family', 'short')
    me.resolve(fx.groupMeOwner)
    await owner()
    expect(readMemory().family).toBe('owner')
    first.unmount()
    vi.restoreAllMocks()
    mockGet({ [ME]: () => new Promise(() => {}) })
    renderUi(GroupCard)
    expect((await card()).querySelector('[data-family]')).toHaveAttribute('data-family', 'owner')
  })

  it("a bigger group: the skeleton takes the card's last height on this device; nothing measured, nothing stored", async () => {
    setWidth(1440)
    userStorage('fitness').set(FAMILY_KEY, JSON.stringify({ family: 'owner', wide: 912, phone: 1030 }))
    const group = deferred<unknown>()
    mockGet({ [ME]: fx.groupMeOwner as unknown as Record<string, unknown>, [GROUP]: () => group.promise })
    renderUi(GroupCard)
    expect(await minHeight()).toBe('912px')
    group.resolve(fx.group)
    await owner()
    await waitFor(async () => expect(await minHeight()).toBe(''))
    // jsdom measures 0 px: nothing is stored then, the last real height stays.
    expect(readMemory()).toEqual({ family: 'owner', wide: 912, phone: 1030 })
  })

  it('the loaded panel holds its height through approve; Check again measures it again', async () => {
    setWidth(390)
    let h = 640
    measure(() => h)
    answer(fx.groupMeOwner)
    const post = deferred<unknown>()
    vi.spyOn(api, 'post').mockReturnValue(post.promise as never)
    renderUi(GroupCard)
    const panel = await owner()
    await waitFor(async () => expect(await minHeight()).toBe('640px'))
    h = 560
    await userEvent.setup().click(within(panel).getByRole('button', { name: 'Approve Lina' }))
    await waitFor(() => expect(within(panel).getByTestId('group-members')).toHaveTextContent('Lina'))
    expect(await minHeight()).toBe('640px')
    await userEvent.setup().click(within(panel).getByRole('button', { name: 'Check again' }))
    await waitFor(async () => expect(await minHeight()).toBe('560px'))
    expect(readMemory()).toEqual({ family: 'owner', phone: 560 })
  })

  it('a short state forgets the owner family; junk in storage reads as short', async () => {
    userStorage('fitness').set(FAMILY_KEY, JSON.stringify({ family: 'owner', wide: 912 }))
    answer(fx.groupMeMember)
    renderUi(GroupCard)
    await within(await card()).findByTestId('group-state')
    await waitFor(() => expect(userStorage('fitness').get(FAMILY_KEY)).toBeNull())
    userStorage('fitness').set(FAMILY_KEY, '{not json')
    expect(readMemory()).toEqual({ family: 'short' })
  })
})

describe('the link-code dialog', () => {
  it('opens on its heading, shows the code, the /link line and the minutes left; Esc gives focus back', async () => {
    answer(fx.groupMeUnlinked)
    const post = deferred<unknown>()
    const spy = vi.spyOn(api, 'post').mockReturnValue(post.promise as never)
    renderUi(GroupCard)
    const user = userEvent.setup()
    const trigger = await within(await card()).findByRole('button', { name: 'Link my Telegram' })
    await user.click(trigger)
    const dialog = await screen.findByRole('dialog', { name: 'Link my Telegram' })
    expect(spy).toHaveBeenCalledWith('/api/fitness/group/link-code', {})
    // The code arrives after opening: focus starts on the dialog, not on a button below it.
    await waitFor(() => expect(document.activeElement).toBe(dialog))
    expect(within(dialog).getByRole('status', { name: 'Making a code' })).toBeInTheDocument()
    post.resolve(fx.linkCode)
    expect(await within(dialog).findByTestId('link-code')).toHaveTextContent('929-402-554')
    expect(dialog).toHaveTextContent('Send /link 929-402-554 to @example_fit_bot in a private chat.')
    expect(within(dialog).getByTestId('code-left')).toHaveTextContent('10 minutes left')
    expect(within(dialog).getByRole('link', { name: /Open @example_fit_bot/ })).toHaveAttribute('href', 'https://t.me/example_fit_bot')
    expect(document.activeElement).toBe(dialog)
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await waitFor(() => expect(document.activeElement).toBe(trigger))
  })

  it('counts down, expires with "New code"; closing reloads the card (a link done in Telegram shows)', async () => {
    let linked = false
    const get = mockGet({ [ME]: () => (linked ? fx.groupMeOwner : fx.groupMeUnlinked), [GROUP]: fx.group as unknown as Record<string, unknown> })
    const spy = vi.spyOn(api, 'post').mockResolvedValueOnce(fx.linkCode).mockResolvedValueOnce({ ...fx.linkCode, code: '111-222-333', expires_at: '2026-11-30T07:50:30' })
    renderUi(GroupCard)
    const user = userEvent.setup()
    await user.click(await within(await card()).findByRole('button', { name: 'Link my Telegram' }))
    const dialog = await screen.findByRole('dialog', { name: 'Link my Telegram' })
    await within(dialog).findByTestId('link-code')
    vi.setSystemTime(new Date('2026-11-30T07:39:30Z'))
    await waitFor(() => expect(within(dialog).getByTestId('code-left')).toHaveTextContent('Less than a minute left'), { timeout: 2500 })
    vi.setSystemTime(new Date('2026-11-30T07:40:00Z'))
    await within(dialog).findByText('This code has expired.', undefined, { timeout: 2500 })
    await user.click(within(dialog).getByRole('button', { name: 'New code' }))
    expect(spy).toHaveBeenCalledTimes(2)
    expect(await within(dialog).findByTestId('link-code')).toHaveTextContent('111-222-333')
    await waitFor(() => expect(within(dialog).getByTestId('code-left')).toHaveTextContent('10 minutes left'))
    linked = true
    // The footer's Close (the SDK's own X is the second "Close").
    await user.click(within(dialog).getAllByRole('button', { name: 'Close' })[0]!)
    await owner()
    expect(get.mock.calls.filter((c) => c[0] === ME).length).toBeGreaterThanOrEqual(2)
  })

  it('a failed code: "Couldn\'t make a code." and Try again; 409 says it is linked already', async () => {
    answer(fx.groupMeUnlinked)
    const spy = vi.spyOn(api, 'post').mockRejectedValueOnce(new ApiError(500, 'x')).mockRejectedValueOnce(new ApiError(409, 'conflict'))
    renderUi(GroupCard)
    const user = userEvent.setup()
    await user.click(await within(await card()).findByRole('button', { name: 'Link my Telegram' }))
    const dialog = await screen.findByRole('dialog', { name: 'Link my Telegram' })
    expect(await within(dialog).findByRole('alert')).toHaveTextContent("Couldn't make a code.")
    await user.click(within(dialog).getByRole('button', { name: 'Try again' }))
    expect(await within(dialog).findByText('Your Telegram is already linked.')).toBeInTheDocument()
    expect(spy).toHaveBeenCalledTimes(2)
  })
})

describe('on the Profile screen', () => {
  it('is the last block, after the profile sheet', async () => {
    setWidth(1440)
    fitnessApi()
    renderFitness('/fitness/profile')
    await within(await card()).findByTestId('group-state')
    const blocks = [...document.querySelectorAll('[data-block]')].map((b) => b.getAttribute('data-testid'))
    // design v2: one sheet of sections, Notifications before "On this device" and "Your data" (card-data).
    expect(blocks).toEqual(['card-you', 'card-targets', 'card-training', 'card-food', 'card-shops', 'card-notify', 'card-device', 'card-data', 'card-group'])
  })
})
