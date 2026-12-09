// Recipes: filters in the URL, pick mode, the recipe page's scaled amounts.
import { api } from '@homehub/sdk'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readFilters, scaledAmount } from './recipes'
import { TODAY, currentUrl, fitnessApi, renderFitness } from './testing'
import { amountText } from './units'

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(TODAY)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

const row = (id: string, short_en: string) => ({ id, short_en, name_en: short_en, name_lt: short_en, meal_types: ['dinner'], active_min: 20, total_min: 30, kcal: 560, protein_g: 44, cost_eur: 1.85, cost_is_estimate: true, cost_checked_on: null, tags: [], diet: 'omnivore', in_season: false, easy: true, side: false, fridge_days: 2 })
const list = { items: [row('chili', 'Chili con carne'), row('curry', 'Light chicken curry')], applied: { diet: 'omnivore', exclude_groups: ['mushrooms'], exclude_ingredients: [] } }

describe('recipe browser', () => {
  it('reads filters from the URL and corrects bad values', () => {
    const f = readFilters(new URLSearchParams('type=dinner,nope&f=high-protein&max=20&sort=zzz&pick=2026-11-26.dinner'))
    expect(f.types).toEqual(['dinner'])
    expect(f.flags).toEqual(['high-protein'])
    expect(f.max).toBeNull()
    expect(f.sort).toBe('fit')
    expect(f.pick).toEqual({ date: '2026-11-26', slot: 'dinner' })
    expect(f.week).toBe('2026-W48')
    expect(f.fixed?.toString()).toBe('type=dinner&f=high-protein&sort=fit&pick=2026-11-26.dinner&week=2026-W48')
  })

  it('states the profile filters once and toggles chips in the URL with replace', async () => {
    fitnessApi({ '/api/fitness/recipes': list })
    renderFitness('/fitness/meals/recipes?week=2026-W48')
    expect(await screen.findByText(/Showing omnivore recipes without mushrooms\./)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'High protein' }))
    await waitFor(() => expect(currentUrl()).toBe('/fitness/meals/recipes?week=2026-W48&f=high-protein'))
    expect(screen.getByRole('button', { name: 'High protein' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText(/Per portion\. Costs are estimates \(prices of 1 Nov 2026\)\./)).toBeInTheDocument()
  })

  it('pick mode: "Use" swaps the slot and returns to the week with "Undo swap"', async () => {
    fitnessApi({ '/api/fitness/recipes': list })
    const patch = vi.spyOn(api, 'patch').mockImplementation(() => new Promise(() => {}))
    renderFitness('/fitness/meals/recipes?pick=2026-11-26.dinner&week=2026-W48&type=dinner')
    expect(await screen.findByTestId('pick-heading')).toHaveTextContent('Pick for Thu dinner')
    const chili = (await screen.findByText('Chili con carne')).closest('li') as HTMLElement
    await waitFor(() => expect(within(chili).getByRole('button', { name: 'Use' })).toBeEnabled())
    fireEvent.click(within(chili).getByRole('button', { name: 'Use' }))
    await waitFor(() => expect(currentUrl()).toBe('/fitness/meals?week=2026-W48'))
    expect(await screen.findByRole('button', { name: 'Undo swap' })).toBeInTheDocument()
    await waitFor(() => expect(patch).toHaveBeenCalledWith('/api/fitness/plans/2026-W48/entries/2026-11-26/dinner', expect.objectContaining({ recipe_id: 'chili' })))
  })
})

describe('recipe page', () => {
  it('scales amounts on the client and rounds them by 6.1', () => {
    expect(amountText(scaledAmount(450, 3, 2.5), 'g')).toBe('380 g')
    expect(amountText(scaledAmount(2, 2, 2.5), 'pcs')).toBe('3 pcs')
    expect(amountText(scaledAmount(1, 3, 2.5), 'g', 'salt')).toBe('to taste')
  })
})

// design v2: the browser and the recipe page are sub-pages with Back; new tests for
// the parts that changed.
describe('design v2', () => {
  const detail = {
    recipe: { id: 'chili', name_en: 'Chili con carne with rice', name_lt: 'Čili su ryžiais', short_en: 'Chili con carne', meal_types: ['dinner'], active_min: 20, total_min: 45, servings: 3, steps: ['Brown the mince.'], tags: ['meal-prep'], fridge_days: 3, diet: 'omnivore', easy: true, retired: false },
    portions: 1,
    cook_note: null,
    ingredients: [
      { id: 'mince', name_lt: 'Malta jautiena', name_en: 'Beef mince', amount: 150, unit: 'g', display: '150 g', pieces: null, staple: false },
      { id: 'salt', name_lt: 'Druska', name_en: 'Salt', amount: 1, unit: 'g', display: 'to taste', pieces: null, staple: true },
    ],
    per_portion: { kcal: 560, protein_g: 44, fat_g: 18, carbs_g: 52, fibre_g: 6 },
    cost_per_portion_eur: 1.85,
    cost_is_estimate: true,
    cost_checked_on: null,
    as_of: '2026-11-01',
    shop_id: 'lidl',
    entry: null,
  }

  it('the filters are three chip groups; the time chips read "15 min or less" and set max=', async () => {
    fitnessApi({ '/api/fitness/recipes': list })
    renderFitness('/fitness/meals/recipes?week=2026-W48')
    expect(await screen.findByRole('group', { name: 'Meal' })).toHaveTextContent('Breakfast')
    expect(screen.getByRole('group', { name: 'Tags' })).toHaveTextContent('Good for leftovers')
    expect(screen.getByRole('link', { name: 'Back to Meals' })).toHaveAttribute('href', '/fitness/meals?week=2026-W48')
    fireEvent.click(within(screen.getByRole('group', { name: 'Time' })).getByRole('button', { name: '15 min or less' }))
    await waitFor(() => expect(currentUrl()).toBe('/fitness/meals/recipes?week=2026-W48&max=15'))
    expect(await screen.findByTestId('recipe-count')).toHaveTextContent('2 recipes')
  })

  it('a recipe opened from the list goes Back to the list', async () => {
    fitnessApi({ '/api/fitness/recipes': list, '/api/fitness/recipes/*': detail })
    renderFitness('/fitness/meals/recipes?week=2026-W48&type=dinner')
    fireEvent.click(await screen.findByRole('link', { name: /^Chili con carne/ }))
    expect(await screen.findByRole('heading', { level: 1, name: 'Chili con carne with rice' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to Recipes' })).toHaveAttribute('href', '/fitness/meals/recipes?week=2026-W48&type=dinner')
  })

  it('opened directly, Back goes to the week plan; the Lithuanian name and at most four facts', async () => {
    fitnessApi({ '/api/fitness/recipes/*': detail })
    renderFitness('/fitness/meals/recipes/chili?week=2026-W48')
    expect(await screen.findByText('Čili su ryžiais')).toHaveAttribute('lang', 'lt')
    expect(screen.getByRole('link', { name: 'Back to Meals' })).toHaveAttribute('href', '/fitness/meals?week=2026-W48')
    const facts = within(screen.getByTestId('recipe-header')).getAllByRole('list')[0] as HTMLElement
    expect(within(facts).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['20 min active', '25 min more to cook', 'Keeps 3 days', 'Good for meal prep'])
    expect(screen.getByRole('heading', { name: 'From the cupboard' })).toBeInTheDocument()
  })

  it('Portions is a number field: a step writes portions= and rescales the amounts', async () => {
    fitnessApi({ '/api/fitness/recipes/*': detail })
    renderFitness('/fitness/meals/recipes/chili')
    const field = await screen.findByTestId('recipe-portions')
    await waitFor(() => expect(field).toHaveValue('1.0'))
    await userEvent.click(screen.getByRole('button', { name: /^Increase/ }))
    await waitFor(() => expect(currentUrl()).toBe('/fitness/meals/recipes/chili?portions=1.5'))
    expect(field).toHaveValue('1.5')
    expect(screen.getByTestId('amount-mince')).toHaveTextContent(amountText(scaledAmount(150, 1, 1.5), 'g'))
  })
})
