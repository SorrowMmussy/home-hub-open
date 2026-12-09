import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import * as React from 'react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { setPresentMode } from '../present'
import { Button, FileButton, IconButton, Menu, MenuItem, MenuSeparator, PresentBadge, PresentToggle, TextLink, useFilePicker } from './actions'
import { Dialog, DialogActions, DialogContent } from './feedback'
import { Calm } from './page'

beforeAll(() => {
  // Radix menus need these; jsdom does not have them.
  Element.prototype.hasPointerCapture ??= () => false
  Element.prototype.releasePointerCapture ??= () => {}
  Element.prototype.scrollIntoView ??= () => {}
})

afterEach(() => {
  setPresentMode(false)
  localStorage.clear()
})

/** Shows where the router went and the `state` it was handed, so a link test can read both. */
function Where() {
  const location = useLocation()
  return <p data-testid="where">{`${location.pathname} ${JSON.stringify(location.state)}`}</p>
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

/** No class of the `out` family: what a "no red here" test reads (Calm). */
const outClass = /(^|\s)[\w:-]*-out(-[\w-]+)?(\s|$)/

describe('Button', () => {
  it('prints data-variant and data-size for each variant and size', () => {
    const variants = ['primary', 'secondary', 'ghost', 'danger'] as const
    const sizes = ['md', 'sm', 'icon'] as const
    for (const variant of variants) {
      for (const size of sizes) {
        const { unmount } = render(
          <Button variant={variant} size={size}>
            Send answer
          </Button>,
        )
        const button = screen.getByRole('button', { name: 'Send answer' })
        expect(button).toHaveAttribute('data-variant', variant)
        expect(button).toHaveAttribute('data-size', size)
        expect(button).toHaveAttribute('type', 'button')
        unmount()
      }
    }
  })

  it('keeps the old defaults: no variant is primary, no size is md, and the old icon size still works', () => {
    render(
      <>
        <Button>Save</Button>
        <Button variant={null} size={null}>
          Keep
        </Button>
        <Button size="icon" aria-label="Refresh" />
      </>,
    )
    for (const name of ['Save', 'Keep']) {
      const button = screen.getByRole('button', { name })
      expect(button).toHaveAttribute('data-variant', 'primary')
      expect(button).toHaveAttribute('data-size', 'md')
      expect(button).toHaveClass('bg-accent', 'text-accent-fg')
    }
    expect(screen.getByRole('button', { name: 'Refresh' })).toHaveAttribute('data-size', 'icon')
  })

  it('draws each variant from its tokens', () => {
    render(
      <>
        <Button variant="primary">A</Button>
        <Button variant="secondary">B</Button>
        <Button variant="ghost">C</Button>
      </>,
    )
    expect(screen.getByRole('button', { name: 'A' })).toHaveClass('bg-accent', 'text-accent-fg')
    expect(screen.getByRole('button', { name: 'B' })).toHaveClass('bg-surface', 'border-line-strong')
    expect(screen.getByRole('button', { name: 'C' })).toHaveClass('border-transparent', 'text-fg-2')
  })

  it('marks sm as a control that grows only its hit area on touch', () => {
    render(
      <>
        <Button variant="secondary" size="sm">
          Answer
        </Button>
        <Button variant="secondary">Snooze 1 day</Button>
      </>,
    )
    expect(screen.getByRole('button', { name: 'Answer' })).toHaveAttribute('data-hit-area')
    expect(screen.getByRole('button', { name: 'Snooze 1 day' })).not.toHaveAttribute('data-hit-area')
  })

  it('draws the icon before the label', () => {
    render(
      <Button variant="primary" icon="send">
        Send answer
      </Button>,
    )
    const button = screen.getByRole('button', { name: 'Send answer' })
    expect(button.firstElementChild?.tagName.toLowerCase()).toBe('svg')
    expect(button.firstElementChild).toHaveAttribute('aria-hidden', 'true')
  })

  it('while loading keeps the label, swaps the icon for the spinner, is busy and ignores presses', async () => {
    const onClick = vi.fn()
    render(
      <Button variant="primary" icon="send" loading onClick={onClick}>
        Saving
      </Button>,
    )
    const button = screen.getByRole('button', { name: 'Saving' })
    expect(button).toHaveAttribute('aria-busy', 'true')
    expect(button).toHaveAttribute('aria-disabled', 'true')
    // Not `disabled`, so focus stays on it.
    expect(button).toBeEnabled()
    const spinner = button.querySelector('[data-spinner]')
    expect(spinner).not.toBeNull()
    expect(button.firstElementChild).toBe(spinner)
    expect(button.querySelectorAll('svg')).toHaveLength(1) // the spinner's, the icon is gone
    // The button writes no animation of its own: the spinner from feedback.tsx turns.
    expect(button.className).not.toMatch(/animate-/)

    button.focus()
    await userEvent.setup().keyboard('{Enter}')
    // aria-disabled sets pointer-events none in the real page; the handler must also refuse a key press.
    expect(onClick).not.toHaveBeenCalled()
    expect(button).toHaveFocus()
  })

  it('while loading is not dimmed: only a button that is off is', () => {
    render(
      <Button variant="primary" loading>
        Saving
      </Button>,
    )
    const classes = [...screen.getByRole('button', { name: 'Saving' }).classList]
    // Off dims; busy (`aria-busy`) is left out of that rule.
    expect(classes).toContain('aria-disabled:not-aria-busy:opacity-50')
    expect(classes).not.toContain('aria-disabled:opacity-50')
  })

  it('is disabled with `disabled` and does not fire', async () => {
    const onClick = vi.fn()
    render(
      <Button variant="secondary" disabled onClick={onClick}>
        Send answer
      </Button>,
    )
    const button = screen.getByRole('button', { name: 'Send answer' })
    expect(button).toBeDisabled()
    expect(button).toHaveClass('disabled:opacity-50')
    await userEvent.setup().click(button)
    expect(onClick).not.toHaveBeenCalled()
  })

  it('fires on click, Enter and Space', async () => {
    const onClick = vi.fn()
    render(
      <Button variant="secondary" onClick={onClick}>
        Snooze 1 day
      </Button>,
    )
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Snooze 1 day' }))
    await user.keyboard('{Enter}')
    await user.keyboard(' ')
    expect(onClick).toHaveBeenCalledTimes(3)
  })

  it('takes the full width with `block`', () => {
    render(
      <>
        <Button variant="primary" block>
          Save
        </Button>
        <Button variant="secondary">Cancel</Button>
      </>,
    )
    expect(screen.getByRole('button', { name: 'Save' })).toHaveClass('w-full')
    expect(screen.getByRole('button', { name: 'Cancel' })).not.toHaveClass('w-full')
  })

  it('with `to` is a router link in the button look that hands `state` over', async () => {
    inRouter(
      <Button variant="primary" to="/budget/settings/import" state={{ from: 'overview' }}>
        Import statement
      </Button>,
    )
    const link = screen.getByRole('link', { name: 'Import statement' })
    expect(link).toHaveAttribute('href', '/budget/settings/import')
    expect(link).toHaveAttribute('data-variant', 'primary')
    expect(link).toHaveAttribute('data-size', 'md')
    await userEvent.setup().click(link)
    expect(screen.getByTestId('where')).toHaveTextContent('/budget/settings/import {"from":"overview"}')
  })

  it('with `to` and `disabled` or `loading` stays a link that does not go', async () => {
    inRouter(
      <>
        <Button variant="primary" to="/a" disabled>
          Off
        </Button>
        <Button variant="primary" to="/b" loading>
          Busy
        </Button>
      </>,
    )
    const user = userEvent.setup()
    const off = screen.getByRole('link', { name: 'Off' })
    expect(off).toHaveAttribute('aria-disabled', 'true')
    off.focus()
    await user.keyboard('{Enter}')
    const busy = screen.getByRole('link', { name: 'Busy' })
    expect(busy).toHaveAttribute('aria-busy', 'true')
    busy.focus()
    await user.keyboard('{Enter}')
    expect(screen.queryByTestId('where')).toBeNull()
  })

  it('with `href` is a plain link; `external` opens a new tab and says so', () => {
    render(
      <>
        <Button variant="secondary" href="/files/report.pdf">
          Download report
        </Button>
        <Button variant="secondary" href="https://example.test/invoice.pdf" external>
          Open PDF
        </Button>
        <Button variant="secondary" href="https://example.test/x" external aria-label="Open the invoice">
          Open
        </Button>
      </>,
    )
    const plain = screen.getByRole('link', { name: 'Download report' })
    expect(plain).toHaveAttribute('href', '/files/report.pdf')
    expect(plain).not.toHaveAttribute('target')
    expect(plain).toHaveAttribute('data-variant', 'secondary')

    const external = screen.getByRole('link', { name: 'Open PDF (opens in a new tab)' })
    expect(external).toHaveAttribute('target', '_blank')
    expect(external).toHaveAttribute('rel', expect.stringContaining('noreferrer'))
    expect(within(external).getByText('(opens in a new tab)', { normalizer: (t) => t.trim() })).toHaveClass('sr-only')
    expect(external.querySelector('svg')).not.toBeNull() // the external icon

    // A module's own aria-label gets the words too.
    expect(screen.getByRole('link', { name: 'Open the invoice, opens in a new tab' })).toHaveAttribute('target', '_blank')
  })

  it('with `asChild` puts its look and hooks on the one child', () => {
    render(
      <Button variant="secondary" size="sm" asChild data-testid="as-child">
        <a href="/x">Go</a>
      </Button>,
    )
    const link = screen.getByRole('link', { name: 'Go' })
    expect(link).toHaveAttribute('data-variant', 'secondary')
    expect(link).toHaveAttribute('data-size', 'sm')
    expect(link).toHaveAttribute('data-testid', 'as-child')
    expect(link).toHaveClass('bg-surface')
  })

  it('passes ref, id, data-* and aria-* to its root, as a button and as a link', () => {
    const buttonRef = React.createRef<HTMLButtonElement>()
    const linkRef = React.createRef<HTMLButtonElement>()
    render(
      <>
        <Button ref={buttonRef} variant="ghost" id="b1" data-testid="hook" aria-describedby="help">
          Not needed
        </Button>
        <Button ref={linkRef} variant="ghost" href="/x" data-testid="hook-link">
          Elsewhere
        </Button>
      </>,
    )
    const button = screen.getByTestId('hook')
    expect(buttonRef.current).toBe(button)
    expect(button).toHaveAttribute('id', 'b1')
    expect(button).toHaveAttribute('aria-describedby', 'help')
    expect(linkRef.current).toBe(screen.getByTestId('hook-link'))
    expect(screen.getByTestId('hook-link').tagName).toBe('A')
  })

  it('submits a form only when asked to', async () => {
    const onSubmit = vi.fn((e: React.FormEvent) => e.preventDefault())
    render(
      <form onSubmit={onSubmit}>
        <Button variant="ghost">Not this</Button>
        <Button variant="primary" type="submit">
          Save
        </Button>
      </form>,
    )
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Not this' }))
    expect(onSubmit).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(onSubmit).toHaveBeenCalledTimes(1)
  })
})

describe('the two danger looks', () => {
  it('is the soft compat look outside a dialog and the solid one inside', () => {
    render(
      <>
        <Button variant="danger">Delete</Button>
        <Dialog open>
          <DialogContent title="Delete 3 payments?" size="sm">
            <DialogActions>
              <Button variant="secondary">Cancel</Button>
              <Button variant="danger">Delete 3 payments</Button>
            </DialogActions>
          </DialogContent>
        </Dialog>
      </>,
    )
    // The dialog makes the page outside inert for screen readers, so find the soft one by text.
    const soft = screen.getByText('Delete').closest('button')
    expect(soft).toHaveAttribute('data-variant', 'danger')
    expect(soft).toHaveClass('bg-out-soft', 'text-out-ink')
    expect(soft).not.toHaveClass('bg-out')

    const solid = screen.getByRole('button', { name: 'Delete 3 payments' })
    expect(solid).toHaveAttribute('data-variant', 'danger')
    expect(solid).toHaveClass('bg-out', 'text-out-fg', 'border-out')
  })

  it('inside Calm the soft look prints no out class, while the dialog confirm stays solid red', () => {
    render(
      <Calm>
        <Button variant="danger">Delete</Button>
        <Dialog open>
          <DialogContent title="Delete the plan?" size="sm">
            <DialogActions>
              <Button variant="secondary">Cancel</Button>
              <Button variant="danger">Delete plan</Button>
            </DialogActions>
          </DialogContent>
        </Dialog>
      </Calm>,
    )
    const soft = screen.getByText('Delete').closest('button')
    expect(soft).toHaveAttribute('data-variant', 'danger')
    expect(soft?.className).not.toMatch(outClass)
    expect(soft).toHaveClass('bg-warn-soft', 'text-warn-ink')

    // A module's "no red here" test leaves this one out by its data-variant.
    const solid = screen.getByRole('button', { name: 'Delete plan' })
    expect(solid).toHaveAttribute('data-variant', 'danger')
    expect(solid).toHaveClass('bg-out')
  })
})

describe('IconButton', () => {
  it('is named by its label and is a ghost md button by default', () => {
    render(<IconButton icon="refresh-cw" label="Refresh" />)
    const button = screen.getByRole('button', { name: 'Refresh' })
    expect(button).toHaveAttribute('data-variant', 'ghost')
    expect(button).toHaveAttribute('data-size', 'icon')
    expect(button).not.toHaveAttribute('data-hit-area')
    expect(button.querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
  })

  it('in sm is 28 with a mouse and grows its hit area on touch', () => {
    render(<IconButton icon="x" label="Dismiss" size="sm" />)
    const button = screen.getByRole('button', { name: 'Dismiss' })
    expect(button).toHaveAttribute('data-size', 'sm')
    expect(button).toHaveAttribute('data-hit-area')
    expect(button).toHaveClass('w-7', 'touch:w-8')
  })

  it('shows its label as a tooltip on keyboard focus', async () => {
    render(
      <>
        <button type="button">Before</button>
        <IconButton icon="refresh-cw" label="Refresh" />
      </>,
    )
    expect(screen.queryByRole('tooltip')).toBeNull()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Before' }))
    await user.tab()
    expect(screen.getByRole('button', { name: 'Refresh' })).toHaveFocus()
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Refresh')
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('tooltip')).toBeNull()
  })

  it('takes a custom tooltip text, or none with tooltip={false}', async () => {
    render(
      <>
        <IconButton icon="eye" label="Present mode (hide amounts)" tooltip="Present mode (Shift+P)" />
        <IconButton icon="x" label="Close" tooltip={false} />
      </>,
    )
    const user = userEvent.setup()
    await user.tab()
    expect(screen.getByRole('button', { name: 'Present mode (hide amounts)' })).toHaveFocus()
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Present mode (Shift+P)')
    await user.tab()
    expect(screen.getByRole('button', { name: 'Close' })).toHaveFocus()
    expect(screen.queryByRole('tooltip')).toBeNull()
  })

  it('while loading keeps its name and shows the spinner in place of the icon', () => {
    render(<IconButton icon="refresh-cw" label="Refresh" loading tooltip={false} />)
    const button = screen.getByRole('button', { name: 'Refresh' })
    expect(button).toHaveAttribute('aria-busy', 'true')
    expect(button.querySelector('[data-spinner]')).not.toBeNull()
    expect(button.querySelectorAll('svg')).toHaveLength(1)
  })

  it('passes ref and data-* to the button, with or without its tooltip', () => {
    const ref = React.createRef<HTMLButtonElement>()
    const plain = React.createRef<HTMLButtonElement>()
    render(
      <>
        <IconButton ref={ref} icon="ellipsis" label="More" data-testid="more" />
        <IconButton ref={plain} icon="x" label="Close" tooltip={false} data-testid="close" />
      </>,
    )
    expect(ref.current).toBe(screen.getByTestId('more'))
    expect(plain.current).toBe(screen.getByTestId('close'))
  })
})

describe('TextLink', () => {
  it('with `to` is a router link that hands `state` over', async () => {
    inRouter(
      <TextLink to="/budget/payments" state={{ from: 'home' }}>
        Show all
      </TextLink>,
    )
    const link = screen.getByRole('link', { name: 'Show all' })
    expect(link).toHaveAttribute('href', '/budget/payments')
    expect(link).toHaveClass('text-accent-ink', 'font-medium')
    await userEvent.setup().click(link)
    expect(screen.getByTestId('where')).toHaveTextContent('/budget/payments {"from":"home"}')
  })

  it('with `href` is a plain link in the same tab', () => {
    render(<TextLink href="/docs">Read the guide</TextLink>)
    const link = screen.getByRole('link', { name: 'Read the guide' })
    expect(link).toHaveAttribute('href', '/docs')
    expect(link).not.toHaveAttribute('target')
  })

  it('with `external` opens a new tab, shows the icon and says so, also in a passed aria-label', () => {
    render(
      <>
        <TextLink href="https://example.test/chat" external>
          Open chat
        </TextLink>
        <TextLink href="https://example.test/b" external aria-label="Open the bank">
          Bank
        </TextLink>
      </>,
    )
    const link = screen.getByRole('link', { name: 'Open chat (opens in a new tab)' })
    expect(link).toHaveAttribute('target', '_blank')
    expect(link).toHaveAttribute('rel', expect.stringContaining('noreferrer'))
    expect(link.querySelector('svg')).not.toBeNull()
    expect(screen.getByRole('link', { name: 'Open the bank, opens in a new tab' })).toBeInTheDocument()
  })

  it('passes ref and data-* to the link', () => {
    const ref = React.createRef<HTMLAnchorElement>()
    render(
      <TextLink ref={ref} href="/x" data-testid="text-link">
        Show all
      </TextLink>,
    )
    expect(ref.current).toBe(screen.getByTestId('text-link'))
  })

  it('`standalone` (a link on its own, not in a sentence) is 24px high and grows a 44px touch area', () => {
    inRouter(
      <>
        <TextLink to="/budget" standalone>
          Back to Budget
        </TextLink>
        <TextLink href="/docs" standalone>
          Show all
        </TextLink>
        <p>
          Read <TextLink href="/guide">the guide</TextLink> first.
        </p>
      </>,
    )
    for (const name of ['Back to Budget', 'Show all']) {
      const link = screen.getByRole('link', { name })
      expect(link).toHaveAttribute('data-hit-area')
      expect(link).toHaveClass('min-h-6', 'relative', 'touch:after:absolute', 'touch:after:h-11', 'touch:after:-inset-x-2')
    }
    // A link inside a sentence keeps the line's height: WCAG 2.5.8 exempts it.
    const inline = screen.getByRole('link', { name: 'the guide' })
    expect(inline).not.toHaveAttribute('data-hit-area')
    expect(inline).not.toHaveClass('min-h-6')
  })
})

describe('FileButton', () => {
  const xml = () => new File(['<x/>'], 'statement.xml', { type: 'text/xml' })

  it('holds a real file input that a test can set; onFile gets the file', async () => {
    const onFile = vi.fn()
    render(
      <FileButton variant="secondary" accept=".xml" onFile={onFile} inputProps={{ 'data-testid': 'xml-input' }}>
        Import bank XML
      </FileButton>,
    )
    const input = screen.getByTestId('xml-input')
    expect(input).toHaveAttribute('type', 'file')
    expect(input).toHaveAttribute('accept', '.xml')
    const file = xml()
    await userEvent.setup().upload(input as HTMLInputElement, file)
    expect(onFile).toHaveBeenCalledWith(file)
  })

  it('offers only what `accept` allows', async () => {
    const onFile = vi.fn()
    render(
      <FileButton accept=".xml" onFile={onFile} inputProps={{ 'data-testid': 'xml-input' }}>
        Import bank XML
      </FileButton>,
    )
    await userEvent.setup().upload(screen.getByTestId('xml-input') as HTMLInputElement, new File(['a'], 'photo.png', { type: 'image/png' }))
    expect(onFile).not.toHaveBeenCalled()
  })

  it('opens the picker from the button; the input is out of sight but not display none', async () => {
    render(
      <FileButton accept=".xml" onFile={() => {}} inputProps={{ 'data-testid': 'xml-input' }}>
        Import bank XML
      </FileButton>,
    )
    const input = screen.getByTestId('xml-input') as HTMLInputElement
    const click = vi.spyOn(input, 'click')
    const button = screen.getByRole('button', { name: 'Import bank XML' })
    expect(button).toHaveAttribute('data-variant', 'secondary')
    await userEvent.setup().click(button)
    expect(click).toHaveBeenCalledTimes(1)

    expect(input).toHaveClass('sr-only')
    expect(input).not.toHaveClass('hidden')
    expect(input.style.display).not.toBe('none')
    expect(input).not.toHaveAttribute('hidden')
    // One tab stop: the button, not the input too.
    expect(input).toHaveAttribute('tabindex', '-1')
  })

  it('takes the same file twice in a row', async () => {
    const onFile = vi.fn()
    render(<FileButton onFile={onFile} inputProps={{ 'data-testid': 'in' }}>Change photo</FileButton>)
    const user = userEvent.setup()
    const input = screen.getByTestId('in') as HTMLInputElement
    const file = new File(['a'], 'me.png', { type: 'image/png' })
    await user.upload(input, file)
    await user.upload(input, file)
    expect(onFile).toHaveBeenCalledTimes(2)
  })

  it('shows loading while the file is sent and then opens no picker', async () => {
    render(
      <FileButton accept=".xml" loading onFile={() => {}} inputProps={{ 'data-testid': 'xml-input' }}>
        Import bank XML
      </FileButton>,
    )
    const click = vi.spyOn(screen.getByTestId('xml-input') as HTMLInputElement, 'click')
    const button = screen.getByRole('button', { name: 'Import bank XML' })
    expect(button).toHaveAttribute('aria-busy', 'true')
    button.focus()
    await userEvent.setup().keyboard('{Enter}')
    expect(click).not.toHaveBeenCalled()
  })

  it('passes ref and data-* to the button', () => {
    const ref = React.createRef<HTMLButtonElement>()
    render(
      <FileButton ref={ref} onFile={() => {}} data-testid="file-button">
        Import bank XML
      </FileButton>,
    )
    expect(ref.current).toBe(screen.getByTestId('file-button'))
  })
})

describe('useFilePicker', () => {
  function Picker({ onFile }: { onFile: (file: File) => void }) {
    const picker = useFilePicker({ accept: '.xml', onFile, inputProps: { 'data-testid': 'picker-input' } })
    return (
      <>
        <Menu trigger={<button type="button">Actions</button>}>
          <MenuItem icon="upload" onSelect={picker.open}>
            Import bank XML
          </MenuItem>
        </Menu>
        {picker.input}
      </>
    )
  }

  it('gives a menu item a real file input that outlives the menu', async () => {
    const onFile = vi.fn()
    render(<Picker onFile={onFile} />)
    const user = userEvent.setup()
    const input = screen.getByTestId('picker-input') as HTMLInputElement
    expect(input).toHaveAttribute('type', 'file')
    expect(input).toHaveAttribute('accept', '.xml')
    expect(input).toHaveClass('sr-only')
    expect(input).not.toHaveClass('hidden')
    const click = vi.spyOn(input, 'click')

    await user.click(screen.getByRole('button', { name: 'Actions' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Import bank XML' }))
    expect(click).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('menu')).toBeNull()
    // The menu is gone; the input is still there to take the file.
    const file = new File(['<x/>'], 'statement.xml', { type: 'text/xml' })
    await user.upload(screen.getByTestId('picker-input') as HTMLInputElement, file)
    expect(onFile).toHaveBeenCalledWith(file)
  })
})

describe('Menu', () => {
  function RowMenu({ onRename = () => {}, onArchive = () => {} }: { onRename?: () => void; onArchive?: () => void }) {
    return (
      <Menu trigger={<IconButton icon="ellipsis" label="More" tooltip={false} />}>
        <MenuItem icon="pencil" onSelect={onRename}>
          Rename
        </MenuItem>
        <MenuItem icon="archive" onSelect={onArchive} data-testid="archive">
          Archive
        </MenuItem>
        <MenuSeparator />
        <MenuItem icon="trash" disabled reason="Turned off in the settings">
          Delete
        </MenuItem>
      </Menu>
    )
  }

  it('opens from its trigger with Enter, puts focus on the first item, and arrows move', async () => {
    render(<RowMenu />)
    const user = userEvent.setup()
    const trigger = screen.getByRole('button', { name: 'More' })
    expect(trigger).toHaveAttribute('aria-haspopup', 'menu')
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    trigger.focus()
    await user.keyboard('{Enter}')
    const menu = await screen.findByRole('menu')
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
    // Named by its trigger.
    expect(menu).toHaveAccessibleName('More')
    expect(screen.getByRole('menuitem', { name: 'Rename' })).toHaveFocus()
    await user.keyboard('{ArrowDown}')
    expect(screen.getByRole('menuitem', { name: 'Archive' })).toHaveFocus()
    await user.keyboard('{ArrowUp}')
    expect(screen.getByRole('menuitem', { name: 'Rename' })).toHaveFocus()
    expect(within(menu).getByRole('separator')).toBeInTheDocument()
  })

  it('opens with ArrowDown; Enter selects the item and closes the menu', async () => {
    const onArchive = vi.fn()
    render(<RowMenu onArchive={onArchive} />)
    const user = userEvent.setup()
    screen.getByRole('button', { name: 'More' }).focus()
    await user.keyboard('{ArrowDown}')
    expect(await screen.findByRole('menuitem', { name: 'Rename' })).toHaveFocus()
    await user.keyboard('{ArrowDown}{Enter}')
    expect(onArchive).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('menu')).toBeNull()
    expect(screen.getByRole('button', { name: 'More' })).toHaveFocus()
  })

  it('closes with Escape and gives focus back to the trigger', async () => {
    const onRename = vi.fn()
    render(<RowMenu onRename={onRename} />)
    const user = userEvent.setup()
    screen.getByRole('button', { name: 'More' }).focus()
    await user.keyboard('{Enter}')
    await screen.findByRole('menu')
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('menu')).toBeNull()
    expect(screen.getByRole('button', { name: 'More' })).toHaveFocus()
    expect(onRename).not.toHaveBeenCalled()
  })

  it('opens on a click and selects on a click', async () => {
    const onRename = vi.fn()
    render(<RowMenu onRename={onRename} />)
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'More' }))
    await user.click(await screen.findByRole('menuitem', { name: 'Rename' }))
    expect(onRename).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('menu')).toBeNull()
  })

  it('keeps a disabled item in the list, reachable, with aria-disabled and its reason, and does nothing on Enter', async () => {
    render(<RowMenu />)
    const user = userEvent.setup()
    screen.getByRole('button', { name: 'More' }).focus()
    await user.keyboard('{Enter}')
    const item = await screen.findByRole('menuitem', { name: /Delete/ })
    expect(item).toHaveAttribute('aria-disabled', 'true')
    expect(within(item).getByText('Turned off in the settings')).toHaveClass('text-meta', 'text-fg-3')
    await user.keyboard('{ArrowDown}{ArrowDown}')
    expect(item).toHaveFocus()
    await user.keyboard('{Enter}')
    // Nothing happened: the menu stays open so the person can read why.
    expect(screen.getByRole('menu')).toBeInTheDocument()
    expect(item).toHaveFocus()
  })

  it('shows no reason on an item that is not disabled', async () => {
    render(
      <Menu trigger={<button type="button">Open</button>}>
        <MenuItem reason="Not shown">Rename</MenuItem>
      </Menu>,
    )
    await userEvent.setup().click(screen.getByRole('button', { name: 'Open' }))
    expect(await screen.findByRole('menuitem', { name: 'Rename' })).toBeInTheDocument()
    expect(screen.queryByText('Not shown')).toBeNull()
  })

  it('passes data-* to its items', async () => {
    render(<RowMenu />)
    await userEvent.setup().click(screen.getByRole('button', { name: 'More' }))
    expect(await screen.findByTestId('archive')).toHaveAttribute('role', 'menuitem')
  })

  it('makes `to` items router links that hand state over, and `href` items new-tab links', async () => {
    inRouter(
      <Menu trigger={<button type="button">Open</button>}>
        <MenuItem icon="settings" to="/budget/settings" state={{ from: 'menu' }}>
          Settings
        </MenuItem>
        <MenuItem icon="external-link" href="https://example.test/help">
          Help
        </MenuItem>
      </Menu>,
    )
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Open' }))
    const help = await screen.findByRole('menuitem', { name: 'Help (opens in a new tab)' })
    expect(help.tagName).toBe('A')
    expect(help).toHaveAttribute('href', 'https://example.test/help')
    expect(help).toHaveAttribute('target', '_blank')
    const settings = screen.getByRole('menuitem', { name: 'Settings' })
    expect(settings.tagName).toBe('A')
    expect(settings).toHaveAttribute('href', '/budget/settings')
    await user.click(settings)
    expect(screen.getByTestId('where')).toHaveTextContent('/budget/settings {"from":"menu"}')
  })

  it('names the menu itself with aria-label', async () => {
    render(
      <Menu trigger={<button type="button">Open</button>} aria-label="Row actions">
        <MenuItem>Rename</MenuItem>
      </Menu>,
    )
    await userEvent.setup().click(screen.getByRole('button', { name: 'Open' }))
    expect(await screen.findByRole('menu')).toHaveAccessibleName('Row actions')
  })

  describe('opened from code', () => {
    function DragHandle({ onMove = () => {} }: { onMove?: () => void }) {
      const [open, setOpen] = React.useState(false)
      const anchor = React.useRef<HTMLButtonElement | null>(null)
      return (
        <>
          <button type="button" ref={anchor} onClick={() => setOpen(true)}>
            Drag Day 8
          </button>
          <Menu open={open} onOpenChange={setOpen} anchor={anchor} aria-label="Day 8">
            <MenuItem onSelect={onMove}>Move to Day 9</MenuItem>
            <MenuItem>Move to Day 10</MenuItem>
          </Menu>
        </>
      )
    }

    it('sets aria-haspopup and aria-expanded on the anchor', async () => {
      render(<DragHandle />)
      const anchor = screen.getByRole('button', { name: 'Drag Day 8' })
      expect(anchor).toHaveAttribute('aria-haspopup', 'menu')
      expect(anchor).toHaveAttribute('aria-expanded', 'false')
      await userEvent.setup().click(anchor)
      await screen.findByRole('menu')
      expect(anchor).toHaveAttribute('aria-expanded', 'true')
    })

    it('is named by its aria-label, takes the keyboard like any menu, and Escape gives focus back to the anchor', async () => {
      render(<DragHandle />)
      const user = userEvent.setup()
      const anchor = screen.getByRole('button', { name: 'Drag Day 8' })
      anchor.focus()
      await user.keyboard('{Enter}')
      const menu = await screen.findByRole('menu')
      expect(menu).toHaveAccessibleName('Day 8')
      expect(screen.getByRole('menuitem', { name: 'Move to Day 9' })).toHaveFocus()
      await user.keyboard('{ArrowDown}')
      expect(screen.getByRole('menuitem', { name: 'Move to Day 10' })).toHaveFocus()
      await user.keyboard('{Escape}')
      expect(screen.queryByRole('menu')).toBeNull()
      expect(anchor).toHaveAttribute('aria-expanded', 'false')
      expect(anchor).toHaveFocus()
    })

    it('selects with Enter and gives focus back to the anchor', async () => {
      const onMove = vi.fn()
      render(<DragHandle onMove={onMove} />)
      const user = userEvent.setup()
      const anchor = screen.getByRole('button', { name: 'Drag Day 8' })
      anchor.focus()
      await user.keyboard('{Enter}')
      await screen.findByRole('menu')
      await user.keyboard('{Enter}')
      expect(onMove).toHaveBeenCalledTimes(1)
      expect(screen.queryByRole('menu')).toBeNull()
      expect(anchor).toHaveFocus()
    })

    it('draws no trigger of its own that a screen reader or the Tab key could reach', () => {
      render(<DragHandle />)
      expect(screen.getAllByRole('button')).toHaveLength(1)
    })
  })
})

describe('PresentToggle', () => {
  it('is the eye button named "Present mode (hide amounts)", aria-pressed, that flips the one switch', async () => {
    render(<PresentToggle />)
    const user = userEvent.setup()
    const toggle = screen.getByTestId('present-toggle')
    expect(toggle).toHaveAccessibleName('Present mode (hide amounts)')
    expect(toggle).toHaveAttribute('aria-pressed', 'false')
    await user.click(toggle)
    expect(toggle).toHaveAttribute('aria-pressed', 'true')
    expect(localStorage.getItem('budget.present')).toBe('1')
    toggle.focus()
    await user.keyboard('{Enter}')
    expect(toggle).toHaveAttribute('aria-pressed', 'false')
    expect(localStorage.getItem('budget.present')).toBeNull()
  })

  it('shows the shortcut in its tooltip on keyboard focus', async () => {
    render(<PresentToggle />)
    await userEvent.setup().tab()
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Present mode (Shift+P)')
  })

  it('takes a module label and follows a change made elsewhere', () => {
    render(<PresentToggle label="Present mode (hide balances)" />)
    const toggle = screen.getByRole('button', { name: 'Present mode (hide balances)' })
    expect(toggle).toHaveAttribute('data-testid', 'present-toggle')
    act(() => setPresentMode(true))
    expect(toggle).toHaveAttribute('aria-pressed', 'true')
  })
})

describe('PresentBadge', () => {
  it('renders nothing while the mode is off', () => {
    const { container } = render(<PresentBadge />)
    expect(container).toBeEmptyDOMElement()
    expect(screen.queryByTestId('present-pill')).toBeNull()
  })

  it('while the mode is on shows "Present mode" as a button that turns the mode off', async () => {
    setPresentMode(true)
    render(
      <>
        <PresentBadge />
        <PresentToggle />
      </>,
    )
    const badge = screen.getByTestId('present-pill')
    expect(badge.tagName).toBe('BUTTON')
    expect(badge).toHaveTextContent('Present mode')
    expect(badge).toHaveAccessibleName('Present mode is on. Turn it off')
    expect(badge).toHaveAttribute('data-hit-area')
    // Drawn 22px high: its touch area is a full 44px, centred on it.
    expect(badge).toHaveClass('relative', 'touch:after:absolute', 'touch:after:h-11', 'touch:after:top-1/2', 'touch:after:-translate-y-1/2')
    await userEvent.setup().click(badge)
    expect(screen.queryByTestId('present-pill')).toBeNull()
    expect(screen.getByTestId('present-toggle')).toHaveAttribute('aria-pressed', 'false')
    expect(localStorage.getItem('budget.present')).toBeNull()
  })

  it('turns the mode off from the keyboard', async () => {
    setPresentMode(true)
    render(<PresentBadge />)
    const user = userEvent.setup()
    await user.tab()
    expect(screen.getByTestId('present-pill')).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(screen.queryByTestId('present-pill')).toBeNull()
  })

  it('passes ref, data-* and aria-* to its button', () => {
    setPresentMode(true)
    const ref = React.createRef<HTMLButtonElement>()
    render(<PresentBadge ref={ref} data-where="header" aria-describedby="x" />)
    const badge = screen.getByTestId('present-pill')
    expect(ref.current).toBe(badge)
    expect(badge).toHaveAttribute('data-where', 'header')
    expect(badge).toHaveAttribute('aria-describedby', 'x')
  })
})
