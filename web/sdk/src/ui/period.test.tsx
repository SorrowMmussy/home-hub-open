// PeriodBar: keys, future months, the phone stepper and picker, swipes, layout per width, correction with a
// replace, history, "Showing …". Rendered in a router, so the URL is the source of truth; the paths and rules
// are those of a sample money module.
import { createEvent, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createRef } from 'react'
import { MemoryRouter, useLocation, useNavigate } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from './feedback'
import { PeriodBar, PeriodContext, usePeriod, usePeriodSwipe, type PeriodOptions, type PeriodState } from './period'
import { periodLabel } from './period-lib'

const TODAY = new Date(2026, 10, 24, 12)

// An overview, a payments, a plan and a cash flow screen.
const SCREENS: Record<string, PeriodOptions> = {
  '/budget': { modes: ['month', 'year'] },
  '/budget/payments': { modes: ['month', 'year', 'all', 'range'] },
  '/budget/plan': { modes: ['month'], ahead: 12 },
  '/budget/cash-flow': { modes: ['month', 'year'] },
}

/** A page: the bar, what `usePeriod()` gives the page, and a chart that takes the bar's swipe. */
function Screen({ busy }: { busy: boolean }) {
  const { pathname } = useLocation()
  const options = SCREENS[pathname] ?? {}
  const { period } = usePeriod(options)
  const swipe = usePeriodSwipe(options)
  return (
    <>
      <PeriodBar {...options} busy={busy} />
      <p data-testid="shown">{periodLabel(period)}</p>
      <div data-testid="chart" {...swipe} />
    </>
  )
}

function Probe() {
  const location = useLocation()
  const navigate = useNavigate()
  return (
    <>
      <p data-testid="location">{location.pathname + location.search}</p>
      <button type="button" data-testid="history-back" onClick={() => navigate(-1)}>
        Back
      </button>
    </>
  )
}

type Setup = { busy?: boolean; entries?: string[] }

function tree(path: string, { busy = false, entries = [] }: Setup) {
  return (
    <TooltipProvider>
      <MemoryRouter initialEntries={[...entries, path]} initialIndex={entries.length}>
        <Screen busy={busy} />
        <Probe />
      </MemoryRouter>
    </TooltipProvider>
  )
}

function renderBar(path = '/budget', setup: Setup = {}) {
  const view = render(tree(path, setup))
  // The router keeps its history across a rerender, so only `busy` changes.
  return { ...view, setBusy: (busy: boolean) => view.rerender(tree(path, { ...setup, busy })) }
}

const currentUrl = () => screen.getByTestId('location').textContent

/** A window `width` wide with a mouse, for the kit's breakpoint hooks (phone < 768, desktop 1024, xl 1280). */
function setWidth(width: number) {
  const answers: Record<string, boolean> = {
    '(width < 48rem)': width < 768,
    '(width >= 64rem)': width >= 1024,
    '(width >= 80rem)': width >= 1280,
    '(pointer: coarse), (width < 48rem)': width < 768,
  }
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: answers[query] ?? false,
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  }))
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(TODAY)
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  document.getSelection()?.removeAllRanges()
})

const months = () => screen.getByRole('listbox', { name: /^Months of/ })
/** A month button is named with the words it shows and its year: "Oct 2026". Tests may write the long form. */
const shortName = (name: string) => name.replace(/^([A-Z][a-z]{2})[a-z]* (\d{4})$/, '$1 $2')
const option = (name: string) => within(months()).getByRole('option', { name: shortName(name) })
const selected = () => within(months()).getAllByRole('option').filter((o) => o.getAttribute('aria-selected') === 'true')

describe('desktop month row (4.2, 4.3)', () => {
  it('is one listbox of 12 months with one tab stop on the selected month', () => {
    renderBar('/budget?m=2026-10')
    expect(months()).toHaveAttribute('aria-orientation', 'horizontal')
    const all = within(months()).getAllByRole('option')
    expect(all.map((o) => o.textContent)).toEqual(['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'])
    expect(all.map((o) => o.dataset.month)).toEqual(Array.from({ length: 12 }, (_, i) => `2026-${String(i + 1).padStart(2, '0')}`))
    expect(all.filter((o) => o.tabIndex === 0).map((o) => o.textContent)).toEqual(['Oct'])
    expect(selected().map((o) => o.textContent)).toEqual(['Oct'])
    // v2: selected is the soft fill and its ink, plus the weight (not colour alone).
    expect(option('October 2026')).toHaveClass('bg-accent-soft', 'text-accent-ink', 'font-semibold')
  })

  it('names each month with the words it shows, then its year (WCAG 2.5.3, label in name)', () => {
    renderBar('/budget?m=2026-10')
    for (const month of within(months()).getAllByRole('option')) {
      expect(month).toHaveAccessibleName(`${month.textContent} 2026`)
    }
  })

  it('Right on Dec 2025 selects Jan 2026 and the row shows 2026; Left goes back; focus follows', async () => {
    const user = userEvent.setup()
    renderBar('/budget?m=2025-12')
    option('December 2025').focus()
    await user.keyboard('{ArrowRight}')
    expect(currentUrl()).toBe('/budget?m=2026-01')
    expect(months()).toHaveAccessibleName('Months of 2026')
    await waitFor(() => expect(document.activeElement).toBe(option('January 2026')))
    await user.keyboard('{ArrowLeft}')
    expect(currentUrl()).toBe('/budget?m=2025-12')
    await waitFor(() => expect(document.activeElement).toBe(option('December 2025')))
  })

  it('S3: presses faster than a render build on the last month asked for (14 x Left from Mar 2026 to Jan 2025)', () => {
    const asked: string[] = []
    const state: PeriodState = {
      period: { kind: 'month', month: '2026-03' },
      rules: { modes: ['month', 'year'], ahead: 0 },
      today: TODAY,
      // The screen never catches up: every press lands on the same, stale button.
      setPeriod: (p) => {
        if (p.kind === 'month') asked.push(p.month)
      },
    }
    render(
      <MemoryRouter>
        <PeriodContext.Provider value={state}>
          <PeriodBar busy={false} />
        </PeriodContext.Provider>
      </MemoryRouter>,
    )
    const march = option('March 2026')
    march.focus()
    for (let i = 0; i < 14; i++) fireEvent.keyDown(march, { key: 'ArrowLeft' })
    expect(asked).toHaveLength(14)
    expect(asked.slice(0, 3)).toEqual(['2026-02', '2026-01', '2025-12'])
    expect(asked.at(-1)).toBe('2025-01')
  })

  it('S3: a year change re-labels the 12 buttons, so focus never falls to <body>', async () => {
    renderBar('/budget?m=2025-12')
    const dec = option('December 2025')
    dec.focus()
    fireEvent.keyDown(dec, { key: 'ArrowRight' })
    expect(currentUrl()).toBe('/budget?m=2026-01')
    // The focused element is still on the page (now showing Dec 2026), and focus moves to Jan.
    expect(dec.isConnected).toBe(true)
    expect(document.activeElement).not.toBe(document.body)
    await waitFor(() => expect(document.activeElement).toBe(option('January 2026')))
    // Left Right Left with no pause ends where it started, focus on it.
    for (const key of ['ArrowLeft', 'ArrowRight', 'ArrowLeft']) fireEvent.keyDown(document.activeElement as HTMLElement, { key })
    expect(currentUrl()).toBe('/budget?m=2025-12')
    await waitFor(() => expect(document.activeElement).toBe(option('December 2025')))
  })

  it('Home and End go to Jan and the latest allowed month; PageUp and PageDown change the year', async () => {
    const user = userEvent.setup()
    renderBar('/budget?m=2026-06')
    option('June 2026').focus()
    await user.keyboard('{End}')
    expect(currentUrl()).toBe('/budget') // November 2026, the current month, is the bare URL
    await waitFor(() => expect(document.activeElement).toBe(option('November 2026')))
    await user.keyboard('{Home}')
    expect(currentUrl()).toBe('/budget?m=2026-01')
    await user.keyboard('{PageUp}')
    expect(currentUrl()).toBe('/budget?m=2025-01')
    await waitFor(() => expect(document.activeElement).toBe(option('January 2025')))
    await user.keyboard('{PageDown}')
    expect(currentUrl()).toBe('/budget?m=2026-01')
    await waitFor(() => expect(document.activeElement).toBe(option('January 2026')))
  })

  it('Up and Down are left to the page (no month change, default not prevented)', () => {
    renderBar('/budget?m=2026-06')
    for (const key of ['ArrowUp', 'ArrowDown']) {
      const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })
      option('June 2026').dispatchEvent(event)
      expect(event.defaultPrevented).toBe(false)
    }
    expect(currentUrl()).toBe('/budget?m=2026-06')
  })

  it('future months are aria-disabled, not clickable, and skipped by the arrows', async () => {
    const user = userEvent.setup()
    renderBar('/budget')
    expect(option('December 2026')).toHaveAttribute('aria-disabled', 'true')
    // v2's disabled look: 50% opacity, no hover.
    expect(option('December 2026')).toHaveClass('opacity-50')
    expect(option('December 2026').className).not.toContain('hover:')
    await user.click(option('December 2026'))
    expect(currentUrl()).toBe('/budget')
    option('November 2026').focus()
    await user.keyboard('{ArrowRight}')
    expect(currentUrl()).toBe('/budget')
    expect(screen.getByRole('button', { name: 'Next year, 2027' })).toHaveAttribute('aria-disabled', 'true')
  })

  it('Plan selects up to 12 months ahead', async () => {
    const user = userEvent.setup()
    renderBar('/budget/plan')
    expect(screen.queryByRole('radio', { name: 'Year' })).not.toBeInTheDocument()
    expect(screen.queryByRole('radiogroup', { name: 'Period' })).not.toBeInTheDocument()
    await user.click(option('December 2026'))
    expect(currentUrl()).toBe('/budget/plan?m=2026-12')
    expect(screen.getByTestId('shown')).toHaveTextContent('December 2026')
    await user.click(screen.getByRole('button', { name: 'Next year, 2027' }))
    expect(currentUrl()).toBe('/budget/plan?m=2027-11') // clamped to 12 months ahead
    expect(option('December 2027')).toHaveAttribute('aria-disabled', 'true')
  })

  it('the year stepper keeps the month; the next year clamps to the latest allowed month', async () => {
    const user = userEvent.setup()
    renderBar('/budget?m=2025-12')
    await user.click(screen.getByRole('button', { name: 'Next year, 2026' }))
    expect(currentUrl()).toBe('/budget')
    await user.click(screen.getByRole('button', { name: 'Previous year, 2025' }))
    expect(currentUrl()).toBe('/budget?m=2025-11')
  })

  it('Year mode selects no month; choosing a month switches back to Month', async () => {
    const user = userEvent.setup()
    renderBar('/budget?m=2026-10')
    await user.click(screen.getByRole('radio', { name: 'Year' }))
    expect(currentUrl()).toBe('/budget?y=2026')
    expect(screen.getByRole('radio', { name: 'Year' })).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByTestId('year-label')).toHaveClass('bg-accent-soft')
    expect(screen.getByTestId('year-label')).toHaveAttribute('aria-current', 'true')
    expect(selected()).toHaveLength(0)
    expect(option('March 2026')).not.toHaveAttribute('aria-disabled')
    await user.click(option('March 2026'))
    expect(currentUrl()).toBe('/budget?m=2026-03')
    expect(screen.getByTestId('year-label')).not.toHaveAttribute('aria-current')
    await user.click(screen.getByRole('radio', { name: 'Year' }))
    await user.click(screen.getByRole('radio', { name: 'Month' }))
    expect(currentUrl()).toBe('/budget') // the latest started month of 2026
  })

  it('Payments offers All and a date range in a dialog', async () => {
    const user = userEvent.setup()
    renderBar('/budget/payments')
    await user.click(screen.getByRole('radio', { name: 'All' }))
    expect(currentUrl()).toBe('/budget/payments?all=1')
    await user.click(screen.getByRole('radio', { name: 'Range' }))
    const dialog = await screen.findByRole('dialog', { name: 'Choose dates' })
    const from = within(dialog).getByLabelText('From')
    const to = within(dialog).getByLabelText('To')
    fireEvent.change(from, { target: { value: '2026-03-01' } })
    fireEvent.change(to, { target: { value: '2026-02-01' } })
    await user.click(within(dialog).getByRole('button', { name: 'Show' }))
    expect(within(dialog).getByText('Pick two dates, the first not after the second.')).toBeInTheDocument()
    expect(to).toHaveAttribute('aria-invalid', 'true')
    fireEvent.change(to, { target: { value: '2026-03-31' } })
    await user.click(within(dialog).getByRole('button', { name: 'Show' }))
    expect(currentUrl()).toBe('/budget/payments?from=2026-03-01&to=2026-03-31')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(screen.getByRole('radio', { name: 'Range' })).toHaveAttribute('aria-checked', 'true')
  })

  it('the Period switch is a radiogroup: the arrows move and pick, and Range opens the dates', async () => {
    const user = userEvent.setup()
    renderBar('/budget/payments')
    const group = screen.getByRole('radiogroup', { name: 'Period' })
    expect(group).toHaveAttribute('data-testid', 'period-modes')
    expect(within(group).getAllByRole('radio').map((r) => r.textContent)).toEqual(['Month', 'Year', 'All', 'Range'])
    screen.getByRole('radio', { name: 'Month' }).focus()
    await user.keyboard('{ArrowRight}')
    expect(currentUrl()).toBe('/budget/payments?y=2026')
    await user.keyboard('{ArrowRight}')
    expect(currentUrl()).toBe('/budget/payments?all=1')
    await user.keyboard('{ArrowRight}')
    expect(await screen.findByRole('dialog', { name: 'Choose dates' })).toBeInTheDocument()
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(currentUrl()).toBe('/budget/payments?all=1')
  })

  it('shows the progress mark only for a period request slower than 200 ms, named while it shows', async () => {
    const user = userEvent.setup()
    const view = renderBar('/budget?m=2026-10')
    const line = screen.getByTestId('period-progress')
    expect(line).not.toHaveAttribute('data-visible')
    expect(line).toHaveAttribute('aria-hidden', 'true')
    await user.click(option('May 2026'))
    view.setBusy(true)
    expect(line).not.toHaveAttribute('data-visible')
    await waitFor(() => expect(line).toHaveAttribute('data-visible'), { timeout: 1000 })
    // Not colour alone: a 2px mark that appears, with a text alternative.
    expect(screen.getByRole('progressbar', { name: 'Loading May 2026' })).toBe(line)
    expect(line).toHaveClass('h-0.5', 'opacity-100')
    view.setBusy(false)
    await waitFor(() => expect(line).not.toHaveAttribute('data-visible'))
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  })
})

describe('the period in the URL', () => {
  it('a period the page cannot show is corrected with a history replace, and the page shows it at once', async () => {
    renderBar('/budget?m=2027-03', { entries: ['/budget/plan'] })
    expect(screen.getByTestId('shown')).toHaveTextContent('November 2026')
    await waitFor(() => expect(currentUrl()).toBe('/budget'))
    expect(option('November 2026')).toHaveAttribute('aria-selected', 'true')
    // Replaced, not pushed: Back leaves the page.
    fireEvent.click(screen.getByTestId('history-back'))
    await waitFor(() => expect(currentUrl()).toBe('/budget/plan'))
  })

  it('keeps the other parameters when it corrects the period', async () => {
    renderBar('/budget/payments?review=1&m=2026-13')
    await waitFor(() => expect(currentUrl()).toBe('/budget/payments?review=1'))
  })

  it('month changes replace the history entry', async () => {
    const user = userEvent.setup()
    renderBar('/budget', { entries: ['/budget/plan'] })
    for (const name of ['October 2026', 'September 2026', 'August 2026', 'July 2026', 'June 2026']) await user.click(option(name))
    expect(currentUrl()).toBe('/budget?m=2026-06')
    expect(screen.getByTestId('shown')).toHaveTextContent('June 2026')
    fireEvent.click(screen.getByTestId('history-back'))
    await waitFor(() => expect(currentUrl()).toBe('/budget/plan'))
  })

  it('announces the new period once its data is on screen, never on first load', async () => {
    const user = userEvent.setup()
    const view = renderBar('/budget')
    const live = screen.getByTestId('period-live')
    expect(live).toHaveAttribute('aria-live', 'polite')
    expect(live).toHaveTextContent('')
    await user.click(option('October 2026'))
    await waitFor(() => expect(live).toHaveTextContent('Showing October 2026'))
    // While the next period loads the announcement waits for it.
    view.setBusy(true)
    await user.click(option('September 2026'))
    await new Promise((r) => setTimeout(r, 120))
    expect(live).toHaveTextContent('Showing October 2026')
    view.setBusy(false)
    await waitFor(() => expect(live).toHaveTextContent('Showing September 2026'))
  })
})

describe('phone stepper and month picker', () => {
  beforeEach(() => setWidth(390))

  it('Previous on January 2026 shows December 2025', async () => {
    const user = userEvent.setup()
    renderBar('/budget?m=2026-01')
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Previous month, December 2025' }))
    expect(currentUrl()).toBe('/budget?m=2025-12')
    // Short on screen so the row fits 390px; the name starts with the same words (WCAG 2.5.3).
    expect(screen.getByTestId('period-label')).toHaveAccessibleName('Dec 2025, choose a month')
    expect(screen.getByTestId('period-label')).toHaveTextContent('Dec 2025')
  })

  it('the label opens the picker on the selected month; choosing one closes it and focus returns', async () => {
    const user = userEvent.setup()
    renderBar('/budget?m=2026-10')
    const label = screen.getByTestId('period-label')
    await user.click(label)
    const dialog = await screen.findByRole('dialog', { name: 'Choose a month' })
    await waitFor(() => expect(document.activeElement).toBe(within(dialog).getByRole('button', { name: shortName('October 2026') })))
    // Arrows move in the 3 x 4 grid: Down goes one row down (three months), Right one month on.
    await user.keyboard('{ArrowUp}')
    expect(document.activeElement).toBe(within(dialog).getByRole('button', { name: shortName('July 2026') }))
    await user.keyboard('{ArrowRight}')
    expect(document.activeElement).toBe(within(dialog).getByRole('button', { name: shortName('August 2026') }))
    expect(within(dialog).getByRole('button', { name: shortName('December 2026') })).toHaveAttribute('aria-disabled', 'true')
    await user.keyboard('{Enter}')
    expect(currentUrl()).toBe('/budget?m=2026-08')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await waitFor(() => expect(document.activeElement).toBe(screen.getByTestId('period-label')))
  })

  it('Esc closes the picker without a change', async () => {
    const user = userEvent.setup()
    renderBar('/budget?m=2026-10')
    await user.click(screen.getByTestId('period-label'))
    await screen.findByRole('dialog', { name: 'Choose a month' })
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(currentUrl()).toBe('/budget?m=2026-10')
  })

  it('a left swipe shows the next month; a vertical drag or a slow swipe does nothing; never past today', () => {
    renderBar('/budget?m=2026-09')
    const bar = screen.getByTestId('period-bar')
    // jsdom stamps events with the real clock, so the times are set on the events themselves.
    const at = (event: Event, timeStamp: number) => {
      Object.defineProperty(event, 'timeStamp', { value: timeStamp })
      return event
    }
    const swipe = (dx: number, dy: number, ms = 200) => {
      fireEvent(bar, at(createEvent.touchStart(bar, { touches: [{ clientX: 200, clientY: 300 }] }), 1000))
      fireEvent(bar, at(createEvent.touchEnd(bar, { changedTouches: [{ clientX: 200 + dx, clientY: 300 + dy }] }), 1000 + ms))
    }
    swipe(-60, 10)
    expect(currentUrl()).toBe('/budget?m=2026-10')
    swipe(-60, 40) // mostly vertical: a scroll
    swipe(-30, 0) // too short
    swipe(-80, 0, 700) // too slow
    expect(currentUrl()).toBe('/budget?m=2026-10')
    swipe(70, 5)
    expect(currentUrl()).toBe('/budget?m=2026-09')
    swipe(-60, 0)
    swipe(-60, 0)
    swipe(-60, 0) // past November: nothing
    expect(currentUrl()).toBe('/budget')
  })
})

describe('phone: modes and the sheet', () => {
  beforeEach(() => setWidth(390))

  it('with two modes the switch stays in the row, and the sheet holds only the picker', async () => {
    const user = userEvent.setup()
    renderBar('/budget?m=2026-10')
    const bar = screen.getByTestId('period-bar')
    expect(within(bar).getByRole('radiogroup', { name: 'Period' })).toHaveAttribute('data-testid', 'period-modes')
    await user.click(screen.getByTestId('period-label'))
    const dialog = await screen.findByRole('dialog', { name: 'Choose a month' })
    expect(within(dialog).queryByRole('radiogroup')).not.toBeInTheDocument()
    expect(within(dialog).getByRole('group', { name: 'Months of 2026' })).toBeInTheDocument()
  })

  it('Year mode steps by year and its sheet is a year list', async () => {
    const user = userEvent.setup()
    renderBar('/budget?y=2025')
    expect(screen.getByRole('button', { name: 'Previous year, 2024' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Next year, 2026' })).not.toHaveAttribute('aria-disabled')
    const label = screen.getByTestId('period-label')
    expect(label).toHaveAccessibleName('2025, choose a year')
    await user.click(label)
    const dialog = await screen.findByRole('dialog', { name: 'Choose a year' })
    const years = within(dialog).getByRole('group', { name: 'Years 2015 to 2026' })
    await waitFor(() => expect(document.activeElement).toBe(within(years).getByRole('button', { name: '2025' })))
    expect(within(years).getByRole('button', { name: '2025' })).toHaveAttribute('aria-pressed', 'true')
    expect(within(dialog).getByRole('button', { name: 'Later years' })).toHaveAttribute('aria-disabled', 'true')
    await user.click(within(dialog).getByRole('button', { name: 'Earlier years' }))
    expect(within(dialog).getByRole('group', { name: 'Years 2003 to 2014' })).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: '2010' }))
    expect(currentUrl()).toBe('/budget?y=2010')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
  })

  it('with four modes the switch moves into the sheet; All and Range disable the steps', async () => {
    const user = userEvent.setup()
    renderBar('/budget/payments?m=2026-10')
    expect(screen.queryByRole('radiogroup', { name: 'Period' })).not.toBeInTheDocument()

    await user.click(screen.getByTestId('period-label'))
    let dialog = await screen.findByRole('dialog', { name: 'Choose a month' })
    expect(within(dialog).getByRole('radio', { name: 'Month' })).toHaveAttribute('aria-checked', 'true')
    await user.click(within(dialog).getByRole('radio', { name: 'Range' }))
    expect(dialog).toHaveAccessibleName('Choose dates')
    expect(currentUrl()).toBe('/budget/payments?m=2026-10') // Range waits for "Show"
    expect(within(dialog).getByLabelText('From')).toHaveValue('2026-10-01')
    fireEvent.change(within(dialog).getByLabelText('From'), { target: { value: '2026-11-01' } })
    fireEvent.change(within(dialog).getByLabelText('To'), { target: { value: '2026-12-14' } })
    await user.click(within(dialog).getByRole('button', { name: 'Show' }))
    expect(currentUrl()).toBe('/budget/payments?from=2026-11-01&to=2026-12-14')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    const label = screen.getByTestId('period-label')
    expect(label).toHaveTextContent('1 Nov to 14 Dec')
    // The name starts with the words on the button (WCAG 2.5.3); a day of this year carries no year on screen or in the name.
    expect(label).toHaveAccessibleName('1 Nov to 14 Dec, choose dates')
    expect(screen.getByRole('button', { name: 'Previous month' })).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByRole('button', { name: 'Next month' })).toHaveAttribute('aria-disabled', 'true')

    await user.click(label)
    dialog = await screen.findByRole('dialog', { name: 'Choose dates' })
    await user.click(within(dialog).getByRole('radio', { name: 'All' }))
    expect(currentUrl()).toBe('/budget/payments?all=1')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(screen.getByTestId('period-label')).toHaveTextContent('All time')
    expect(screen.getByRole('button', { name: 'Next month' })).toHaveAttribute('aria-disabled', 'true')

    await user.click(screen.getByTestId('period-label'))
    dialog = await screen.findByRole('dialog', { name: 'Choose a month' })
    await user.click(within(dialog).getByRole('radio', { name: 'Year' }))
    expect(currentUrl()).toBe('/budget/payments?y=2026')
    expect(dialog).toHaveAccessibleName('Choose a year')
  })

  it('a swipe that starts on a text selection is left alone', () => {
    renderBar('/budget?m=2026-09')
    const bar = screen.getByTestId('period-bar')
    const range = document.createRange()
    range.selectNodeContents(screen.getByTestId('shown'))
    document.getSelection()?.addRange(range)
    const swipe = () => {
      fireEvent.touchStart(bar, { touches: [{ clientX: 200, clientY: 300 }] })
      fireEvent.touchEnd(bar, { changedTouches: [{ clientX: 120, clientY: 300 }] })
    }
    swipe()
    expect(currentUrl()).toBe('/budget?m=2026-09')
    document.getSelection()?.removeAllRanges()
    swipe()
    expect(currentUrl()).toBe('/budget?m=2026-10')
  })
})

describe('usePeriodSwipe and PeriodContext', () => {
  it("hands the bar's swipe to a chart: it steps the same period, never past the latest month", () => {
    renderBar('/budget?m=2026-10')
    const chart = screen.getByTestId('chart')
    const swipe = (dx: number) => {
      fireEvent.touchStart(chart, { touches: [{ clientX: 200, clientY: 300 }] })
      fireEvent.touchEnd(chart, { changedTouches: [{ clientX: 200 + dx, clientY: 300 }] })
    }
    swipe(80)
    expect(currentUrl()).toBe('/budget?m=2026-09')
    swipe(-80)
    swipe(-80)
    swipe(-80)
    expect(currentUrl()).toBe('/budget')
  })

  it('below a PeriodContext the bar shows that period, and puts data-*, aria-* and the ref on its root', () => {
    const state: PeriodState = { period: { kind: 'year', year: 2025 }, rules: { modes: ['month', 'year'], ahead: 0 }, today: TODAY, setPeriod: vi.fn() }
    const ref = createRef<HTMLDivElement>()
    render(
      <MemoryRouter initialEntries={['/budget?m=2026-02']}>
        <PeriodContext.Provider value={state}>
          <PeriodBar ref={ref} data-section="overview" aria-describedby="hint" />
        </PeriodContext.Provider>
      </MemoryRouter>,
    )
    const bar = screen.getByTestId('period-bar')
    expect(ref.current).toBe(bar)
    expect(bar).toHaveAttribute('data-section', 'overview')
    expect(bar).toHaveAttribute('aria-describedby', 'hint')
    expect(screen.getByTestId('year-label')).toHaveTextContent('2025')
    expect(screen.getByRole('radio', { name: 'Year' })).toHaveAttribute('aria-checked', 'true')
    fireEvent.click(option('March 2025'))
    expect(state.setPeriod).toHaveBeenCalledWith({ kind: 'month', month: '2025-03' })
  })
})

describe('bar layout is the same on every tab (N3, N4, N6, N1)', () => {
  const strip = () => screen.getByTestId('month-row')
  const bar = () => screen.getByTestId('period-bar')
  const parts = () =>
    [...bar().children]
      .filter((c) => !['period-progress', 'period-live'].includes(c.getAttribute('data-testid') ?? ''))
      .map((c) => c.getAttribute('data-testid') ?? c.getAttribute('role'))

  it('N4: from 1280 px the strip comes right after the year stepper and the switch sits at the end, on every tab', () => {
    setWidth(1440)
    for (const path of ['/budget', '/budget/payments', '/budget/plan', '/budget/cash-flow']) {
      const view = renderBar(path)
      expect(parts()).toEqual(path === '/budget/plan' ? ['group', 'month-row'] : ['group', 'month-row', 'period-modes'])
      if (path !== '/budget/plan') expect(screen.getByTestId('period-modes')).toHaveClass('ml-auto')
      view.unmount()
    }
  })

  it('N6: from 768 to 1279 px the strip is a second row across the full width, on every tab', () => {
    setWidth(1024)
    for (const path of ['/budget', '/budget/payments', '/budget/plan']) {
      const view = renderBar(path)
      expect(bar()).toHaveClass('flex-col')
      expect(strip().parentElement).toBe(bar())
      expect(strip()).toHaveClass('grid-cols-12', 'w-full')
      expect(parts().at(-1)).toBe('month-row')
      view.unmount()
    }
  })

  it('N3: the chosen mode is a quiet box with a border; the accent stays on the selected month only', () => {
    renderBar('/budget?m=2026-10')
    const month = within(screen.getByTestId('period-modes')).getByRole('radio', { name: 'Month' })
    expect(month).toHaveAttribute('aria-checked', 'true')
    expect(month).toHaveClass('bg-surface', 'border-line-strong')
    expect(month.className).not.toContain('accent')
    expect(bar().querySelectorAll('.bg-accent-soft')).toHaveLength(1)
    expect(bar().querySelectorAll('.bg-accent:not([data-testid="period-progress"])')).toHaveLength(0)
  })

  it('N1: the steppers show their label as a tooltip', async () => {
    const user = userEvent.setup()
    renderBar('/budget?m=2026-10')
    await user.hover(screen.getByRole('button', { name: 'Previous year, 2025' }))
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Previous year, 2025')
  })
})
