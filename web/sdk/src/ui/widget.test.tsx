import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState, type ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { Widget, WidgetFrameContext } from './widget'

const inRouter = (ui: ReactNode) => render(<MemoryRouter>{ui}</MemoryRouter>)

const body = <p>3 subscriptions</p>

describe('Widget rendered alone (a module test)', () => {
  it('draws its children and prints data-widget on its root, with id, data-* and aria-* passed through', () => {
    inRouter(
      <Widget data-testid="subs-widget" id="subs" aria-label="Subscriptions">
        {body}
      </Widget>,
    )
    const widget = screen.getByTestId('subs-widget')
    expect(widget).toHaveAttribute('data-widget')
    expect(widget).toHaveAttribute('id', 'subs')
    expect(widget).toHaveAttribute('aria-label', 'Subscriptions')
    expect(widget).not.toHaveAttribute('aria-busy')
    expect(within(widget).getByText('3 subscriptions')).toBeInTheDocument()
  })

  it('prints the count and the aside above the body, so tests can read them', () => {
    inRouter(
      <Widget data-testid="w" aside="3 this week" count={{ value: 3, label: '3 waiting for you' }}>
        {body}
      </Widget>,
    )
    const count = screen.getByRole('img', { name: '3 waiting for you' })
    expect(count).toHaveTextContent('3')
    // `accent` when no tone is given: a widget count means "this many wait for you".
    expect(count).toHaveAttribute('data-tone', 'accent')
    const aside = screen.getByText('3 this week')
    expect(aside).toHaveClass('text-meta', 'text-fg-3')
    const content = screen.getByText('3 subscriptions')
    expect(count.compareDocumentPosition(content) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(aside.compareDocumentPosition(content) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('takes the count tone', () => {
    inRouter(<Widget count={{ value: 2, label: '2 down', tone: 'out' }}>{body}</Widget>)
    expect(screen.getByRole('img', { name: '2 down' })).toHaveAttribute('data-tone', 'out')
  })

  it('a count of 0 shows nothing', () => {
    const { container } = inRouter(<Widget count={{ value: 0, label: 'Nothing waits for you' }}>{body}</Widget>)
    expect(screen.queryByRole('img')).toBeNull()
    expect(container.querySelector('[data-count]')).toBeNull()
  })

  it('`loading` shows skeleton rows in place of the content and is announced with aria-busy', () => {
    inRouter(
      <Widget data-testid="w" loading action={{ label: 'Add a subscription', to: '/budget/subscriptions' }}>
        {body}
      </Widget>,
    )
    const widget = screen.getByTestId('w')
    expect(widget).toHaveAttribute('aria-busy', 'true')
    expect(widget.querySelectorAll('[data-skeleton]').length).toBeGreaterThan(0)
    expect(screen.queryByText('3 subscriptions')).toBeNull()
    expect(screen.queryByRole('link', { name: 'Add a subscription' })).toBeNull()
  })

  it('`error` shows an ErrorState with Try again in place of the content; it does not take focus', async () => {
    const onRetry = vi.fn()
    inRouter(
      <Widget data-testid="w" loading error={{ title: "Couldn't load subscriptions", onRetry }}>
        {body}
      </Widget>,
    )
    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent("Couldn't load subscriptions")
    expect(alert).not.toHaveFocus()
    // The error wins over a loading flag that is still on: no skeleton, not busy.
    expect(screen.getByTestId('w').querySelector('[data-skeleton]')).toBeNull()
    expect(screen.getByTestId('w')).not.toHaveAttribute('aria-busy')
    expect(screen.queryByText('3 subscriptions')).toBeNull()
    await userEvent.setup().click(within(alert).getByRole('button', { name: 'Try again' }))
    expect(onRetry).toHaveBeenCalledOnce()
  })

  it('`error` without onRetry draws no Try again', () => {
    inRouter(<Widget error={{ title: "Couldn't load subscriptions" }}>{body}</Widget>)
    expect(within(screen.getByRole('alert')).queryByRole('button')).toBeNull()
  })

  it('`empty` shows what will show here and the one way to make it', () => {
    inRouter(
      <Widget
        empty={{ title: 'No subscriptions yet', body: 'They show here after an import.', action: { label: 'Import a statement', to: '/budget/settings/import' } }}
        action={{ label: 'Add a subscription', to: '/budget/subscriptions' }}
      >
        {body}
      </Widget>,
    )
    expect(screen.getByText('No subscriptions yet')).toBeInTheDocument()
    expect(screen.getByText('They show here after an import.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Import a statement' })).toHaveAttribute('href', '/budget/settings/import')
    expect(screen.queryByText('3 subscriptions')).toBeNull()
    // One action at most: the empty state's own.
    expect(screen.queryByRole('link', { name: 'Add a subscription' })).toBeNull()
  })

  it('an empty action may be a button', async () => {
    const onClick = vi.fn()
    inRouter(<Widget empty={{ title: 'No goals yet', action: { label: 'Add a goal', onClick } }} />)
    await userEvent.setup().click(screen.getByRole('button', { name: 'Add a goal' }))
    expect(onClick).toHaveBeenCalledOnce()
  })

  it('`action` is one small secondary link or button under the content', async () => {
    const { unmount } = inRouter(<Widget action={{ label: 'Add a subscription', to: '/budget/subscriptions' }}>{body}</Widget>)
    const link = screen.getByRole('link', { name: 'Add a subscription' })
    expect(link).toHaveAttribute('href', '/budget/subscriptions')
    expect(link).toHaveAttribute('data-variant', 'secondary')
    expect(link).toHaveAttribute('data-size', 'sm')
    expect(screen.getByText('3 subscriptions').compareDocumentPosition(link) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    unmount()

    const onClick = vi.fn()
    inRouter(<Widget action={{ label: 'Answer', onClick }}>{body}</Widget>)
    await userEvent.setup().click(screen.getByRole('button', { name: 'Answer' }))
    expect(onClick).toHaveBeenCalledOnce()
  })
})

describe('Widget inside core\'s cell (WidgetFrameContext)', () => {
  // Core's cell keeps the head element in state through a callback ref, as WidgetBoard does.
  function Cell({ children }: { children: ReactNode }) {
    const [headSlot, setHeadSlot] = useState<HTMLElement | null>(null)
    return (
      <div data-testid="cell">
        <div data-testid="head">
          <h2>Subscriptions</h2>
          <span ref={setHeadSlot} data-testid="head-slot" />
        </div>
        <WidgetFrameContext.Provider value={{ headSlot }}>{children}</WidgetFrameContext.Provider>
      </div>
    )
  }

  it('portals the count and the aside into the head slot and does not print them in the body', () => {
    inRouter(
      <Cell>
        <Widget data-testid="w" aside="3 this week" count={{ value: 3, label: '3 waiting for you' }}>
          {body}
        </Widget>
      </Cell>,
    )
    const slot = screen.getByTestId('head-slot')
    expect(within(slot).getByRole('img', { name: '3 waiting for you' })).toHaveTextContent('3')
    expect(within(slot).getByText('3 this week')).toBeInTheDocument()
    const widget = screen.getByTestId('w')
    expect(within(widget).queryByRole('img')).toBeNull()
    expect(within(widget).queryByText('3 this week')).toBeNull()
    expect(within(widget).getByText('3 subscriptions')).toBeInTheDocument()
  })

  it('draws nothing of the head until the slot exists', () => {
    inRouter(
      <WidgetFrameContext.Provider value={{ headSlot: null }}>
        <Widget data-testid="w" aside="3 this week" count={{ value: 3, label: '3 waiting for you' }}>
          {body}
        </Widget>
      </WidgetFrameContext.Provider>,
    )
    expect(screen.queryByText('3 this week')).toBeNull()
    expect(screen.queryByRole('img')).toBeNull()
    expect(screen.getByText('3 subscriptions')).toBeInTheDocument()
  })

  it('keeps drawing loading, error and empty in the body', () => {
    inRouter(
      <Cell>
        <Widget data-testid="w" aside="3 this week" error={{ title: "Couldn't load subscriptions" }} />
      </Cell>,
    )
    expect(within(screen.getByTestId('w')).getByRole('alert')).toHaveTextContent("Couldn't load subscriptions")
    expect(within(screen.getByTestId('head-slot')).getByText('3 this week')).toBeInTheDocument()
  })
})

describe('Widget takes no className', () => {
  it('a className that slips past the types is not printed', () => {
    // @ts-expect-error Widget is a layout component and takes no className
    const { container } = inRouter(<Widget className="caller-class">{body}</Widget>)
    expect(container.querySelector('.caller-class')).toBeNull()
    expect(container.querySelector('[data-widget]')?.className).toContain('flex')
  })
})
