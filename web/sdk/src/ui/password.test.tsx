import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { PasswordField } from './password'

describe('PasswordField', () => {
  it('is a password box named by its label, with the hint and the error as its description', () => {
    render(<PasswordField label="Password" hint="At least 12 characters" error="Too short" autoComplete="new-password" />)
    const box = screen.getByLabelText('Password')
    expect(box).toHaveAttribute('type', 'password')
    expect(box).toHaveAttribute('autocomplete', 'new-password')
    expect(box).toHaveAccessibleDescription('At least 12 characters Too short')
    expect(box).toBeInvalid()
  })

  it('shows and hides what was typed, and says so', async () => {
    const user = userEvent.setup()
    render(<PasswordField label="Password" autoComplete="current-password" />)
    const box = screen.getByLabelText('Password')
    await user.type(box, 'correct horse')
    await user.click(screen.getByRole('button', { name: 'Show password' }))
    expect(box).toHaveAttribute('type', 'text')
    expect(box).toHaveValue('correct horse')
    expect(screen.getByRole('status')).toHaveTextContent('The password is shown')
    await user.click(screen.getByRole('button', { name: 'Hide password' }))
    expect(box).toHaveAttribute('type', 'password')
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
  })

  it('the button works from the keyboard and does not send the form', async () => {
    const user = userEvent.setup()
    const onSubmit = vi.fn((e: React.FormEvent) => e.preventDefault())
    render(
      <form onSubmit={onSubmit}>
        <PasswordField label="Password" autoComplete="current-password" />
      </form>,
    )
    await user.tab()
    expect(screen.getByLabelText('Password')).toHaveFocus()
    await user.tab()
    const button = screen.getByRole('button', { name: 'Show password' })
    expect(button).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(onSubmit).not.toHaveBeenCalled()
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'text')
  })

  it('hides the password again when the form is sent', async () => {
    const user = userEvent.setup()
    render(
      <form onSubmit={(e) => e.preventDefault()}>
        <PasswordField label="Password" autoComplete="current-password" />
        <button type="submit">Sign in</button>
      </form>,
    )
    await user.click(screen.getByRole('button', { name: 'Show password' }))
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'text')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'password')
  })

  it('passes hooks and a ref to the box, and turns both off when disabled', () => {
    const ref = { current: null as HTMLInputElement | null }
    render(<PasswordField ref={ref} label="Password" autoComplete="current-password" data-testid="pw" name="password" disabled />)
    expect(ref.current).toBe(screen.getByTestId('pw'))
    expect(ref.current).toHaveAttribute('name', 'password')
    expect(ref.current).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Show password' })).toBeDisabled()
  })

  it('prints its hit-area mark, so the touch test finds it', () => {
    render(<PasswordField label="Password" autoComplete="current-password" />)
    expect(screen.getByRole('button', { name: 'Show password' })).toHaveAttribute('data-hit-area')
  })
})
