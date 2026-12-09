// Rules that hold across the kit's families, and details that sit between two of them.
import { render, screen, within } from '@testing-library/react'
import * as React from 'react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it } from 'vitest'
import { setPresentMode } from '../present'
import { Button, Menu, MenuItem } from './actions'
import { Badge, Count, Row, Rows, StatusDot } from './data'
import { Dialog, DialogContent, Notice } from './feedback'
import { Field, Input } from './forms'
import { Calm, Page, Sheet, SheetSection } from './page'

afterEach(() => setPresentMode(false))

/** Every class name printed under an element, the way a module's own "no red here" test reads them. */
const classesIn = (root: HTMLElement) => [root, ...root.querySelectorAll<HTMLElement>('*')].flatMap((el) => [...el.classList])
const red = (name: string) => /(^|:)(text|bg|border|ring|outline|fill|stroke)-out(-|$)/.test(name)

function Alarms() {
  return (
    <>
      <Badge state="error">Failed</Badge>
      <Notice tone="out">The plan could not be saved.</Notice>
      <StatusDot tone="out">Down</StatusDot>
      <Count value={2} label="2 failed" tone="out" />
      <Button variant="danger">Remove</Button>
      <Field label="Name" error="Write a name">
        <Input defaultValue="" />
      </Field>
    </>
  )
}

describe('Calm: modules that never show red', () => {
  it('outside Calm the same states print the out colours', () => {
    const { container } = render(<Alarms />)
    expect(classesIn(container).some(red)).toBe(true)
  })

  it('inside Calm no out class is printed: the kit picks the warning classes instead', () => {
    const { container } = render(
      <Calm>
        <Alarms />
      </Calm>,
    )
    expect(classesIn(container).filter(red)).toEqual([])
    expect(classesIn(container).some((name) => /(^|:)(text|bg|border)-warn(-|$)/.test(name))).toBe(true)
    // The words do not change.
    expect(screen.getByText('Failed')).toBeInTheDocument()
    expect(screen.getAllByRole('alert').map((el) => el.textContent)).toEqual(['The plan could not be saved.', 'Write a name'])
  })

  it('the solid danger button of a confirm dialog stays red there', () => {
    render(
      <Calm>
        <Dialog open>
          <DialogContent title="Delete the list for good?">
            <Button variant="danger">Delete</Button>
          </DialogContent>
        </Dialog>
      </Calm>,
    )
    const button = screen.getByRole('button', { name: 'Delete' })
    expect(button).toHaveAttribute('data-variant', 'danger')
    expect([...button.classList].some(red)).toBe(true)
  })
})

describe('details between families', () => {
  it('a row that is a link keeps its action beside the link, not inside it', () => {
    render(
      <MemoryRouter>
        <Rows>
          <Row title="Music" href="/budget/subscriptions/1" action={<Button size="sm">Pause</Button>} data-testid="sub" />
        </Rows>
      </MemoryRouter>,
    )
    const link = screen.getByRole('link', { name: /Music/ })
    expect(link).toHaveAttribute('data-testid', 'sub')
    const action = screen.getByRole('button', { name: 'Pause' })
    expect(link).not.toContainElement(action)
    expect(within(screen.getByRole('listitem')).getByRole('button', { name: 'Pause' })).toBe(action)
  })

  it('an external row says so with a space before the words', () => {
    render(
      <Rows>
        <Row title="Docs" href="https://example.org/docs" external />
      </Rows>,
    )
    const link = screen.getByRole('link')
    expect(link).toHaveAccessibleName('Docs (opens in a new tab)')
    expect(link).toHaveAttribute('target', '_blank')
  })

  it('a dialog without a description has none, and is not described by its own title', () => {
    render(
      <Dialog open>
        <DialogContent title="Rename the space">
          <p>body</p>
        </DialogContent>
      </Dialog>,
    )
    const dialog = screen.getByRole('dialog', { name: 'Rename the space' })
    expect(dialog).not.toHaveAttribute('aria-describedby')
    expect(dialog).toHaveAccessibleDescription('')
  })

  it('a dialog with a description is described by it', () => {
    render(
      <Dialog open>
        <DialogContent title="Delete Home?" description="Its payments stay with their owners.">
          <p>body</p>
        </DialogContent>
      </Dialog>,
    )
    expect(screen.getByRole('dialog', { name: 'Delete Home?' })).toHaveAccessibleDescription('Its payments stay with their owners.')
  })

  it('a confirm before something that cannot be undone is an alert dialog, described by what is lost', () => {
    render(
      <Dialog open>
        <DialogContent role="alertdialog" title="Remove Ann from Home?" description="Her payments stay with the space." size="sm">
          <Button variant="danger">Remove</Button>
        </DialogContent>
      </Dialog>,
    )
    const confirm = screen.getByRole('alertdialog', { name: 'Remove Ann from Home?' })
    expect(confirm).toHaveAccessibleDescription('Her payments stay with the space.')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('a dialog opened from code gives focus back to what had it', async () => {
    function Opened() {
      const [open, setOpen] = React.useState(false)
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>
            Open the row
          </button>
          <Dialog open={open} onOpenChange={setOpen}>
            <DialogContent title="Payment">
              <p>body</p>
            </DialogContent>
          </Dialog>
        </>
      )
    }
    render(<Opened />)
    const user = userEvent.setup()
    const opener = screen.getByRole('button', { name: 'Open the row' })
    await user.click(opener)
    expect(screen.getByRole('dialog', { name: 'Payment' })).toContainElement(document.activeElement as HTMLElement)
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(opener).toHaveFocus()
  })

  describe('a dialog opened from a menu item gives focus back to the menu button', () => {
    function RowActions() {
      const [open, setOpen] = React.useState(false)
      return (
        <>
          <Menu trigger={<Button>More for Home</Button>}>
            <MenuItem onSelect={() => setOpen(true)}>Delete</MenuItem>
          </Menu>
          <button type="button">Elsewhere</button>
          <Dialog open={open} onOpenChange={setOpen}>
            <DialogContent title="Delete Home?">
              <p>body</p>
            </DialogContent>
          </Dialog>
        </>
      )
    }

    it('with a mouse', async () => {
      render(<RowActions />)
      const user = userEvent.setup()
      const more = screen.getByRole('button', { name: 'More for Home' })
      await user.click(more)
      await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
      expect(await screen.findByRole('dialog', { name: 'Delete Home?' })).toContainElement(document.activeElement as HTMLElement)
      await user.keyboard('{Escape}')
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
      expect(more).toHaveFocus()
    })

    it('with the keyboard', async () => {
      render(<RowActions />)
      const user = userEvent.setup()
      const more = screen.getByRole('button', { name: 'More for Home' })
      more.focus()
      await user.keyboard('{Enter}')
      expect(await screen.findByRole('menuitem', { name: 'Delete' })).toHaveFocus()
      await user.keyboard('{Enter}')
      expect(await screen.findByRole('dialog', { name: 'Delete Home?' })).toContainElement(document.activeElement as HTMLElement)
      await user.keyboard('{Escape}')
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
      expect(more).toHaveFocus()
    })
  })

  describe('a menu leaves focus where an item sent it', () => {
    // Household's "Send a reset link": the new link's field takes focus by itself when it arrives, which
    // can be before the menu has finished closing. The menu must not take focus back to its button then.
    function ResetLink() {
      const field = React.useRef<HTMLInputElement | null>(null)
      return (
        <>
          <Menu trigger={<Button>More for Ann</Button>}>
            <MenuItem onSelect={() => window.setTimeout(() => field.current?.focus(), 0)}>Send a reset link</MenuItem>
            <MenuItem onSelect={() => {}}>Rename</MenuItem>
          </Menu>
          <input ref={field} aria-label="Reset link" readOnly />
        </>
      )
    }

    it('a field that took focus while the menu closed keeps it', async () => {
      render(<ResetLink />)
      const user = userEvent.setup()
      await user.click(screen.getByRole('button', { name: 'More for Ann' }))
      await user.click(screen.getByRole('menuitem', { name: 'Send a reset link' }))
      await new Promise((resolve) => window.setTimeout(resolve, 20))
      expect(screen.queryByRole('menu')).not.toBeInTheDocument()
      expect(screen.getByRole('textbox', { name: 'Reset link' })).toHaveFocus()
    })

    it('an item that sends focus nowhere still gives it back to the menu button', async () => {
      render(<ResetLink />)
      const user = userEvent.setup()
      const more = screen.getByRole('button', { name: 'More for Ann' })
      more.focus()
      await user.keyboard('{Enter}')
      await user.click(await screen.findByRole('menuitem', { name: 'Rename' }))
      await new Promise((resolve) => window.setTimeout(resolve, 20))
      expect(more).toHaveFocus()
    })
  })

  it('a titled section is a region named by its heading, and shows its help line', () => {
    render(
      <Sheet>
        <SheetSection title="Password" description="At least 12 characters.">
          <p>form</p>
        </SheetSection>
        <SheetSection aria-label="Sessions" title="Where you are signed in">
          <p>list</p>
        </SheetSection>
        <SheetSection>
          <p>untitled</p>
        </SheetSection>
      </Sheet>,
    )
    const password = screen.getByRole('region', { name: 'Password' })
    expect(within(password).getByRole('heading', { level: 2, name: 'Password' })).toBeInTheDocument()
    expect(within(password).getByText('At least 12 characters.')).toBeInTheDocument()
    // A name the page gave wins over the heading.
    expect(screen.getByRole('region', { name: 'Sessions' })).toBeInTheDocument()
    expect(screen.getAllByRole('region')).toHaveLength(2)
  })

  it('the Back link of a page gets a 44px hit area on touch', () => {
    render(
      <MemoryRouter>
        <Page title="Household" back={{ to: '/account', label: 'Account' }} />
      </MemoryRouter>,
    )
    const back = screen.getByRole('link', { name: 'Back to Account' })
    expect(back).toHaveAttribute('data-hit-area')
    // A standalone TextLink: a 44px area centred on the link, whatever the height of its line.
    expect([...back.classList]).toEqual(expect.arrayContaining(['touch:after:h-11', 'touch:after:top-1/2', 'touch:after:-translate-y-1/2']))
  })

  it('an empty private field has nothing to hide, so it shows no mask in Present mode', () => {
    setPresentMode(true)
    render(
      <Field label="Amount">
        <Input private value="" onChange={() => {}} />
      </Field>,
    )
    expect(screen.getByLabelText('Amount')).not.toHaveAttribute('data-masked')
  })

  it('a disabled menu item has no hover fill, only the focus ring', async () => {
    render(
      <Menu trigger={<Button>More</Button>}>
        <MenuItem onSelect={() => {}}>Rename</MenuItem>
        <MenuItem disabled reason="Turned off in the settings">
          Archive
        </MenuItem>
      </Menu>,
    )
    await userEvent.setup().click(screen.getByRole('button', { name: 'More' }))
    const classes = (name: string | RegExp) => [...screen.getByRole('menuitem', { name }).classList]
    expect(classes('Rename')).toContain('data-highlighted:bg-hover')
    expect(classes(/Archive/)).not.toContain('data-highlighted:bg-hover')
    expect(classes(/Archive/)).toContain('focus-visible:outline-ring')
  })

  it('a count of failures inside Calm is drawn in the warning colours', () => {
    render(
      <Calm>
        <Count value={2} label="2 failed" tone="out" />
      </Calm>,
    )
    expect(screen.getByRole('img', { name: '2 failed' })).toHaveClass('bg-warn-soft', 'text-warn-ink')
  })
})
