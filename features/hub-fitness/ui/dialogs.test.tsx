// for every dialog (the 23 `<DialogContent` uses in 10 files, one opened two ways): it opens with focus on its first
// field (on its heading when the first control is an icon button), Esc closes
// it, and focus is back on the control that opened it.
import { api } from '@homehub/sdk'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { queue } from './queue'
import { TODAY, fitnessApi, fx, renderFitness, setWidth } from './testing'
import { resetRestCache, skipRest } from './timer'
import type { ShoppingOut, Workout } from './types'

type User = ReturnType<typeof userEvent.setup>
type Answers = Parameters<typeof fitnessApi>[0]

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(TODAY)
  queue.reset()
  resetRestCache()
  // Writes never answer: a dialog under test must not depend on them.
  for (const m of ['post', 'put', 'patch', 'delete'] as const) vi.spyOn(api, m).mockImplementation(() => new Promise(() => {}))
})
afterEach(() => {
  skipRest()
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  queue.reset()
})

const w = fx.workout as Workout
const we = w.exercises[0]!
const item = (fx.shopping as ShoppingOut).sections[0]!.items[0]!
const detail = {
  exercise: { id: 'barbell-curl', name_en: 'Barbell curl', name_lt: 'Bicepso lenkimas su štanga', pattern: 'biceps', equipment: ['barbell'], level: 'beginner', measure: 'reps', load: 'external', unilateral: false, step_kg: 2.5, primary_muscles: ['biceps'], secondary_muscles: [], cues: [], alternatives: [], next: null, prev: null, retired: false },
  prefs: { step_kg: null, rep_lo: null, rep_hi: null, rest_s: null },
}
const history = { sessions: [], e1rm: [], records: { best_e1rm: null, heaviest: null, most_reps: null }, trend: 'new' }
const weights = { items: [{ date: '2026-11-24', kg: 86.2, trend_kg: 86.4 }, { date: '2026-11-25', kg: 86.0, trend_kg: 86.3 }] }
const ownPrice = { ingredient_id: item.ingredient_id, name_lt: item.name_lt, name_en: item.name_en, shop_id: 'lidl', price_eur: 1.99, amount: 1000, unit: 'g', unit_price_eur: 1.99, observed_on: '2026-11-24' }

/** Clicks a button by its name and returns it: the button is the trigger. */
async function button(user: User, name: string | RegExp, scope?: HTMLElement) {
  const el = scope ? await within(scope).findByRole('button', { name }) : await screen.findByRole('button', { name })
  await user.click(el)
  return el
}

/** Opens a row menu and picks an item; focus must come back to the menu's button. */
async function menu(user: User, label: string, pick: string) {
  const more = await button(user, label)
  await user.click(await screen.findByRole('menuitem', { name: pick }))
  return more
}

type Case = {
  title: string | RegExp
  path: string
  width?: number
  answers?: Answers
  /** Opens the dialog; returns the element focus must return to. */
  open: (user: User) => Promise<HTMLElement>
  /**
   * `field`: the first control Tab reaches. `heading`: the first control is an icon button or
   * arrives after opening, so the dialog opens on its heading. `label`: a named first field.
   */
  start: 'field' | 'heading' | { label: string }
}

const CASES: Case[] = [
  // mealdialog.tsx
  {
    title: 'Thu dinner',
    path: '/fitness/meals?week=2026-W48',
    start: 'heading',
    open: async (user) => {
      const grid = await screen.findByRole('grid')
      await waitFor(() => expect(grid.querySelector('[data-cell="2026-11-26.dinner"]')).not.toBeNull())
      const cell = grid.querySelector<HTMLElement>('[data-cell="2026-11-26.dinner"]')!
      await user.click(cell)
      return cell
    },
  },
  // weekbar.tsx
  { title: 'Choose a week', path: '/fitness/meals?week=2026-W48', start: 'field', open: async (user) => {
    const label = await screen.findByTestId('week-label')
    await user.click(label)
    return label
  } },
  // workouts.tsx
  { title: 'A lighter week', path: '/fitness/workouts', start: 'field', open: async (user) => button(user, 'Review', await screen.findByTestId('deload-line')) },
  { title: 'Edit program', path: '/fitness/workouts', start: 'heading', open: (user) => button(user, 'Edit program') },
  { title: 'Make a new program?', path: '/fitness/workouts', start: 'field', open: (user) => button(user, 'New program') },
  // exercise.tsx
  {
    title: 'Barbell curl settings',
    path: '/fitness/workouts/exercises/barbell-curl',
    answers: { '/api/fitness/exercises/*': (_q, path) => (path.endsWith('/history') ? history : detail) },
    start: 'field',
    open: (user) => button(user, 'Settings'),
  },
  // logger.tsx
  {
    title: `Swap ${we.name_en}`,
    path: `/fitness/workouts/session/${w.id}`,
    answers: { '/api/fitness/workouts/*': (_q, path) => (path.endsWith('/alternatives') ? { items: [{ exercise_id: 'dumbbell-bench-press', name_en: 'Dumbbell bench press', last: null }] } : fx.workout) },
    start: 'heading', // the list loads after opening: Tab reaches its first exercise
    open: (user) => menu(user, `${we.name_en}: more`, 'Swap…'),
  },
  // design v2: the menu item opens a dialog, so it reads "Note…".
  { title: `Note on ${we.name_en}`, path: `/fitness/workouts/session/${w.id}`, start: 'field', open: (user) => menu(user, `${we.name_en}: more`, 'Note…') },
  { title: 'Finish the session?', path: `/fitness/workouts/session/${w.id}`, start: 'field', open: (user) => button(user, 'Finish') },
  // design v2: Remove from today asks in a dialog; it opens on Cancel, the safe button.
  { title: `Remove ${we.name_en} from today?`, path: `/fitness/workouts/session/${w.id}`, start: 'field', open: (user) => menu(user, `${we.name_en}: more`, 'Remove from today') },
  // profile.tsx
  { title: 'You and your goal', path: '/fitness/profile', start: 'field', open: async (user) => button(user, 'Edit', await screen.findByTestId('card-you')) },
  {
    // Opens after a training change that outdates the program; focus goes back to that Edit.
    title: 'Make a new program from next Monday?',
    path: '/fitness/profile',
    start: 'field',
    open: async (user) => {
      vi.spyOn(api, 'put').mockResolvedValue({ profile: fx.profile, target_changed: false, program_outdated: true })
      const edit = await button(user, 'Edit', await screen.findByTestId('card-training'))
      await button(user, 'Save', await screen.findByRole('dialog', { name: 'Training setup' }))
      return edit
    },
  },
  { title: 'Target history', path: '/fitness/profile', start: 'field', open: (user) => button(user, /history/i) },
  { title: 'Your prices', path: '/fitness/profile', answers: { '/api/fitness/prices': { items: [ownPrice] } }, start: 'heading', open: (user) => button(user, /^Your prices: 1/) },
  // group.tsx (Profile row D). The code arrives after opening, so Link opens on its heading.
  { title: 'Link my Telegram', path: '/fitness/profile', answers: { '/api/fitness/group/me': fx.groupMeUnlinked }, start: 'heading', open: (user) => button(user, 'Link my Telegram') },
  {
    title: 'Remove Tomas?',
    path: '/fitness/profile',
    answers: { '/api/fitness/group/me': fx.groupMeOwner, '/api/fitness/group': fx.group as unknown as Record<string, unknown> },
    start: 'field', // Cancel, the safe button, before Remove
    open: (user) => button(user, 'Remove Tomas'),
  },
  // progress.tsx
  { title: 'Log weight', path: '/fitness/progress', start: 'field', open: (user) => button(user, 'Log weight') },
  { title: 'All weigh-ins', path: '/fitness/progress', answers: { '/api/fitness/weights': weights }, start: 'heading', open: (user) => button(user, 'All weigh-ins') },
  { title: 'Change your daily target?', path: '/fitness/progress', start: 'field', open: (user) => button(user, 'Review') },
  // shopping.tsx
  { title: 'Shop for these days', path: '/fitness/shopping?week=2026-W48', start: 'field', open: (user) => button(user, /^Days: /) },
  { title: 'Shop at', path: '/fitness/shopping?week=2026-W48', start: 'field', open: (user) => button(user, /^Shop: /) },
  { title: item.name_en, path: '/fitness/shopping?week=2026-W48', start: 'field', open: (user) => menu(user, `${item.name_en}: more`, 'Show recipes') },
  // The shop comes prefilled with the list's shop, so the form starts on the price.
  { title: 'Set my price', path: '/fitness/shopping?week=2026-W48', start: { label: 'Price €' }, open: (user) => menu(user, `${item.name_en}: more`, 'Set my price…') },
  // today.tsx
  { title: 'Add food', path: '/fitness', start: 'field', open: (user) => button(user, 'Add food') },
  { title: 'Lunch: something else', path: '/fitness', start: 'field', open: (user) => menu(user, 'Lunch: more', 'Ate something else…') },
]

/** What Tab reaches inside the dialog, in order (the SDK's Close button comes last). */
function tabbable(root: HTMLElement): HTMLElement[] {
  return [...root.querySelectorAll<HTMLElement>('a[href], button, input, select, textarea, [tabindex]')].filter(
    (el) => el.tabIndex >= 0 && !(el as HTMLButtonElement).disabled && !(el instanceof HTMLInputElement && el.type === 'hidden'),
  )
}

describe('every dialog', () => {
  it.each(CASES)('$title: opens on its first field or heading, Esc closes, focus returns', async (c) => {
    setWidth(c.width ?? 1280)
    fitnessApi(c.answers)
    renderFitness(c.path)
    const user = userEvent.setup()
    const trigger = await c.open(user)
    const dialog = await screen.findByRole('dialog', { name: c.title })
    await waitFor(() => expect(dialog.contains(document.activeElement)).toBe(true))
    const active = document.activeElement as HTMLElement
    if (c.start === 'heading') {
      expect(active === dialog || active.hasAttribute('data-dialog-start')).toBe(true)
    } else if (typeof c.start === 'object') {
      expect(active).toBe(within(dialog).getByLabelText(c.start.label))
    } else {
      const order = tabbable(dialog)
      expect(order.length).toBeGreaterThan(1) // a field before the Close button
      expect(active).toBe(order[0])
    }
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await waitFor(() => expect(document.activeElement).toBe(trigger))
  })
})
