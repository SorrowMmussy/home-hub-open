import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createRef, useRef, useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setPresentMode } from '../present'
import { Field } from './field'
import { DateField, FileField, NumberField, Option, OptionGroup, Scale, TimeField, type NumberFieldProps, type ScaleProps } from './fields'
import { Calm } from './page'

// Present mode is a per-device setting in localStorage: every test starts with it off.
beforeEach(() => {
  localStorage.clear()
  setPresentMode(false)
})
afterEach(() => {
  setPresentMode(false)
  vi.useRealTimers()
})

// Any `out` colour class (`text-out-ink`, `border-out`, `bg-out-soft`, `ring-out`), but not `outline-*`.
const OUT = /-out(?![a-z])/
const outClasses = (root: HTMLElement) => [...root.querySelectorAll('[class]')].map((el) => el.getAttribute('class') ?? '').filter((c) => OUT.test(c))

/* ---------- NumberField ---------- */

/** A NumberField the way a module holds one: the value in state, every change reported to `spy`. */
function Num({ start = null, spy, ...props }: Partial<NumberFieldProps> & { start?: number | null; spy?: (value: number | null) => void }) {
  const [value, setValue] = useState<number | null>(start)
  return (
    <NumberField
      label="Weight"
      value={value}
      onValueChange={(next) => {
        setValue(next)
        spy?.(next)
      }}
      {...props}
    />
  )
}

describe('NumberField', () => {
  it('is a text box named by its label, never type="number", with spinbutton values and the unit inside', () => {
    render(<Num start={75.8} step={0.1} min={30} max={300} unit="kg" />)
    const box = screen.getByRole('spinbutton', { name: 'Weight' })
    expect(box).toHaveAttribute('type', 'text')
    expect(box).toHaveAttribute('inputmode', 'decimal')
    expect(box).toHaveValue('75.8')
    expect(box).toHaveAttribute('aria-valuenow', '75.8')
    expect(box).toHaveAttribute('aria-valuemin', '30')
    expect(box).toHaveAttribute('aria-valuemax', '300')
    expect(box).toHaveAttribute('aria-valuetext', '75.8 kg')
    expect(screen.getByText('kg')).toHaveAttribute('aria-hidden', 'true')
    expect(screen.getByLabelText('Weight')).toBe(box)
  })

  it('asks a phone for the number pad when the step is whole', () => {
    render(<Num label="Days a week" start={4} min={2} max={6} />)
    expect(screen.getByRole('spinbutton', { name: 'Days a week' })).toHaveAttribute('inputmode', 'numeric')
  })

  it('shows the decimals of its step and a real minus', () => {
    const { rerender } = render(<NumberField label="Weight" value={76} step={0.1} />)
    expect(screen.getByRole('spinbutton')).toHaveValue('76.0')
    rerender(<NumberField label="Weight" value={-3} />)
    expect(screen.getByRole('spinbutton')).toHaveValue('−3')
    rerender(<NumberField label="Weight" value={null} placeholder="7" />)
    expect(screen.getByRole('spinbutton')).toHaveValue('')
    expect(screen.getByRole('spinbutton')).toHaveAttribute('placeholder', '7')
    expect(screen.getByRole('spinbutton')).not.toHaveAttribute('aria-valuenow')
  })

  it.each([
    ['12', 12],
    ['12,5', 12.5],
    ['12.5', 12.5],
    ['', null],
    ['abc', null],
    ['-3', -3],
    ['−3', -3],
    [' 7 ', 7],
    ['1e3', null],
    [',5', 0.5],
  ])('typing %j hands over %s and keeps what was typed', async (typed, expected) => {
    const spy = vi.fn()
    render(<Num start={5} spy={spy} />)
    const box = screen.getByRole('spinbutton', { name: 'Weight' })
    const user = userEvent.setup()
    await user.clear(box)
    if (typed) await user.type(box, typed)
    expect(spy).toHaveBeenLastCalledWith(expected)
    expect(box).toHaveValue(typed)
  })

  it('writes a typed comma as a point when focus leaves, and never rounds what was typed', async () => {
    render(
      <>
        <Num start={75.8} step={0.1} />
        <Num label="Days" start={4} />
      </>,
    )
    const user = userEvent.setup()
    const weight = screen.getByRole('spinbutton', { name: 'Weight' })
    await user.clear(weight)
    await user.type(weight, '76,0')
    expect(weight).toHaveValue('76,0')
    await user.tab()
    expect(weight).toHaveValue('76.0')
    const days = screen.getByRole('spinbutton', { name: 'Days' })
    await user.clear(days)
    await user.type(days, '12,5')
    await user.tab()
    expect(days).toHaveValue('12.5')
  })

  it('keeps an unreadable text when focus leaves, and takes a new value from outside', async () => {
    const { rerender } = render(<NumberField label="Weight" value={75.8} step={0.1} onValueChange={() => {}} />)
    const user = userEvent.setup()
    const box = screen.getByRole('spinbutton')
    await user.clear(box)
    await user.type(box, 'abc')
    await user.tab()
    expect(box).toHaveValue('abc')
    rerender(<NumberField label="Weight" value={90} step={0.1} onValueChange={() => {}} />)
    expect(box).toHaveValue('90.0')
  })

  it('names its step buttons from the label, or with the words the module passes', () => {
    render(
      <>
        <NumberField label="Weight" value={80} />
        <NumberField label="Height" value={180} decreaseLabel="1 cm less" increaseLabel="1 cm more" />
        <NumberField label="VAT rate" value={21} />
      </>,
    )
    expect(screen.getByRole('button', { name: 'Decrease weight' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Increase weight' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '1 cm less' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '1 cm more' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Increase VAT rate' })).toBeInTheDocument()
    // The step buttons are not extra tab stops: the arrow keys step from the box.
    expect(screen.getByRole('button', { name: 'Increase weight' })).toHaveAttribute('tabindex', '-1')
  })

  it('steps by its step without float noise, and focus stays in the box', async () => {
    const spy = vi.fn()
    render(<Num start={75.8} step={0.1} spy={spy} />)
    const user = userEvent.setup()
    const box = screen.getByRole('spinbutton')
    box.focus()
    await user.click(screen.getByRole('button', { name: 'Increase weight' }))
    expect(spy).toHaveBeenLastCalledWith(75.9)
    expect(box).toHaveValue('75.9')
    expect(box).toHaveFocus()
    await user.click(screen.getByRole('button', { name: 'Decrease weight' }))
    await user.click(screen.getByRole('button', { name: 'Decrease weight' }))
    expect(spy).toHaveBeenLastCalledWith(75.7)
    expect(box).toHaveValue('75.7')
  })

  it('steps with the arrow keys', async () => {
    const spy = vi.fn()
    render(<Num start={4} min={2} max={6} spy={spy} />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('spinbutton'))
    await user.keyboard('{ArrowUp}')
    expect(spy).toHaveBeenLastCalledWith(5)
    await user.keyboard('{ArrowDown}{ArrowDown}')
    expect(spy).toHaveBeenLastCalledWith(3)
    expect(screen.getByRole('spinbutton')).toHaveValue('3')
  })

  it('stops the buttons and the keys at min and max, and turns the button at the end off', async () => {
    const spy = vi.fn()
    render(<Num start={299.95} step={0.1} min={30} max={300} spy={spy} />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Increase weight' }))
    expect(spy).toHaveBeenLastCalledWith(300)
    expect(screen.getByRole('spinbutton')).toHaveValue('300.0')
    expect(screen.getByRole('button', { name: 'Increase weight' })).toBeDisabled()
    await user.click(screen.getByRole('spinbutton'))
    await user.keyboard('{ArrowUp}')
    expect(spy).toHaveBeenCalledTimes(1)
  })

  it('hands over a typed number outside min and max as typed, for the module to explain', async () => {
    const spy = vi.fn()
    render(<Num start={75} min={35} max={300} spy={spy} />)
    const user = userEvent.setup()
    const box = screen.getByRole('spinbutton')
    await user.clear(box)
    await user.type(box, '400')
    expect(spy).toHaveBeenLastCalledWith(400)
    await user.tab()
    expect(box).toHaveValue('400')
    // A step from outside the range comes back inside it.
    await user.click(screen.getByRole('button', { name: 'Decrease weight' }))
    expect(spy).toHaveBeenLastCalledWith(300)
  })

  it('starts the first step of an empty field from startAt', async () => {
    const spy = vi.fn()
    render(<Num label="Hours slept" step={0.5} min={0} max={14} startAt={7} placeholder="7" increaseLabel="Half an hour more" spy={spy} />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Half an hour more' }))
    expect(spy).toHaveBeenLastCalledWith(7.5)
    expect(screen.getByRole('spinbutton', { name: 'Hours slept' })).toHaveValue('7.5')
  })

  it('lands the first step of an empty field without startAt on min', async () => {
    const spy = vi.fn()
    render(<Num label="Days" min={1} max={31} spy={spy} />)
    await userEvent.setup().click(screen.getByRole('button', { name: 'Increase days' }))
    expect(spy).toHaveBeenLastCalledWith(1)
  })

  it('repeats while a step button is held, and the click at the end adds nothing', () => {
    vi.useFakeTimers()
    const spy = vi.fn()
    render(<Num start={10} spy={spy} />)
    const plus = screen.getByRole('button', { name: 'Increase weight' })
    fireEvent.pointerDown(plus, { button: 0 })
    expect(spy).not.toHaveBeenCalled()
    act(() => {
      vi.advanceTimersByTime(400)
    })
    expect(spy).toHaveBeenLastCalledWith(11)
    act(() => {
      vi.advanceTimersByTime(160)
    })
    expect(spy).toHaveBeenLastCalledWith(13)
    fireEvent.pointerUp(plus)
    fireEvent.click(plus)
    act(() => {
      vi.advanceTimersByTime(1000)
    })
    expect(spy).toHaveBeenCalledTimes(3)
    expect(screen.getByRole('spinbutton')).toHaveValue('13')
  })

  it('keeps a pointer press from taking focus, and a click without a pointer steps once', () => {
    const spy = vi.fn()
    render(<Num start={10} spy={spy} />)
    const plus = screen.getByRole('button', { name: 'Increase weight' })
    expect(fireEvent.pointerDown(plus, { button: 0 })).toBe(false)
    expect(fireEvent.mouseDown(plus)).toBe(false)
    fireEvent.pointerUp(plus)
    fireEvent.click(plus)
    fireEvent.click(plus) // a screen reader's press: no pointer before it
    expect(spy).toHaveBeenCalledTimes(2)
  })

  it('commits once on Enter and once when focus leaves, never twice for the same edit', async () => {
    const commit = vi.fn()
    render(
      <>
        <Num start={75.8} step={0.1} onCommit={commit} />
        <button type="button">Next</button>
      </>,
    )
    const user = userEvent.setup()
    const box = screen.getByRole('spinbutton')
    await user.clear(box)
    await user.type(box, '76,4{Enter}')
    expect(commit).toHaveBeenCalledTimes(1)
    expect(commit).toHaveBeenLastCalledWith(76.4)
    expect(box).toHaveValue('76.4')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(commit).toHaveBeenCalledTimes(1)
    await user.click(box)
    await user.keyboard('{ArrowUp}')
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(commit).toHaveBeenCalledTimes(2)
    expect(commit).toHaveBeenLastCalledWith(76.5)
  })

  it('does not commit when a step button is pressed while typing', async () => {
    const commit = vi.fn()
    render(<Num start={75.8} step={0.1} onCommit={commit} />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('spinbutton'))
    await user.click(screen.getByRole('button', { name: 'Increase weight' }))
    expect(commit).not.toHaveBeenCalled()
  })

  it('cancels on Esc, and the blur after a cancel commits nothing', async () => {
    const commit = vi.fn()
    const cancel = vi.fn()
    const outer = vi.fn()
    render(
      <div onKeyDown={(e) => e.key === 'Escape' && outer()}>
        <Num start={75.8} step={0.1} onCommit={commit} onCancel={cancel} />
        <button type="button">Next</button>
      </div>,
    )
    const user = userEvent.setup()
    await user.type(screen.getByRole('spinbutton'), '1')
    await user.keyboard('{Escape}')
    expect(cancel).toHaveBeenCalledTimes(1)
    expect(outer).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(commit).not.toHaveBeenCalled()
  })

  it('leaves Enter and Esc alone without onCommit and onCancel', async () => {
    const submit = vi.fn((e: React.FormEvent) => e.preventDefault())
    render(
      <form onSubmit={submit}>
        <Num start={4} />
      </form>,
    )
    await userEvent.setup().type(screen.getByRole('spinbutton'), '{Enter}')
    expect(submit).toHaveBeenCalledTimes(1)
  })

  it('is described by its hint, its error and "Optional", and keeps the label as its name', () => {
    render(<NumberField label="Weight" value={20} optional hint="Your weight this morning" error="Enter a weight from 35 to 300 kg." />)
    const box = screen.getByRole('spinbutton')
    expect(box).toHaveAccessibleName('Weight')
    expect(box).toHaveAccessibleDescription('Optional Your weight this morning Enter a weight from 35 to 300 kg.')
    expect(box).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('alert')).toHaveTextContent('Enter a weight from 35 to 300 kg.')
    expect(box.className).toContain('aria-invalid:border-out')
  })

  it('draws an error in the warning colours inside Calm', () => {
    const { container } = render(
      <Calm>
        <NumberField label="Days" value={40} error="Enter 1 to 31 days." />
      </Calm>,
    )
    expect(screen.getByRole('spinbutton').className).toContain('aria-invalid:border-warn')
    expect(screen.getByRole('alert').className).toContain('text-warn-ink')
    expect(outClasses(container)).toEqual([])
  })

  it('turns off typing and stepping when disabled, and stepping when read-only', async () => {
    const spy = vi.fn()
    const { rerender } = render(<NumberField label="Weight" value={80} disabled onValueChange={spy} />)
    expect(screen.getByRole('spinbutton')).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Increase weight' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Decrease weight' })).toBeDisabled()
    rerender(<NumberField label="Weight" value={80} readOnly onValueChange={spy} />)
    const box = screen.getByRole('spinbutton')
    expect(box).toHaveAttribute('readonly')
    expect(screen.getByRole('button', { name: 'Increase weight' })).toBeDisabled()
    const user = userEvent.setup()
    await user.click(box)
    await user.keyboard('{ArrowUp}')
    expect(spy).not.toHaveBeenCalled()
  })

  it('is 36 high with a mouse and 44 on touch with 16px text; size="lg" draws 48px buttons', () => {
    const { rerender } = render(<NumberField label="Weight" value={80} />)
    expect(screen.getByRole('spinbutton').className).toContain('h-(--control-h)')
    expect(screen.getByRole('spinbutton').className).toContain('touch:text-field')
    expect(screen.getByRole('button', { name: 'Increase weight' }).className).toContain('h-(--control-h)')
    rerender(<NumberField label="Weight" value={80} size="lg" />)
    const plus = screen.getByRole('button', { name: 'Increase weight' })
    expect(plus.className).toContain('size-12')
    expect(plus.className).not.toContain('h-(--control-h)')
    expect(screen.getByRole('spinbutton').className).toContain('h-12')
  })

  it('in Present mode with private shows a mask until it has focus, and keeps the number out of the page', async () => {
    act(() => setPresentMode(true))
    const { container } = render(<NumberField label="Amount" value={1250} private unit="€" onValueChange={() => {}} />)
    const box = screen.getByRole('spinbutton', { name: 'Amount' })
    expect(box).toHaveValue('')
    expect(box).toHaveAttribute('data-masked')
    expect(box).not.toHaveAttribute('aria-valuenow')
    expect(box).not.toHaveAttribute('aria-valuetext')
    expect(screen.getByText('••••')).toHaveAttribute('aria-hidden', 'true')
    expect(container.innerHTML).not.toContain('1250')
    await userEvent.setup().click(box)
    expect(box).toHaveValue('1250')
    expect(screen.queryByText('••••')).toBeNull()
  })

  it('puts id, data-* and aria-* on the box itself and forwards its ref there', () => {
    const ref = createRef<HTMLInputElement>()
    render(<NumberField ref={ref} label="Weight" value={80} id="weight" data-testid="weight-value" aria-describedby="extra" name="kg" />)
    const box = screen.getByTestId('weight-value')
    expect(box).toBe(ref.current)
    expect(box).toHaveAttribute('id', 'weight')
    expect(box).toHaveAttribute('name', 'kg')
    expect(box).toHaveAttribute('aria-describedby', 'extra')
    expect(box).toHaveAccessibleName('Weight')
  })

  it('keeps its name with labelHidden', () => {
    render(<NumberField label="Actual minutes for Call the bank" labelHidden value={20} unit="min" step={5} />)
    expect(screen.getByRole('spinbutton', { name: 'Actual minutes for Call the bank' })).toHaveValue('20')
    expect(screen.getByText('Actual minutes for Call the bank').parentElement).toHaveClass('sr-only')
  })
})

/* ---------- Scale ---------- */

function Rating({ start = null, spy, ...props }: Partial<ScaleProps> & { start?: number | null; spy?: (value: number | null) => void }) {
  const [value, setValue] = useState<number | null>(start)
  return (
    <Scale
      label="Energy"
      value={value}
      onValueChange={(next) => {
        setValue(next)
        spy?.(next)
      }}
      {...props}
    />
  )
}

describe('Scale', () => {
  it('is a radiogroup of numbered boxes named "n of max", the label naming the group', () => {
    render(<Rating />)
    const group = screen.getByRole('radiogroup', { name: 'Energy' })
    const boxes = within(group).getAllByRole('radio')
    expect(boxes.map((b) => b.textContent)).toEqual(['1', '2', '3', '4', '5'])
    expect(boxes.map((b) => b.getAttribute('aria-label'))).toEqual(['1 of 5', '2 of 5', '3 of 5', '4 of 5', '5 of 5'])
    for (const box of boxes) expect(box).toHaveAttribute('aria-checked', 'false')
    // Nothing chosen: the first box holds the one tab stop.
    expect(boxes.map((b) => b.tabIndex)).toEqual([0, -1, -1, -1, -1])
  })

  it('names a box with its word as written, for all words or for some', () => {
    const { rerender } = render(<Rating labels={['Rough', 'Poor', 'OK', 'Good', 'Great']} />)
    expect(screen.getByRole('radio', { name: '3 of 5, OK' })).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: '5 of 5, Great' })).toBeInTheDocument()
    rerender(<Rating label="How hard was it?" min={1} max={10} labels={{ 1: 'very easy', 3: 'moderate', 5: 'hard', 7: 'very hard', 10: 'as hard as it gets' }} />)
    expect(screen.getAllByRole('radio')).toHaveLength(10)
    expect(screen.getByRole('radio', { name: '7 of 10, very hard' })).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: '8 of 10' })).toBeInTheDocument()
    // The words at the ends are drawn under the first and last box.
    expect(screen.getByText('very easy')).toHaveClass('text-micro', 'text-fg-3')
    expect(screen.getByText('as hard as it gets')).toHaveClass('text-micro', 'text-fg-3')
  })

  it('draws lowLabel and highLabel under the ends', () => {
    render(<Rating lowLabel="Low" highLabel="High" />)
    expect(screen.getByText('Low')).toHaveClass('text-micro', 'text-fg-3')
    expect(screen.getByText('High')).toHaveClass('text-micro', 'text-fg-3')
  })

  it('fills the chosen box with the accent, gives it the tab stop and writes its word under the row', () => {
    render(<Rating start={3} labels={['Empty', 'Low', 'OK', 'Good', 'Charged']} />)
    const chosen = screen.getByRole('radio', { name: '3 of 5, OK' })
    expect(chosen).toHaveAttribute('aria-checked', 'true')
    expect(chosen).toHaveClass('bg-accent', 'text-accent-fg')
    expect(chosen).toHaveAttribute('tabindex', '0')
    expect(screen.getByRole('radio', { name: '1 of 5, Empty' })).toHaveAttribute('tabindex', '-1')
    expect(screen.getByText('OK', { selector: 'span' })).toHaveClass('text-meta', 'font-medium')
  })

  it('picks on a tap; with clearable a second tap on the chosen box clears it', async () => {
    const spy = vi.fn()
    const user = userEvent.setup()
    const { unmount } = render(<Rating spy={spy} />)
    await user.click(screen.getByRole('radio', { name: '4 of 5' }))
    expect(spy).toHaveBeenLastCalledWith(4)
    await user.click(screen.getByRole('radio', { name: '4 of 5' }))
    expect(spy).toHaveBeenLastCalledWith(4)
    expect(screen.getByRole('radio', { name: '4 of 5' })).toHaveAttribute('aria-checked', 'true')
    unmount()
    render(<Rating start={4} clearable spy={spy} />)
    await user.click(screen.getByRole('radio', { name: '4 of 5' }))
    expect(spy).toHaveBeenLastCalledWith(null)
    expect(screen.getByRole('radio', { name: '4 of 5' })).toHaveAttribute('aria-checked', 'false')
  })

  it('moves and picks with the arrow keys, wrapping at the ends, and Home and End', async () => {
    const spy = vi.fn()
    render(<Rating spy={spy} />)
    const user = userEvent.setup()
    await user.tab()
    expect(screen.getByRole('radio', { name: '1 of 5' })).toHaveFocus()
    await user.keyboard('{ArrowRight}')
    expect(spy).toHaveBeenLastCalledWith(2)
    expect(screen.getByRole('radio', { name: '2 of 5' })).toHaveFocus()
    expect(screen.getByRole('radio', { name: '2 of 5' })).toHaveAttribute('aria-checked', 'true')
    await user.keyboard('{ArrowLeft}{ArrowLeft}')
    expect(spy).toHaveBeenLastCalledWith(5)
    expect(screen.getByRole('radio', { name: '5 of 5' })).toHaveFocus()
    await user.keyboard('{Home}')
    expect(spy).toHaveBeenLastCalledWith(1)
    await user.keyboard('{End}')
    expect(spy).toHaveBeenLastCalledWith(5)
    await user.keyboard('{ArrowDown}')
    expect(spy).toHaveBeenLastCalledWith(1)
  })

  it('puts optionProps on each box and its own hooks on the group', () => {
    const ref = createRef<HTMLDivElement>()
    render(<Scale ref={ref} label="Energy" value={null} onValueChange={() => {}} data-testid="energy" optionProps={(n) => ({ 'data-testid': `energy-${n}` })} />)
    expect(screen.getByTestId('energy')).toBe(ref.current)
    expect(screen.getByTestId('energy')).toHaveAttribute('role', 'radiogroup')
    expect(screen.getByTestId('energy-3')).toHaveAttribute('aria-label', '3 of 5')
  })

  it('is described by its hint, its error and "Optional"', () => {
    render(<Rating optional hint="How you feel right now" error="Pick how you feel, from 1 to 5." />)
    const group = screen.getByRole('radiogroup', { name: 'Energy' })
    expect(group).toHaveAccessibleDescription('Optional How you feel right now Pick how you feel, from 1 to 5.')
    expect(group).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('alert')).toHaveTextContent('Pick how you feel, from 1 to 5.')
    expect(screen.getByRole('radio', { name: '1 of 5' })).toHaveClass('border-out')
  })

  it('draws an error in the warning colours inside Calm', () => {
    const { container } = render(
      <Calm>
        <Rating error="Pick how you feel, from 1 to 5." />
      </Calm>,
    )
    expect(screen.getByRole('radio', { name: '1 of 5' })).toHaveClass('border-warn')
    expect(outClasses(container)).toEqual([])
  })

  it('turns every box off when disabled', () => {
    render(<Rating start={2} disabled />)
    for (const box of screen.getAllByRole('radio')) expect(box).toBeDisabled()
    expect(screen.getByRole('radiogroup')).toHaveAttribute('aria-disabled', 'true')
  })

  it('is one row of up to seven boxes, and ten boxes take two rows of five on a phone; each box is 44 on touch', () => {
    const { rerender } = render(<Rating />)
    expect(screen.getByRole('radiogroup').style.getPropertyValue('--scale-phone-cols')).toBe('5')
    rerender(<Rating min={1} max={10} />)
    const group = screen.getByRole('radiogroup')
    expect(group.style.getPropertyValue('--scale-cols')).toBe('10')
    expect(group.style.getPropertyValue('--scale-phone-cols')).toBe('5')
    expect(group.className).toContain('md:grid-cols-[repeat(var(--scale-cols),minmax(0,1fr))]')
    for (const box of screen.getAllByRole('radio')) expect(box.className).toContain('h-(--control-h) min-w-(--control-h)')
  })
})

/* ---------- OptionGroup, Option ---------- */

const ANSWERS = (
  <>
    <Option value="live" title="Go live tonight" description="Real data from 03:00." />
    <Option value="test" title="Test one more week" description="The safe choice." price="€14" recommended />
    <Option value="private" title="Go live for Private only" description="Home stays on test data." />
  </>
)

function Answers({ start = null, spy, submit, disabled, keysWithin }: { start?: string | null; spy?: (v: string) => void; submit?: (v: string) => void; disabled?: boolean; keysWithin?: React.RefObject<HTMLElement | null> }) {
  const [value, setValue] = useState<string | null>(start)
  return (
    <OptionGroup
      label="Your answer"
      value={value}
      onValueChange={(next) => {
        setValue(next)
        spy?.(next)
      }}
      onSubmit={submit}
      disabled={disabled}
      keysWithin={keysWithin}
      data-testid="answers"
    >
      <Option value="live" title="Go live tonight" description="Real data from 03:00." />
      <Option value="test" title="Test one more week" description="The safe choice." price="€14" recommended data-testid="answer-test" />
      <Option value="later" title="Ask again later" disabled />
      <Option value="private" title="Go live for Private only" description="Home stays on test data." />
    </OptionGroup>
  )
}

describe('OptionGroup', () => {
  it('is a radiogroup of big answers named by their title and described by badge, trade-off and price', () => {
    render(
      <OptionGroup label="Your answer" value="test" onValueChange={() => {}}>
        {ANSWERS}
      </OptionGroup>,
    )
    const group = screen.getByRole('radiogroup', { name: 'Your answer' })
    const answers = within(group).getAllByRole('radio')
    expect(answers).toHaveLength(3)
    const test = screen.getByRole('radio', { name: 'Test one more week' })
    expect(test).toHaveAccessibleDescription('Recommended The safe choice. €14')
    expect(screen.getByRole('radio', { name: 'Go live tonight' })).toHaveAccessibleDescription('Real data from 03:00.')
    // Each answer shows its number key, hidden from the name.
    expect(answers.map((a) => a.querySelector('[aria-hidden="true"]')?.textContent)).toEqual(['1', '2', '3'])
  })

  it('marks the chosen answer with a 2px accent border, the soft fill and a filled key', () => {
    render(
      <OptionGroup label="Your answer" value="test" onValueChange={() => {}}>
        {ANSWERS}
      </OptionGroup>,
    )
    const chosen = screen.getByRole('radio', { name: 'Test one more week' })
    expect(chosen).toHaveAttribute('aria-checked', 'true')
    expect(chosen).toHaveClass('border-2', 'border-accent', 'bg-accent-soft')
    expect(within(chosen).getByText('2')).toHaveClass('bg-accent', 'text-accent-fg')
    const other = screen.getByRole('radio', { name: 'Go live tonight' })
    expect(other).toHaveAttribute('aria-checked', 'false')
    expect(other).toHaveClass('border-line-strong')
    expect(other).not.toHaveClass('border-2')
    expect(chosen).toHaveAttribute('tabindex', '0')
    expect(other).toHaveAttribute('tabindex', '-1')
  })

  it('keeps the "Recommended" badge seen on the chosen answer: it takes the surface on the soft fill', () => {
    const group = (value: string) => (
      <OptionGroup label="Your answer" value={value} onValueChange={() => {}}>
        {ANSWERS}
      </OptionGroup>
    )
    const { rerender } = render(group('live'))
    const badge = () => within(screen.getByRole('radio', { name: 'Test one more week' })).getByText('Recommended')
    expect(badge()).not.toHaveClass('bg-surface')
    rerender(group('test'))
    expect(badge()).toHaveClass('bg-surface')
    expect(badge()).not.toHaveClass('bg-accent-soft')
  })

  it('picks on a click', async () => {
    const spy = vi.fn()
    render(<Answers spy={spy} />)
    await userEvent.setup().click(screen.getByRole('radio', { name: 'Go live for Private only' }))
    expect(spy).toHaveBeenLastCalledWith('private')
    expect(screen.getByRole('radio', { name: 'Go live for Private only' })).toHaveAttribute('aria-checked', 'true')
  })

  it('picks with number keys while focus is inside the group and moves focus to the answer', async () => {
    const spy = vi.fn()
    render(<Answers start="test" spy={spy} />)
    const user = userEvent.setup()
    await user.tab()
    expect(screen.getByRole('radio', { name: 'Test one more week' })).toHaveFocus()
    await user.keyboard('4')
    expect(spy).toHaveBeenLastCalledWith('private')
    expect(screen.getByRole('radio', { name: 'Go live for Private only' })).toHaveFocus()
    await user.keyboard('3') // a disabled answer
    await user.keyboard('9') // no ninth answer
    expect(spy).toHaveBeenCalledTimes(1)
  })

  it('with keysWithin picks with number keys anywhere in the pane, never in a field and never outside', async () => {
    const spy = vi.fn()
    function Pane() {
      const pane = useRef<HTMLDivElement>(null)
      return (
        <>
          <div ref={pane}>
            <button type="button">Enlarge</button>
            <Answers start="test" spy={spy} keysWithin={pane} />
            <textarea aria-label="Or write your own answer" />
          </div>
          <button type="button">Outside</button>
        </>
      )
    }
    render(<Pane />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Enlarge' }))
    await user.keyboard('1')
    expect(spy).toHaveBeenLastCalledWith('live')
    expect(screen.getByRole('radio', { name: 'Go live tonight' })).toHaveFocus()
    await user.keyboard('4')
    expect(spy).toHaveBeenLastCalledWith('private')
    expect(spy).toHaveBeenCalledTimes(2)
    await user.click(screen.getByRole('textbox', { name: 'Or write your own answer' }))
    await user.keyboard('2')
    expect(screen.getByRole('textbox')).toHaveValue('2')
    await user.click(screen.getByRole('button', { name: 'Outside' }))
    await user.keyboard('2')
    expect(spy).toHaveBeenCalledTimes(2)
  })

  it('moves and picks with the arrow keys, skipping a disabled answer and wrapping', async () => {
    const spy = vi.fn()
    render(<Answers start="test" spy={spy} />)
    const user = userEvent.setup()
    await user.tab()
    await user.keyboard('{ArrowDown}')
    expect(spy).toHaveBeenLastCalledWith('private')
    expect(screen.getByRole('radio', { name: 'Go live for Private only' })).toHaveFocus()
    await user.keyboard('{ArrowDown}')
    expect(spy).toHaveBeenLastCalledWith('live')
    await user.keyboard('{ArrowUp}')
    expect(spy).toHaveBeenLastCalledWith('private')
    await user.keyboard('{Home}')
    expect(spy).toHaveBeenLastCalledWith('live')
  })

  it('sends the chosen answer with Enter; Enter on another answer picks it', async () => {
    const spy = vi.fn()
    const submit = vi.fn()
    render(<Answers start="test" spy={spy} submit={submit} />)
    const user = userEvent.setup()
    await user.tab()
    await user.keyboard('{Enter}')
    expect(submit).toHaveBeenCalledWith('test')
    expect(spy).not.toHaveBeenCalled()
    screen.getByRole('radio', { name: 'Go live tonight' }).focus()
    await user.keyboard('{Enter}')
    expect(spy).toHaveBeenLastCalledWith('live')
    expect(submit).toHaveBeenCalledTimes(1)
    await user.keyboard('{Enter}')
    expect(submit).toHaveBeenLastCalledWith('live')
  })

  it('turns every answer off when disabled', () => {
    render(<Answers start="test" disabled />)
    for (const answer of screen.getAllByRole('radio')) expect(answer).toBeDisabled()
    expect(screen.getByRole('radiogroup')).toHaveAttribute('aria-disabled', 'true')
  })

  it('takes its name, hint and error from a Field around it', () => {
    render(
      <Field label="Activity" hint="On a normal day" error="Choose how active you are.">
        <OptionGroup value={null} onValueChange={() => {}}>
          {ANSWERS}
        </OptionGroup>
      </Field>,
    )
    const group = screen.getByRole('radiogroup', { name: 'Activity' })
    expect(group).toHaveAccessibleDescription('On a normal day Choose how active you are.')
    expect(group).toHaveAttribute('aria-invalid', 'true')
    // Nothing chosen: the first answer holds the tab stop.
    expect(screen.getByRole('radio', { name: 'Go live tonight' })).toHaveAttribute('tabindex', '0')
  })

  it('puts hooks on the group and on each answer, and forwards refs', () => {
    const group = createRef<HTMLDivElement>()
    const answer = createRef<HTMLButtonElement>()
    render(
      <>
        <p id="why">Agents read your answer at once.</p>
        <OptionGroup ref={group} label="Your answer" value="a" onValueChange={() => {}} data-testid="options" aria-describedby="why">
          <Option ref={answer} value="a" title="Yes" description="Ship it." data-testid="option-a" aria-describedby="why" />
        </OptionGroup>
      </>,
    )
    expect(screen.getByTestId('options')).toBe(group.current)
    expect(screen.getByTestId('options')).toHaveAccessibleDescription('Agents read your answer at once.')
    expect(screen.getByTestId('option-a')).toBe(answer.current)
    expect(screen.getByTestId('option-a')).toHaveAttribute('role', 'radio')
    // A module's own description joins the kit's, it does not replace it.
    expect(screen.getByTestId('option-a')).toHaveAccessibleName('Yes')
    expect(screen.getByTestId('option-a')).toHaveAccessibleDescription('Ship it. Agents read your answer at once.')
  })

  it('prints no red inside Calm', () => {
    const { container } = render(
      <Calm>
        <OptionGroup label="Your answer" value="test" onValueChange={() => {}}>
          {ANSWERS}
        </OptionGroup>
      </Calm>,
    )
    expect(outClasses(container)).toEqual([])
  })
})

/* ---------- DateField, TimeField ---------- */

describe('DateField', () => {
  it("is the browser's date input in the kit's box, named by its label, reading and writing YYYY-MM-DD", () => {
    const spy = vi.fn()
    render(<DateField label="Buy by" value="2026-12-02" onValueChange={spy} />)
    const box = screen.getByLabelText('Buy by')
    expect(box).toHaveAttribute('type', 'date')
    expect(box).toHaveValue('2026-12-02')
    expect(box).toHaveAccessibleName('Buy by')
    expect(box.className).toContain('h-(--control-h)')
    expect(box.className).toContain('touch:text-field')
    fireEvent.change(box, { target: { value: '2026-12-24' } })
    expect(spy).toHaveBeenLastCalledWith('2026-12-24')
    fireEvent.change(box, { target: { value: '' } })
    expect(spy).toHaveBeenLastCalledWith('')
  })

  it('writes the chosen date in words, with the module hint after it on the same line', () => {
    const { rerender } = render(<DateField label="Start date" value="2026-12-02" hint="Empty means 1 December." />)
    const box = screen.getByLabelText('Start date')
    expect(box).toHaveAccessibleDescription('Wednesday 2 December 2026. Empty means 1 December.')
    expect(screen.getByText('Wednesday 2 December 2026').parentElement).toHaveTextContent('Wednesday 2 December 2026. Empty means 1 December.')
    rerender(<DateField label="Start date" value="" hint="Empty means 1 December." />)
    expect(box).toHaveAccessibleDescription('Empty means 1 December.')
    rerender(<DateField label="Start date" value={null} />)
    expect(box).not.toHaveAttribute('aria-describedby')
    rerender(<DateField label="Start date" value="2026-02-28" />)
    expect(box).toHaveAccessibleDescription('Saturday 28 February 2026')
  })

  it('is described by "Optional" and its error, and draws the error in the warning colours inside Calm', () => {
    const { container, rerender } = render(<DateField label="Ends" value="2026-01-31" optional error="Pick a day after the start." />)
    const box = screen.getByLabelText('Ends')
    expect(box).toHaveAccessibleName('Ends')
    expect(box).toHaveAccessibleDescription('Optional Saturday 31 January 2026 Pick a day after the start.')
    expect(box).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('alert')).toHaveTextContent('Pick a day after the start.')
    rerender(
      <Calm>
        <DateField label="Ends" value="2026-01-31" optional error="Pick a day after the start." />
      </Calm>,
    )
    expect(outClasses(container)).toEqual([])
  })

  it('takes min, max, disabled and hooks on the input itself', () => {
    const ref = createRef<HTMLInputElement>()
    render(<DateField ref={ref} label="From" value="2026-12-01" min="2026-01-01" max="2026-12-31" disabled id="from" data-testid="range-from" />)
    const box = screen.getByTestId('range-from')
    expect(box).toBe(ref.current)
    expect(box).toHaveAttribute('id', 'from')
    expect(box).toHaveAttribute('min', '2026-01-01')
    expect(box).toHaveAttribute('max', '2026-12-31')
    expect(box).toBeDisabled()
    expect(box).toHaveAccessibleName('From')
  })
})

describe('date and time picker icon', () => {
  it("gives the box the Hub ring while the icon (a tab stop of its own) has focus, never the browser's outline", () => {
    render(
      <>
        <DateField label="Buy by" value="2026-12-02" onValueChange={() => {}} />
        <TimeField label="Start" value="07:30" onValueChange={() => {}} />
      </>,
    )
    for (const box of [screen.getByLabelText('Buy by'), screen.getByLabelText('Start')]) {
      expect(box).toHaveClass(
        'focus-within:border-accent',
        'focus-within:outline-2',
        'focus-within:outline-offset-2',
        'focus-within:outline-ring',
        '[&::-webkit-calendar-picker-indicator]:outline-none',
      )
      // The ring on the box itself stays the kit's.
      expect(box).toHaveClass('focus-visible:outline-ring')
    }
  })
})

describe('TimeField', () => {
  it("is the browser's time input, reading and writing HH:MM, named even with labelHidden", () => {
    const spy = vi.fn()
    render(<TimeField label="Start time for Call the bank" labelHidden value="07:30" onValueChange={spy} id="wake" data-enter="own" />)
    const box = screen.getByLabelText('Start time for Call the bank')
    expect(box).toHaveAttribute('type', 'time')
    expect(box).toHaveAttribute('id', 'wake')
    expect(box).toHaveAttribute('data-enter', 'own')
    expect(box).toHaveValue('07:30')
    fireEvent.change(box, { target: { value: '08:15' } })
    expect(spy).toHaveBeenLastCalledWith('08:15')
    expect(box.className).toContain('h-(--control-h)')
  })

  it('is described by its hint and error and has no date words', () => {
    render(<TimeField label="Morning nudge" value="" optional hint="Leave empty for no nudge." error="Enter a time like 07:30." />)
    const box = screen.getByLabelText('Morning nudge')
    expect(box).toHaveAccessibleDescription('Optional Leave empty for no nudge. Enter a time like 07:30.')
    expect(box).toHaveAttribute('aria-invalid', 'true')
  })
})

/* ---------- FileField ---------- */

const csv = (name = 'statement.csv', size = 2048) => new File(['a'.repeat(size)], name, { type: 'text/csv' })

describe('FileField', () => {
  it('holds a real file input named by its label and described by its hint, hidden from sight but not with display none', () => {
    const ref = createRef<HTMLInputElement>()
    render(<FileField ref={ref} label="Statement" accept=".csv" hint="CSV from your bank, up to 5 MB" onFiles={() => {}} data-testid="drop-area" inputProps={{ 'data-testid': 'import-file' }} />)
    const input = screen.getByLabelText('Statement')
    expect(input).toBe(ref.current)
    expect(input).toBe(screen.getByTestId('import-file'))
    expect(input).toHaveAttribute('type', 'file')
    expect(input).toHaveAttribute('accept', '.csv')
    expect(input).toHaveAccessibleDescription('CSV from your bank, up to 5 MB')
    expect(input).toHaveClass('sr-only')
    expect(input).not.toHaveClass('hidden')
    expect(input).not.toHaveAttribute('hidden')
    const area = screen.getByTestId('drop-area')
    expect(area).toHaveClass('border-dashed', 'border-line-strong', 'rounded-lg')
    expect(within(area).getByText('Drop a file here or choose one')).toBeInTheDocument()
    expect(within(area).getByText('Choose file')).toHaveAttribute('data-variant', 'secondary')
  })

  it('hands over a picked file and shows its name, its size and "Remove"', async () => {
    const files = vi.fn()
    const removed = vi.fn()
    render(<FileField label="Statement" accept=".csv" onFiles={files} onRemove={removed} />)
    const user = userEvent.setup()
    const file = csv()
    await user.upload(screen.getByLabelText('Statement'), file)
    expect(files).toHaveBeenCalledWith([file])
    expect(screen.getByText('statement.csv')).toBeInTheDocument()
    expect(screen.getByText('2.0 KB')).toBeInTheDocument()
    const remove = screen.getByRole('button', { name: 'Remove' })
    expect(remove).toHaveAccessibleDescription('statement.csv 2.0 KB')
    await user.click(remove)
    expect(removed).toHaveBeenCalledTimes(1)
    expect(screen.queryByText('statement.csv')).toBeNull()
    expect(screen.getByLabelText('Statement')).toHaveFocus()
    // The input is emptied after each pick, so the same file can be picked again.
    await user.upload(screen.getByLabelText('Statement'), file)
    expect(files).toHaveBeenCalledTimes(2)
  })

  it('takes a drop with the drag look, and a drop never submits the form around it', () => {
    const files = vi.fn()
    const submit = vi.fn()
    render(
      <form onSubmit={submit}>
        <FileField label="Statement" onFiles={files} data-testid="drop-area" />
      </form>,
    )
    const area = screen.getByTestId('drop-area')
    const file = csv()
    const dataTransfer = { files: [file, csv('second.csv')], types: ['Files'], dropEffect: 'none' }
    fireEvent.dragOver(area, { dataTransfer })
    expect(area).toHaveClass('border-accent', 'bg-accent-soft')
    fireEvent.drop(area, { dataTransfer })
    expect(area).not.toHaveClass('bg-accent-soft')
    expect(files).toHaveBeenCalledWith([file])
    expect(submit).not.toHaveBeenCalled()
  })

  it('takes several files with multiple', async () => {
    const files = vi.fn()
    render(<FileField label="Receipts" multiple onFiles={files} />)
    const a = csv('a.csv', 10)
    const b = csv('b.csv', 3 * 1024 * 1024)
    await userEvent.setup().upload(screen.getByLabelText('Receipts'), [a, b])
    expect(files).toHaveBeenCalledWith([a, b])
    expect(screen.getByText('10 bytes')).toBeInTheDocument()
    expect(screen.getByText('3.0 MB')).toBeInTheDocument()
    expect(screen.getByLabelText('Receipts')).toHaveAttribute('multiple')
  })

  it('opens the picker from anywhere on the area', async () => {
    render(<FileField label="Statement" onFiles={() => {}} />)
    const input = screen.getByLabelText<HTMLInputElement>('Statement')
    const click = vi.spyOn(input, 'click')
    await userEvent.setup().click(screen.getByText('Drop a file here or choose one'))
    expect(click).toHaveBeenCalledTimes(1)
  })

  it('takes nothing while disabled', async () => {
    const files = vi.fn()
    render(<FileField label="Statement" disabled onFiles={files} data-testid="drop-area" />)
    const input = screen.getByLabelText<HTMLInputElement>('Statement')
    expect(input).toBeDisabled()
    const area = screen.getByTestId('drop-area')
    expect(area).toHaveClass('opacity-50')
    // The dimmed area says it is off, so its words count as an inactive control (WCAG 1.4.3).
    expect(area).toHaveAttribute('aria-disabled', 'true')
    const click = vi.spyOn(input, 'click')
    await userEvent.setup().click(area)
    expect(click).not.toHaveBeenCalled()
    fireEvent.drop(area, { dataTransfer: { files: [csv()], types: ['Files'] } })
    expect(files).not.toHaveBeenCalled()
  })

  it('shows the upload progress while busy, then "Remove"', () => {
    const { rerender } = render(<FileField label="Photo of the item" files={[csv('tea.jpg')]} busy onFiles={() => {}} data-testid="photo" />)
    expect(screen.getByTestId('photo')).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByRole('status')).toHaveTextContent('Uploading')
    expect(screen.queryByRole('button', { name: 'Remove' })).toBeNull()
    rerender(<FileField label="Photo of the item" files={[csv('tea.jpg')]} onFiles={() => {}} data-testid="photo" />)
    expect(screen.getByTestId('photo')).not.toHaveAttribute('aria-busy')
    expect(screen.getByRole('button', { name: 'Remove' })).toBeInTheDocument()
  })

  it('shows the files the module keeps, and is empty again when the module empties them', () => {
    const { rerender } = render(<FileField label="Statement" files={[csv()]} onFiles={() => {}} />)
    expect(screen.getByText('statement.csv')).toBeInTheDocument()
    rerender(<FileField label="Statement" files={null} onFiles={() => {}} />)
    expect(screen.queryByText('statement.csv')).toBeNull()
    expect(screen.getByText('Drop a file here or choose one')).toBeInTheDocument()
  })

  it('is described by its error, with the invalid border, in the warning colours inside Calm', () => {
    const { container, rerender } = render(<FileField label="Photo of the item" optional error="Use a JPEG, PNG or WebP photo." onFiles={() => {}} data-testid="photo" />)
    const input = screen.getByLabelText('Photo of the item')
    expect(input).toHaveAccessibleName('Photo of the item')
    expect(input).toHaveAccessibleDescription('Optional Use a JPEG, PNG or WebP photo.')
    expect(input).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('alert')).toHaveTextContent('Use a JPEG, PNG or WebP photo.')
    expect(screen.getByTestId('photo')).toHaveClass('border-out')
    rerender(
      <Calm>
        <FileField label="Photo of the item" optional error="Use a JPEG, PNG or WebP photo." onFiles={() => {}} data-testid="photo" />
      </Calm>,
    )
    expect(screen.getByTestId('photo')).toHaveClass('border-warn')
    expect(outClasses(container)).toEqual([])
  })
})
