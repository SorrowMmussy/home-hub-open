import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import * as React from 'react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setPresentMode } from '../present'
import { Button } from './actions'
import {
  Badge,
  Code,
  CopyField,
  Count,
  Delta,
  Disclosure,
  Facts,
  Kbd,
  List,
  ListItem,
  MetaList,
  Meter,
  Money,
  NoRevealContext,
  Private,
  Row,
  Rows,
  Stat,
  StatusDot,
  TBody,
  TD,
  TH,
  THead,
  TR,
  Table,
  usePrivateText,
} from './data'
import { Toaster, dismissToast } from './feedback'
import { Checkbox, Switch } from './forms'
import { Icon } from './icons'
import { Calm } from './page'
import { FILL, INK, SOFT, STATES, type StateName, type Tone } from './states'

const M = '−' // the real minus sign

beforeEach(() => localStorage.clear())
afterEach(() => {
  act(() => setPresentMode(false))
  act(() => dismissToast())
  localStorage.clear()
  vi.useRealTimers()
  vi.restoreAllMocks()
})

/** The class Lucide prints for a registry icon, to tell which icon a component drew. */
function iconClass(name: string): string | null {
  const { container, unmount } = render(<Icon name={name} />)
  const cls = container.querySelector('svg')?.getAttribute('class') ?? null
  unmount()
  return cls
}

/** Every class on an element and below it, to prove that none of them is an `out` class. */
function allClasses(root: Element): string {
  return [root, ...root.querySelectorAll('*')].map((el) => el.getAttribute('class') ?? '').join(' ')
}
const OUT = /(^|[\s:-])(bg|text|border|ring)-out\b/

function inPresentMode() {
  act(() => setPresentMode(true))
}

/* ---------- Private, usePrivateText, Money ---------- */

describe('Private', () => {
  it('shows the value while Present mode is off', () => {
    render(<Private data-testid="shares">12.5 shares</Private>)
    expect(screen.getByTestId('shares')).toHaveTextContent('12.5 shares')
    expect(screen.getByTestId('shares')).not.toHaveAttribute('data-masked')
  })

  it('in Present mode draws the mask named "Hidden" and leaves the value out of the page', () => {
    inPresentMode()
    render(<Private data-testid="shares">12.5 shares</Private>)
    const mask = screen.getByTestId('shares')
    expect(mask).toHaveAttribute('data-masked')
    expect(mask).toHaveClass('text-fg-3')
    expect(within(mask).getByText('••••')).toHaveAttribute('aria-hidden', 'true')
    expect(within(mask).getByText('Hidden')).toHaveClass('sr-only')
    // Not in text, not in a title, not in a name: nowhere in the markup.
    expect(document.body.innerHTML).not.toContain('12.5')
    // Without `reveal` the mask is not a button.
    expect(screen.queryByRole('button')).toBeNull()
    // No CSS animation and no canvas: the moving dots are one picture, the engine's, in a browser
    // (spoiler.test.tsx, spoiler-engine.test.ts).
    expect(allClasses(mask)).not.toMatch(/animate-/)
    expect(mask.querySelector('canvas')).toBeNull()
  })

  it('with reveal is a button that shows the value for about 3 seconds and does not reach a clickable parent', () => {
    vi.useFakeTimers()
    inPresentMode()
    const parent = vi.fn()
    render(
      <div onClick={parent}>
        <Private reveal data-testid="code">
          ACME
        </Private>
      </div>,
    )
    const mask = screen.getByRole('button', { name: 'Hidden' })
    expect(mask).toHaveAttribute('data-masked')
    expect(mask).toHaveAttribute('data-testid', 'code')
    expect(mask).not.toHaveAttribute('title', expect.stringContaining('ACME'))
    expect(document.body.innerHTML).not.toContain('ACME')

    fireEvent.click(mask)
    expect(parent).not.toHaveBeenCalled()
    expect(screen.getByTestId('code')).toHaveTextContent('ACME')
    expect(screen.queryByRole('button')).toBeNull()

    act(() => vi.advanceTimersByTime(2900))
    expect(screen.getByTestId('code')).toHaveTextContent('ACME')
    act(() => vi.advanceTimersByTime(100))
    expect(screen.getByRole('button', { name: 'Hidden' })).toBeInTheDocument()
    expect(document.body.innerHTML).not.toContain('ACME')
  })

  it('opens with the keyboard too (the mask is a real button)', async () => {
    inPresentMode()
    const user = userEvent.setup()
    render(<Private reveal>ACME</Private>)
    await user.tab()
    expect(screen.getByRole('button', { name: 'Hidden' })).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(screen.getByText('ACME')).toBeInTheDocument()
  })

  it('inside a link or a button the mask is plain text, with no nested button', () => {
    inPresentMode()
    render(
      <>
        <a href="/accounts">
          Account <Private reveal>0000</Private>
        </a>
        <button type="button">
          Holding <Private reveal>12.5 shares</Private>
        </button>
      </>,
    )
    const link = screen.getByRole('link', { name: /Account/ })
    expect(within(link).queryByRole('button')).toBeNull()
    expect(link.querySelector('[data-masked]')).toHaveTextContent('Hidden')
    const button = screen.getByRole('button', { name: /Holding/ })
    expect(within(button).queryByRole('button')).toBeNull()
    expect(button.querySelector('[data-masked]')?.tagName).toBe('SPAN')
    expect(document.body.innerHTML).not.toMatch(/0000|12\.5/)
  })

  it('shows the value again when the mode turns off, and hides it again (a shown value is forgotten) when it turns back on', () => {
    inPresentMode()
    render(<Private reveal data-testid="v">ACME</Private>)
    fireEvent.click(screen.getByRole('button', { name: 'Hidden' }))
    expect(screen.getByTestId('v')).toHaveTextContent('ACME')
    act(() => setPresentMode(false))
    expect(screen.getByTestId('v')).toHaveTextContent('ACME')
    expect(screen.getByTestId('v')).not.toHaveAttribute('data-masked')
    act(() => setPresentMode(true))
    expect(screen.getByTestId('v')).toHaveAttribute('data-masked')
    expect(document.body.innerHTML).not.toContain('ACME')
  })

  it('hides the value again on every switch, not only the first (on, off, on, off, on)', () => {
    inPresentMode()
    render(<Private data-testid="v">ACME</Private>)
    for (let i = 0; i < 2; i += 1) {
      act(() => setPresentMode(false))
      expect(screen.getByTestId('v')).toHaveTextContent('ACME')
      act(() => setPresentMode(true))
      expect(screen.getByTestId('v')).toHaveAttribute('data-masked')
      expect(document.body.innerHTML).not.toContain('ACME')
    }
  })

  it('fades a value in when the mode turns off, never when a page opens', () => {
    render(<Private data-testid="v">ACME</Private>)
    expect(screen.getByTestId('v').className).not.toMatch(/animate-/)
    act(() => setPresentMode(true))
    act(() => setPresentMode(false))
    expect(screen.getByTestId('v')).toHaveClass('animate-fade-in')
  })
})

describe('usePrivateText', () => {
  function Probe() {
    const hide = usePrivateText()
    return <p data-testid="text">{hide('€1,284 of €2,985')}</p>
  }

  it('gives the text, or the mask while Present mode is on', () => {
    render(<Probe />)
    expect(screen.getByTestId('text')).toHaveTextContent('€1,284 of €2,985')
    act(() => setPresentMode(true))
    expect(screen.getByTestId('text')).toHaveTextContent(/^••••$/)
    act(() => setPresentMode(false))
    expect(screen.getByTestId('text')).toHaveTextContent('€1,284 of €2,985')
  })
})

describe('Money', () => {
  it('takes cents or an amount and writes them the one Hub way', () => {
    render(
      <>
        <Money cents={128450} data-testid="cents" />
        <Money amount={1284.5} data-testid="amount" />
        <Money cents={-2490} data-testid="minus" />
      </>,
    )
    expect(screen.getByTestId('cents')).toHaveTextContent('€1,284.50')
    expect(screen.getByTestId('amount')).toHaveTextContent('€1,284.50')
    expect(screen.getByTestId('minus')).toHaveTextContent(`${M}€24.90`)
  })

  it('takes currency, whole, sign and symbol', () => {
    render(
      <>
        <Money amount={182.34} currency="USD" data-testid="usd" />
        <Money amount={182.34} currency="USD" symbol="short" data-testid="short" />
        <Money cents={128450} whole data-testid="whole" />
        <Money cents={211600} sign="always" whole data-testid="always" />
        <Money cents={-2490} sign="never" data-testid="never" />
        <Money cents={-40} whole data-testid="rounded" />
      </>,
    )
    expect(screen.getByTestId('usd')).toHaveTextContent('US$182.34')
    expect(screen.getByTestId('short')).toHaveTextContent(/^\$182\.34$/)
    expect(screen.getByTestId('whole')).toHaveTextContent(/^€1,285$/)
    expect(screen.getByTestId('always')).toHaveTextContent('+€2,116')
    expect(screen.getByTestId('never')).toHaveTextContent(/^€24\.90$/)
    // The sign is decided after rounding: −€0.40 as a whole number reads "€0".
    expect(screen.getByTestId('rounded')).toHaveTextContent(/^€0$/)
  })

  it('is never red for a normal expense', () => {
    render(<Money cents={-2490} data-testid="m" />)
    expect(allClasses(screen.getByTestId('m'))).not.toMatch(OUT)
  })

  it('is hidden in Present mode, and a press shows it (a Private with reveal)', () => {
    inPresentMode()
    render(<Money cents={128450} data-testid="m" />)
    expect(document.body.innerHTML).not.toContain('1,284')
    const mask = screen.getByRole('button', { name: 'Hidden' })
    expect(mask).toHaveAttribute('data-testid', 'm')
    fireEvent.click(mask)
    expect(screen.getByTestId('m')).toHaveTextContent('€1,284.50')
  })

  it('inside NoRevealContext (content only screen readers get) the mask is plain text, never a hidden tab stop', () => {
    inPresentMode()
    render(
      <NoRevealContext.Provider value>
        <Money cents={128450} data-testid="m" />
        <Private reveal>Secret plan</Private>
      </NoRevealContext.Provider>,
    )
    expect(screen.queryByRole('button')).toBeNull()
    expect(screen.getByTestId('m')).toHaveTextContent('Hidden')
    expect(document.body.innerHTML).not.toContain('1,284')
    expect(document.body.innerHTML).not.toContain('Secret plan')
  })
})

/* ---------- Stat, Delta ---------- */

describe('Stat', () => {
  it('draws the label above the value, with an optional note, and forwards hooks', () => {
    render(<Stat label="Income" value="€3,400" note="Two payments" data-testid="stat" />)
    const stat = screen.getByTestId('stat')
    const [label, value] = stat.querySelectorAll('p')
    expect(label).toHaveTextContent('Income')
    expect(label).toHaveClass('text-meta', 'font-medium', 'text-fg-2')
    expect(value).toHaveTextContent('€3,400')
    expect(value).toHaveClass('text-figure', 'text-fg')
    expect(screen.getByText('Two payments')).toHaveClass('text-meta')
  })

  it('has three sizes: sm is text-heading, md text-figure, hero text-display', () => {
    render(
      <>
        <Stat label="A" value="1" size="sm" />
        <Stat label="B" value="2" />
        <Stat label="C" value="3" size="hero" />
      </>,
    )
    expect(screen.getByText('1')).toHaveClass('text-heading')
    expect(screen.getByText('2')).toHaveClass('text-figure')
    expect(screen.getByText('3')).toHaveClass('text-display')
  })

  it('colours the value with the ink of its tone; inside Calm an out tone is drawn in warn', () => {
    const tones = ['in', 'out', 'warn'] as const
    render(
      <>
        {tones.map((tone) => (
          <Stat key={tone} label={tone} value={`+${tone}`} tone={tone} />
        ))}
        <Calm>
          <Stat label="Calm" value="−calm" tone="out" data-testid="calm" />
        </Calm>
      </>,
    )
    for (const tone of tones) expect(screen.getByText(`+${tone}`)).toHaveClass(INK[tone])
    expect(screen.getByText('−calm')).toHaveClass('text-warn-ink')
    expect(allClasses(screen.getByTestId('calm'))).not.toMatch(OUT)
  })

  it('labelHidden keeps the label for screen readers only', () => {
    render(<Stat label="Net worth" value="€10" labelHidden />)
    expect(screen.getByText('Net worth')).toHaveClass('sr-only')
  })
})

describe('Delta', () => {
  it('says the direction with an icon and words, never with colour alone or an arrow character', () => {
    render(
      <>
        <Delta direction="down" tone="in" data-testid="down">
          €212 less
        </Delta>
        <Delta direction="up" tone="out" data-testid="up">
          €40 more
        </Delta>
        <Delta direction="flat" data-testid="flat">
          the same
        </Delta>
      </>,
    )
    const icons = { down: 'trending-down', up: 'trending-up', flat: 'minus' }
    for (const [direction, icon] of Object.entries(icons)) {
      const delta = screen.getByTestId(direction)
      expect(delta).toHaveAttribute('data-direction', direction)
      expect(delta.querySelector('svg')).toHaveAttribute('class', iconClass(icon))
      expect(delta.textContent).not.toMatch(/[↑↓→←▲▼]/)
    }
    expect(screen.getByTestId('down')).toHaveTextContent('€212 less')
    expect(screen.getByTestId('down')).toHaveClass('text-in-ink')
    expect(screen.getByTestId('up')).toHaveClass('text-out-ink')
  })

  it('is neutral by default: fg text and an fg-2 icon; inside Calm out is warn', () => {
    render(
      <>
        <Delta direction="flat" data-testid="flat">
          the same
        </Delta>
        <Calm>
          <Delta direction="up" tone="out" data-testid="calm">
            more
          </Delta>
        </Calm>
      </>,
    )
    expect(screen.getByTestId('flat')).toHaveClass('text-fg')
    expect(screen.getByTestId('flat').querySelector('svg')?.parentElement).toHaveClass('text-fg-2')
    expect(screen.getByTestId('calm')).toHaveClass('text-warn-ink')
    expect(allClasses(screen.getByTestId('calm'))).not.toMatch(OUT)
  })
})

/* ---------- MetaList, Facts ---------- */

describe('MetaList', () => {
  it('is a list of the given facts, with no dot or bullet between them; empty items are skipped', () => {
    render(<MetaList items={['Family dashboard', null, 'asked 2 hours ago', '', false, <Money key="m" cents={1400} whole />]} data-testid="meta" />)
    const list = screen.getByRole('list')
    expect(list).toHaveAttribute('data-testid', 'meta')
    const items = within(list).getAllByRole('listitem')
    expect(items.map((li) => li.textContent)).toEqual(['Family dashboard', 'asked 2 hours ago', '€14'])
    expect(list.textContent).not.toMatch(/[·•|]/)
    for (const li of items) expect(li).toHaveClass('border-l', 'border-line')
  })

  it('renders nothing when no item is left', () => {
    const { container } = render(<MetaList items={[null, '']} />)
    expect(container).toBeEmptyDOMElement()
  })
})

describe('Facts', () => {
  it('is a dl of label and value pairs; a missing value reads "Not set", a 0 is a value', () => {
    render(
      <Facts
        data-testid="facts"
        items={[
          { label: 'Date', value: '2 December 2026' },
          { label: 'Account' },
          { label: 'Note', value: '' },
          { label: 'Category', value: null },
          { label: 'Splits', value: 0 },
        ]}
      />,
    )
    const facts = screen.getByTestId('facts')
    expect(facts.tagName).toBe('DL')
    const terms = [...facts.querySelectorAll('dt')].map((dt) => dt.textContent)
    const values = [...facts.querySelectorAll('dd')].map((dd) => dd.textContent)
    expect(terms).toEqual(['Date', 'Account', 'Note', 'Category', 'Splits'])
    expect(values).toEqual(['2 December 2026', 'Not set', 'Not set', 'Not set', '0'])
    expect(screen.getAllByText('Not set')[0]).toHaveClass('text-fg-3')
    expect(screen.getByText('2 December 2026')).toHaveClass('text-body', 'text-fg', 'tabular-nums')
  })

  it('columns={2} puts the pairs in a two-column grid', () => {
    render(<Facts items={[{ label: 'A', value: '1' }]} columns={2} data-testid="facts" />)
    expect(screen.getByTestId('facts')).toHaveClass('grid-cols-2')
  })
})

/* ---------- Rows, Row ---------- */

function Where() {
  const location = useLocation()
  return (
    <p data-testid="where">
      {location.pathname} {JSON.stringify(location.state)}
    </p>
  )
}

function inRouter(ui: React.ReactNode) {
  return render(
    <MemoryRouter initialEntries={['/']}>
      <Routes>
        <Route path="/" element={ui} />
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('Rows and Row', () => {
  it('a plain row is a list item with its title, description, value and below line; hooks land on the li', () => {
    render(
      <Rows data-testid="rows">
        <Row
          data-testid="row"
          id="spotify"
          aria-describedby="x"
          leading={<Icon name="receipt" />}
          title="Music family plan"
          description="Renews Fri 4 Dec"
          value={<Money cents={1799} />}
          below={<MetaList items={['Monthly', 'Card']} />}
        />
      </Rows>,
    )
    const list = screen.getByTestId('rows')
    expect(list.tagName).toBe('UL')
    expect(list).toHaveClass('divide-y', 'divide-line')
    const row = screen.getByTestId('row')
    expect(row.tagName).toBe('LI')
    expect(row).toHaveAttribute('id', 'spotify')
    expect(row).toHaveAttribute('aria-describedby', 'x')
    expect(row).toHaveClass('min-h-(--row-h)')
    expect(screen.getByText('Music family plan')).toHaveClass('font-medium')
    expect(screen.getByText('Renews Fri 4 Dec')).toHaveClass('text-meta', 'text-fg-3')
    expect(screen.getByText('€17.99').parentElement).toHaveClass('tabular-nums', 'whitespace-nowrap')
    expect(within(row).getByText('Monthly')).toBeInTheDocument()
    expect(within(row).queryByRole('link')).toBeNull()
    expect(within(row).queryByRole('button')).toBeNull()
  })

  it('Rows size="lg" draws 64px rows', () => {
    render(
      <Rows size="lg">
        <Row title="Milk" data-testid="row" />
      </Rows>,
    )
    expect(screen.getByTestId('row')).toHaveClass('min-h-16')
  })

  it('a row with href is a link with a chevron; hooks and href land on the link and state goes to the router', async () => {
    const user = userEvent.setup()
    inRouter(
      <Rows>
        <Row href="/payments/7" state={{ from: 'list' }} title="Rent" value="€900" data-testid="row" />
      </Rows>,
    )
    const link = screen.getByRole('link', { name: /Rent/ })
    expect(link).toHaveAttribute('data-testid', 'row')
    expect(link).toHaveAttribute('href', '/payments/7')
    expect(link.querySelector('svg')).toHaveAttribute('class', iconClass('chevron-right'))
    expect(link.closest('li')).not.toHaveAttribute('data-testid')
    await user.click(link)
    expect(screen.getByTestId('where')).toHaveTextContent('/payments/7 {"from":"list"}')
  })

  it('external opens a new tab, shows the external icon and says so', () => {
    inRouter(
      <Rows>
        <Row href="https://example.com/doc" external title="Docs" />
        <Row href="mailto:someone@example.com" title="Mail" />
      </Rows>,
    )
    const link = screen.getByRole('link', { name: /^Docs ?\(opens in a new tab\)$/ })
    expect(link).toHaveAttribute('href', 'https://example.com/doc')
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', expect.stringContaining('noreferrer'))
    expect(link.querySelector('svg')).toHaveAttribute('class', iconClass('external-link'))
    // A URL with a scheme is a plain link and stays in this tab unless `external` says otherwise.
    const mail = screen.getByRole('link', { name: 'Mail' })
    expect(mail).toHaveAttribute('href', 'mailto:someone@example.com')
    expect(mail).not.toHaveAttribute('target')
  })

  it('a row with onClick is a button with the chevron, by click and by keyboard', async () => {
    const user = userEvent.setup()
    const open = vi.fn()
    render(
      <Rows>
        <Row onClick={open} title="Groceries" description="12 payments" data-testid="row" />
      </Rows>,
    )
    const button = screen.getByRole('button', { name: /Groceries/ })
    expect(button).toHaveAttribute('type', 'button')
    expect(button).toHaveAttribute('data-testid', 'row')
    expect(button.querySelector('svg')).toHaveAttribute('class', iconClass('chevron-right'))
    await user.click(button)
    expect(open).toHaveBeenCalledTimes(1)
    button.focus()
    await user.keyboard('{Enter}')
    await user.keyboard(' ')
    expect(open).toHaveBeenCalledTimes(3)
  })

  it('a clickable row holds text only: a Money in it is plain text in Present mode', () => {
    inPresentMode()
    inRouter(
      <Rows>
        <Row href="/x" title="Rent" value={<Money cents={90000} />} />
      </Rows>,
    )
    const link = screen.getByRole('link', { name: /Rent/ })
    expect(within(link).queryByRole('button')).toBeNull()
    expect(link.querySelector('[data-masked]')).toHaveTextContent('Hidden')
    expect(document.body.innerHTML).not.toContain('900')
  })

  it('a row with its own controls keeps action outside any link; titleHref and titleState make the title a link', async () => {
    const user = userEvent.setup()
    const log = vi.fn()
    inRouter(
      <Rows>
        <Row
          data-testid="row"
          title="Pasta bake"
          titleHref="/recipes/3"
          titleState={{ tab: 'steps' }}
          action={
            <Button size="sm" variant="secondary" onClick={log}>
              Log
            </Button>
          }
        />
      </Rows>,
    )
    const row = screen.getByTestId('row')
    expect(row.tagName).toBe('LI')
    const title = screen.getByRole('link', { name: 'Pasta bake' })
    const action = screen.getByRole('button', { name: 'Log' })
    expect(title).toHaveAttribute('href', '/recipes/3')
    // A link on its own, not in a sentence: 24px with a mouse, a 44px touch area.
    expect(title).toHaveAttribute('data-hit-area')
    expect(title).toHaveClass('min-h-6', 'relative', 'touch:after:h-11')
    expect(title.contains(action)).toBe(false)
    expect(action.closest('a')).toBeNull()
    await user.click(action)
    expect(log).toHaveBeenCalled()
    await user.click(title)
    expect(screen.getByTestId('where')).toHaveTextContent('/recipes/3 {"tab":"steps"}')
  })

  it('with a Checkbox in leading the row except its action is the checkbox label', async () => {
    const user = userEvent.setup()
    const remove = vi.fn()
    render(
      <Rows>
        <Row
          data-testid="row"
          leading={<Checkbox />}
          title="Milk"
          description="2 litres"
          action={
            <Button size="sm" variant="ghost" onClick={remove}>
              Delete
            </Button>
          }
        />
      </Rows>,
    )
    const box = screen.getByRole('checkbox', { name: /Milk/ })
    const label = box.closest('label')
    expect(label).not.toBeNull()
    expect(label).toHaveTextContent('Milk')
    expect(label).toHaveTextContent('2 litres')
    const action = screen.getByRole('button', { name: 'Delete' })
    expect(label?.contains(action)).toBe(false)
    // A tap anywhere on the row ticks it; the action does not.
    await user.click(screen.getByText('2 litres'))
    expect(box).toBeChecked()
    await user.click(action)
    expect(box).toBeChecked()
    expect(remove).toHaveBeenCalled()
    // Space on the focused box ticks too.
    box.focus()
    await user.keyboard(' ')
    expect(box).not.toBeChecked()
  })

  it('with a Switch in leading the switch is named by the row', async () => {
    const user = userEvent.setup()
    render(
      <Rows>
        <Row leading={<Switch />} title="Wi-Fi alerts" />
      </Rows>,
    )
    const toggle = screen.getByRole('switch', { name: 'Wi-Fi alerts' })
    await user.click(screen.getByText('Wi-Fi alerts'))
    expect(toggle).toBeChecked()
  })
})

/* ---------- Badge, Count, StatusDot ---------- */

describe('Badge', () => {
  const states = Object.keys(STATES) as StateName[]

  it.each(states)('state="%s" draws the icon and the colour of the state table, beside its word', (state) => {
    render(<Badge state={state}>Word</Badge>)
    const badge = screen.getByText('Word')
    const { icon, tone } = STATES[state]
    expect(badge).toHaveAttribute('data-state', state)
    expect(badge).not.toHaveAttribute('data-tone')
    expect(badge).toHaveClass(SOFT[tone], INK[tone], 'h-5.5', 'rounded-md', 'text-micro', 'font-semibold')
    expect(badge.querySelector('svg')).toHaveAttribute('class', iconClass(icon))
    expect(badge.querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
  })

  it.each(['neutral', 'accent', 'in', 'warn', 'out'] as Tone[])('tone="%s" is the soft fill and the ink, with no icon', (tone) => {
    render(<Badge tone={tone}>Label</Badge>)
    const badge = screen.getByText('Label')
    expect(badge).toHaveAttribute('data-tone', tone)
    expect(badge).toHaveClass(SOFT[tone], INK[tone])
    expect(badge.querySelector('svg')).toBeNull()
  })

  // The old kit pinned `bg-warn/12 text-warn ring-warn/25`; v2 draws the soft fill and the ink on purpose.
  it('has a warn tone in the warn soft fill and ink, like the out and in tones', () => {
    render(<Badge tone="warn">Sell soon</Badge>)
    const badge = screen.getByText('Sell soon')
    expect(badge).toHaveClass('bg-warn-soft', 'text-warn-ink')
    expect(badge.className).not.toMatch(/fg-2|accent|\bout\b|\bin\b/)
  })

  it('stays neutral by default', () => {
    render(<Badge>New</Badge>)
    expect(screen.getByText('New')).toHaveClass('bg-surface-2', 'text-fg-2')
    expect(screen.getByText('New')).toHaveAttribute('data-tone', 'neutral')
  })

  it('carries one plain icon for a label, and forwards hooks and a ref', () => {
    const ref = React.createRef<HTMLSpanElement>()
    render(
      <Badge ref={ref} icon="user" data-testid="b" aria-describedby="why">
        Only you can do this
      </Badge>,
    )
    const badge = screen.getByTestId('b')
    expect(ref.current).toBe(badge)
    expect(badge).toHaveAttribute('aria-describedby', 'why')
    expect(badge.querySelector('svg')).toHaveAttribute('class', iconClass('user'))
  })

  it('inside Calm the error state prints no out class and takes the warning look; the words stay', () => {
    render(
      <Calm>
        <Badge state="error">Failed</Badge>
        <Badge tone="out">Old out</Badge>
      </Calm>,
    )
    const badge = screen.getByText('Failed')
    expect(allClasses(badge)).not.toMatch(OUT)
    expect(badge).toHaveClass('bg-warn-soft', 'text-warn-ink')
    expect(badge.querySelector('svg')).toHaveAttribute('class', iconClass(STATES.warning.icon))
    expect(badge).toHaveAttribute('data-state', 'error')
    expect(allClasses(screen.getByText('Old out'))).not.toMatch(OUT)
  })
})

describe('Count', () => {
  it('with a label is role="img" named by it, so the words join the name of what it sits in', () => {
    render(
      <a href="/tasks">
        Tasks <Count value={3} label="3 waiting for you" tone="accent" data-testid="c" />
      </a>,
    )
    const count = screen.getByRole('img', { name: '3 waiting for you' })
    expect(count).toHaveTextContent('3')
    expect(count).toHaveAttribute('data-tone', 'accent')
    expect(count).toHaveAttribute('data-testid', 'c')
    expect(screen.getByRole('link')).toHaveAccessibleName('Tasks 3 waiting for you')
  })

  it('above 99 shows "99+" and the label keeps the real number', () => {
    render(<Count value={140} label="140 waiting for you" />)
    const count = screen.getByRole('img', { name: '140 waiting for you' })
    expect(count).toHaveTextContent(/^99\+$/)
  })

  it('without a label is a plain total read after the name', () => {
    render(
      <button type="button">
        Blocked <Count value={3} />
      </button>,
    )
    expect(screen.queryByRole('img')).toBeNull()
    expect(screen.getByRole('button')).toHaveAccessibleName('Blocked 3')
  })

  it('0 is written as 0: hiding an empty count is the caller’s choice (menu, widget)', () => {
    render(<Count value={0} data-testid="c" />)
    expect(screen.getByTestId('c')).toHaveTextContent(/^0$/)
  })

  it('has three tones: quiet (the default), accent and out', () => {
    render(
      <>
        <Count value={1} data-testid="quiet" />
        <Count value={2} tone="accent" data-testid="accent" />
        <Count value={3} tone="out" data-testid="out" />
      </>,
    )
    expect(screen.getByTestId('quiet')).toHaveClass('bg-surface-2', 'text-fg-2')
    expect(screen.getByTestId('quiet')).toHaveAttribute('data-tone', 'quiet')
    expect(screen.getByTestId('accent')).toHaveClass('bg-accent', 'text-accent-fg')
    expect(screen.getByTestId('out')).toHaveClass('bg-out', 'text-out-fg')
  })
})

describe('StatusDot', () => {
  it('is a dot and its words; the dot is never alone', () => {
    render(
      <StatusDot tone="out" data-testid="s">
        Home DNS resolver is down
      </StatusDot>,
    )
    const status = screen.getByTestId('s')
    expect(status).toHaveTextContent('Home DNS resolver is down')
    expect(status.firstElementChild).toHaveClass('size-2', 'rounded-full', 'bg-out')
    expect(status.firstElementChild).toBeEmptyDOMElement()
  })

  it('draws each tone in the state colour; info is the accent; neutral is fg-3', () => {
    const tones = ['neutral', 'accent', 'in', 'warn', 'out'] as const
    render(
      <>
        {tones.map((tone) => (
          <StatusDot key={tone} tone={tone} data-testid={tone}>
            {tone}
          </StatusDot>
        ))}
        <StatusDot tone="info" data-testid="info">
          info
        </StatusDot>
      </>,
    )
    for (const tone of tones) expect(screen.getByTestId(tone).firstElementChild).toHaveClass(FILL[tone])
    expect(screen.getByTestId('neutral').firstElementChild).toHaveClass('bg-fg-3')
    expect(screen.getByTestId('info').firstElementChild).toHaveClass('bg-accent')
    expect(screen.getByTestId('info')).toHaveAttribute('data-tone', 'info')
  })

  it('inside Calm out is drawn in warn and prints no out class', () => {
    render(
      <Calm>
        <StatusDot tone="out" data-testid="s">
          Behind plan
        </StatusDot>
      </Calm>,
    )
    expect(screen.getByTestId('s').firstElementChild).toHaveClass('bg-warn')
    expect(allClasses(screen.getByTestId('s'))).not.toMatch(OUT)
  })
})

/* ---------- Meter ---------- */

describe('Meter', () => {
  it('is a meter named by its label, with its value, min, max and words', () => {
    render(<Meter label="Plan" value={1284} max={2985} valueText="€1,284 of €2,985" data-testid="m" />)
    const meter = screen.getByRole('meter', { name: 'Plan' })
    expect(meter).toHaveAttribute('aria-valuenow', '1284')
    expect(meter).toHaveAttribute('aria-valuemin', '0')
    expect(meter).toHaveAttribute('aria-valuemax', '2985')
    expect(meter).toHaveAttribute('aria-valuetext', '€1,284 of €2,985')
    expect(meter).toHaveClass('h-2', 'bg-track')
    expect(screen.getByText('€1,284 of €2,985')).toHaveClass('tabular-nums', 'text-fg-2')
    expect(screen.getByText('€1,284 of €2,985').parentElement).toHaveClass('text-meta')
    expect(screen.getByTestId('m')).toContainElement(meter)
    // accent is the default tone, and the fill is the share of the bar.
    const fill = meter.firstElementChild as HTMLElement
    expect(fill).toHaveClass('bg-accent')
    expect(fill.style.width).toMatch(/^43\.0\d*%$/)
  })

  it('takes aside, note, target and thin', () => {
    render(
      <Meter
        label="Disk"
        value={95}
        max={100}
        valueText="95%"
        tone="out"
        aside={<Badge state="error">Nearly full</Badge>}
        note="Clean up the downloads folder"
        target={80}
        thin
      />,
    )
    const meter = screen.getByRole('meter', { name: 'Disk' })
    expect(meter).toHaveClass('h-1')
    expect(meter.firstElementChild).toHaveClass('bg-out')
    expect(screen.getByText('Nearly full')).toBeInTheDocument()
    expect(screen.getByText('Clean up the downloads folder')).toHaveClass('text-meta', 'text-fg-3')
    expect(meter.querySelector<HTMLElement>('[data-target]')?.style.left).toBe('80%')
  })

  it.each(['accent', 'neutral', 'in', 'warn', 'out'] as Tone[])('tone="%s" fills the bar in that colour', (tone) => {
    render(<Meter label="Plan" value={1} max={2} tone={tone} />)
    expect(screen.getByRole('meter').firstElementChild).toHaveClass(FILL[tone])
  })

  it('inside Calm out is drawn in warn', () => {
    render(
      <Calm>
        <Meter label="Plan" value={1} max={2} tone="out" data-testid="m" />
      </Calm>,
    )
    expect(screen.getByRole('meter').firstElementChild).toHaveClass('bg-warn')
    expect(allClasses(screen.getByTestId('m'))).not.toMatch(OUT)
  })

  it('labelHidden keeps the name for screen readers; valueHidden draws only the bar', () => {
    render(<Meter label="Plan" value={1} max={2} valueText="half" labelHidden valueHidden />)
    const meter = screen.getByRole('meter', { name: 'Plan' })
    expect(screen.getByText('Plan')).toHaveClass('sr-only')
    expect(screen.queryByText('half')).toBeNull()
    expect(meter).toHaveAttribute('aria-valuetext', 'half')
  })

  it('with private in Present mode draws no fill and no value, in the bar, the words or the name', () => {
    inPresentMode()
    render(<Meter label="Plan" value={1284} max={2985} valueText="€1,284 of €2,985" target={2000} private />)
    const meter = screen.getByRole('meter', { name: 'Plan' })
    expect(meter).toBeEmptyDOMElement()
    expect(meter).toHaveAttribute('aria-valuetext', 'Hidden')
    expect(meter).toHaveAttribute('aria-valuenow', '0')
    expect(document.body.innerHTML).not.toMatch(/1,284|2,985|1284|2985/)
    expect(document.querySelector('[data-masked]')).toHaveTextContent('Hidden')
  })

  it('a module hides its words with usePrivateText, as the docs show', () => {
    function Plan() {
      const hide = usePrivateText()
      return <Meter label="Plan" value={1284} max={2985} valueText={hide('€1,284 of €2,985')} private />
    }
    render(<Plan />)
    expect(screen.getByText('€1,284 of €2,985')).toBeInTheDocument()
    act(() => setPresentMode(true))
    expect(document.body.innerHTML).not.toContain('1,284')
    act(() => setPresentMode(false))
    expect(screen.getByRole('meter')).toHaveAttribute('aria-valuetext', '€1,284 of €2,985')
  })

  it('without private the bar stays in Present mode', () => {
    inPresentMode()
    render(<Meter label="Sleep" value={7} max={8} />)
    expect(screen.getByRole('meter')).toHaveAttribute('aria-valuenow', '7')
    expect(screen.getByRole('meter').firstElementChild).not.toBeNull()
  })
})

/* ---------- Disclosure ---------- */

describe('Disclosure', () => {
  it('is a button with aria-expanded; the content is absent while closed and controlled by aria-controls when open', async () => {
    const user = userEvent.setup()
    render(
      <Disclosure title="Answered" count={2} data-testid="d">
        <p>Folded content</p>
      </Disclosure>,
    )
    const button = screen.getByRole('button', { name: /Answered/ })
    expect(button).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('Folded content')).toBeNull()
    expect(screen.getByTestId('d')).not.toHaveAttribute('data-open')

    await user.click(button)
    expect(button).toHaveAttribute('aria-expanded', 'true')
    const panel = screen.getByText('Folded content').closest('[id]')
    expect(panel).not.toBeNull()
    expect(button).toHaveAttribute('aria-controls', panel?.id)
    expect(screen.getByTestId('d')).toHaveAttribute('data-open')

    await user.click(button)
    expect(screen.queryByText('Folded content')).toBeNull()
  })

  it('Enter and Space toggle it', async () => {
    const user = userEvent.setup()
    render(
      <Disclosure title="Systems">
        <p>Inside</p>
      </Disclosure>,
    )
    await user.tab()
    const button = screen.getByRole('button', { name: /Systems/ })
    expect(button).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(screen.getByText('Inside')).toBeInTheDocument()
    await user.keyboard(' ')
    expect(screen.queryByText('Inside')).toBeNull()
  })

  it('takes the Row slots plus count, countLabel and aside inside the button', () => {
    render(
      <Disclosure
        title="Bills"
        leading={<Icon name="receipt" />}
        description="Rent, power and water"
        value="€1,140"
        below="Due this week"
        count={3}
        countLabel="3 bills"
        aside="Updated today"
      >
        <p>Inside</p>
      </Disclosure>,
    )
    const button = screen.getByRole('button')
    for (const text of ['Bills', 'Rent, power and water', '€1,140', 'Due this week', 'Updated today']) {
      expect(within(button).getByText(text)).toBeInTheDocument()
    }
    expect(screen.getByText('Updated today')).toHaveClass('text-meta', 'text-fg-3')
    expect(within(button).getByText('3')).toHaveAttribute('aria-label', '3 bills')
    // Closed, the description is one line that shortens.
    expect(screen.getByText('Rent, power and water')).toHaveClass('truncate')
  })

  it('draws action beside the opening button, not inside it', async () => {
    const user = userEvent.setup()
    const more = vi.fn()
    render(
      <Disclosure title="New bikes" action={<Button onClick={more}>More for New bikes</Button>}>
        <p>Inside</p>
      </Disclosure>,
    )
    const opener = screen.getByRole('button', { name: /^New bikes/ })
    const action = screen.getByRole('button', { name: 'More for New bikes' })
    expect(opener.contains(action)).toBe(false)
    await user.click(action)
    expect(more).toHaveBeenCalled()
    expect(opener).toHaveAttribute('aria-expanded', 'false')
  })

  it('buttonProps put hooks on the opening button and cannot take its toggle away', async () => {
    const user = userEvent.setup()
    const seen = vi.fn()
    render(
      <Disclosure title="March" buttonProps={{ id: 'march', 'data-testid': 'opener', onClick: seen }}>
        <p>Inside</p>
      </Disclosure>,
    )
    const opener = screen.getByTestId('opener')
    expect(opener).toHaveAttribute('id', 'march')
    expect(opener).toHaveAttribute('aria-expanded', 'false')
    await user.click(opener)
    expect(seen).toHaveBeenCalledTimes(1)
    expect(opener).toHaveAttribute('aria-expanded', 'true')
  })

  it('is controlled with open and onOpenChange', async () => {
    const user = userEvent.setup()
    const change = vi.fn()
    const { rerender } = render(
      <Disclosure title="Months" open={false} onOpenChange={change}>
        <p>Inside</p>
      </Disclosure>,
    )
    await user.click(screen.getByRole('button', { name: /Months/ }))
    expect(change).toHaveBeenLastCalledWith(true)
    // The parent decides: still closed until it passes open.
    expect(screen.queryByText('Inside')).toBeNull()
    rerender(
      <Disclosure title="Months" open onOpenChange={change}>
        <p>Inside</p>
      </Disclosure>,
    )
    expect(screen.getByText('Inside')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Months/ }))
    expect(change).toHaveBeenLastCalledWith(false)
  })

  it('uncontrolled it keeps its own state, starting from defaultOpen, and still reports changes', async () => {
    const user = userEvent.setup()
    const change = vi.fn()
    render(
      <Disclosure title="Notes" defaultOpen onOpenChange={change}>
        <p>Inside</p>
      </Disclosure>,
    )
    expect(screen.getByText('Inside')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Notes/ }))
    expect(screen.queryByText('Inside')).toBeNull()
    expect(change).toHaveBeenCalledWith(false)
  })
})

/* ---------- Kbd, Code, CopyField ---------- */

describe('Kbd and Code', () => {
  it('Kbd is a kbd hint, not drawn on touch', () => {
    render(<Kbd data-testid="k">J</Kbd>)
    const kbd = screen.getByTestId('k')
    expect(kbd.tagName).toBe('KBD')
    expect(kbd).toHaveTextContent('J')
    expect(kbd).toHaveClass('font-mono', 'touch:hidden')
  })

  it('Code is inline code in the monospace face on surface-2', () => {
    render(<Code data-testid="c">homehub migrate</Code>)
    const code = screen.getByTestId('c')
    expect(code.tagName).toBe('CODE')
    expect(code).toHaveClass('font-mono', 'bg-surface-2', 'rounded-sm')
  })
})

describe('CopyField', () => {
  it('is a real read-only input named by its visible label, with hooks on the input', () => {
    render(<CopyField label="Redirect URL" value="https://hub.example/cb" hint="Paste it in the app" data-testid="url" />)
    const input = screen.getByRole('textbox', { name: 'Redirect URL' })
    expect(input.tagName).toBe('INPUT')
    expect(input).toHaveAttribute('readonly')
    expect(input).toHaveAttribute('data-testid', 'url')
    expect(screen.getByDisplayValue('https://hub.example/cb')).toBe(input)
    expect(input).toHaveAccessibleDescription('Paste it in the app')
    expect(input).toHaveClass('font-mono')
    expect(screen.getByText('Redirect URL')).not.toHaveClass('sr-only')
  })

  it('multiline is a read-only textarea that breaks anywhere', () => {
    render(<CopyField label="Address" value="0x1234567890abcdef1234567890abcdef12345678" multiline />)
    const area = screen.getByRole('textbox', { name: 'Address' })
    expect(area.tagName).toBe('TEXTAREA')
    expect(area).toHaveAttribute('readonly')
    expect(area).toHaveClass('break-all')
    expect(area).toHaveValue('0x1234567890abcdef1234567890abcdef12345678')
  })

  it('"Copy" writes the value to the clipboard and raises the toast "Copied"', async () => {
    const user = userEvent.setup()
    // user-event installs its own clipboard at setup; watch that one.
    const write = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined)
    render(
      <>
        <CopyField label="Token" value="abc-123" />
        <Toaster />
      </>,
    )
    await user.click(screen.getByRole('button', { name: 'Copy' }))
    expect(write).toHaveBeenCalledWith('abc-123')
    expect(await screen.findByText('Copied')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('Copied')
  })

  it('without clipboard permission it selects the value instead, and says nothing', async () => {
    const user = userEvent.setup()
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'))
    render(
      <>
        <CopyField label="Token" value="abc-123" />
        <Toaster />
      </>,
    )
    const input = screen.getByRole<HTMLInputElement>('textbox', { name: 'Token' })
    await user.click(screen.getByRole('button', { name: 'Copy' }))
    await vi.waitFor(() => expect(input.selectionEnd).toBe('abc-123'.length))
    expect(input.selectionStart).toBe(0)
    expect(screen.queryByText('Copied')).toBeNull()
  })
})

/* ---------- Table primitives, List ---------- */

describe('Table primitives', () => {
  it('build a real table that scrolls sideways in its own box; numeric cells align right and tabular', () => {
    render(
      <Table aria-label="Payments" data-testid="t">
        <THead>
          <TR>
            <TH>Payee</TH>
            <TH numeric>Amount</TH>
          </TR>
        </THead>
        <TBody>
          <TR data-testid="row">
            <TD>Rent</TD>
            <TD numeric>€900.00</TD>
          </TR>
        </TBody>
      </Table>,
    )
    const table = screen.getByRole('table', { name: 'Payments' })
    expect(table).toHaveAttribute('data-testid', 't')
    expect(table.parentElement).toHaveClass('overflow-x-auto')
    const headers = screen.getAllByRole('columnheader')
    expect(headers.map((h) => h.textContent)).toEqual(['Payee', 'Amount'])
    expect(headers[0]).toHaveAttribute('scope', 'col')
    expect(headers[0]).toHaveClass('text-meta', 'font-medium', 'text-fg-2')
    expect(headers[1]).toHaveClass('text-right', 'tabular-nums')
    expect(screen.getByText('€900.00')).toHaveClass('text-right', 'tabular-nums', 'whitespace-nowrap')
    expect(screen.getByText('Rent')).not.toHaveClass('text-right')
    expect(screen.getByTestId('row')).toHaveClass('border-b', 'border-line')
    expect(within(table).getAllByRole('row')).toHaveLength(2)
  })

  it('sits like DataTable: reaches out to the edges of a padded part, and its outer cells and caption line up with the heading', () => {
    render(
      <Table aria-label="Payments">
        <caption>Payments in December</caption>
        <TBody>
          <TR>
            <TD>Rent</TD>
            <TD numeric>€900.00</TD>
          </TR>
        </TBody>
      </Table>,
    )
    const table = screen.getByRole('table', { name: 'Payments' })
    const box = table.parentElement!
    expect(box).toHaveAttribute('data-table-box')
    // Out by the part's padding inside a sheet section, a cell or a dialog; nowhere else.
    expect(box).toHaveClass(
      '-mx-(--table-out)',
      '[--table-out:0px]',
      'in-data-sheet-section:[--table-out:var(--card-pad)]',
      'in-data-cell:[--table-out:var(--card-pad)]',
      'in-[[role=dialog]]:[--table-out:var(--card-pad)]',
      'in-data-sheet:[--table-edge:var(--card-pad)]',
    )
    expect(table).toHaveClass('[&_tr>*:first-child]:pl-(--table-edge)', '[&_tr>*:last-child]:pr-(--table-edge)', '[&>caption]:px-(--table-edge)')
  })
})

describe('List and ListItem', () => {
  it('are a list with hairlines and its items, forwarding props', () => {
    render(
      <List aria-label="Things" data-testid="l">
        <ListItem data-testid="i">One</ListItem>
        <ListItem>Two</ListItem>
      </List>,
    )
    const list = screen.getByRole('list', { name: 'Things' })
    expect(list).toHaveAttribute('data-testid', 'l')
    expect(list).toHaveClass('divide-y', 'divide-line')
    expect(within(list).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['One', 'Two'])
    expect(screen.getByTestId('i')).toHaveClass('min-h-11')
  })
})
