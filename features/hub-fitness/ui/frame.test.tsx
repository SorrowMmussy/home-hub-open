// The frame (2.2–2.5): menu item, tab row, setup redirect, titles, the WeekBar and its URL rules.
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { hasWeekBar, tabFor } from './frame'
import feature from './index'
import { pickerWeeks } from './weekbar'
import { TODAY, currentUrl, fitnessApi, fx, renderFitness, setWidth } from './testing'

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(TODAY)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const tabs = () => within(screen.getByRole('navigation', { name: 'Fitness' })).getAllByRole('link')

describe('menu, routes and tabs', () => {
  it('has one Fitness item, one route and the Home card', () => {
    expect(feature.nav).toEqual([{ label: 'Fitness', path: '/fitness', icon: 'dumbbell' }])
    expect(feature.routes.map((r) => r.path)).toEqual(['/fitness/*'])
    expect(feature.panels?.map((p) => [p.id, p.href, p.order])).toEqual([['fitness-today', '/fitness', 20]])
  })

  it('maps paths to tabs', () => {
    expect(tabFor('/fitness')?.id).toBe('today')
    expect(tabFor('/fitness/meals/recipes/x')?.id).toBe('meals')
    expect(tabFor('/fitness/workouts/session/3')?.id).toBe('workouts')
    expect(tabFor('/fitness/nope')).toBeNull()
    expect(hasWeekBar('/fitness/meals')).toBe(true)
    expect(hasWeekBar('/fitness/meals/recipes')).toBe(false)
  })

  it('six tabs in order, the active one marked, badges named, one H1 and the title', async () => {
    fitnessApi()
    renderFitness('/fitness/progress')
    expect(tabs().map((t) => t.textContent?.replace(/\d+$/, ''))).toEqual(['Today', 'Meals', 'Shopping', 'Workouts', 'Progress', 'Profile'])
    const active = tabs().filter((t) => t.getAttribute('aria-current') === 'page')
    expect(active).toHaveLength(1)
    expect(active[0]?.dataset.tab).toBe('progress')
    // The kit's count is read with the tab's name (design v2: `countLabel`).
    expect(await screen.findByRole('link', { name: 'Progress 1 suggestion to review' })).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    await waitFor(() => expect(document.title).toBe('Progress · Fitness · Home Hub'))
  })

  it('screens name themselves ("Week 48 · Meals · Fitness · Home Hub")', async () => {
    fitnessApi()
    renderFitness('/fitness/meals?week=2026-W48')
    await waitFor(() => expect(document.title).toBe('Week 48 · Meals · Fitness · Home Hub'))
  })

  it('no badge when nothing waits', async () => {
    fitnessApi({ '/api/fitness/today': { ...fx.today, badges: { progress: 0, workouts: 0 } } })
    renderFitness('/fitness')
    await screen.findByTestId('today-hero')
    expect(screen.queryByTestId('badge-progress')).toBeNull()
  })

  it('without a profile any /fitness URL redirects (replace) to setup with next=', async () => {
    fitnessApi({ '/api/fitness/profile': { profile: null }, '/api/fitness/today': { date: '2026-11-25', profile: null } })
    renderFitness('/fitness/shopping?week=2026-W49', ['/'])
    await waitFor(() => expect(currentUrl()).toBe(`/fitness/setup?next=${encodeURIComponent('/fitness/shopping?week=2026-W49')}`))
    // design v2: setup is a kit StepFlow; "Set up Fitness" is the flow label and the h1 is the step title.
    expect(screen.getByText('Set up Fitness')).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1, name: 'About you' })).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Fitness' })).toBeNull()
    fireEvent.click(screen.getByTestId('history-back'))
    await waitFor(() => expect(currentUrl()).toBe('/'))
  })
})

describe('WeekBar (2.5)', () => {
  it('←/→ change the week with replace, within the plannable range', async () => {
    fitnessApi()
    renderFitness('/fitness/meals?week=2026-W48', ['/fitness'])
    const bar = await screen.findByTestId('week-bar')
    expect(screen.getByTestId('week-label')).toHaveTextContent('Week 48: 23 Nov – 29 Nov')
    fireEvent.keyDown(bar, { key: 'ArrowRight' })
    await waitFor(() => expect(currentUrl()).toBe('/fitness/meals?week=2026-W49'))
    fireEvent.keyDown(bar, { key: 'ArrowLeft' })
    fireEvent.keyDown(bar, { key: 'ArrowLeft' })
    await waitFor(() => expect(currentUrl()).toBe('/fitness/meals?week=2026-W47'))
    // Replace, not push: one Back leaves the screen.
    fireEvent.click(screen.getByTestId('history-back'))
    await waitFor(() => expect(currentUrl()).toBe('/fitness'))
  })

  it('disables weeks before the first plan week and after 4 weeks ahead', async () => {
    fitnessApi()
    renderFitness(`/fitness/meals?week=${fx.plan.weeks.first}`)
    await screen.findByTestId('week-bar')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Previous week' })).toHaveAttribute('aria-disabled', 'true'))
    fireEvent.click(screen.getByRole('button', { name: 'Previous week' }))
    expect(currentUrl()).toBe(`/fitness/meals?week=${fx.plan.weeks.first}`)
  })

  it('rewrites a malformed or out-of-range week with replace', async () => {
    fitnessApi()
    const first = renderFitness('/fitness/shopping?week=2026-49')
    await waitFor(() => expect(currentUrl()).toBe('/fitness/shopping?week=2026-W48'))
    first.unmount()
    renderFitness('/fitness/meals?week=2027-W40')
    await waitFor(() => expect(currentUrl()).toContain(`week=${fx.plan.weeks.last}`))
  })

  it('on a Saturday bare Meals shows next week; Meals → Shopping keeps the week', async () => {
    vi.setSystemTime(new Date('2026-11-28T10:00:00Z'))
    fitnessApi()
    renderFitness('/fitness/meals')
    expect(await screen.findByTestId('week-label')).toHaveTextContent('Week 49')
    expect(screen.getByRole('link', { name: 'Shopping' })).toHaveAttribute('href', '/fitness/shopping?week=2026-W49')
  })

  it('lists the 8 weeks around this one in the picker', () => {
    expect(pickerWeeks('2026-11-25')).toEqual(['2026-W45', '2026-W46', '2026-W47', '2026-W48', '2026-W49', '2026-W50', '2026-W51', '2026-W52'])
  })

  it('design v2: the WeekBar belongs to Meals and Shopping, not to Today; nothing is a sticky band', async () => {
    setWidth(390)
    fitnessApi()
    const view = renderFitness('/fitness/meals?week=2026-W48')
    await screen.findByTestId('week-bar')
    expect(screen.queryByTestId('fitness-band')).toBeNull()
    view.unmount()
    renderFitness('/fitness')
    await screen.findByTestId('today-hero')
    expect(screen.queryByTestId('week-bar')).toBeNull()
  })
})
