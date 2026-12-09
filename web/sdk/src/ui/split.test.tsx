import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createRef, useEffect, useRef, useState } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Badge } from './data'
import { Split, SplitItem } from './split'

/** A window `width` wide for the kit's hooks (jsdom has no `matchMedia`, which reads as a wide desktop). */
function windowOf(width: number) {
  const answers: Record<string, boolean> = {
    '(width < 48rem)': width < 768,
    '(width >= 64rem)': width >= 1024,
    '(width >= 80rem)': width >= 1280,
    '(pointer: coarse), (width < 48rem)': width < 768,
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

const asks = [
  { id: 'a1', title: 'Go live with bank sync, or test one more week?' },
  { id: 'a2', title: 'Renew the family domain for another year?' },
  { id: 'a3', title: 'Sign in to the bank once to renew access' },
]

/** The Tasks inbox shape: buttons, a pane head, a detail that may move focus to its own title. */
function Inbox({ initial = null, titleTakesFocus = false }: { initial?: string | null; titleTakesFocus?: boolean }) {
  const [selected, setSelected] = useState<string | null>(initial)
  return (
    <MemoryRouter>
      <Split
        data-testid="needs-you"
        id="needs-you"
        selected={selected}
        onBack={() => setSelected(null)}
        backLabel="All 3"
        list={
          <div data-testid="ask-list">
            <p>Waiting for you</p>
            {asks.map((ask) => (
              <SplitItem key={ask.id} id={ask.id} data-chat="7" title={ask.title} onClick={() => setSelected(ask.id)} />
            ))}
          </div>
        }
        detail={selected ? <Detail key={selected} id={selected} takeFocus={titleTakesFocus} /> : <p>Nothing open</p>}
      />
    </MemoryRouter>
  )
}

function Detail({ id, takeFocus }: { id: string; takeFocus: boolean }) {
  const title = useRef<HTMLHeadingElement | null>(null)
  useEffect(() => {
    if (takeFocus) title.current?.focus()
  }, [takeFocus])
  return (
    <article data-testid="ask-detail">
      <h2 ref={title} tabIndex={-1}>
        {`Ask ${id}`}
      </h2>
      <label>
        Or write your own answer
        <textarea />
      </label>
      <label>
        Search
        <input type="search" />
      </label>
      <button type="button">Send answer</button>
    </article>
  )
}

const item = (name: string | RegExp) => screen.getByRole('button', { name })
const pane = (which: 'list' | 'detail') => screen.getByTestId('needs-you').querySelector<HTMLElement>(`[data-split-${which}]`)!

describe('Split on a desktop window', () => {
  it('shows both panes side by side, the list pane 272 to 368 wide, with hooks on its root', () => {
    render(<Inbox initial="a1" />)
    const root = screen.getByTestId('needs-you')
    expect(root).toHaveAttribute('id', 'needs-you')
    expect(root).toHaveAttribute('data-view', 'both')
    expect(root.className).toContain('lg:grid-cols-[minmax(17rem,23rem)_minmax(0,1fr)]')
    expect(pane('list')).not.toHaveAttribute('hidden')
    expect(pane('detail')).not.toHaveAttribute('hidden')
    expect(pane('detail').className).toContain('lg:border-l')
    expect(screen.getByRole('heading', { name: 'Ask a1' })).toBeInTheDocument()
    // No Back link while the list is beside the detail.
    expect(screen.queryByRole('button', { name: 'All 3' })).not.toBeInTheDocument()
  })

  it('marks the open item: aria-current, soft fill, ink title and a bar that is not colour', () => {
    render(<Inbox initial="a2" />)
    const open = item(asks[1]!.title)
    expect(open).toHaveAttribute('aria-current', 'true')
    expect(open.className).toContain('bg-accent-soft')
    expect(open.className).toContain('before:bg-accent')
    expect(open.className).toContain('before:w-0.75')
    expect(open.querySelector('.text-accent-ink')).toHaveTextContent(asks[1]!.title)
    for (const rest of [asks[0]!, asks[2]!]) {
      const other = item(rest.title)
      expect(other).not.toHaveAttribute('aria-current')
      expect(other.className).not.toContain('bg-accent-soft')
    }
  })

  it('draws rest, hover, pressed and focus-visible on every item, with the ring inside its edge', () => {
    render(<Inbox />)
    const rest = item(asks[0]!.title)
    expect(rest.className).toContain('hover:bg-hover')
    expect(rest.className).toContain('active:bg-press')
    expect(rest.className).toContain('focus-visible:outline-2')
    expect(rest.className).toContain('focus-visible:outline-ring')
    expect(rest.className).toContain('focus-visible:-outline-offset-3')
    expect(rest.className).not.toContain('focus-visible:-outline-offset-2')
    expect(rest.className).toContain('border-t')
    // The first hairline sits on the edge above instead of doubling it.
    expect(pane('list').className).toContain('-mt-px')
  })

  it('puts the id, data-* and aria-* hooks on the button', () => {
    render(
      <MemoryRouter>
        <Split
          onBack={() => {}}
          list={<SplitItem id="ask-12" data-chat="7" data-testid="ask-row" aria-label="Renew the domain, 5 hours ago" title="Renew the domain" />}
          detail={null}
        />
      </MemoryRouter>,
    )
    const row = screen.getByTestId('ask-row')
    expect(row.tagName).toBe('BUTTON')
    expect(row).toHaveAttribute('id', 'ask-12')
    expect(row).toHaveAttribute('data-chat', '7')
    expect(row).toHaveAttribute('type', 'button')
    expect(screen.getByRole('button', { name: 'Renew the domain, 5 hours ago' })).toBe(row)
  })

  it('forwards a ref to its root, and an item its ref to the link or button', () => {
    const split = createRef<HTMLDivElement>()
    const row = createRef<HTMLElement>()
    render(
      <MemoryRouter>
        <Split ref={split} onBack={() => {}} list={<SplitItem ref={row} id="a1" title="Renew the domain" />} detail={null} />
      </MemoryRouter>,
    )
    expect(split.current).toHaveAttribute('data-split')
    expect(row.current).toBe(screen.getByRole('button', { name: 'Renew the domain' }))
  })

  it('draws the title, up to two lines of description, one MetaList line and one badge', () => {
    render(
      <MemoryRouter>
        <Split
          onBack={() => {}}
          list={
            <SplitItem
              id="a1"
              title="Go live with bank sync, or test one more week?"
              description="The sync ran on test data for 14 days."
              meta={['Family dashboard', '2 hours ago', null]}
              badge={<Badge state="waiting">Holds back 21%</Badge>}
            />
          }
          detail={null}
        />
      </MemoryRouter>,
    )
    const row = screen.getByRole('button')
    expect(row.querySelector('.font-medium')).toHaveTextContent('Go live with bank sync, or test one more week?')
    const description = screen.getByText('The sync ran on test data for 14 days.')
    expect(description.className).toContain('line-clamp-2')
    const facts = screen.getAllByRole('listitem').map((li) => li.textContent)
    expect(facts).toEqual(['Family dashboard', '2 hours ago'])
    expect(screen.getByText('Holds back 21%')).toHaveAttribute('data-state', 'waiting')
  })

  it('with `to` an item is a link: hooks and href on it, aria-current="page" on the open one', () => {
    const projects = [
      { slug: 'family', name: 'Family dashboard' },
      { slug: 'garden', name: 'Garden robot' },
    ]
    render(
      <MemoryRouter initialEntries={['/tasks/roadmaps/garden']}>
        <Split
          selected="garden"
          backTo="/tasks/roadmaps"
          backLabel="Roadmaps"
          list={
            <nav aria-label="Roadmaps">
              {projects.map((p) => (
                <SplitItem key={p.slug} id={p.slug} to={`/tasks/roadmaps/${p.slug}`} data-testid={`project-${p.slug}`} aria-label={`${p.name}, 50%`} title={p.name} />
              ))}
            </nav>
          }
          detail={<h2>Garden robot</h2>}
        />
      </MemoryRouter>,
    )
    const open = screen.getByTestId('project-garden')
    expect(open.tagName).toBe('A')
    expect(open).toHaveAttribute('href', '/tasks/roadmaps/garden')
    expect(open).toHaveAttribute('id', 'garden')
    expect(open).toHaveAttribute('aria-current', 'page')
    expect(open.className).toContain('bg-accent-soft')
    expect(screen.getByRole('link', { name: 'Family dashboard, 50%' })).not.toHaveAttribute('aria-current')
    expect(screen.getByRole('navigation', { name: 'Roadmaps' })).toBeInTheDocument()
  })
})

describe('Split keys', () => {
  it('J and K move between items while focus is in the split; the arrows inside the list', async () => {
    const user = userEvent.setup()
    render(<Inbox initial="a1" />)
    item(asks[0]!.title).focus()
    await user.keyboard('j')
    expect(item(asks[1]!.title)).toHaveFocus()
    await user.keyboard('J')
    expect(item(asks[2]!.title)).toHaveFocus()
    await user.keyboard('j') // stays on the last
    expect(item(asks[2]!.title)).toHaveFocus()
    await user.keyboard('k')
    expect(item(asks[1]!.title)).toHaveFocus()
    await user.keyboard('{ArrowUp}')
    expect(item(asks[0]!.title)).toHaveFocus()
    await user.keyboard('{ArrowDown}')
    expect(item(asks[1]!.title)).toHaveFocus()
  })

  it('from the detail, J and K start at the open item; the arrows do nothing there', async () => {
    const user = userEvent.setup()
    render(<Inbox initial="a2" />)
    const send = screen.getByRole('button', { name: 'Send answer' })
    send.focus()
    await user.keyboard('{ArrowDown}')
    expect(send).toHaveFocus()
    await user.keyboard('j')
    expect(item(asks[2]!.title)).toHaveFocus()
    send.focus()
    await user.keyboard('k')
    expect(item(asks[0]!.title)).toHaveFocus()
  })

  it('leaves letters alone in a field and with Ctrl, Alt or Cmd held', async () => {
    const user = userEvent.setup()
    render(<Inbox initial="a1" />)
    const textarea = screen.getByRole('textbox', { name: 'Or write your own answer' })
    await user.click(textarea)
    await user.keyboard('jk')
    expect(textarea).toHaveValue('jk')
    expect(textarea).toHaveFocus()
    const search = screen.getByRole('searchbox', { name: 'Search' })
    await user.click(search)
    await user.keyboard('j{ArrowDown}')
    expect(search).toHaveFocus()
    item(asks[0]!.title).focus()
    await user.keyboard('{Control>}j{/Control}{Alt>}j{/Alt}{Meta>}j{/Meta}')
    expect(item(asks[0]!.title)).toHaveFocus()
  })

  it('listens on nothing outside the split', async () => {
    const user = userEvent.setup()
    render(
      <>
        <button type="button">Outside</button>
        <Inbox initial="a1" />
      </>,
    )
    screen.getByRole('button', { name: 'Outside' }).focus()
    await user.keyboard('jj')
    expect(screen.getByRole('button', { name: 'Outside' })).toHaveFocus()
  })

  it('Enter on an item opens it', async () => {
    const user = userEvent.setup()
    render(<Inbox initial="a1" />)
    item(asks[0]!.title).focus()
    await user.keyboard('j{Enter}')
    expect(item(asks[1]!.title)).toHaveAttribute('aria-current', 'true')
    expect(screen.getByRole('heading', { name: 'Ask a2' })).toBeInTheDocument()
  })
})

describe('Split under 1024', () => {
  it('on a phone with nothing open shows the list alone, each item with a chevron and no selected look', () => {
    windowOf(390)
    render(<Inbox />)
    expect(screen.getByTestId('needs-you')).toHaveAttribute('data-view', 'list')
    expect(pane('detail')).toHaveAttribute('hidden')
    expect(screen.queryByText('Nothing open')).not.toBeVisible()
    for (const ask of asks) {
      const row = item(ask.title)
      expect(row.querySelector('svg')).not.toBeNull()
      expect(row).not.toHaveAttribute('aria-current')
    }
  })

  it('picking an item shows its detail alone, starting with Back; Back shows the list and returns focus', async () => {
    windowOf(390)
    const user = userEvent.setup()
    render(<Inbox />)
    await user.click(item(asks[1]!.title))
    expect(screen.getByTestId('needs-you')).toHaveAttribute('data-view', 'detail')
    expect(pane('list')).toHaveAttribute('hidden')
    expect(screen.queryByRole('button', { name: asks[0]!.title })).not.toBeInTheDocument()
    const back = screen.getByRole('button', { name: 'All 3' })
    // Back comes first in the detail, and the picked item went away with the list, so focus lands on it.
    expect(pane('detail').querySelector('button')).toBe(back)
    expect(back).toHaveFocus()
    expect(back.className).toContain('-ml-2.5')

    await user.click(back)
    expect(screen.getByTestId('needs-you')).toHaveAttribute('data-view', 'list')
    expect(item(asks[1]!.title)).toHaveFocus()
  })

  it('leaves focus where the detail put it', async () => {
    windowOf(390)
    const user = userEvent.setup()
    render(<Inbox titleTakesFocus />)
    await user.click(item(asks[2]!.title))
    expect(screen.getByRole('heading', { name: 'Ask a3' })).toHaveFocus()
  })

  it('keeps the list in the page while the detail shows, so what the module folded stays folded', async () => {
    windowOf(390)
    const user = userEvent.setup()
    render(<Inbox />)
    await user.click(item(asks[0]!.title))
    expect(screen.getByTestId('ask-list')).toBeInTheDocument()
    expect(screen.getByTestId('ask-list')).not.toBeVisible()
  })

  it('from 768 to 1023 it is one pane at a time too', () => {
    windowOf(900)
    render(<Inbox initial="a1" />)
    expect(screen.getByTestId('needs-you')).toHaveAttribute('data-view', 'detail')
    expect(screen.getByRole('button', { name: 'All 3' })).toBeInTheDocument()
  })

  it('with `backTo` Back is a link to the list, named by `backLabel` ("Back" by default)', () => {
    windowOf(390)
    const { rerender } = render(
      <MemoryRouter>
        <Split selected="rules" backTo="/budget/settings" backLabel="Settings" list={<SplitItem id="rules" to="/budget/settings/rules" title="Rules" />} detail={<p>Rules</p>} />
      </MemoryRouter>,
    )
    expect(screen.getByRole('link', { name: 'Settings' })).toHaveAttribute('href', '/budget/settings')
    rerender(
      <MemoryRouter>
        <Split selected="rules" onBack={() => {}} list={<SplitItem id="rules" title="Rules" />} detail={<p>Rules</p>} />
      </MemoryRouter>,
    )
    expect(screen.getByRole('button', { name: 'Back' })).toBeInTheDocument()
  })
})
