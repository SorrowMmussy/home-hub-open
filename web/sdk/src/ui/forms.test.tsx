import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { setPresentMode } from '../present'
import { Checkbox, Chip, ChipGroup, Field, Input, RadioGroup, SearchField, Select, Switch, Textarea, type SelectOption } from './forms'
import { Calm } from './page'

// Radix Select uses pointer capture and scrolls the chosen item into view; jsdom has neither.
beforeAll(() => {
  Element.prototype.hasPointerCapture = () => false
  Element.prototype.setPointerCapture = () => {}
  Element.prototype.releasePointerCapture = () => {}
  Element.prototype.scrollIntoView = () => {}
})

// Present mode is a per-device setting in localStorage: every test starts with it off.
beforeEach(() => {
  localStorage.clear()
  setPresentMode(false)
})
afterEach(() => setPresentMode(false))

// Any `out` colour class (`text-out-ink`, `border-out`, `bg-out-soft`, `ring-out`), but not `outline-*`.
const OUT = /-out(?![a-z])/

/* ---------- Input, Textarea ---------- */

describe('Input', () => {
  it('is a text box by default and takes the other types', () => {
    render(
      <>
        <Input aria-label="Name" />
        <Input aria-label="Email" type="email" />
        <Input aria-label="Password" type="password" />
      </>,
    )
    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveAttribute('type', 'text')
    expect(screen.getByRole('textbox', { name: 'Email' })).toHaveAttribute('type', 'email')
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'password')
  })

  it('is the shared box: control height, 16px text on touch, and spacing classes from the caller', () => {
    render(<Input aria-label="Name" className="mt-2" />)
    const box = screen.getByRole('textbox')
    expect(box).toHaveClass('h-(--control-h)', 'rounded-lg', 'border-line-strong', 'bg-surface', 'text-body', 'touch:text-field', 'mt-2')
  })

  it('types, and calls onChange, onFocus and onBlur', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    const onFocus = vi.fn()
    const onBlur = vi.fn()
    render(<Input aria-label="Name" onChange={onChange} onFocus={onFocus} onBlur={onBlur} />)
    await user.type(screen.getByRole('textbox'), 'Eve')
    expect(screen.getByRole('textbox')).toHaveValue('Eve')
    expect(onChange).toHaveBeenCalledTimes(3)
    expect(onFocus).toHaveBeenCalledTimes(1)
    await user.tab()
    expect(onBlur).toHaveBeenCalledTimes(1)
  })

  it('is disabled: not focusable, not editable, and dimmed', async () => {
    const user = userEvent.setup()
    render(<Input aria-label="Name" disabled defaultValue="Eve" />)
    const box = screen.getByRole('textbox')
    expect(box).toBeDisabled()
    expect(box.className).toContain('disabled:opacity-50')
    await user.type(box, 'x')
    expect(box).toHaveValue('Eve')
    await user.tab()
    expect(box).not.toHaveFocus()
  })

  it('is read-only: focusable, not editable', async () => {
    const user = userEvent.setup()
    render(<Input aria-label="Name" readOnly defaultValue="Eve" />)
    const box = screen.getByRole('textbox')
    await user.click(box)
    await user.keyboard('x')
    expect(box).toHaveFocus()
    expect(box).toHaveValue('Eve')
    expect(box).toHaveAttribute('readonly')
  })

  it('forwards the ref, id, data-* and aria-* to the input itself', () => {
    const ref = { current: null as HTMLInputElement | null }
    render(<Input ref={ref} id="who" aria-label="Name" data-testid="name-input" aria-required="true" />)
    const box = screen.getByTestId('name-input')
    expect(ref.current).toBe(box)
    expect(box.tagName).toBe('INPUT')
    expect(box).toHaveAttribute('id', 'who')
    expect(box).toHaveAttribute('aria-required', 'true')
  })

  describe('private', () => {
    function Amount() {
      const [value, setValue] = useState('1250.00')
      return (
        <Field label="Amount">
          <Input private inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} data-testid="amount" />
        </Field>
      )
    }

    it('shows the value as usual while Present mode is off', () => {
      render(<Amount />)
      const box = screen.getByRole('textbox', { name: 'Amount' })
      expect(box).toHaveValue('1250.00')
      expect(box).not.toHaveAttribute('data-masked')
      expect(screen.queryByText('••••')).toBeNull()
    })

    it('shows the mask until focus in Present mode, and the value is nowhere in the page meanwhile', async () => {
      const user = userEvent.setup()
      setPresentMode(true)
      render(<Amount />)
      const box = screen.getByRole('textbox', { name: 'Amount' })
      expect(box).toHaveAttribute('data-masked')
      expect(box).toHaveValue('')
      expect(screen.getByText('••••')).toHaveAttribute('aria-hidden', 'true')
      expect(document.body.innerHTML).not.toContain('1250')

      // Focus shows that one field, and editing works.
      await user.click(box)
      expect(box).not.toHaveAttribute('data-masked')
      expect(box).toHaveValue('1250.00')
      expect(screen.queryByText('••••')).toBeNull()
      await user.keyboard('{Backspace}{Backspace}{Backspace}')
      expect(box).toHaveValue('1250')

      // Leaving the field masks it again, and the new value is not in the page either.
      await user.tab()
      expect(box).toHaveValue('')
      expect(screen.getByText('••••')).toBeInTheDocument()
      expect(document.body.innerHTML).not.toContain('1250')
    })

    it('follows the mode when it changes while the field is shown', () => {
      render(<Amount />)
      const box = screen.getByRole('textbox', { name: 'Amount' })
      act(() => setPresentMode(true))
      expect(box).toHaveValue('')
      expect(box).toHaveAttribute('data-masked')
      act(() => setPresentMode(false))
      expect(box).toHaveValue('1250.00')
      expect(box).not.toHaveAttribute('data-masked')
    })
  })
})

describe('Textarea', () => {
  it('is a multi-line box of three rows that grows by hand, with 16px text on touch', () => {
    render(<Textarea aria-label="Note" className="mt-2" />)
    const box = screen.getByRole('textbox', { name: 'Note' })
    expect(box.tagName).toBe('TEXTAREA')
    expect(box).toHaveAttribute('rows', '3')
    expect(box).toHaveClass('resize-y', 'h-auto', 'touch:text-field', 'border-line-strong', 'mt-2')
    expect(box).not.toHaveClass('h-(--control-h)')
  })

  it('types several lines, and forwards the ref, data-*, disabled and readOnly', async () => {
    const user = userEvent.setup()
    const ref = { current: null as HTMLTextAreaElement | null }
    const { rerender } = render(<Textarea ref={ref} aria-label="Note" data-testid="note" rows={5} />)
    const box = screen.getByTestId('note')
    expect(ref.current).toBe(box)
    expect(box).toHaveAttribute('rows', '5')
    await user.type(box, 'One{Enter}Two')
    expect(box).toHaveValue('One\nTwo')
    rerender(<Textarea ref={ref} aria-label="Note" data-testid="note" readOnly />)
    expect(box).toHaveAttribute('readonly')
    rerender(<Textarea ref={ref} aria-label="Note" data-testid="note" disabled />)
    expect(box).toBeDisabled()
  })

  it('takes an invalid mark from its Field, and warn inside Calm', () => {
    render(
      <Calm>
        <Field label="Note" error="Write at most 200 characters">
          <Textarea />
        </Field>
      </Calm>,
    )
    const box = screen.getByRole('textbox', { name: 'Note' })
    expect(box).toHaveAttribute('aria-invalid', 'true')
    expect(box.className).not.toMatch(OUT)
  })
})

/* ---------- Select ---------- */

const categories: SelectOption[] = [
  { value: 'food', label: 'Food' },
  { value: 'rent', label: 'Rent' },
  { value: 'old', label: 'Old category', disabled: true },
  { value: 'fun', label: 'Fun' },
]

function Category(props: { initial?: string; onValueChange?: (v: string) => void; name?: string }) {
  const [value, setValue] = useState(props.initial)
  return (
    <Field label="Category" hint="Where the payment goes">
      <Select
        options={categories}
        value={value}
        onValueChange={(v) => {
          setValue(v)
          props.onValueChange?.(v)
        }}
        placeholder="Choose a category"
        name={props.name}
        data-testid="category"
      />
    </Field>
  )
}

describe('Select', () => {
  it('is named by its Field label and described by its hint', () => {
    render(<Category />)
    const trigger = screen.getByRole('combobox', { name: 'Category' })
    expect(screen.getByLabelText('Category')).toBe(trigger)
    expect(trigger).toHaveAccessibleDescription('Where the payment goes')
    expect(trigger).toHaveAttribute('data-testid', 'category')
  })

  it('is named by its own aria-label outside a Field', () => {
    render(<Select aria-label="Sort by" options={categories} value="food" />)
    expect(screen.getByRole('combobox', { name: 'Sort by' })).toHaveTextContent('Food')
  })

  it('shows the placeholder in the quiet colour until something is chosen', () => {
    render(<Category />)
    const trigger = screen.getByRole('combobox', { name: 'Category' })
    expect(trigger).toHaveTextContent('Choose a category')
    expect(trigger).toHaveAttribute('data-placeholder')
    expect(trigger).toHaveClass('data-placeholder:text-fg-3', 'h-(--control-h)', 'touch:text-field')
  })

  it('opens with the keyboard; the arrow keys and Enter pick, and the value shows', async () => {
    const user = userEvent.setup()
    const onValueChange = vi.fn()
    render(<Category initial="food" onValueChange={onValueChange} />)
    const trigger = screen.getByRole('combobox', { name: 'Category' })
    await user.tab()
    expect(trigger).toHaveFocus()

    await user.keyboard('{Enter}')
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
    const list = screen.getByRole('listbox')
    expect(within(list).getAllByRole('option').map((o) => o.textContent)).toEqual(['Food', 'Rent', 'Old category', 'Fun'])
    expect(within(list).getByRole('option', { name: 'Food' })).toHaveAttribute('aria-selected', 'true')

    await user.keyboard('{ArrowDown}{Enter}')
    expect(onValueChange).toHaveBeenLastCalledWith('rent')
    expect(screen.queryByRole('listbox')).toBeNull()
    expect(trigger).toHaveTextContent('Rent')
    expect(trigger).not.toHaveAttribute('data-placeholder')
    expect(trigger).toHaveFocus()
  })

  it('skips a disabled option with the arrow keys and cannot pick it', async () => {
    const user = userEvent.setup()
    const onValueChange = vi.fn()
    render(<Category initial="rent" onValueChange={onValueChange} />)
    await user.tab()
    await user.keyboard('{ArrowDown}')
    const disabled = screen.getByRole('option', { name: 'Old category' })
    expect(disabled).toHaveAttribute('aria-disabled', 'true')
    expect(disabled).toHaveAttribute('data-disabled')

    // From Rent, one step down passes the disabled option and lands on Fun.
    await user.keyboard('{ArrowDown}{Enter}')
    expect(onValueChange).toHaveBeenLastCalledWith('fun')
    expect(screen.getByRole('combobox', { name: 'Category' })).toHaveTextContent('Fun')
  })

  it('closes with Escape and keeps the value', async () => {
    const user = userEvent.setup()
    const onValueChange = vi.fn()
    render(<Category initial="food" onValueChange={onValueChange} />)
    await user.tab()
    await user.keyboard('{Enter}')
    await user.keyboard('{ArrowDown}{Escape}')
    expect(screen.queryByRole('listbox')).toBeNull()
    expect(onValueChange).not.toHaveBeenCalled()
    expect(screen.getByRole('combobox', { name: 'Category' })).toHaveTextContent('Food')
  })

  it('sends its value under its name with the form', async () => {
    const user = userEvent.setup()
    const { container } = render(
      <form>
        <Category initial="food" name="category" />
      </form>,
    )
    const form = container.querySelector('form')
    if (!form) throw new Error('no form')
    expect(new FormData(form).get('category')).toBe('food')
    await user.tab()
    await user.keyboard('{Enter}{ArrowDown}{Enter}')
    expect(new FormData(form).get('category')).toBe('rent')
  })

  it('is disabled: it does not open', async () => {
    const user = userEvent.setup()
    render(<Select aria-label="Sort by" options={categories} value="food" disabled />)
    const trigger = screen.getByRole('combobox', { name: 'Sort by' })
    expect(trigger).toBeDisabled()
    await user.click(trigger)
    await user.keyboard('{Enter}')
    expect(screen.queryByRole('listbox')).toBeNull()
  })

  it('takes the invalid mark of its Field, warn inside Calm', () => {
    render(
      <Calm>
        <Field label="Category" error="Choose a category">
          <Select options={categories} />
        </Field>
      </Calm>,
    )
    const trigger = screen.getByRole('combobox', { name: 'Category' })
    expect(trigger).toHaveAttribute('aria-invalid', 'true')
    expect(trigger).toHaveAccessibleDescription('Choose a category')
    expect(trigger.className).not.toMatch(OUT)
  })
})

/* ---------- Checkbox, Switch ---------- */

describe('Checkbox', () => {
  it('is named by its label alone and described by its description', () => {
    render(<Checkbox label="Email me" description="Once a week, on Monday" />)
    const box = screen.getByRole('checkbox', { name: 'Email me' })
    expect(box).toHaveAccessibleDescription('Once a week, on Monday')
    expect(box).toHaveAttribute('type', 'checkbox')
  })

  it('is a 20px box with 4 radius in a 24px hit area', () => {
    render(<Checkbox label="Email me" />)
    const box = screen.getByRole('checkbox')
    expect(box).toHaveClass('size-5', 'rounded-sm', 'checked:bg-accent', 'focus-visible:outline-ring')
    expect(box.parentElement).toHaveClass('size-6')
  })

  it('toggles from a click on its label or its description: the words are part of the target', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    render(<Checkbox label="Email me" description="Once a week" onChange={onChange} />)
    const box = screen.getByRole('checkbox', { name: 'Email me' })
    await user.click(screen.getByText('Email me'))
    expect(box).toBeChecked()
    await user.click(screen.getByText('Once a week'))
    expect(box).not.toBeChecked()
    expect(onChange).toHaveBeenCalledTimes(2)
  })

  it('toggles with Space', async () => {
    const user = userEvent.setup()
    render(<Checkbox label="Email me" />)
    await user.tab()
    const box = screen.getByRole('checkbox', { name: 'Email me' })
    expect(box).toHaveFocus()
    await user.keyboard(' ')
    expect(box).toBeChecked()
    await user.keyboard(' ')
    expect(box).not.toBeChecked()
  })

  it('shows checked from its props', () => {
    render(<Checkbox label="Email me" checked onChange={() => {}} />)
    expect(screen.getByRole('checkbox', { name: 'Email me', checked: true })).toBeChecked()
  })

  it('is indeterminate (mixed) while some of a group are ticked, and stops being so', () => {
    const { rerender } = render(<Checkbox label="All payments" indeterminate checked={false} onChange={() => {}} />)
    const box = screen.getByRole('checkbox', { name: 'All payments' })
    expect(box).toBePartiallyChecked()
    rerender(<Checkbox label="All payments" checked onChange={() => {}} />)
    expect(box).not.toBePartiallyChecked()
    expect(box).toBeChecked()
  })

  it('is disabled: no toggle, and the label is dimmed', async () => {
    const user = userEvent.setup()
    render(<Checkbox label="Email me" disabled />)
    const box = screen.getByRole('checkbox', { name: 'Email me' })
    expect(box).toBeDisabled()
    await user.click(screen.getByText('Email me'))
    expect(box).not.toBeChecked()
    expect(screen.getByText('Email me').closest('label')).toHaveClass('opacity-50')
  })

  it('without a label is the box alone; ref, data-* and aria-* land on the input', () => {
    const ref = { current: null as HTMLInputElement | null }
    render(<Checkbox ref={ref} aria-label="Pick Groceries" data-testid="pick" className="ml-2" />)
    const box = screen.getByTestId('pick')
    expect(ref.current).toBe(box)
    expect(box).toHaveAccessibleName('Pick Groceries')
    expect(box.closest('label')).toBeNull()
    expect(box.parentElement).toHaveClass('ml-2')
  })
})

describe('Switch', () => {
  it('is a switch named by its label and described by its description', () => {
    render(<Switch label="Dark theme" description="Follows the system at night" />)
    const sw = screen.getByRole('switch', { name: 'Dark theme' })
    expect(sw).toHaveAccessibleDescription('Follows the system at night')
    expect(sw).not.toBeChecked()
  })

  it('reports its checked state (aria-checked comes from the native checkbox)', () => {
    render(<Switch label="Dark theme" checked onChange={() => {}} />)
    expect(screen.getByRole('switch', { name: 'Dark theme', checked: true })).toBeChecked()
  })

  it('toggles with Space and with a click on its label', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    render(<Switch label="Dark theme" onChange={onChange} />)
    const sw = screen.getByRole('switch', { name: 'Dark theme' })
    await user.tab()
    expect(sw).toHaveFocus()
    await user.keyboard(' ')
    expect(sw).toBeChecked()
    await user.click(screen.getByText('Dark theme'))
    expect(sw).not.toBeChecked()
    expect(onChange).toHaveBeenCalledTimes(2)
  })

  it('is disabled: no toggle', async () => {
    const user = userEvent.setup()
    render(<Switch label="Dark theme" disabled data-testid="theme-switch" />)
    const sw = screen.getByTestId('theme-switch')
    expect(sw).toBeDisabled()
    await user.click(screen.getByText('Dark theme'))
    expect(sw).not.toBeChecked()
  })

  it('forwards the ref', () => {
    const ref = { current: null as HTMLInputElement | null }
    render(<Switch ref={ref} aria-label="Dark theme" />)
    expect(ref.current).toBe(screen.getByRole('switch', { name: 'Dark theme' }))
  })
})

/* ---------- RadioGroup ---------- */

const repeats = [
  { value: 'never', label: 'Never' },
  { value: 'weekly', label: 'Weekly', description: 'Every Monday' },
  { value: 'yearly', label: 'Yearly', disabled: true },
  { value: 'monthly', label: 'Monthly' },
]

function Repeat(props: { onValueChange?: (v: string) => void; disabled?: boolean; inField?: boolean }) {
  const [value, setValue] = useState<string | null>('never')
  const group = (
    <RadioGroup
      label={props.inField ? undefined : 'Repeat'}
      value={value}
      onValueChange={(v) => {
        setValue(v)
        props.onValueChange?.(v)
      }}
      options={repeats}
      disabled={props.disabled}
      data-testid="repeat"
    />
  )
  return props.inField ? (
    <Field label="Repeat" hint="You can change it later">
      {group}
    </Field>
  ) : (
    group
  )
}

describe('RadioGroup', () => {
  it('is a radiogroup named by its label, with a real radio per option', () => {
    render(<Repeat />)
    const group = screen.getByRole('radiogroup', { name: 'Repeat' })
    expect(group).toHaveAttribute('data-testid', 'repeat')
    const radios = within(group).getAllByRole('radio')
    expect(radios).toHaveLength(4)
    for (const radio of radios) expect(radio).toHaveAttribute('type', 'radio')
    expect(screen.getByRole('radio', { name: 'Never' })).toBeChecked()
  })

  it('names an option by its label and describes it by its description', () => {
    render(<Repeat />)
    expect(screen.getByRole('radio', { name: 'Weekly' })).toHaveAccessibleDescription('Every Monday')
  })

  it('picks with a click on the words', async () => {
    const user = userEvent.setup()
    const onValueChange = vi.fn()
    render(<Repeat onValueChange={onValueChange} />)
    await user.click(screen.getByText('Monthly'))
    expect(onValueChange).toHaveBeenCalledWith('monthly')
    expect(screen.getByRole('radio', { name: 'Monthly' })).toBeChecked()
  })

  it('moves and picks with the arrow keys, skipping a disabled option, with one tab stop', async () => {
    const user = userEvent.setup()
    const onValueChange = vi.fn()
    render(<Repeat onValueChange={onValueChange} />)
    await user.tab()
    expect(screen.getByRole('radio', { name: 'Never' })).toHaveFocus()
    await user.keyboard('{ArrowDown}')
    expect(screen.getByRole('radio', { name: 'Weekly' })).toHaveFocus()
    expect(screen.getByRole('radio', { name: 'Weekly' })).toBeChecked()
    await user.keyboard('{ArrowRight}')
    expect(screen.getByRole('radio', { name: 'Monthly' })).toHaveFocus()
    expect(onValueChange.mock.calls.map(([v]) => v)).toEqual(['weekly', 'monthly'])
    await user.keyboard('{ArrowUp}')
    expect(screen.getByRole('radio', { name: 'Weekly' })).toBeChecked()
    // Leaving the group is one Tab, not one per radio.
    await user.tab()
    expect(document.body).toHaveFocus()
  })

  it('disables one option', async () => {
    const user = userEvent.setup()
    render(<Repeat />)
    const yearly = screen.getByRole('radio', { name: 'Yearly' })
    expect(yearly).toBeDisabled()
    expect(yearly.closest('label')).toHaveClass('opacity-50')
    await user.click(screen.getByText('Yearly'))
    expect(yearly).not.toBeChecked()
  })

  it('disables the whole group', () => {
    render(<Repeat disabled />)
    for (const radio of screen.getAllByRole('radio')) expect(radio).toBeDisabled()
  })

  it('is named by its Field label inside a Field, and described by the hint', () => {
    render(<Repeat inField />)
    const group = screen.getByRole('radiogroup', { name: 'Repeat' })
    expect(group).toHaveAccessibleDescription('You can change it later')
  })

  it('keeps one form name for its radios, its own when given', () => {
    const { rerender } = render(<RadioGroup label="Repeat" value="never" onValueChange={() => {}} options={repeats} />)
    const names = new Set(screen.getAllByRole('radio').map((r) => r.getAttribute('name')))
    expect(names.size).toBe(1)
    rerender(<RadioGroup label="Repeat" value="never" onValueChange={() => {}} options={repeats} name="repeat" />)
    for (const radio of screen.getAllByRole('radio')) expect(radio).toHaveAttribute('name', 'repeat')
  })
})

/* ---------- SearchField ---------- */

function Search(props: { onValueChange?: (v: string) => void; initial?: string }) {
  const [value, setValue] = useState(props.initial ?? '')
  return (
    <SearchField
      label="Search payments"
      placeholder="Shop, note or amount"
      value={value}
      onValueChange={(v) => {
        setValue(v)
        props.onValueChange?.(v)
      }}
      data-testid="payment-search"
    />
  )
}

describe('SearchField', () => {
  it('is a search landmark with a search box named by its label, which is not drawn', () => {
    render(<Search />)
    const landmark = screen.getByRole('search')
    const box = within(landmark).getByRole('searchbox', { name: 'Search payments' })
    expect(box).toHaveAttribute('data-testid', 'payment-search')
    expect(box).toHaveAttribute('placeholder', 'Shop, note or amount')
    expect(screen.getByText('Search payments').closest('.sr-only')).not.toBeNull()
    expect(box).toHaveClass('touch:text-field')
  })

  it('draws its label with labelHidden={false}, and takes a hint and an error', () => {
    render(<SearchField label="Search payments" labelHidden={false} hint="At least two letters" error="No payment matches" value="x" onValueChange={() => {}} />)
    expect(screen.getByText('Search payments').closest('.sr-only')).toBeNull()
    const box = screen.getByRole('searchbox', { name: 'Search payments' })
    expect(box).toHaveAccessibleDescription('At least two letters No payment matches')
    expect(box).toHaveAttribute('aria-invalid', 'true')
  })

  it('calls onValueChange as you type', async () => {
    const user = userEvent.setup()
    const onValueChange = vi.fn()
    render(<Search onValueChange={onValueChange} />)
    await user.type(screen.getByRole('searchbox'), 'mil')
    expect(onValueChange.mock.calls.map(([v]) => v)).toEqual(['m', 'mi', 'mil'])
    expect(screen.getByRole('searchbox')).toHaveValue('mil')
  })

  it('shows "Clear search" only with a value; it clears and puts focus back in the box', async () => {
    const user = userEvent.setup()
    const onValueChange = vi.fn()
    render(<Search onValueChange={onValueChange} />)
    expect(screen.queryByRole('button', { name: 'Clear search' })).toBeNull()
    await user.type(screen.getByRole('searchbox'), 'milk')
    await user.click(screen.getByRole('button', { name: 'Clear search' }))
    expect(onValueChange).toHaveBeenLastCalledWith('')
    expect(screen.getByRole('searchbox')).toHaveValue('')
    expect(screen.getByRole('searchbox')).toHaveFocus()
    expect(screen.queryByRole('button', { name: 'Clear search' })).toBeNull()
  })

  it('clears from the keyboard: Tab to the button, Enter', async () => {
    const user = userEvent.setup()
    render(<Search initial="milk" />)
    await user.tab()
    expect(screen.getByRole('searchbox')).toHaveFocus()
    await user.tab()
    expect(screen.getByRole('button', { name: 'Clear search' })).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(screen.getByRole('searchbox')).toHaveValue('')
    expect(screen.getByRole('searchbox')).toHaveFocus()
  })

  it('forwards the ref to the box, and is disabled', () => {
    const ref = { current: null as HTMLInputElement | null }
    render(<SearchField ref={ref} label="Search" value="" onValueChange={() => {}} disabled />)
    expect(ref.current).toBe(screen.getByRole('searchbox', { name: 'Search' }))
    expect(ref.current).toBeDisabled()
  })
})

/* ---------- Chip, ChipGroup ---------- */

describe('Chip', () => {
  it('is a toggle with aria-pressed; off and on', async () => {
    const user = userEvent.setup()
    function Filter() {
      const [on, setOn] = useState(false)
      return (
        <Chip pressed={on} onPressedChange={setOn}>
          Blocked
        </Chip>
      )
    }
    render(<Filter />)
    const chip = screen.getByRole('button', { name: 'Blocked', pressed: false })
    expect(chip.querySelector('svg')).toBeNull()
    await user.click(chip)
    expect(chip).toHaveAttribute('aria-pressed', 'true')
    // Pressed: the soft fill and its ink, and a tick so it is not colour alone.
    expect(chip).toHaveClass('bg-accent-soft', 'text-accent-ink')
    expect(chip.querySelector('svg')).not.toBeNull()
    await user.keyboard(' ')
    expect(chip).toHaveAttribute('aria-pressed', 'false')
    await user.keyboard('{Enter}')
    expect(chip).toHaveAttribute('aria-pressed', 'true')
  })

  it('is a 32px pill that grows only its hit area on touch, and forwards ref and data-*', () => {
    const ref = { current: null as HTMLButtonElement | null }
    render(
      <Chip ref={ref} data-testid="chip-blocked" className="ml-1">
        Blocked
      </Chip>,
    )
    const chip = screen.getByTestId('chip-blocked')
    expect(ref.current).toBe(chip)
    expect(chip).toHaveAttribute('type', 'button')
    expect(chip).toHaveAttribute('data-chip')
    expect(chip).toHaveAttribute('data-hit-area')
    expect(chip).toHaveClass('h-8', 'rounded-full', 'border-line-strong', 'touch:min-w-11', 'ml-1')
    expect(chip.className).toContain('touch:after:-inset-y-1.5')
  })

  it('reads a count as a plain total after its name, 99+ above 99', () => {
    render(
      <>
        <Chip count={3}>Blocked</Chip>
        <Chip count={250}>Done</Chip>
      </>,
    )
    expect(screen.getByRole('button', { name: 'Blocked 3' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Done 99+' })).toBeInTheDocument()
  })

  it('reads countLabel for the count when the number needs words', () => {
    render(
      <Chip count={2} countLabel="2 need you">
        Blocked
      </Chip>,
    )
    expect(screen.getByRole('button', { name: 'Blocked 2 need you' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: '2 need you' })).toHaveTextContent('2')
  })

  it('is disabled with a count of 0 and says why', async () => {
    const user = userEvent.setup()
    const onPressedChange = vi.fn()
    render(
      <Chip count={0} reason="No blocked tasks this week" onPressedChange={onPressedChange}>
        Blocked
      </Chip>,
    )
    const chip = screen.getByRole('button', { name: 'Blocked 0' })
    expect(chip).toHaveAttribute('aria-disabled', 'true')
    expect(chip).toHaveAccessibleDescription('No blocked tasks this week')
    expect(chip).toHaveAttribute('title', 'No blocked tasks this week')
    expect(chip).toHaveClass('opacity-50')
    // It stays focusable so the reason can be read, and neither a click nor a key presses it.
    await user.tab()
    expect(chip).toHaveFocus()
    await user.keyboard('{Enter} ')
    await user.click(chip)
    expect(onPressedChange).not.toHaveBeenCalled()
    expect(chip).toHaveAttribute('aria-pressed', 'false')
  })

  it('says why with a default reason when a count of 0 comes without one', () => {
    render(<Chip count={0}>Blocked</Chip>)
    const chip = screen.getByRole('button', { name: 'Blocked 0' })
    expect(chip).toHaveAttribute('aria-disabled', 'true')
    expect(chip.getAttribute('aria-describedby')).toBeTruthy()
    expect(chip).toHaveAccessibleDescription(chip.getAttribute('title') ?? '')
  })

  it('is disabled by its prop, with its reason', async () => {
    const user = userEvent.setup()
    const onPressedChange = vi.fn()
    render(
      <Chip disabled reason="Pick a month first" onPressedChange={onPressedChange}>
        Late
      </Chip>,
    )
    const chip = screen.getByRole('button', { name: 'Late' })
    expect(chip).toHaveAttribute('aria-disabled', 'true')
    expect(chip).toHaveAccessibleDescription('Pick a month first')
    await user.click(chip)
    expect(onPressedChange).not.toHaveBeenCalled()
  })

  it('draws an icon from the registry before the label, hidden from screen readers', () => {
    render(<Chip icon="tag">Groceries</Chip>)
    const chip = screen.getByRole('button', { name: 'Groceries' })
    const svg = chip.querySelector('svg')
    expect(svg).toHaveAttribute('aria-hidden', 'true')
    expect(chip.firstElementChild).toBe(svg)
  })

  it('with onRemove is a label with one remove button named "Remove filter: <text>"', async () => {
    const user = userEvent.setup()
    const onRemove = vi.fn()
    render(
      <Chip onRemove={onRemove} data-testid="remove-groceries">
        Groceries
      </Chip>,
    )
    const buttons = screen.getAllByRole('button')
    expect(buttons).toHaveLength(1)
    const remove = screen.getByRole('button', { name: 'Remove filter: Groceries' })
    expect(remove).toHaveAttribute('data-hit-area')
    expect(remove).toHaveAttribute('data-testid', 'remove-groceries')
    expect(remove).toHaveClass('size-6')
    expect(remove).not.toHaveAttribute('aria-pressed')
    const chip = remove.closest('[data-chip]')
    expect(chip).toHaveTextContent('Groceries')
    expect(chip?.tagName).toBe('SPAN')
    // On touch the whole chip is the button's hit area (the chip is the positioned box), and 6px past its
    // end: the x sits 16px in from the end, so a finger 20px to its right still lands on it.
    expect(chip).toHaveClass('relative')
    expect(remove).toHaveClass('touch:after:absolute', 'touch:after:left-0', 'touch:after:-right-1.5', 'touch:after:-inset-y-1.5')

    await user.click(remove)
    expect(onRemove).toHaveBeenCalledTimes(1)
    await user.keyboard('{Enter}')
    expect(onRemove).toHaveBeenCalledTimes(2)
  })
})

function Show() {
  const [shown, setShown] = useState<string[]>(['open'])
  const toggle = (v: string) => (on: boolean) => setShown((s) => (on ? [...s, v] : s.filter((x) => x !== v)))
  return (
    <>
      <ChipGroup label="Show" data-testid="show">
        <Chip pressed={shown.includes('open')} onPressedChange={toggle('open')} count={4}>
          Open
        </Chip>
        <Chip pressed={shown.includes('blocked')} onPressedChange={toggle('blocked')} count={3}>
          Blocked
        </Chip>
        <Chip pressed={shown.includes('done')} onPressedChange={toggle('done')} count={0} reason="Nothing done yet">
          Done
        </Chip>
      </ChipGroup>
      <output>{shown.join(',')}</output>
    </>
  )
}

function Estimate(props: { initial?: string | null; clearable?: boolean; disabled?: boolean; onValueChange?: (v: string | null) => void }) {
  const [value, setValue] = useState<string | null>(props.initial ?? null)
  return (
    <ChipGroup
      label="Estimate"
      type="single"
      value={value}
      clearable={props.clearable}
      disabled={props.disabled}
      onValueChange={(v) => {
        setValue(v)
        props.onValueChange?.(v)
      }}
    >
      <Chip value="s">Small</Chip>
      <Chip value="m">Medium</Chip>
      <Chip value="l" count={0} reason="Too big for one day">
        Large
      </Chip>
      <Chip value="xl">Huge</Chip>
    </ChipGroup>
  )
}

describe('ChipGroup', () => {
  describe('multiple (the default)', () => {
    it('is a group named by its label; each chip toggles itself and the page keeps the list', async () => {
      const user = userEvent.setup()
      render(<Show />)
      const group = screen.getByRole('group', { name: 'Show' })
      expect(group).toHaveAttribute('data-testid', 'show')
      expect(within(group).getByRole('button', { name: 'Open 4', pressed: true })).toBeInTheDocument()
      // Each chip is its own tab stop, and Space toggles it.
      await user.tab()
      expect(screen.getByRole('button', { name: 'Open 4' })).toHaveFocus()
      await user.tab()
      expect(screen.getByRole('button', { name: 'Blocked 3' })).toHaveFocus()
      await user.keyboard(' ')
      expect(screen.getByRole('status')).toHaveTextContent('open,blocked')
      await user.click(screen.getByRole('button', { name: 'Open 4' }))
      expect(screen.getByRole('status')).toHaveTextContent('blocked')
      expect(screen.getByRole('button', { name: 'Open 4' })).toHaveAttribute('aria-pressed', 'false')
    })

    it('leaves a count-0 chip off', async () => {
      const user = userEvent.setup()
      render(<Show />)
      await user.click(screen.getByRole('button', { name: 'Done 0' }))
      expect(screen.getByRole('status')).toHaveTextContent('open')
      expect(screen.getByRole('status')).not.toHaveTextContent('done')
    })

    it('disables every chip when the group is disabled', async () => {
      const user = userEvent.setup()
      const onPressedChange = vi.fn()
      render(
        <ChipGroup label="Show" disabled>
          <Chip onPressedChange={onPressedChange}>Open</Chip>
        </ChipGroup>,
      )
      expect(screen.getByRole('group', { name: 'Show' })).toHaveAttribute('aria-disabled', 'true')
      const chip = screen.getByRole('button', { name: 'Open' })
      expect(chip).toHaveAttribute('aria-disabled', 'true')
      await user.click(chip)
      expect(onPressedChange).not.toHaveBeenCalled()
    })
  })

  describe('single', () => {
    it('is a radiogroup of radio chips, one of them checked', () => {
      render(<Estimate initial="m" />)
      const group = screen.getByRole('radiogroup', { name: 'Estimate' })
      const radios = within(group).getAllByRole('radio')
      expect(radios.map((r) => r.getAttribute('aria-checked'))).toEqual(['false', 'true', 'false', 'false'])
      for (const radio of radios) expect(radio).not.toHaveAttribute('aria-pressed')
      expect(screen.getByRole('radio', { name: 'Medium', checked: true })).toHaveClass('bg-accent-soft')
    })

    it('has one tab stop: the chosen chip, or the first one when nothing is chosen', async () => {
      const user = userEvent.setup()
      const { unmount } = render(<Estimate initial="m" />)
      expect(screen.getAllByRole('radio').map((r) => r.tabIndex)).toEqual([-1, 0, -1, -1])
      await user.tab()
      expect(screen.getByRole('radio', { name: 'Medium' })).toHaveFocus()
      await user.tab()
      expect(document.body).toHaveFocus()
      unmount()

      render(<Estimate />)
      expect(screen.getAllByRole('radio').map((r) => r.tabIndex)).toEqual([0, -1, -1, -1])
    })

    it('moves and picks with the arrow keys, skips a disabled chip and wraps', async () => {
      const user = userEvent.setup()
      const onValueChange = vi.fn()
      render(<Estimate initial="s" onValueChange={onValueChange} />)
      await user.tab()
      await user.keyboard('{ArrowRight}')
      expect(screen.getByRole('radio', { name: 'Medium' })).toHaveFocus()
      expect(screen.getByRole('radio', { name: 'Medium' })).toHaveAttribute('aria-checked', 'true')
      await user.keyboard('{ArrowDown}')
      // Large has a count of 0: it is skipped.
      expect(screen.getByRole('radio', { name: 'Huge' })).toHaveFocus()
      await user.keyboard('{ArrowRight}')
      expect(screen.getByRole('radio', { name: 'Small' })).toHaveFocus()
      await user.keyboard('{ArrowLeft}')
      expect(screen.getByRole('radio', { name: 'Huge' })).toHaveFocus()
      await user.keyboard('{ArrowUp}')
      expect(screen.getByRole('radio', { name: 'Medium' })).toHaveFocus()
      expect(onValueChange.mock.calls.map(([v]) => v)).toEqual(['m', 'xl', 's', 'xl', 'm'])
      expect(screen.getAllByRole('radio').map((r) => r.tabIndex)).toEqual([-1, 0, -1, -1])
    })

    it('picks with a click, and a second click keeps the answer', async () => {
      const user = userEvent.setup()
      const onValueChange = vi.fn()
      render(<Estimate onValueChange={onValueChange} />)
      await user.click(screen.getByRole('radio', { name: 'Huge' }))
      expect(screen.getByRole('radio', { name: 'Huge' })).toHaveAttribute('aria-checked', 'true')
      await user.click(screen.getByRole('radio', { name: 'Huge' }))
      expect(screen.getByRole('radio', { name: 'Huge' })).toHaveAttribute('aria-checked', 'true')
      expect(onValueChange).not.toHaveBeenCalledWith(null)
    })

    it('with clearable, a second tap on the chosen chip clears it', async () => {
      const user = userEvent.setup()
      const onValueChange = vi.fn()
      render(<Estimate initial="s" clearable onValueChange={onValueChange} />)
      await user.click(screen.getByRole('radio', { name: 'Small' }))
      expect(onValueChange).toHaveBeenLastCalledWith(null)
      expect(screen.getAllByRole('radio').every((r) => r.getAttribute('aria-checked') === 'false')).toBe(true)
      // With nothing chosen, the first chip holds the tab stop again.
      expect(screen.getByRole('radio', { name: 'Small' }).tabIndex).toBe(0)
      await user.keyboard(' ')
      expect(onValueChange).toHaveBeenLastCalledWith('s')
    })

    it('does not pick a count-0 chip, which says why', async () => {
      const user = userEvent.setup()
      const onValueChange = vi.fn()
      render(<Estimate onValueChange={onValueChange} />)
      const large = screen.getByRole('radio', { name: 'Large 0' })
      expect(large).toHaveAttribute('aria-disabled', 'true')
      expect(large).toHaveAccessibleDescription('Too big for one day')
      await user.click(large)
      expect(onValueChange).not.toHaveBeenCalled()
    })

    it('is disabled as a whole', async () => {
      const user = userEvent.setup()
      const onValueChange = vi.fn()
      render(<Estimate initial="s" disabled onValueChange={onValueChange} />)
      expect(screen.getByRole('radiogroup', { name: 'Estimate' })).toHaveAttribute('aria-disabled', 'true')
      for (const radio of screen.getAllByRole('radio')) expect(radio).toHaveAttribute('aria-disabled', 'true')
      await user.click(screen.getByRole('radio', { name: 'Medium' }))
      expect(onValueChange).not.toHaveBeenCalled()
    })

    it('is named and described by its Field', () => {
      render(
        <Field label="How big is it" hint="A guess is fine" error="Choose a size">
          <ChipGroup type="single" value={null} onValueChange={() => {}}>
            <Chip value="s">Small</Chip>
          </ChipGroup>
        </Field>,
      )
      const group = screen.getByRole('radiogroup', { name: 'How big is it' })
      expect(group).toHaveAccessibleDescription('A guess is fine Choose a size')
    })
  })
})
