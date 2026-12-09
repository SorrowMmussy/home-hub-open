// Exercise help: the picture in a fixed 2:1 box, the steps and cues, one
// plain video link with the channel named, the credits dialog; the logger's Menu › How to
// and the swap dialog's two tiers.
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { authors, pictureNote, projectOf, videoLength, videoText } from './media'
import { TODAY, fitnessApi, fx, renderFitness } from './testing'
import type { ExerciseDetail, ExerciseHistory } from './types'

const history: ExerciseHistory = { sessions: [], e1rm: [], records: { best_e1rm: null, heaviest: null, most_reps: null }, trend: 'new' }

function exercise(detail: ExerciseDetail) {
  return fitnessApi({ '/api/fitness/exercises/*': (_q, path) => (path.endsWith('/history') ? history : detail) })
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(TODAY)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('words', () => {
  it('names the video by its channel and, when known, its length (the bot\'s rule)', () => {
    const v = fx.exerciseSquat.media!.video!
    expect(videoText(v)).toBe('Video: Nuffield Health')
    // design v2: no dot joins.
    expect(videoText({ ...v, seconds: 40 })).toBe('Video: Nuffield Health, 40 s')
    expect(videoText({ ...v, seconds: 135 })).toBe('Video: Nuffield Health, 2:15')
    expect(videoLength(0)).toBeNull()
  })

  it('says when a picture is borrowed or shows a small difference', () => {
    expect(pictureNote(fx.exerciseBorrowed.media!.image)).toBe('The picture shows the dumbbell reverse lunge: the same movement.')
    expect(pictureNote({ ...fx.exerciseSquat.media!.image!, shows: 'on a treadmill' })).toBe('The picture shows it on a treadmill.')
    expect(pictureNote(fx.exerciseSquat.media!.image)).toBeNull()
  })

  it('counts pictures per author and project, most first', () => {
    expect(projectOf('https://github.com/bryllim/workout-guide/tree/abc/packages/x')).toBe('github.com/bryllim/workout-guide')
    const rows = authors(fx.credits.items)
    expect(rows[0]?.n).toBeGreaterThanOrEqual(rows[rows.length - 1]?.n ?? 0)
    expect(rows.reduce((n, r) => n + r.n, 0)).toBe(fx.credits.items.length)
  })
})

describe('the exercise page', () => {
  it('shows the picture with its alt text in a 2:1 box, the video link and the steps in "How to do it"', async () => {
    exercise(fx.exerciseSquat)
    renderFitness('/fitness/workouts/exercises/back-squat')
    const header = await screen.findByTestId('exercise-header')
    const img = await within(header).findByRole('img', { name: fx.exerciseSquat.media!.image!.alt })
    expect(img).toHaveAttribute('src', '/api/fitness/media/exercises/back-squat-5ca05a95.png')
    expect(img).toHaveAttribute('width', '1024')
    expect(img).toHaveAttribute('height', '512')
    expect(within(header).getByTestId('picture-box').className).toContain('aspect-[2/1]')
    expect(within(header).getByText('Start on the left, end on the right.')).toBeInTheDocument()

    expect(within(header).queryByTestId('steps')).toBeNull() // the disclosure starts closed
    await userEvent.click(within(header).getByRole('button', { name: 'How to do it' }))
    const steps = within(header).getByTestId('steps')
    expect(steps.tagName).toBe('OL')
    expect(within(steps).getAllByRole('listitem').map((li) => li.textContent)).toEqual(fx.exerciseSquat.media!.steps)
    // The cues come under the steps.
    expect(within(within(header).getByTestId('cues')).getAllByRole('listitem')).toHaveLength(fx.exerciseSquat.exercise.cues.length)
  })

  it('the video is a plain link to YouTube in a new tab with the channel named; nothing from YouTube loads', async () => {
    exercise(fx.exerciseSquat)
    const { container } = renderFitness('/fitness/workouts/exercises/back-squat')
    const link = await screen.findByTestId('video-link')
    expect(link.tagName).toBe('A')
    expect(link).toHaveAttribute('href', 'https://www.youtube.com/watch?v=L4LJs0VFo9w')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(link).toHaveTextContent('Video: Nuffield Health')
    expect(container.querySelector('iframe, video, embed, object')).toBeNull()
    for (const el of container.querySelectorAll('[src]')) expect(el.getAttribute('src') ?? '').not.toMatch(/youtube|ytimg|googlevideo/)
  })

  it('without a picture the box is there with one quiet line, and nothing else changes shape', async () => {
    exercise(fx.exerciseNoPicture)
    renderFitness('/fitness/workouts/exercises/band-chest-fly')
    const header = await screen.findByTestId('exercise-header')
    const line = await within(header).findByText('No picture for this exercise yet.')
    const box = within(header).getByTestId('picture-box')
    expect(box).toContainElement(line)
    expect(box.className).toContain('aspect-[2/1]')
    expect(within(header).queryByRole('img')).toBeNull()
    expect(within(header).queryByRole('button', { name: 'Picture credits' })).toBeNull()
    expect(within(header).getByText('No video link for this exercise yet.')).toBeInTheDocument()
  })

  it('the first load draws the same box (a skeleton inside it)', async () => {
    fitnessApi({ '/api/fitness/exercises/*': (_q, path) => (path.endsWith('/history') ? history : new Promise(() => {})) })
    renderFitness('/fitness/workouts/exercises/back-squat')
    const header = await screen.findByTestId('exercise-header')
    expect(within(header).getByTestId('picture-box').className).toContain('aspect-[2/1]')
  })

  it('a borrowed picture says whose it is; the credits dialog shows that picture first', async () => {
    exercise(fx.exerciseBorrowed)
    renderFitness('/fitness/workouts/exercises/bodyweight-reverse-lunge')
    const header = await screen.findByTestId('exercise-header')
    expect(await within(header).findByText('The picture shows the dumbbell reverse lunge: the same movement.')).toBeInTheDocument()
    await userEvent.click(within(header).getByRole('button', { name: 'Picture credits' }))
    const dialog = await screen.findByRole('dialog', { name: 'Picture credits' })
    const mine = await within(dialog).findByTestId('credit-this')
    const row = fx.credits.items.find((r) => r.file === 'reverse-lunge-6058fd84.png')!
    expect(mine).toHaveTextContent(`by ${row.author}`)
    // design v2: the kit's external links add "(opens in a new tab)" to their names; this picture is
    // kit Facts, so "Changes" is a label beside its value.
    expect(within(mine).getByRole('link', { name: /^Source/ })).toHaveAttribute('href', row.source_url)
    expect(within(mine).getByRole('link', { name: /^CC BY-SA 4\.0/ })).toHaveAttribute('rel', 'noopener noreferrer')
    expect(within(mine).getByText('Changes').nextElementSibling).toHaveTextContent(row.changes)
    expect(within(dialog).getByText(`All ${fx.credits.items.length} pictures`)).toBeInTheDocument()
    // design v2: the toggle is a ghost button "Show every picture".
    await userEvent.click(within(dialog).getByRole('button', { name: 'Show every picture' }))
    expect(within(within(dialog).getByTestId('credit-list')).getAllByRole('listitem')).toHaveLength(fx.credits.items.length)
  })
})

describe('the logger', () => {
  it('Menu › How to opens the same block in a dialog', async () => {
    fitnessApi({ '/api/fitness/exercises/*': (_q, path) => (path.endsWith('/history') ? history : fx.exerciseSquat) })
    renderFitness(`/fitness/workouts/session/${fx.workout.id}`)
    const card = await screen.findByTestId('exercise-card-1')
    await userEvent.click(within(card).getByRole('button', { name: `${fx.workout.exercises[0]!.name_en}: more` }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'How to' }))
    const dialog = await screen.findByRole('dialog', { name: `How to: ${fx.workout.exercises[0]!.name_en}` })
    expect(await within(dialog).findByRole('img', { name: fx.exerciseSquat.media!.image!.alt })).toBeInTheDocument()
    expect(within(within(dialog).getByTestId('steps')).getAllByRole('listitem')).toHaveLength(fx.exerciseSquat.media!.steps.length)
    expect(within(dialog).getByTestId('video-link')).toHaveAttribute('target', '_blank')
  })

  it('the swap dialog shows the two tiers with their headings and says "From now on" is remembered', async () => {
    const items = [
      { exercise_id: 'front-squat', name_en: 'Front squat', equipment: ['barbell'], tier: 'same', last: null },
      { exercise_id: 'goblet-squat', name_en: 'Goblet squat', equipment: ['dumbbell'], tier: 'same', last: '24 × 10, 10, 10' },
      { exercise_id: 'leg-extension', name_en: 'Leg extension', equipment: ['machine'], tier: 'muscle', last: null },
    ]
    fitnessApi({ '/api/fitness/workouts/*': (_q, path) => (path.endsWith('/alternatives') ? { items } : fx.workout) })
    renderFitness(`/fitness/workouts/session/${fx.workout.id}`)
    const card = await screen.findByTestId('exercise-card-1')
    await userEvent.click(within(card).getByRole('button', { name: `${fx.workout.exercises[0]!.name_en}: more` }))
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Swap…' }))
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveTextContent('From now on is remembered, also by a new program.')
    // design v2: each tier is a kit RadioGroup (real radios named by the exercise, "Last time …" as
    // their description, with the unit on the weight).
    const same = await within(dialog).findByRole('radiogroup', { name: 'Same movement' })
    const muscle = within(dialog).getByRole('radiogroup', { name: 'Same muscle' })
    const [front, goblet] = within(same).getAllByRole('radio')
    expect(front).toHaveAccessibleName('Front squat')
    expect(front).toHaveAccessibleDescription('Not done before')
    expect(goblet).toHaveAccessibleName('Goblet squat')
    expect(goblet).toHaveAccessibleDescription('Last time 24 kg × 10, 10, 10')
    expect(within(same).getAllByRole('radio')).toHaveLength(2)
    expect(within(muscle).getAllByRole('radio')).toHaveLength(1)
    await userEvent.click(within(muscle).getByRole('radio'))
    await waitFor(() => expect(within(muscle).getByRole('radio')).toBeChecked())
    expect(within(dialog).getByRole('button', { name: 'From now on' })).toBeEnabled()
  })
})
