import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import * as React from 'react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { Button } from './actions'
import {
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  DialogTrigger,
  EmptyState,
  ErrorState,
  Notice,
  Skeleton,
  SkeletonRows,
  SkeletonStat,
  Spinner,
  Toaster,
  Tooltip,
  TooltipProvider,
  dismissToast,
  toast,
} from './feedback'
import { Calm } from './page'

beforeAll(() => {
  // Radix needs these; jsdom does not have them.
  Element.prototype.hasPointerCapture ??= () => false
  Element.prototype.releasePointerCapture ??= () => {}
  Element.prototype.setPointerCapture ??= () => {}
  Element.prototype.scrollIntoView ??= () => {}
})

afterEach(() => {
  act(() => dismissToast())
  vi.useRealTimers()
})

/** Every class on an element and all inside it, SVG icons included. */
const classesIn = (root: Element) => [root, ...root.querySelectorAll('*')].map((el) => el.getAttribute('class') ?? '').join(' ')

/** A class of the `out` family: what a "no red here" test reads (Calm). */
const outClass = /(^|\s)[\w:-]*-out(-[\w-]+)?(\s|$)/

describe('Spinner', () => {
  it('prints data-spinner, is hidden from screen readers and turns only when motion is allowed', () => {
    const { container } = render(<Spinner />)
    const spinner = container.querySelector('[data-spinner]')
    expect(spinner).toHaveAttribute('aria-hidden', 'true')
    expect(spinner).toHaveClass('motion-safe:animate-spin')
    expect(spinner?.querySelector('svg')).toHaveAttribute('width', '20')
  })

  it('is 16 in a small button', () => {
    const { container } = render(<Spinner size={16} />)
    expect(container.querySelector('[data-spinner] svg')).toHaveAttribute('width', '16')
  })

  it('passes data-* to its root', () => {
    render(<Spinner data-testid="wait" />)
    expect(screen.getByTestId('wait')).toHaveAttribute('data-spinner')
  })
})

describe('Skeletons', () => {
  it('Skeleton prints data-skeleton, is hidden from screen readers, shows late and stands still under reduced motion', () => {
    render(<Skeleton className="h-6 w-24" data-testid="sk" />)
    const skeleton = screen.getByTestId('sk')
    expect(skeleton).toHaveAttribute('data-skeleton')
    expect(skeleton).toHaveAttribute('aria-hidden', 'true')
    // `animate-skeleton` holds it back 300 ms, then pulses its opacity (index.css).
    expect(skeleton).toHaveClass('animate-skeleton', 'motion-reduce:animate-none', 'h-6', 'w-24')
    expect(skeleton.className).not.toMatch(/shimmer|gradient/)
  })

  it('SkeletonRows draws `count` rows, 3 by default, as one hidden block', () => {
    const { container, rerender } = render(<SkeletonRows data-testid="rows" />)
    const rows = () => screen.getByTestId('rows').children
    expect(screen.getByTestId('rows')).toHaveAttribute('data-skeleton')
    expect(screen.getByTestId('rows')).toHaveAttribute('aria-hidden', 'true')
    expect(rows()).toHaveLength(3)
    rerender(<SkeletonRows count={5} data-testid="rows" />)
    expect(rows()).toHaveLength(5)
    // Each row is a row's height, so nothing jumps when the rows come.
    for (const row of rows()) expect(row).toHaveClass('min-h-(--row-h)')
    expect(screen.queryAllByRole('img')).toHaveLength(0)
    expect(container.textContent).toBe('')
  })

  it('SkeletonStat draws a label and a number in the height of each Stat size', () => {
    const heights = { sm: 'h-6', md: 'h-8', hero: 'h-12' } as const
    for (const size of ['sm', 'md', 'hero'] as const) {
      const { unmount } = render(<SkeletonStat size={size} data-testid="stat" />)
      const stat = screen.getByTestId('stat')
      expect(stat).toHaveAttribute('data-skeleton')
      expect(stat).toHaveAttribute('aria-hidden', 'true')
      expect(stat.children).toHaveLength(2)
      expect(stat.children[1]).toHaveClass(heights[size])
      unmount()
    }
  })
})

describe('Tooltip', () => {
  it('works without a provider above it, and opens on keyboard focus', async () => {
    render(
      <Tooltip content="Weigh-in of 30 November 2026">
        <button type="button">Weigh-in</button>
      </Tooltip>,
    )
    await userEvent.setup().tab()
    expect(screen.getByRole('button', { name: 'Weigh-in' })).toHaveFocus()
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Weigh-in of 30 November 2026')
  })

  it('works under the shell provider, and opens on hover', async () => {
    render(
      <TooltipProvider delayDuration={0}>
        <Tooltip content="Refresh the list">
          <button type="button">Refresh</button>
        </Tooltip>
      </TooltipProvider>,
    )
    const user = userEvent.setup()
    await user.hover(screen.getByRole('button', { name: 'Refresh' }))
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Refresh the list')
    await user.unhover(screen.getByRole('button', { name: 'Refresh' }))
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('tooltip')).toBeNull()
  })

  it('describes its trigger while open and closes with Escape', async () => {
    render(
      <Tooltip content="Present mode (Shift+P)">
        <button type="button">Eye</button>
      </Tooltip>,
    )
    const user = userEvent.setup()
    await user.tab()
    await screen.findByRole('tooltip')
    expect(screen.getByRole('button', { name: 'Eye' })).toHaveAccessibleDescription('Present mode (Shift+P)')
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('tooltip')).toBeNull()
  })

  it('never opens on a tap', async () => {
    render(
      <Tooltip content="Only on hover">
        <button type="button">Tap me</button>
      </Tooltip>,
    )
    const user = userEvent.setup()
    await user.pointer({ keys: '[TouchA]', target: screen.getByRole('button', { name: 'Tap me' }) })
    expect(screen.queryByRole('tooltip')).toBeNull()
  })
})

describe('Dialog', () => {
  function Confirm({ onDelete = () => {} }: { onDelete?: () => void }) {
    return (
      <Dialog>
        <DialogTrigger asChild>
          <Button variant="secondary">Delete payments</Button>
        </DialogTrigger>
        <DialogContent title="Delete 3 payments?" description="They go from December. Their categories stay." size="sm" data-testid="confirm">
          <DialogActions>
            <DialogClose asChild>
              <Button variant="secondary">Cancel</Button>
            </DialogClose>
            <Button variant="danger" onClick={onDelete}>
              Delete 3 payments
            </Button>
          </DialogActions>
        </DialogContent>
      </Dialog>
    )
  }

  it('is named by its title and described by its description', async () => {
    render(<Confirm />)
    await userEvent.setup().click(screen.getByRole('button', { name: 'Delete payments' }))
    const dialog = await screen.findByRole('dialog')
    expect(dialog).toHaveAccessibleName('Delete 3 payments?')
    expect(dialog).toHaveAccessibleDescription('They go from December. Their categories stay.')
    expect(within(dialog).getByText('Delete 3 payments?')).toHaveClass('text-heading')
    expect(dialog).toHaveAttribute('data-testid', 'confirm')
  })

  it('puts first focus on the least harmful button of a confirm, not on the close button', async () => {
    render(<Confirm />)
    await userEvent.setup().click(screen.getByRole('button', { name: 'Delete payments' }))
    await screen.findByRole('dialog')
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus()
  })

  it('puts first focus on the first field of a form', async () => {
    render(
      <Dialog>
        <DialogTrigger asChild>
          <Button variant="secondary">Rename</Button>
        </DialogTrigger>
        <DialogContent title="Rename the list">
          <label>
            Name
            <input defaultValue="Groceries" />
          </label>
          <DialogActions>
            <DialogClose asChild>
              <Button variant="secondary">Cancel</Button>
            </DialogClose>
            <Button variant="primary">Save</Button>
          </DialogActions>
        </DialogContent>
      </Dialog>,
    )
    await userEvent.setup().click(screen.getByRole('button', { name: 'Rename' }))
    await screen.findByRole('dialog')
    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveFocus()
  })

  it('keeps Tab inside, with the close button last', async () => {
    render(<Confirm />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Delete payments' }))
    await screen.findByRole('dialog')
    await user.tab()
    expect(screen.getByRole('button', { name: 'Delete 3 payments' })).toHaveFocus()
    await user.tab()
    expect(screen.getByRole('button', { name: 'Close' })).toHaveFocus()
    await user.tab()
    expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus()
    await user.tab({ shift: true })
    expect(screen.getByRole('button', { name: 'Close' })).toHaveFocus()
  })

  it('closes with Escape and gives focus back to the trigger', async () => {
    render(<Confirm />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Delete payments' }))
    await screen.findByRole('dialog')
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByRole('button', { name: 'Delete payments' })).toHaveFocus()
  })

  it('closes with the close button and with Cancel, and gives focus back', async () => {
    render(<Confirm />)
    const user = userEvent.setup()
    const trigger = screen.getByRole('button', { name: 'Delete payments' })
    await user.click(trigger)
    await user.click(await screen.findByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(trigger).toHaveFocus()
    await user.click(trigger)
    await user.click(await screen.findByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('draws the confirm as the solid danger button', async () => {
    const onDelete = vi.fn()
    render(<Confirm onDelete={onDelete} />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Delete payments' }))
    const confirm = await screen.findByRole('button', { name: 'Delete 3 payments' })
    expect(confirm).toHaveAttribute('data-variant', 'danger')
    expect(confirm).toHaveClass('bg-out', 'text-out-fg')
    await user.click(confirm)
    expect(onDelete).toHaveBeenCalledTimes(1)
  })

  it('says its step beside the title and keeps Back on the left of the actions', () => {
    render(
      <Dialog open>
        <DialogContent title="Import a statement" step="Step 2 of 3">
          <DialogActions back={<Button variant="ghost">Back</Button>} data-testid="actions">
            <Button variant="secondary">Cancel</Button>
            <Button variant="primary">Next</Button>
          </DialogActions>
        </DialogContent>
      </Dialog>,
    )
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByText('Step 2 of 3')).toHaveClass('text-meta', 'text-fg-3')
    expect(dialog).toHaveAccessibleName('Import a statement')
    const actions = screen.getByTestId('actions')
    expect(actions).toHaveAttribute('data-dialog-actions')
    // Back first and pushed left from md up; then cancel, then the confirm last.
    expect(actions.firstElementChild).toContainElement(screen.getByRole('button', { name: 'Back' }))
    expect(actions.firstElementChild).toHaveClass('md:mr-auto')
    const names = within(actions)
      .getAllByRole('button')
      .map((b) => b.textContent)
    expect(names).toEqual(['Back', 'Cancel', 'Next'])
    // On a phone they stack with the confirm on top.
    expect(actions).toHaveClass('flex-col-reverse', 'md:flex-row')
  })

  it('takes a size, sm for a confirm, md by default, lg for a long form', () => {
    const widths = { sm: 'md:max-w-sm', md: 'md:max-w-md', lg: 'md:max-w-2xl' } as const
    for (const size of ['sm', 'md', 'lg'] as const) {
      const { unmount } = render(
        <Dialog open>
          <DialogContent title="Title" size={size}>
            Body
          </DialogContent>
        </Dialog>,
      )
      expect(screen.getByRole('dialog')).toHaveAttribute('data-size', size)
      expect(screen.getByRole('dialog')).toHaveClass(widths[size])
      unmount()
    }
    render(
      <Dialog open>
        <DialogContent title="Title">Body</DialogContent>
      </Dialog>,
    )
    expect(screen.getByRole('dialog')).toHaveAttribute('data-size', 'md')
  })

  it('on a phone is a bottom sheet with a grab area, or fills the screen with phone="full" (the default for lg)', () => {
    const cases = [
      { size: 'md', phone: undefined, full: false },
      { size: 'md', phone: 'full', full: true },
      { size: 'lg', phone: undefined, full: true },
      { size: 'lg', phone: 'sheet', full: false },
    ] as const
    for (const { size, phone, full } of cases) {
      const { unmount } = render(
        <Dialog open>
          <DialogContent title="Title" size={size} phone={phone}>
            Body
          </DialogContent>
        </Dialog>,
      )
      const dialog = screen.getByRole('dialog')
      expect(dialog).toHaveClass('fixed', 'bottom-0', 'inset-x-0')
      if (full) {
        expect(dialog).toHaveClass('top-0')
        expect(dialog).not.toHaveClass('rounded-t-2xl')
        expect(dialog.querySelector('.cursor-grab')).toBeNull()
      } else {
        expect(dialog).toHaveClass('rounded-t-2xl', 'max-h-[90dvh]')
        expect(dialog).not.toHaveClass('top-0')
        // The grab area is for a finger: hidden from screen readers and from md up.
        const grab = dialog.querySelector('.cursor-grab')
        expect(grab).toHaveAttribute('aria-hidden', 'true')
        expect(grab).toHaveClass('md:hidden')
      }
      unmount()
    }
  })

  it('closes when the sheet is dragged down by its grab area, and stays on a short drag', () => {
    const onOpenChange = vi.fn()
    render(
      <Dialog open onOpenChange={onOpenChange}>
        <DialogContent title="Title">Body</DialogContent>
      </Dialog>,
    )
    const grab = screen.getByRole('dialog').querySelector('.cursor-grab') as HTMLElement
    fireEvent.pointerDown(grab, { clientY: 100, pointerId: 1 })
    fireEvent.pointerMove(grab, { clientY: 140, pointerId: 1 })
    fireEvent.pointerUp(grab, { clientY: 140, pointerId: 1 })
    expect(onOpenChange).not.toHaveBeenCalled()
    fireEvent.pointerDown(grab, { clientY: 100, pointerId: 1 })
    fireEvent.pointerUp(grab, { clientY: 300, pointerId: 1 })
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('passes ref and data-* to the dialog box', () => {
    const ref = React.createRef<HTMLDivElement>()
    render(
      <Dialog open>
        <DialogContent ref={ref} title="Title" data-testid="box">
          Body
        </DialogContent>
      </Dialog>,
    )
    expect(ref.current).toBe(screen.getByTestId('box'))
    expect(ref.current).toHaveAttribute('role', 'dialog')
  })
})

describe('Notice', () => {
  const tones = [
    { tone: 'info', soft: 'bg-accent-soft', mark: 'text-accent', role: 'status' },
    { tone: 'in', soft: 'bg-in-soft', mark: 'text-in', role: 'status' },
    { tone: 'warn', soft: 'bg-warn-soft', mark: 'text-warn', role: 'status' },
    { tone: 'out', soft: 'bg-out-soft', mark: 'text-out', role: 'alert' },
  ] as const

  it('draws each tone in its soft fill with the state icon in its colour, as a status, and an alert for out', () => {
    for (const { tone, soft, mark, role } of tones) {
      const { unmount } = render(<Notice tone={tone}>9 payments need a category</Notice>)
      const notice = screen.getByRole(role)
      expect(notice).toHaveTextContent('9 payments need a category')
      expect(notice).toHaveAttribute('data-tone', tone)
      expect(notice).toHaveClass(soft, 'text-fg', 'rounded-lg')
      const icon = notice.querySelector('svg')
      expect(icon).toHaveAttribute('aria-hidden', 'true')
      expect(icon?.parentElement).toHaveClass(mark)
      unmount()
    }
  })

  it('is info by default', () => {
    render(<Notice>Sent by hand earlier. Nothing was sent.</Notice>)
    const notice = screen.getByRole('status')
    expect(notice).toHaveAttribute('data-tone', 'info')
    expect(notice).toHaveClass('bg-accent-soft')
    expect(notice.querySelector('svg')).toHaveClass('lucide-info')
  })

  it('with state="waiting" draws the waiting icon and colour in place of a tone, as a status', () => {
    render(<Notice state="waiting">Until you answer: holds back 21%</Notice>)
    const notice = screen.getByRole('status')
    expect(notice).toHaveAttribute('data-tone', 'waiting')
    expect(notice).toHaveClass('bg-warn-soft')
    expect(notice.querySelector('svg')).toHaveClass('lucide-hourglass')
  })

  it('puts the title on a first line in medium and the action on the right', async () => {
    const onReview = vi.fn()
    render(
      <Notice
        tone="warn"
        title="Some payments need you"
        action={
          <Button variant="secondary" size="sm" onClick={onReview}>
            Review
          </Button>
        }
      >
        9 payments need a category
      </Notice>,
    )
    const notice = screen.getByRole('status')
    expect(within(notice).getByText('Some payments need you')).toHaveClass('font-medium')
    await userEvent.setup().click(within(notice).getByRole('button', { name: 'Review' }))
    expect(onReview).toHaveBeenCalledTimes(1)
  })

  it('takes another role when passed one', () => {
    render(
      <Notice tone="out" role="note">
        Old warning
      </Notice>,
    )
    expect(screen.getByRole('note')).toHaveTextContent('Old warning')
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('inside Calm draws the out tone in the warning colours and prints no out class; the words stay', () => {
    render(
      <Calm>
        <Notice tone="out">Couldn't save the plan. Try again.</Notice>
      </Calm>,
    )
    const notice = screen.getByText("Couldn't save the plan. Try again.").closest('[data-tone]') as HTMLElement
    expect(notice).toHaveClass('bg-warn-soft')
    expect(classesIn(notice)).not.toMatch(outClass)
    expect(notice.querySelector('svg')).toHaveClass('lucide-triangle-exclamation-point')
  })

  it('passes ref and data-* to its root', () => {
    const ref = React.createRef<HTMLDivElement>()
    render(
      <Notice ref={ref} data-testid="notice">
        Text
      </Notice>,
    )
    expect(ref.current).toBe(screen.getByTestId('notice'))
  })
})

describe('toast', () => {
  const region = () => document.querySelector('[data-toaster]') as HTMLElement

  it('shows in a polite status region that is there before any toast', () => {
    render(<Toaster />)
    expect(region()).toHaveAttribute('role', 'status')
    expect(region()).toHaveAttribute('aria-live', 'polite')
    expect(region()).toBeEmptyDOMElement()
    act(() => toast('Copied'))
    expect(within(region()).getByText('Copied')).toBeInTheDocument()
  })

  it('shows one at a time: a new toast replaces the one on screen', () => {
    render(<Toaster />)
    act(() => toast({ title: 'Answer sent' }))
    act(() => toast({ title: 'Saved', description: 'The plan for December' }))
    expect(screen.queryByText('Answer sent')).toBeNull()
    expect(screen.getByText('Saved')).toBeInTheDocument()
    expect(screen.getByText('The plan for December')).toBeInTheDocument()
    expect(region().querySelectorAll('[data-toast]')).toHaveLength(1)
  })

  it('goes away after 5 s, or after its own duration', () => {
    vi.useFakeTimers()
    render(<Toaster />)
    act(() => toast('Saved'))
    act(() => vi.advanceTimersByTime(4900))
    expect(screen.getByText('Saved')).toBeInTheDocument()
    act(() => vi.advanceTimersByTime(100))
    expect(screen.queryByText('Saved')).toBeNull()

    act(() => toast({ title: 'Copied', duration: 2000 }))
    act(() => vi.advanceTimersByTime(2000))
    expect(screen.queryByText('Copied')).toBeNull()
  })

  it('gives a replacing toast its full time', () => {
    vi.useFakeTimers()
    render(<Toaster />)
    act(() => toast('First'))
    act(() => vi.advanceTimersByTime(3000))
    act(() => toast('Second'))
    act(() => vi.advanceTimersByTime(3000))
    expect(screen.getByText('Second')).toBeInTheDocument()
    act(() => vi.advanceTimersByTime(2000))
    expect(screen.queryByText('Second')).toBeNull()
  })

  it('stays while hovered and goes after the pointer leaves', () => {
    vi.useFakeTimers()
    render(<Toaster />)
    act(() => toast('Saved'))
    const card = region().querySelector('[data-toast]') as HTMLElement
    fireEvent.mouseEnter(card)
    act(() => vi.advanceTimersByTime(20000))
    expect(screen.getByText('Saved')).toBeInTheDocument()
    fireEvent.mouseLeave(card)
    act(() => vi.advanceTimersByTime(5000))
    expect(screen.queryByText('Saved')).toBeNull()
  })

  it('stays while focus is inside it and goes after focus leaves', () => {
    vi.useFakeTimers()
    render(
      <>
        <button type="button">Elsewhere</button>
        <Toaster />
      </>,
    )
    act(() => toast('Saved'))
    act(() => screen.getByRole('button', { name: 'Dismiss' }).focus())
    act(() => vi.advanceTimersByTime(20000))
    expect(screen.getByText('Saved')).toBeInTheDocument()
    act(() => screen.getByRole('button', { name: 'Elsewhere' }).focus())
    act(() => vi.advanceTimersByTime(5000))
    expect(screen.queryByText('Saved')).toBeNull()
  })

  it('does not keep the next toast forever after one was closed while hovered', () => {
    vi.useFakeTimers()
    render(<Toaster />)
    act(() => toast('Saved'))
    const card = region().querySelector('[data-toast]') as HTMLElement
    fireEvent.mouseEnter(card)
    // The pointer is on the card when Dismiss takes it away: no mouseleave ever comes.
    fireEvent.click(within(card).getByRole('button', { name: 'Dismiss' }))
    expect(screen.queryByText('Saved')).toBeNull()
    act(() => toast('Copied'))
    act(() => vi.advanceTimersByTime(5000))
    expect(screen.queryByText('Copied')).toBeNull()
  })

  it('has one action button that runs and closes the toast', async () => {
    const onUndo = vi.fn()
    render(<Toaster />)
    act(() => toast({ title: 'Weigh-in of 30 Nov deleted', action: { label: 'Undo', onClick: onUndo } }))
    const undo = screen.getByRole('button', { name: 'Undo' })
    expect(undo).toHaveAttribute('data-variant', 'secondary')
    await userEvent.setup().click(undo)
    expect(onUndo).toHaveBeenCalledTimes(1)
    expect(screen.queryByText('Weigh-in of 30 Nov deleted')).toBeNull()
  })

  it('closes with its Dismiss button, and dismissToast() takes it away', async () => {
    render(<Toaster />)
    act(() => toast('Saved'))
    await userEvent.setup().click(screen.getByRole('button', { name: 'Dismiss' }))
    expect(screen.queryByText('Saved')).toBeNull()
    act(() => toast('Copied'))
    act(() => dismissToast())
    expect(screen.queryByText('Copied')).toBeNull()
  })
})

describe('EmptyState', () => {
  it('in a section: the title is a medium paragraph, not a heading, left-aligned, with body and action', () => {
    render(
      <EmptyState
        title="No payments in December"
        body="Import a statement to see them here."
        action={<Button variant="secondary">Import statement</Button>}
        data-testid="empty"
      />,
    )
    expect(screen.queryByRole('heading')).toBeNull()
    expect(screen.getByText('No payments in December')).toHaveClass('font-medium')
    expect(screen.getByText('Import a statement to see them here.')).toHaveClass('text-fg-2')
    expect(screen.getByRole('button', { name: 'Import statement' })).toBeInTheDocument()
    const empty = screen.getByTestId('empty')
    expect(empty).toHaveClass('items-start')
    expect(empty).not.toHaveClass('text-center')
  })

  it('on a page: centred, the title an h2, or the h1 with level={1}', () => {
    const { rerender } = render(<EmptyState size="page" title="Nothing to answer" />)
    expect(screen.getByRole('heading', { level: 2, name: 'Nothing to answer' })).toBeInTheDocument()
    expect(screen.getByRole('heading').parentElement).toHaveClass('text-center')
    rerender(<EmptyState size="page" level={1} title="All done" />)
    expect(screen.getByRole('heading', { level: 1, name: 'All done' })).toHaveClass('text-title')
  })

  it('takes an icon as a registry key, or a node from old callers', () => {
    const { container, rerender } = render(<EmptyState title="Quiet night" icon="moon" />)
    const icon = container.querySelector('svg')
    expect(icon).toHaveClass('lucide-moon')
    expect(icon).toHaveAttribute('width', '24')
    expect(icon).toHaveAttribute('aria-hidden', 'true')
    rerender(<EmptyState title="Quiet night" icon={<span data-testid="old-icon" />} />)
    expect(screen.getByTestId('old-icon')).toBeInTheDocument()
  })

  it('draws no icon when given none', () => {
    const { container } = render(<EmptyState title="No tasks" />)
    expect(container.querySelector('svg')).toBeNull()
  })
})

describe('ErrorState', () => {
  it('is an alert in the neutral inks with "Try again" that calls onRetry', async () => {
    const onRetry = vi.fn()
    render(<ErrorState title="Couldn't load payments" body="Check the connection." onRetry={onRetry} />)
    const alert = screen.getByRole('alert')
    expect(alert).toHaveTextContent("Couldn't load payments")
    expect(alert).toHaveTextContent('Check the connection.')
    expect(classesIn(alert)).not.toMatch(outClass)
    const retry = within(alert).getByRole('button', { name: 'Try again' })
    expect(retry).toHaveAttribute('data-variant', 'secondary')
    expect(retry).toHaveAttribute('data-size', 'sm')
    await userEvent.setup().click(retry)
    expect(onRetry).toHaveBeenCalledTimes(1)
  })

  it('draws no button without onRetry, and takes another label', () => {
    const { rerender } = render(<ErrorState title="Couldn't load payments" />)
    expect(screen.queryByRole('button')).toBeNull()
    rerender(<ErrorState title="Couldn't load the chart" onRetry={() => {}} retryLabel="Load again" />)
    expect(screen.getByRole('button', { name: 'Load again' })).toBeInTheDocument()
  })

  it('on a page is centred with a full-size button', () => {
    render(<ErrorState size="page" title="Couldn't load Budget" onRetry={() => {}} />)
    expect(screen.getByRole('alert')).toHaveClass('text-center')
    expect(screen.getByRole('button', { name: 'Try again' })).toHaveAttribute('data-size', 'md')
  })

  it('on a page its title is a heading like EmptyState: an h2, or the h1 with level={1}; in a section it stays a line', () => {
    const { rerender } = render(<ErrorState size="page" title="Couldn't load Budget" />)
    expect(screen.getByRole('heading', { level: 2, name: "Couldn't load Budget" })).toHaveClass('text-heading')
    rerender(<ErrorState size="page" level={1} title="Cannot reach the Hub" />)
    expect(screen.getByRole('heading', { level: 1, name: 'Cannot reach the Hub' })).toHaveClass('text-title')
    rerender(<ErrorState title="Couldn't load payments" />)
    expect(screen.queryByRole('heading')).toBeNull()
    expect(screen.getByText("Couldn't load payments").tagName).toBe('P')
  })

  it('takes focus only with `focus`', () => {
    const { unmount } = render(<ErrorState title="Couldn't load payments" />)
    expect(screen.getByRole('alert')).not.toHaveFocus()
    expect(screen.getByRole('alert')).not.toHaveAttribute('tabindex')
    unmount()
    render(<ErrorState size="page" title="Couldn't load Budget" focus />)
    expect(screen.getByRole('alert')).toHaveFocus()
    expect(screen.getByRole('alert')).toHaveAttribute('tabindex', '-1')
  })

  it('passes data-* and aria-* to its root', () => {
    render(<ErrorState title="Couldn't load" data-testid="error" aria-describedby="x" />)
    expect(screen.getByTestId('error')).toHaveAttribute('role', 'alert')
    expect(screen.getByTestId('error')).toHaveAttribute('aria-describedby', 'x')
  })
})
