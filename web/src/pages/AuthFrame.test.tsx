import { render, screen } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, it } from 'vitest'
import { AuthFrame, AuthTitle } from './AuthFrame'

it('has one main and one h1, and the panel is decoration hidden from screen readers', () => {
  render(
    <AuthFrame>
      <AuthTitle title="Sign in" lead="One sentence." />
    </AuthFrame>,
  )
  expect(screen.getAllByRole('main')).toHaveLength(1)
  expect(screen.getByRole('heading', { level: 1, name: 'Sign in' })).toBeInTheDocument()
  expect(screen.getByText('One sentence.')).toBeInTheDocument()
  const panel = screen.getByTestId('auth-panel')
  expect(panel).toHaveAttribute('aria-hidden', 'true')
  expect(screen.getByRole('main')).not.toContainElement(panel)
  expect(panel).toHaveTextContent('Home Hub')
  expect(screen.getByRole('main')).not.toHaveTextContent('Home Hub')
})

it('draws the panel from theme tokens only, so it follows every theme', () => {
  const css = readFileSync(join(__dirname, '../index.css'), 'utf8')
  const rule = /\.auth-wash \{([^}]*)\}/.exec(css)?.[1] ?? ''
  expect(rule).toContain('var(--accent)')
  expect(rule).not.toMatch(/#[0-9a-f]{3}/i)
})
