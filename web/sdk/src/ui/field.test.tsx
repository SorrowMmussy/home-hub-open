import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { Field, Label, fieldProps, inputBox, useField, type FieldWiring } from './field'
import { Input, Textarea } from './forms'
import { Calm } from './page'

// Any `out` colour class (`text-out-ink`, `border-out`, `bg-out-soft`, `ring-out`), but not `outline-*`.
const OUT = /-out(?![a-z])/

describe('Field', () => {
  it('names the control by its label alone', () => {
    render(
      <Field label="Monthly budget" hint="Leave empty for no limit" optional>
        <Input inputMode="decimal" />
      </Field>,
    )
    const box = screen.getByLabelText('Monthly budget')
    expect(screen.getByRole('textbox', { name: 'Monthly budget' })).toBe(box)
    // "Optional" and the hint are not part of the name.
    expect(box).toHaveAccessibleName('Monthly budget')
    expect(box).toHaveAttribute('inputmode', 'decimal')
  })

  it('draws the label above the control as meta text, and required has no mark', () => {
    const { container } = render(
      <Field label="Name">
        <Input />
      </Field>,
    )
    const label = screen.getByText('Name')
    expect(label.tagName).toBe('LABEL')
    expect(label).toHaveClass('text-meta', 'font-medium')
    expect(label).toHaveAttribute('for', screen.getByRole('textbox').id)
    expect(container).not.toHaveTextContent('*')
    expect(container).not.toHaveTextContent('Optional')
    expect(container.firstElementChild).toHaveAttribute('data-field')
  })

  it('makes the hint, the error and "Optional" the description, in that order', () => {
    render(
      <Field label="Monthly budget" hint="Leave empty for no limit" error="Enter an amount, for example 1250.00" optional>
        <Input />
      </Field>,
    )
    const box = screen.getByRole('textbox', { name: 'Monthly budget' })
    expect(box).toHaveAccessibleDescription('Optional Leave empty for no limit Enter an amount, for example 1250.00')
    expect(screen.getByText('Optional')).toHaveClass('text-meta', 'text-fg-3')
    expect(screen.getByText('Leave empty for no limit')).toHaveClass('text-meta', 'text-fg-3')
  })

  it('has no description and no invalid mark when there is no hint, error or "Optional"', () => {
    render(
      <Field label="Name">
        <Input />
      </Field>,
    )
    const box = screen.getByRole('textbox', { name: 'Name' })
    expect(box).not.toHaveAttribute('aria-describedby')
    expect(box).not.toHaveAttribute('aria-invalid')
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('reads the error out (role="alert"), marks the control invalid and draws the error icon', () => {
    render(
      <Field label="Amount" error="Enter an amount, for example 1250.00">
        <Input />
      </Field>,
    )
    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent('Enter an amount, for example 1250.00')
    expect(alert).toHaveClass('text-meta', 'text-out-ink')
    expect(alert.querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
    const box = screen.getByRole('textbox', { name: 'Amount' })
    expect(box).toHaveAttribute('aria-invalid', 'true')
    expect(box).toBeInvalid()
    expect(box).toHaveAccessibleDescription('Enter an amount, for example 1250.00')
    expect(box.className).toContain('aria-invalid:border-out')
  })

  it('treats an empty or false error as no error, and clears the error as soon as it is gone', () => {
    const { rerender } = render(
      <Field label="Amount" error="">
        <Input />
      </Field>,
    )
    expect(screen.queryByRole('alert')).toBeNull()
    rerender(
      <Field label="Amount" error={false}>
        <Input />
      </Field>,
    )
    expect(screen.queryByRole('alert')).toBeNull()
    rerender(
      <Field label="Amount" error="Enter an amount">
        <Input />
      </Field>,
    )
    expect(screen.getByRole('textbox')).toHaveAttribute('aria-invalid', 'true')
    rerender(
      <Field label="Amount" error={null}>
        <Input />
      </Field>,
    )
    expect(screen.queryByRole('alert')).toBeNull()
    expect(screen.getByRole('textbox')).not.toHaveAttribute('aria-invalid')
    expect(screen.getByRole('textbox')).not.toHaveAttribute('aria-describedby')
  })

  it('keeps the name with labelHidden without drawing it, and the hint still shows', () => {
    render(
      <Field label="Amount" labelHidden hint="In euros">
        <Input />
      </Field>,
    )
    const box = screen.getByRole('textbox', { name: 'Amount' })
    expect(box).toBeInTheDocument()
    expect(screen.getByText('Amount').closest('.sr-only')).not.toBeNull()
    expect(screen.getByText('In euros').closest('.sr-only')).toBeNull()
    expect(box).toHaveAccessibleDescription('In euros')
  })

  it('gives its own id to the control', () => {
    render(
      <Field label="Name" id="person-name">
        <Input />
      </Field>,
    )
    expect(screen.getByLabelText('Name')).toHaveAttribute('id', 'person-name')
  })

  it("lets the control's own id win and still names the control by the label", () => {
    render(
      <Field label="Name" hint="As on the card">
        <Input id="card-name" />
      </Field>,
    )
    const box = screen.getByLabelText('Name')
    expect(box).toHaveAttribute('id', 'card-name')
    expect(screen.getByRole('textbox', { name: 'Name' })).toBe(box)
    expect(box).toHaveAccessibleDescription('As on the card')
  })

  it("adds the control's own aria-describedby to the field's", () => {
    render(
      <>
        <p id="extra">Shown on the invoice</p>
        <Field label="Name" hint="As on the card">
          <Input aria-describedby="extra" />
        </Field>
      </>,
    )
    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveAccessibleDescription('Shown on the invoice As on the card')
  })

  it('names a Textarea the same way', () => {
    render(
      <Field label="Note" hint="Only you see it" error="Write at most 200 characters">
        <Textarea />
      </Field>,
    )
    const box = screen.getByRole('textbox', { name: 'Note' })
    expect(box.tagName).toBe('TEXTAREA')
    expect(box).toHaveAccessibleDescription('Only you see it Write at most 200 characters')
    expect(box).toHaveAttribute('aria-invalid', 'true')
  })

  it('focuses the control when the label is clicked', async () => {
    const user = userEvent.setup()
    render(
      <Field label="Name">
        <Input />
      </Field>,
    )
    await user.click(screen.getByText('Name'))
    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveFocus()
  })

  it('draws the error and the invalid border in the warning colours inside Calm, with no out class', () => {
    render(
      <Calm>
        <Field label="Gift budget" error="Enter an amount, for example 40">
          <Input />
        </Field>
      </Calm>,
    )
    const alert = screen.getByRole('alert')
    const box = screen.getByRole('textbox', { name: 'Gift budget' })
    // The words stay; the colours change.
    expect(alert).toHaveTextContent('Enter an amount, for example 40')
    expect(alert).toHaveClass('text-warn-ink')
    expect(box.className).toContain('aria-invalid:border-warn')
    expect(box).toHaveAttribute('aria-invalid', 'true')
    for (const el of [alert, box, ...alert.querySelectorAll('*')]) expect(el.getAttribute('class') ?? '').not.toMatch(OUT)
    // The warning icon replaces the error one, so the mark is not the same red circle.
    render(
      <Field label="Other" error="Enter an amount">
        <Input />
      </Field>,
    )
    const [calm, plain] = screen.getAllByRole('alert')
    expect(calm?.querySelector('svg')?.getAttribute('class')).not.toEqual(plain?.querySelector('svg')?.getAttribute('class'))
  })

  it('hands its wiring to the control inside it through useField, and none outside', () => {
    const seen: (FieldWiring | null)[] = []
    function Probe() {
      seen.push(useField())
      return null
    }
    render(
      <>
        <Probe />
        <Field label="Name" hint="Hint" error="Error">
          <Probe />
        </Field>
      </>,
    )
    expect(seen[0]).toBeNull()
    const wiring = seen[1]
    expect(wiring?.invalid).toBe(true)
    expect(wiring?.describedBy?.split(' ')).toHaveLength(2)
    expect(document.getElementById(wiring?.labelId ?? '')).toHaveTextContent('Name')
  })
})

describe('fieldProps', () => {
  const wiring: FieldWiring = { id: 'f', labelId: 'f-label', describedBy: 'f-hint f-error', invalid: true }

  it('gives a control outside a Field nothing', () => {
    expect(fieldProps(null, {})).toEqual({ id: undefined, 'aria-labelledby': undefined, 'aria-describedby': undefined, 'aria-invalid': undefined })
  })

  it('gives the id, the description and the invalid mark of the field', () => {
    expect(fieldProps(wiring, {})).toEqual({ id: 'f', 'aria-labelledby': undefined, 'aria-describedby': 'f-hint f-error', 'aria-invalid': true })
  })

  it('lets own props win, and names a control with its own id through the label id', () => {
    expect(fieldProps(wiring, { id: 'mine', 'aria-describedby': 'x', 'aria-invalid': false })).toEqual({
      id: 'mine',
      'aria-labelledby': 'f-label',
      'aria-describedby': 'x f-hint f-error',
      'aria-invalid': false,
    })
    expect(fieldProps(wiring, { id: 'mine', 'aria-labelledby': 'own-label' })['aria-labelledby']).toBe('own-label')
  })
})

describe('inputBox', () => {
  it('is the control height, 8 radius, surface fill and a line-strong border, with 16px text on touch', () => {
    const box = inputBox(false).split(' ')
    for (const c of ['h-(--control-h)', 'rounded-lg', 'bg-surface', 'border', 'border-line-strong', 'touch:text-field']) expect(box).toContain(c)
    expect(box).toContain('hover:border-fg-3')
    expect(box).toContain('focus-visible:border-accent')
    expect(box).toContain('placeholder:text-fg-3')
    expect(box).toContain('disabled:opacity-50')
    expect(box).toContain('focus-visible:outline-ring')
  })

  it('marks an invalid box out, and warn inside Calm', () => {
    expect(inputBox(false)).toContain('aria-invalid:border-out')
    expect(inputBox(true)).toContain('aria-invalid:border-warn')
    expect(inputBox(true)).not.toMatch(OUT)
  })
})

describe('Label', () => {
  it('is a label element in meta text that points at its control and takes spacing classes', () => {
    render(
      <>
        <Label htmlFor="who" className="mb-2" data-testid="who-label">
          Who
        </Label>
        <input id="who" />
      </>,
    )
    const label = screen.getByTestId('who-label')
    expect(label.tagName).toBe('LABEL')
    expect(label).toHaveClass('text-meta', 'font-medium', 'text-fg', 'mb-2')
    expect(screen.getByLabelText('Who')).toHaveAttribute('id', 'who')
  })
})
