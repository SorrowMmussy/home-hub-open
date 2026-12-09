// Setup: steps, validation, answers kept in the person's storage, nothing saved before "Create my plan".
import { api, userStorage } from '@homehub/sdk'
import { fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { activityFor, emptyDraft, paceResult, toProfileIn, validateStep } from './setup'
import { TODAY, currentUrl, fitnessApi, fx, renderFitness } from './testing'

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(TODAY)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

const noProfile = () => fitnessApi({ '/api/fitness/profile': { profile: null }, '/api/fitness/today': { date: '2026-11-25', profile: null } })

describe('setup rules', () => {
  it('validates ranges per step', () => {
    const d = { ...emptyDraft(), birth_year: '2015', height_cm: '182', weight_kg: '86,5', sex: 'm' as const }
    expect(validateStep(1, d, 2026)).toEqual({ birth_year: 'Enter a year from 1930 to 2010.' })
    expect(validateStep(2, { ...d, training_days: 4 }, 2026).training_weekdays).toBe('Pick 4 days.')
    expect(toProfileIn({ ...d, birth_year: '1990' }).weight_kg).toBe(86.5)
  })
  it('prefills activity from the training days and shows the pace in kg', () => {
    expect([2, 3, 5, 6].map(activityFor)).toEqual(['light', 'moderate', 'moderate', 'very'])
    expect(paceResult('lose', 'steady', 86)).toBe('≈ 0.4 kg a week')
    expect(paceResult('gain', 'slow', 70)).toBe('≈ 0.5 kg a month')
  })
})

describe('setup flow', () => {
  it('shows validation on Next, keeps answers on reload, writes nothing before Create', async () => {
    noProfile()
    const post = vi.spyOn(api, 'post')
    const view = renderFitness('/fitness/setup')
    // design v2: a five-step StepFlow: "Step 1 of 5" in its top row, the step's name as the h1.
    expect(await screen.findByText('Step 1 of 5')).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1, name: 'About you' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('Choose one.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('radio', { name: 'Male' }))
    fireEvent.change(screen.getByLabelText('Birth year'), { target: { value: '1990' } })
    fireEvent.change(screen.getByLabelText('Height'), { target: { value: '182' } })
    fireEvent.change(screen.getByLabelText('Weight'), { target: { value: '86' } })
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    await waitFor(() => expect(currentUrl()).toBe('/fitness/setup?step=2'))
    view.unmount()
    // A reload keeps the answers (the person's storage).
    renderFitness('/fitness/setup?step=1')
    expect(await screen.findByLabelText('Birth year')).toHaveValue('1990')
    expect(post).not.toHaveBeenCalled()
  })

  it('the summary shows the targets and the closed "Why these numbers?"', async () => {
    noProfile()
    userStorage('fitness').set('setup', JSON.stringify({ ...emptyDraft(), sex: 'm', birth_year: '1990', height_cm: '182', weight_kg: '86', activity: 'moderate', training_days: 4, training_weekdays: [1, 3, 5, 6] }))
    const post = vi.spyOn(api, 'post').mockImplementation((path: string) =>
      path.endsWith('/profile/preview') ? Promise.resolve({ targets: fx.targets.current, explanation: fx.targets.explanation, rails: [] } as never) : new Promise(() => {}),
    )
    renderFitness('/fitness/setup?step=5')
    // design v2: one figure per hero: "2,350 kcal", then Stats for protein, fat and carbs.
    expect(await screen.findByTestId('targets-headline')).toHaveTextContent(/^2,350 kcal$/)
    expect(screen.getByText('Protein').parentElement).toHaveTextContent('170 g')
    const why = screen.getByRole('button', { name: 'Why these numbers?' })
    expect(why).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(why)
    expect(screen.getByTestId('explanation')).toHaveTextContent('1,823 kcal')
    expect(screen.getByTestId('explanation')).toHaveTextContent('2,825 kcal')
    expect(screen.getByTestId('explanation')).toHaveTextContent(`${'−'}473 kcal`)
    expect(post).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByRole('button', { name: 'Create my plan' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/api/fitness/setup', expect.objectContaining({ sex: 'm', birth_year: 1990 })))
  })

  it('the safe-minimum line shows when the floor rail applies', async () => {
    noProfile()
    userStorage('fitness').set('setup', JSON.stringify({ ...emptyDraft(), sex: 'f', birth_year: '1966', height_cm: '160', weight_kg: '50', activity: 'sedentary', pace: 'faster' }))
    vi.spyOn(api, 'post').mockResolvedValue({ targets: { kcal: 1200, protein_g: 100, fat_g: 40, carbs_g: 110 }, explanation: [], rails: ['floor'] } as never)
    renderFitness('/fitness/setup?step=5')
    expect(await screen.findByTestId('rail')).toHaveTextContent('Your target is held at 1,200 kcal, the safe minimum without a doctor.')
  })
})
