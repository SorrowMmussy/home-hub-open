import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createRef, type ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setPresentMode } from '../present'
import { Button } from './actions'
import { useCalm } from './context'
import { Badge } from './data'
import { TabNav } from './nav'
import {
  Calm,
  Card,
  CardTitle,
  Cell,
  Page,
  PageHeader,
  Section,
  SectionHeader,
  Sheet,
  SheetGrid,
  SheetSection,
  Toolbar,
  ToolbarSpacer,
} from './page'

beforeEach(() => {
  localStorage.clear()
  setPresentMode(false)
})
afterEach(() => {
  setPresentMode(false)
  localStorage.clear()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

const inRouter = (ui: ReactNode) => render(<MemoryRouter initialEntries={['/budget/payments']}>{ui}</MemoryRouter>)

const headingLevel = (name: string) => Number(screen.getByRole('heading', { name }).tagName.slice(1))

describe('Page and PageHeader', () => {
  it('the title is the one h1 of the page, even with sections and cells under it', () => {
    inRouter(
      <Page title="Budget">
        <Section title="Working now">
          <Sheet>
            <SheetSection title="Where it went">body</SheetSection>
          </Sheet>
        </Section>
        <Sheet>
          <SheetGrid columns={2}>
            <Cell title="Spent">1</Cell>
            <Cell title="Left">2</Cell>
          </SheetGrid>
        </Sheet>
      </Page>,
    )
    const h1s = screen.getAllByRole('heading', { level: 1 })
    expect(h1s).toHaveLength(1)
    expect(h1s[0]).toHaveTextContent('Budget')
    expect(h1s[0]).toHaveClass('text-title')
  })

  it('draws the subtitle as one quiet line under the title', () => {
    inRouter(<Page title="Home" subtitle="Wednesday 2 December" />)
    const subtitle = screen.getByText('Wednesday 2 December')
    expect(subtitle.tagName).toBe('P')
    expect(subtitle).toHaveClass('text-body', 'text-fg-2')
  })

  it('`back` is a link above the title that shows the parent and is named "Back to <label>"', () => {
    inRouter(<Page title="Apple" back={{ to: '/trading/holdings', label: 'Holdings' }} />)
    const back = screen.getByRole('link', { name: 'Back to Holdings' })
    expect(back).toHaveAttribute('href', '/trading/holdings')
    expect(back).toHaveTextContent('Holdings')
    expect(back.querySelector('svg')).not.toBeNull()
    // Above the title: it comes first in reading order.
    const h1 = screen.getByRole('heading', { level: 1 })
    expect(back.compareDocumentPosition(h1) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('the Back link stands alone: a standalone TextLink with a 44px touch area', () => {
    inRouter(<Page title="Apple" back={{ to: '/trading/holdings', label: 'Holdings' }} />)
    const back = screen.getByRole('link', { name: 'Back to Holdings' })
    expect(back).toHaveAttribute('data-hit-area')
    expect(back).toHaveClass('min-h-6', 'touch:after:h-11', 'text-accent-ink')
  })

  it('without `back` there is no Back link', () => {
    inRouter(<Page title="Budget" />)
    expect(screen.queryByRole('link', { name: /^Back to/ })).toBeNull()
  })

  it('draws `badge`, `switcher` and `actions` in the header', () => {
    inRouter(
      <Page
        title="Budget"
        badge={<Badge>Archived</Badge>}
        switcher={<div role="radiogroup" aria-label="Space" />}
        actions={
          <>
            <Button variant="primary">Import statement</Button>
            <Button variant="secondary">Export</Button>
          </>
        }
      />,
    )
    const header = document.querySelector<HTMLElement>('[data-page-header]')!
    expect(within(header).getByText('Archived')).toBeInTheDocument()
    expect(within(header).getByRole('radiogroup', { name: 'Space' })).toBeInTheDocument()
    expect(within(header).getByRole('button', { name: 'Import statement' })).toBeInTheDocument()
    expect(within(header).getByRole('button', { name: 'Export' })).toBeInTheDocument()
  })

  it('draws `tabs` between the header and the content', () => {
    inRouter(
      <Page
        title="Budget"
        tabs={
          <TabNav
            label="Budget"
            items={[
              { to: '/budget', label: 'Overview', end: true },
              { to: '/budget/payments', label: 'Payments', count: 9 },
            ]}
          />
        }
      >
        <Sheet data-testid="content">content</Sheet>
      </Page>,
    )
    const nav = screen.getByRole('navigation', { name: 'Budget' })
    expect(within(nav).getByRole('link', { current: 'page' })).toHaveAttribute('href', '/budget/payments')
    const header = document.querySelector<HTMLElement>('[data-page-header]')!
    expect(header.compareDocumentPosition(nav) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(nav.compareDocumentPosition(screen.getByTestId('content')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('`width` is 1200 by default and 42rem when narrow', () => {
    const { container, rerender } = inRouter(<Page title="Budget" />)
    const page = container.querySelector('[data-page]')
    expect(page).toHaveAttribute('data-width', 'default')
    expect(page).not.toHaveClass('max-w-2xl')
    rerender(
      <MemoryRouter>
        <Page title="Settings" width="narrow" />
      </MemoryRouter>,
    )
    expect(container.querySelector('[data-page]')).toHaveAttribute('data-width', 'narrow')
    expect(container.querySelector('[data-page]')).toHaveClass('max-w-2xl')
  })

  it('passes id, data-* and aria-* to its root', () => {
    inRouter(<Page title="Budget" id="budget-page" data-testid="budget-frame" aria-describedby="hint" />)
    const page = screen.getByTestId('budget-frame')
    expect(page).toHaveAttribute('id', 'budget-page')
    expect(page).toHaveAttribute('aria-describedby', 'hint')
    expect(page).toHaveAttribute('data-page')
  })

  it('shows the Present mode badge beside the title while the mode is on, and not while it is off', async () => {
    inRouter(<Page title="Budget" />)
    expect(screen.queryByTestId('present-pill')).toBeNull()

    act(() => setPresentMode(true))
    const pill = screen.getByTestId('present-pill')
    expect(pill).toHaveTextContent('Present mode')
    // Beside the title: in the same row as the h1.
    expect(screen.getByRole('heading', { level: 1 }).parentElement).toContainElement(pill)

    // The badge is the way out of the mode.
    await userEvent.setup().click(pill)
    expect(screen.queryByTestId('present-pill')).toBeNull()
  })

  it('shows the Present mode badge on the first render when the mode is already on', () => {
    setPresentMode(true)
    inRouter(<Page title="Budget" />)
    expect(screen.getByTestId('present-pill')).toBeInTheDocument()
  })

  it('PageHeader alone draws the same head', () => {
    setPresentMode(true)
    inRouter(<PageHeader title="Payments" subtitle="December" back={{ to: '/budget', label: 'Budget' }} />)
    expect(screen.getByRole('heading', { level: 1, name: 'Payments' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Back to Budget' })).toHaveAttribute('href', '/budget')
    expect(screen.getByText('December')).toBeInTheDocument()
    expect(screen.getByTestId('present-pill')).toBeInTheDocument()
  })
})

describe('Section and SectionHeader', () => {
  it('a section title is an h2 in text-heading, with the aside and the action on its line', () => {
    render(
      <Section title="Working now" aside="4 agents, none of them needs you" action={<a href="/tasks">Show all</a>} data-testid="working">
        <p>body</p>
      </Section>,
    )
    const section = screen.getByTestId('working')
    expect(section.tagName).toBe('SECTION')
    const title = within(section).getByRole('heading', { name: 'Working now' })
    expect(title.tagName).toBe('H2')
    expect(title).toHaveClass('text-heading')
    expect(within(section).getByText('4 agents, none of them needs you')).toHaveClass('text-meta', 'text-fg-3')
    expect(within(section).getByRole('link', { name: 'Show all' })).toBeInTheDocument()
    expect(within(section).getByText('body')).toBeInTheDocument()
  })

  it('a section without a title draws no heading', () => {
    render(<Section data-testid="plain">body</Section>)
    expect(within(screen.getByTestId('plain')).queryByRole('heading')).toBeNull()
  })

  it('`width="narrow"` keeps the content to 42rem', () => {
    const { container, rerender } = render(<Section title="Wide">body</Section>)
    expect(container.querySelector('.max-w-2xl')).toBeNull()
    rerender(
      <Section title="Narrow" width="narrow">
        <p>body</p>
      </Section>,
    )
    expect(screen.getByText('body').parentElement).toHaveClass('max-w-2xl')
  })

  it('SectionHeader alone is an h2 by default and takes a lower level', () => {
    render(
      <>
        <SectionHeader title="Top" aside="3" />
        <SectionHeader title="Lower" level={4} />
      </>,
    )
    expect(headingLevel('Top')).toBe(2)
    expect(headingLevel('Lower')).toBe(4)
  })
})

describe('heading levels follow the nesting', () => {
  it('a cell title is an h2 straight under the page, an h3 inside a titled section', () => {
    render(
      <>
        <Sheet>
          <SheetGrid columns={2}>
            <Cell title="Budget">1</Cell>
          </SheetGrid>
        </Sheet>
        <Section title="Working now">
          <Sheet>
            <SheetGrid columns={2}>
              <Cell title="Agents">2</Cell>
            </SheetGrid>
          </Sheet>
        </Section>
        <Sheet>
          <SheetSection title="Where it went">
            <SheetGrid columns={2}>
              <Cell title="Food">3</Cell>
            </SheetGrid>
          </SheetSection>
        </Sheet>
      </>,
    )
    expect(headingLevel('Budget')).toBe(2)
    expect(headingLevel('Working now')).toBe(2)
    expect(headingLevel('Agents')).toBe(3)
    expect(headingLevel('Where it went')).toBe(2)
    expect(headingLevel('Food')).toBe(3)
  })

  it('a sheet section title is an h2, or an h3 when its sheet sits in a titled section', () => {
    render(
      <>
        <Sheet>
          <SheetSection title="Alone">a</SheetSection>
        </Sheet>
        <Section title="Outer">
          <Sheet>
            <SheetSection title="Inside">b</SheetSection>
          </Sheet>
        </Section>
        <Section>
          <Sheet>
            <SheetSection title="Under an untitled section">c</SheetSection>
          </Sheet>
        </Section>
      </>,
    )
    expect(headingLevel('Alone')).toBe(2)
    expect(headingLevel('Inside')).toBe(3)
    expect(headingLevel('Under an untitled section')).toBe(2)
  })

  it('an untitled part hands its own level down unchanged', () => {
    render(
      <Section title="Top">
        <Sheet>
          <SheetSection>
            <Cell>
              <Cell title="Still h3">x</Cell>
            </Cell>
          </SheetSection>
        </Sheet>
      </Section>,
    )
    expect(headingLevel('Still h3')).toBe(3)
  })

  it('goes down one level at a time and never past h6', () => {
    render(
      <Section title="Level two">
        <Sheet>
          <SheetSection title="Level three">
            <Cell title="Level four">
              <Cell title="Level five">
                <Cell title="Level six">
                  <Cell title="Still six">
                    <SheetSection title="Six again">x</SheetSection>
                  </Cell>
                </Cell>
              </Cell>
            </Cell>
          </SheetSection>
        </Sheet>
      </Section>,
    )
    expect(['Level two', 'Level three', 'Level four', 'Level five', 'Level six', 'Still six', 'Six again'].map(headingLevel)).toEqual([2, 3, 4, 5, 6, 6, 6])
  })
})

describe('Sheet, SheetSection, SheetGrid, Cell', () => {
  it('Sheet is the one surface: data-sheet, clipped with overflow-clip (never hidden), hooks and ref', () => {
    const ref = createRef<HTMLDivElement>()
    render(
      <Sheet ref={ref} data-testid="sheet" id="main-sheet" aria-label="Payments">
        <SheetSection>one</SheetSection>
        <SheetSection>two</SheetSection>
      </Sheet>,
    )
    const sheet = screen.getByTestId('sheet')
    expect(ref.current).toBe(sheet)
    expect(sheet).toHaveAttribute('data-sheet')
    expect(sheet).toHaveAttribute('id', 'main-sheet')
    expect(sheet).toHaveAttribute('aria-label', 'Payments')
    expect(sheet).toHaveClass('overflow-clip', 'rounded-xl', 'border-line', 'bg-surface', 'divide-y')
    expect(sheet).not.toHaveClass('overflow-hidden')
    expect(sheet.querySelectorAll('[data-sheet-section]')).toHaveLength(2)
  })

  it('SheetSection draws its head (title, aside, action) and keeps narrow content to 42rem', () => {
    render(
      <Sheet>
        <SheetSection title="Where it went" aside="13 categories" action={<a href="/budget/categories">Show all</a>} width="narrow" data-testid="part">
          <p>chart</p>
        </SheetSection>
      </Sheet>,
    )
    const part = screen.getByTestId('part')
    expect(part.tagName).toBe('SECTION')
    expect(within(part).getByRole('heading', { name: 'Where it went' })).toBeInTheDocument()
    expect(within(part).getByText('13 categories')).toBeInTheDocument()
    expect(within(part).getByRole('link', { name: 'Show all' })).toBeInTheDocument()
    expect(screen.getByText('chart').parentElement).toHaveClass('max-w-2xl')
  })

  it('SheetSection without width does not narrow', () => {
    render(
      <SheetSection>
        <p>wide</p>
      </SheetSection>,
    )
    expect(screen.getByText('wide').parentElement).not.toHaveClass('max-w-2xl')
  })

  it('SheetGrid takes equal columns as a number', () => {
    render(<SheetGrid columns={3} data-testid="grid" />)
    const grid = screen.getByTestId('grid')
    expect(grid).toHaveAttribute('data-sheet-grid')
    expect(grid.style.getPropertyValue('--sheet-grid')).toBe('repeat(3, minmax(0, 1fr))')
    expect(grid).toHaveClass('md:grid-cols-(--sheet-grid)', 'grid-cols-1')
  })

  it('SheetGrid takes a ratio like "5-7"', () => {
    render(<SheetGrid columns="5-7" data-testid="grid" />)
    expect(screen.getByTestId('grid').style.getPropertyValue('--sheet-grid')).toBe('minmax(0, 5fr) minmax(0, 7fr)')
  })

  it('SheetGrid is one column on a phone, or two with phoneColumns={2}', () => {
    render(
      <>
        <SheetGrid columns={4} data-testid="one" />
        <SheetGrid columns={4} phoneColumns={2} data-testid="two" />
      </>,
    )
    expect(screen.getByTestId('one')).toHaveClass('grid-cols-1')
    expect(screen.getByTestId('two')).toHaveClass('grid-cols-2')
    expect(screen.getByTestId('two')).not.toHaveClass('grid-cols-1')
  })

  it('SheetGrid leaves an empty cell out in one column on a phone, so it is no blank band; two phone columns keep it', () => {
    render(
      <>
        <SheetGrid columns={3} data-testid="one">
          <Cell title="Spent">1</Cell>
          <Cell title="Left">2</Cell>
          <Cell data-testid="filler" />
        </SheetGrid>
        <SheetGrid columns={4} phoneColumns={2} data-testid="two" />
      </>,
    )
    // jsdom draws no CSS: the rule is the class, and the filler matches its selector.
    expect(screen.getByTestId('one')).toHaveClass('max-md:[&>[data-cell]:empty]:hidden')
    expect(screen.getByTestId('filler').matches('[data-cell]:empty')).toBe(true)
    expect(screen.getByTestId('two')).not.toHaveClass('max-md:[&>[data-cell]:empty]:hidden')
  })

  it("Cell takes a section's head: title, aside and action", async () => {
    const onAdd = vi.fn()
    render(
      <SheetGrid columns={2}>
        <Cell
          title="Today's meals"
          aside="3 of 4"
          action={
            <Button variant="secondary" size="sm" onClick={onAdd}>
              Add food
            </Button>
          }
          data-testid="meals"
        >
          <p>rows</p>
        </Cell>
      </SheetGrid>,
    )
    const cell = screen.getByTestId('meals')
    expect(cell).toHaveAttribute('data-cell')
    expect(within(cell).getByRole('heading', { name: "Today's meals" })).toHaveClass('text-body', 'font-semibold')
    expect(within(cell).getByText('3 of 4')).toHaveClass('text-meta', 'text-fg-3')
    await userEvent.setup().click(within(cell).getByRole('button', { name: 'Add food' }))
    expect(onAdd).toHaveBeenCalledOnce()
    expect(within(cell).getByText('rows')).toBeInTheDocument()
  })

  it('Cell without a title draws no head', () => {
    render(<Cell data-testid="plain">x</Cell>)
    expect(within(screen.getByTestId('plain')).queryByRole('heading')).toBeNull()
  })

  it('Cell `span` takes that many columns from md up', () => {
    const ref = createRef<HTMLDivElement>()
    render(
      <SheetGrid columns={3}>
        <Cell data-testid="one">a</Cell>
        <Cell span={2} ref={ref} data-testid="two">
          b
        </Cell>
      </SheetGrid>,
    )
    expect(screen.getByTestId('one').className).not.toMatch(/col-span/)
    expect(screen.getByTestId('two')).toHaveClass('md:col-span-2')
    expect(ref.current).toBe(screen.getByTestId('two'))
  })
})

describe('Toolbar', () => {
  it('is a row of controls; ToolbarSpacer pushes the rest to the end and is hidden from screen readers', () => {
    render(
      <Sheet>
        <Toolbar data-testid="bar">
          <button type="button">Filter</button>
          <ToolbarSpacer />
          <div role="radiogroup" aria-label="View" />
        </Toolbar>
      </Sheet>,
    )
    const bar = screen.getByTestId('bar')
    expect(bar).toHaveAttribute('data-toolbar')
    expect(bar).not.toHaveClass('sticky')
    const spacer = bar.children[1]
    expect(spacer).toHaveAttribute('aria-hidden', 'true')
    expect(spacer).toHaveClass('flex-1')
    expect(spacer).toBeEmptyDOMElement()
  })

  it('`sticky` sticks at --shell-top and sets --sticky-top on its sheet to its own bottom edge', () => {
    // jsdom has no ResizeObserver and no layout; a browser has both.
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    )
    vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(56)
    const { unmount } = render(
      <Sheet data-testid="sheet">
        <Toolbar sticky data-testid="bar">
          <button type="button">Filter</button>
        </Toolbar>
      </Sheet>,
    )
    expect(screen.getByTestId('bar')).toHaveClass('sticky', 'top-(--shell-top)')
    const sheet = screen.getByTestId('sheet')
    expect(sheet.style.getPropertyValue('--sticky-top')).toBe('calc(var(--shell-top) + 56px)')
    unmount()
    expect(sheet.style.getPropertyValue('--sticky-top')).toBe('')
  })

  it('without `sticky` it leaves the sheet alone', () => {
    vi.stubGlobal(
      'ResizeObserver',
      class {
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    )
    render(
      <Sheet data-testid="sheet">
        <Toolbar>x</Toolbar>
      </Sheet>,
    )
    expect(screen.getByTestId('sheet').style.getPropertyValue('--sticky-top')).toBe('')
  })
})

describe('Card and CardTitle', () => {
  // v2 changes the classes on purpose: the old `hub-card` and `text-[15px] tracking-tight` become the
  // v2 tokens (surface, 1px line, 12 radius, no shadow) and the `text-body` role.
  it('Card is one separate thing on the page background: surface, hairline, 12 radius, no shadow', () => {
    const ref = createRef<HTMLDivElement>()
    render(
      <Card ref={ref} data-testid="card" className="mt-4" role="region" aria-label="Sign in">
        body
      </Card>,
    )
    const card = screen.getByTestId('card')
    expect(ref.current).toBe(card)
    expect(card).toHaveClass('rounded-xl', 'border', 'border-line', 'bg-surface', 'mt-4')
    expect(card.className).not.toMatch(/shadow|hub-card/)
    expect(screen.getByRole('region', { name: 'Sign in' })).toHaveTextContent('body')
  })

  it('CardTitle is an h2 by default, an h3 with as="h3", and keeps its className', () => {
    render(
      <>
        <CardTitle className="mb-2">Sign in</CardTitle>
        <CardTitle as="h3" id="sub">
          Details
        </CardTitle>
      </>,
    )
    const title = screen.getByRole('heading', { name: 'Sign in' })
    expect(title.tagName).toBe('H2')
    expect(title).toHaveClass('text-body', 'font-semibold', 'text-fg', 'mb-2')
    const sub = screen.getByRole('heading', { name: 'Details' })
    expect(sub.tagName).toBe('H3')
    expect(sub).toHaveAttribute('id', 'sub')
  })
})

describe('Calm', () => {
  function Probe() {
    return <p data-testid="probe">{useCalm() ? 'calm' : 'not calm'}</p>
  }

  it('renders no element of its own, and useCalm() is true inside it', () => {
    const { container } = render(
      <Calm>
        <Probe />
      </Calm>,
    )
    expect(container.children).toHaveLength(1)
    expect(container.firstElementChild).toBe(screen.getByTestId('probe'))
    expect(screen.getByTestId('probe')).toHaveTextContent(/^calm$/)
  })

  it('useCalm() is false outside it', () => {
    render(<Probe />)
    expect(screen.getByTestId('probe')).toHaveTextContent('not calm')
  })
})

describe('layout components take no className', () => {
  it('a className that slips past the types is not printed, and the kit keeps its own classes', () => {
    const slipped = { className: 'caller-class' }
    const { container } = render(
      <MemoryRouter>
        <Page title="Budget" {...(slipped as object)}>
          <Section title="Part" {...(slipped as object)}>
            <Sheet {...(slipped as object)}>
              <Toolbar sticky {...(slipped as object)}>
                x
              </Toolbar>
              <SheetSection title="Inner" {...(slipped as object)}>
                <SheetGrid columns={2} {...(slipped as object)}>
                  <Cell title="Cell" {...(slipped as object)}>
                    y
                  </Cell>
                </SheetGrid>
              </SheetSection>
            </Sheet>
          </Section>
        </Page>
      </MemoryRouter>,
    )
    expect(container.querySelector('.caller-class')).toBeNull()
    for (const hook of ['data-page', 'data-section', 'data-sheet', 'data-toolbar', 'data-sheet-section', 'data-sheet-grid', 'data-cell']) {
      expect(container.querySelector(`[${hook}]`)?.className).toBeTruthy()
    }
    expect((container.querySelector('[data-sheet-grid]') as HTMLElement).style.getPropertyValue('--sheet-grid')).not.toBe('')
  })

  it('the types refuse a className', () => {
    render(
      <>
        {/* @ts-expect-error Page takes no className */}
        <Page title="A" className="x" />
        {/* @ts-expect-error Section takes no className */}
        <Section className="x" />
        {/* @ts-expect-error Sheet takes no className */}
        <Sheet className="x" />
        {/* @ts-expect-error SheetSection takes no className */}
        <SheetSection className="x" />
        {/* @ts-expect-error SheetGrid takes no className */}
        <SheetGrid columns={2} className="x" />
        {/* @ts-expect-error Cell takes no className */}
        <Cell className="x" />
        {/* @ts-expect-error Toolbar takes no className */}
        <Toolbar className="x" />
      </>,
      { wrapper: MemoryRouter },
    )
    expect(document.querySelector('.x')).toBeNull()
  })
})
