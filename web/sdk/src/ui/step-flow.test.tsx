import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createRef } from 'react'
import { createPortal } from 'react-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Calm, Sheet, SheetSection } from './page'
import { Option, OptionGroup, Scale } from './fields'
import { Field, Input, Textarea } from './forms'
import { ActionBar, StepFlow, type StepFlowProps } from './step-flow'

/** A window `width` wide, with a coarse pointer or not (jsdom has no `matchMedia`: a wide desktop with a mouse). */
function windowOf(width: number, coarse = false) {
  const answers: Record<string, boolean> = {
    '(width < 48rem)': width < 768,
    '(width >= 64rem)': width >= 1024,
    '(width >= 80rem)': width >= 1280,
    '(pointer: coarse), (width < 48rem)': coarse || width < 768,
  }
  vi.stubGlobal('matchMedia', (query: string) => ({
    media: query,
    matches: answers[query] ?? false,
    addEventListener: () => {},
    removeEventListener: () => {},
  }))
}

afterEach(() => {
  vi.unstubAllGlobals()
})

type FlowProps = Partial<StepFlowProps> & { onNext?: () => void }

function Flow({ children, ...props }: FlowProps) {
  return (
    <StepFlow label="Morning" step={3} of={8} title="Anything on your mind?" onNext={() => {}} {...props}>
      {children ?? (
        <div data-step="dump">
          <Field id="win" label="Yesterday's win, in one line" hint="Big or small">
            <Input />
          </Field>
        </div>
      )}
    </StepFlow>
  )
}

const heading = () => screen.getByRole('heading', { level: 1 })

describe('StepFlow', () => {
  it('draws the name, the count in words, a segment per step and the question as the h1', () => {
    render(<Flow data-testid="morning-flow" />)
    const flow = screen.getByTestId('morning-flow')
    expect(flow.className).toContain('max-w-2xl')
    expect(screen.getByText('Morning')).toBeInTheDocument()
    expect(screen.getByText('Step 3 of 8')).toBeInTheDocument()
    expect(heading()).toHaveTextContent('Anything on your mind?')
    expect(heading().className).toContain('text-title')
    const progress = flow.querySelector('[data-step-progress]')!
    expect(progress).toHaveAttribute('aria-hidden', 'true')
    const segments = [...progress.children]
    expect(segments).toHaveLength(8)
    expect(segments.filter((s) => s.hasAttribute('data-done'))).toHaveLength(3)
    expect(segments[0]!.className).toContain('bg-accent')
    expect(segments[3]!.className).toContain('bg-track')
    expect(screen.getByRole('textbox', { name: "Yesterday's win, in one line" })).toBeInTheDocument()
  })

  it('shows Close, Back and Skip only when their handler is passed; Next always, primary and last', async () => {
    const user = userEvent.setup()
    const { rerender } = render(<Flow />)
    expect(screen.queryByRole('button', { name: 'Close' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Back' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Skip' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Next' })).toHaveAttribute('data-variant', 'primary')

    const onClose = vi.fn()
    const onBack = vi.fn()
    const onSkip = vi.fn()
    rerender(<Flow onClose={onClose} onBack={onBack} onSkip={onSkip} nextLabel="Start the day" />)
    const close = screen.getByRole('button', { name: 'Close' })
    const back = screen.getByRole('button', { name: 'Back' })
    const skip = screen.getByRole('button', { name: 'Skip' })
    const next = screen.getByRole('button', { name: 'Start the day' })
    expect(back).toHaveAttribute('data-variant', 'secondary')
    expect(skip).toHaveAttribute('data-variant', 'ghost')
    const bar = next.closest('[data-action-bar]')!
    expect([...bar.querySelectorAll('button')]).toEqual([back, skip, next])
    await user.click(close)
    await user.click(back)
    await user.click(skip)
    expect([onClose, onBack, onSkip].map((fn) => fn.mock.calls.length)).toEqual([1, 1, 1])

    rerender(<Flow onClose={onClose} closeLabel="Close and keep my progress" />)
    expect(screen.getByRole('button', { name: 'Close and keep my progress' })).toBeInTheDocument()
  })

  it('puts the aside in the top row, on a line of its own on a phone', () => {
    render(<Flow aside={<button type="button">Switch to a short day</button>} onClose={() => {}} />)
    const aside = screen.getByRole('button', { name: 'Switch to a short day' }).parentElement!
    expect(aside.className).toContain('max-md:basis-full')
    expect(aside.className).toContain('max-md:order-last')
    // The name shortens; the count never does.
    expect(screen.getByText('Morning').className).toContain('truncate')
    expect(screen.getByText('Step 3 of 8').className).toContain('shrink-0')
  })

  it('forwards a ref to its root and to the ActionBar', () => {
    const flow = createRef<HTMLDivElement>()
    const bar = createRef<HTMLDivElement>()
    render(
      <>
        <StepFlow ref={flow} label="Set up Fitness" step={1} of={5} title="About you" onNext={() => {}} />
        <ActionBar ref={bar} data-testid="bar" />
      </>,
    )
    expect(flow.current).toHaveAttribute('data-step-flow')
    expect(bar.current).toBe(screen.getByTestId('bar'))
  })

  it('nextLoading shows the spinner, keeps the words and takes no second press', async () => {
    const user = userEvent.setup()
    const onNext = vi.fn()
    render(<Flow onNext={onNext} nextLoading />)
    const next = screen.getByRole('button', { name: 'Next' })
    expect(next).toHaveAttribute('aria-busy', 'true')
    expect(next.querySelector('[data-spinner]')).not.toBeNull()
    await user.click(next)
    await user.click(screen.getByRole('textbox'))
    await user.keyboard('{Enter}')
    expect(onNext).not.toHaveBeenCalled()
  })
})

describe('StepFlow focus', () => {
  it('moves focus to the title when the flow opens and on every step', () => {
    const { rerender } = render(<Flow step={1} title="First, close yesterday" children={<p>Nothing to close.</p>} />)
    expect(heading()).toHaveFocus()
    expect(heading()).toHaveAttribute('tabindex', '-1')
    screen.getByRole('button', { name: 'Next' }).focus()
    rerender(<Flow step={2} title="Good morning. How are you today?" children={<p>Check-in</p>} />)
    expect(heading()).toHaveFocus()
    expect(heading()).toHaveTextContent('Good morning. How are you today?')
  })

  it('off touch hands focus to the field marked data-autofocus', () => {
    const { rerender } = render(<Flow step={1} children={<p>Nothing to close.</p>} />)
    rerender(
      <Flow step={2}>
        <Field id="new-priority" label="New priority">
          <Input data-autofocus="" />
        </Field>
      </Flow>,
    )
    expect(screen.getByRole('textbox', { name: 'New priority' })).toHaveFocus()
  })

  it('on touch focus always goes to the title, so the keyboard does not jump up', () => {
    windowOf(1440, true)
    render(
      <Flow>
        <Field id="new-priority" label="New priority">
          <Input data-autofocus="" />
        </Field>
      </Flow>,
    )
    expect(heading()).toHaveFocus()
  })

  it('on a phone too', () => {
    windowOf(390)
    render(
      <Flow>
        <Input aria-label="Your answer" data-autofocus="" />
      </Flow>,
    )
    expect(heading()).toHaveFocus()
  })
})

describe('StepFlow Enter', () => {
  it('Enter in a one-line field is Next', async () => {
    const user = userEvent.setup()
    const onNext = vi.fn()
    render(<Flow onNext={onNext} />)
    await user.click(screen.getByRole('textbox'))
    await user.keyboard('{Enter}')
    expect(onNext).toHaveBeenCalledTimes(1)
  })

  it('leaves Enter alone in a textarea, on a button and in a field marked data-enter="own"', async () => {
    const user = userEvent.setup()
    const onNext = vi.fn()
    const onSkip = vi.fn()
    const add = vi.fn()
    render(
      <Flow onNext={onNext} onSkip={onSkip}>
        <Field label="One line each">
          <Textarea />
        </Field>
        <Field id="new-priority" label="New priority">
          <Input
            data-enter="own"
            onKeyDown={(e) => {
              if (e.key === 'Enter') add()
            }}
          />
        </Field>
      </Flow>,
    )
    const textarea = screen.getByRole('textbox', { name: 'One line each' })
    await user.click(textarea)
    await user.keyboard('milk{Enter}bread')
    expect(textarea).toHaveValue('milk\nbread')

    await user.click(screen.getByRole('textbox', { name: 'New priority' }))
    await user.keyboard('{Enter}')
    expect(add).toHaveBeenCalledTimes(1)

    screen.getByRole('button', { name: 'Skip' }).focus()
    await user.keyboard('{Enter}')
    expect(onSkip).toHaveBeenCalledTimes(1)
    expect(onNext).not.toHaveBeenCalled()
  })

  it('leaves Enter alone with a modifier, when the module handled it, and in a portal', async () => {
    const user = userEvent.setup()
    const onNext = vi.fn()
    render(
      <Flow onNext={onNext}>
        <div
          onKeyDown={(e) => {
            // Morning's wrapper: Ctrl or Cmd + Enter is its own, and a radio's Enter too.
            if (e.key === 'Enter' && e.currentTarget.dataset.handled === 'yes') e.preventDefault()
          }}
          data-handled="yes"
        >
          <Input aria-label="Handled" />
        </div>
        <Input aria-label="Plain" />
        {createPortal(<Input aria-label="In a dialog" />, document.body)}
      </Flow>,
    )
    await user.click(screen.getByRole('textbox', { name: 'Handled' }))
    await user.keyboard('{Enter}')
    await user.click(screen.getByRole('textbox', { name: 'Plain' }))
    await user.keyboard('{Shift>}{Enter}{/Shift}{Control>}{Enter}{/Control}')
    await user.click(screen.getByRole('textbox', { name: 'In a dialog' }))
    await user.keyboard('{Enter}')
    expect(onNext).not.toHaveBeenCalled()
  })
})

describe('StepFlow error', () => {
  function Missing(props: FlowProps) {
    return (
      <Flow errorField="new-priority" {...props}>
        <Field id="new-priority" label="New priority" hint="Add one to go on">
          <Input />
        </Field>
        <button type="button">Elsewhere</button>
      </Flow>
    )
  }

  it('shows what is missing beside the buttons as a warning alert and moves focus to the field', () => {
    const { rerender } = render(<Missing />)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    screen.getByRole('button', { name: 'Elsewhere' }).focus()
    rerender(<Missing error="Add one priority to go on" />)
    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('Add one priority to go on')
    expect(alert.className).toContain('text-warn-ink')
    expect(alert.className).not.toMatch(/-out\b|-out-/)
    expect(alert.closest('[data-action-bar]')).not.toBeNull()
    expect(alert.querySelector('svg')).not.toBeNull()
    const field = screen.getByRole('textbox', { name: 'New priority' })
    expect(field).toHaveFocus()
    // Tied to the field, after its own hint; a nudge, so the field is not marked invalid.
    expect(field).toHaveAccessibleDescription('Add one to go on Add one priority to go on')
    expect(field.getAttribute('aria-describedby')!.split(' ')).toContain(alert.id)
    expect(field).not.toHaveAttribute('aria-invalid')

    rerender(<Missing />)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(field).toHaveAccessibleDescription('Add one to go on')
  })

  it('Next pressed again with the answer still missing sends focus back to the field', async () => {
    const user = userEvent.setup()
    const onNext = vi.fn()
    render(<Missing error="Add one priority to go on" onNext={onNext} />)
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(onNext).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('textbox', { name: 'New priority' })).toHaveFocus()
    // Enter in the field shows the same thing: Next runs, focus stays.
    await user.keyboard('{Enter}')
    expect(onNext).toHaveBeenCalledTimes(2)
    expect(screen.getByRole('textbox', { name: 'New priority' })).toHaveFocus()
  })

  it('moves focus into a group that cannot take it itself: the tab stop of an OptionGroup or a Scale', async () => {
    const user = userEvent.setup()
    const answers = (error?: string) => (
      <Flow errorField="answer" error={error}>
        <OptionGroup id="answer" label="Your answer" value="b" onValueChange={() => {}}>
          <Option value="a" title="Walk" />
          <Option value="b" title="Swim" />
        </OptionGroup>
      </Flow>
    )
    const { rerender, unmount } = render(answers())
    rerender(answers('Pick one to go on'))
    // The chosen answer holds the group's one tab stop.
    expect(screen.getByRole('radio', { name: 'Swim' })).toHaveFocus()
    expect(screen.getByRole('radiogroup', { name: 'Your answer' })).toHaveAccessibleDescription('Pick one to go on')
    unmount()

    render(
      <Flow errorField="energy" error="Pick one to go on">
        <Scale id="energy" label="Energy" value={null} onValueChange={() => {}} />
      </Flow>,
    )
    expect(screen.getByRole('radio', { name: '1 of 5' })).toHaveFocus()
    // Next pressed again sends focus back into the group, not onto Next.
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByRole('radio', { name: '1 of 5' })).toHaveFocus()
  })

  it('prints no `out` class inside Calm', () => {
    const { container } = render(
      <Calm>
        <Missing error="Pick one to go on" />
      </Calm>,
    )
    expect(container.innerHTML).not.toMatch(/\b(text|bg|border|ring)-out\b/)
  })
})

describe('ActionBar', () => {
  it('holds its start on the left and the buttons on the right, with the row above them', () => {
    render(
      <ActionBar data-testid="session-bar" above={<p data-testid="rest-bar">Rest 1:40</p>} start={<span>Exercise 2 of 6</span>}>
        <button type="button">Finish</button>
      </ActionBar>,
    )
    const bar = screen.getByTestId('session-bar')
    expect(bar).toContainElement(screen.getByTestId('rest-bar'))
    expect(bar.textContent).toBe('Rest 1:40Exercise 2 of 6Finish')
    expect(screen.getByText('Exercise 2 of 6').parentElement!.className).toContain('mr-auto')
  })

  it('without a start the buttons still sit on the right', () => {
    render(
      <ActionBar data-testid="bar">
        <button type="submit">Save settings</button>
      </ActionBar>,
    )
    expect(screen.getByRole('button', { name: 'Save settings' }).parentElement!.className).toContain('justify-end')
  })

  it('sticks above the dock with the shell variables and keeps clear of the safe area; edge to edge on a phone', () => {
    render(<ActionBar data-testid="bar" />)
    const bar = screen.getByTestId('bar')
    for (const name of ['sticky', 'bottom-(--shell-bottom)', 'border-t', 'border-line', 'bg-surface', 'px-3', 'pt-3', 'not-in-data-sheet:max-md:-mx-(--page-x)']) {
      expect(bar.className.split(' ')).toContain(name)
    }
    expect(bar.className).toContain('env(safe-area-inset-bottom)-var(--shell-bottom)')
    expect(bar.className).not.toMatch(/bottom-\[\d/)
  })

  it('as the last part of a sheet it takes the sheet\'s hairline and padding, so no line is drawn twice', () => {
    render(
      <Sheet>
        <SheetSection title="Squat">fields</SheetSection>
        <ActionBar data-testid="bar">
          <button type="button">Log set</button>
        </ActionBar>
      </Sheet>,
    )
    const bar = screen.getByTestId('bar')
    // The sheet's divide line is the bar's top line; its own border goes, and it lines up with the sections.
    expect(bar.parentElement).toHaveAttribute('data-sheet')
    expect(bar.className.split(' ')).toEqual(expect.arrayContaining(['[[data-sheet]>&]:border-t-0', '[[data-sheet]>&]:px-(--card-pad)']))
  })

  it('lets a focused field scroll clear of it while one is in the page, and puts the page back after', () => {
    const page = document.documentElement.style
    const first = render(<ActionBar />)
    const second = render(<ActionBar />)
    expect(page.scrollPaddingBottom).toContain('var(--shell-bottom)')
    first.unmount()
    expect(page.scrollPaddingBottom).toContain('var(--shell-bottom)')
    second.unmount()
    expect(page.scrollPaddingBottom).toBe('')
  })
})
