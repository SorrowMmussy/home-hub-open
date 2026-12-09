// The module registration, the frame of the tab screens and the Scanner dialog on the mock API
// Holdings, Candidates and Record a buy have their own files.
import { setPresentMode } from '@homehub/sdk'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import path from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import trading from '../index'
import { SCENES } from './mock'
import { renderApp } from './testing'

afterEach(() => setPresentMode(false))

describe('module registration (8.1, 8.10)', () => {
  it('adds exactly one menu item and the widget, and keeps /trading on the spider', () => {
    expect(trading.nav.map((n) => n.label)).toEqual(['Spider', 'Contrarian'])
    expect(trading.nav[1]).toEqual({ label: 'Contrarian', path: '/trading/contrarian', icon: 'scale' })
    expect(trading.routes.map((r) => r.path)).toContain('/trading/contrarian/*')
    const panel = trading.panels?.[0]
    expect(panel).toMatchObject({ id: 'contrarian-holdings', title: 'Contrarian', icon: 'scale', size: 'wide', href: '/trading/contrarian' })
    expect(panel?.description).toBe('Your holdings: weight, profit or loss, and how far each is from its sell point.')
  })
})

describe('frame', () => {
  it('has one H1, link tabs with aria-current, the scanner sentence and the title', async () => {
    renderApp('/trading/contrarian/candidates')
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Contrarian')
    const nav = screen.getByRole('navigation', { name: 'Contrarian' })
    expect(within(nav).getByRole('link', { name: /Candidates/ })).toHaveAttribute('aria-current', 'page')
    expect(within(nav).queryByRole('tablist')).toBeNull()
    // the scanner's line as a sentence in local time, and its state as a badge
    await screen.findByText(/^Scanned 27 companies on 21 Nov at \d\d:\d\d$/)
    expect(screen.getByTestId('scanner-state')).toHaveTextContent('OK')
    expect(document.title).toBe('Candidates · Contrarian · Home Hub')
    expect(await within(nav).findByLabelText('7 in the buy zone')).toBeInTheDocument()
    expect(await within(nav).findByLabelText('1 sell signal')).toBeInTheDocument()
    // the setup hint is in the Scanner dialog, not in the header
    expect(screen.queryByText(/SEC contact/)).toBeNull()
  })

  it('the Present toggle is the last action; Page shows the badge while the mode is on', async () => {
    renderApp()
    await screen.findAllByTestId('holding-row')
    const toggle = screen.getByRole('button', { name: 'Present mode (hide amounts)' })
    expect(toggle).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: 'Refresh' })).toBeInTheDocument()
    await userEvent.click(toggle)
    expect(await screen.findByTestId('present-pill')).toBeInTheDocument()
    expect(localStorage.getItem('budget.present')).toBe('1')
    await userEvent.click(screen.getByRole('button', { name: 'Present mode (hide amounts)' }))
    await waitFor(() => expect(screen.queryByTestId('present-pill')).toBeNull())
  })

  it('a late scanner says so with a warning badge', async () => {
    const scene = SCENES.showroom()
    scene.summary.scanner.state = 'late'
    renderApp('/trading/contrarian', { scene })
    expect(await screen.findByTestId('scanner-state')).toHaveTextContent('Late')
  })

  it('opens the Scanner dialog with the jobs, the setup hints and the requests by source', async () => {
    renderApp()
    await userEvent.click(await screen.findByRole('button', { name: 'Scanner details' }))
    const dialog = await screen.findByRole('dialog', { name: 'Scanner' })
    expect(await within(dialog).findByText('Daily scan')).toBeInTheDocument()
    expect(within(dialog).getAllByText(/1,842 companies, 4 in the buy zone/)[0]).toBeInTheDocument()
    expect(within(dialog).getByText(/the SEC asks for a contact address first/)).toBeInTheDocument()
    expect(within(dialog).getByText('Prices are typed in by hand.')).toBeInTheDocument()
    expect(within(dialog).getByText('News search')).toBeInTheDocument()
    expect(within(dialog).queryByText('api.gdeltproject.org')).toBeNull()
    expect(within(dialog).getByText(/^Near target: CRSN \$34\.05, sell point \$36\.63/)).toBeInTheDocument()
    expect(within(dialog).queryByText(/UTC/)).toBeNull()
  })
})

describe('tokens only', () => {
  it('no colour literal and no emoji in ui/contrarian (tests excluded)', () => {
    const files: string[] = []
    const walk = (dir: string) => {
      for (const f of readdirSync(dir)) {
        const p = path.join(dir, f)
        if (statSync(p).isDirectory()) {
          if (f !== 'mock') walk(p)
        } else if (/\.tsx?$/.test(f) && !/\.test\.tsx?$/.test(f)) files.push(p)
      }
    }
    walk(path.dirname(new URL(import.meta.url).pathname))
    for (const f of files) {
      const text = readFileSync(f, 'utf8')
      expect(text, f).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgb\(|hsl\(/)
      expect(text, f).not.toMatch(/\p{Extended_Pictographic}/u)
      expect(text, f).not.toMatch(/\btext-(xs|sm|base|lg|xl|2xl)\b/)
    }
  })
})

