import {
  Button,
  Calm,
  FileButton,
  IconButton,
  Menu,
  MenuItem,
  MenuSeparator,
  PresentBadge,
  PresentToggle,
  Sheet,
  TextLink,
  toast,
  useFilePicker,
  usePresentMode,
} from '@homehub/sdk'
import * as React from 'react'
import { Family, Sample, Specimen, Specimens } from './gallery'

/*
 * Actions: a button does something, a link goes somewhere. Nothing here sends anything:
 * a press answers with a toast, a picked file stays in the browser.
 */

/** The look of the focus ring, drawn still, because a picture cannot hold real keyboard focus. */
const RING_AS_DRAWN = 'outline-2 outline-offset-2 outline-ring'

function LoadingButton() {
  const [saving, setSaving] = React.useState(false)
  return (
    <Button
      variant="primary"
      loading={saving}
      onClick={() => {
        setSaving(true)
        setTimeout(() => {
          setSaving(false)
          toast({ title: 'Saved' })
        }, 1500)
      }}
    >
      Save
    </Button>
  )
}

function MenuSample() {
  const picker = useFilePicker({ accept: '.xml', onFile: (file) => toast({ title: `${file.name} picked`, description: 'Nothing was sent: this is the gallery.' }) })
  return (
    <>
      <Menu trigger={<IconButton icon="ellipsis" label="More" variant="secondary" />}>
        <MenuItem icon="pencil" onSelect={() => toast({ title: 'Renamed' })}>
          Rename
        </MenuItem>
        <MenuItem icon="copy" onSelect={() => toast({ title: 'Copied' })}>
          Make a copy
        </MenuItem>
        <MenuItem icon="upload" onSelect={picker.open}>
          Import bank XML…
        </MenuItem>
        <MenuSeparator />
        <MenuItem icon="chart-column" to="/kit#charts">
          Go to the charts
        </MenuItem>
        <MenuItem icon="book-open" href="https://lucide.dev/icons/">
          Lucide icons
        </MenuItem>
        <MenuSeparator />
        <MenuItem icon="share-2" disabled reason="Turned off in the settings">
          Share with Ben
        </MenuItem>
        <MenuItem icon="trash" onSelect={() => toast({ title: 'Opens the confirm in a real module' })}>
          Delete
        </MenuItem>
      </Menu>
      <Menu trigger={<Button variant="secondary" icon="arrow-up-down">Sort</Button>} align="start">
        <MenuItem onSelect={() => toast({ title: 'Sorted by date' })}>By date</MenuItem>
        <MenuItem onSelect={() => toast({ title: 'Sorted by amount' })}>By amount</MenuItem>
      </Menu>
      {picker.input}
    </>
  )
}

function PresentSample() {
  const present = usePresentMode()
  return (
    <Specimens columns={2}>
      <Specimen label="The eye button" note="It takes no state: every toggle on every page follows the one switch. Shift+P works on every page.">
        <PresentToggle data-testid="kit-present-toggle" />
        <span className="text-meta text-fg-2">{present.on ? 'On: amounts are hidden' : 'Off: amounts show'}</span>
      </Specimen>
      <Specimen label="The badge a Page shows while it is on" note="It is also the way out: pressing it turns the mode off.">
        {present.on ? <PresentBadge data-testid="kit-present-pill" /> : <span className="text-meta text-fg-3">Turn the mode on to see it here and beside the page title.</span>}
      </Specimen>
    </Specimens>
  )
}

export function ActionsFamily() {
  return (
    <Family id="actions" aside="A button does something; a link goes somewhere">
      <Sheet>
        <Sample
          id="button"
          title="Button"
          about="Name the variant in new code. One primary per view; everything else that matters is secondary; ghost is for small, well-known actions beside others. Hover and pressed cannot be drawn still: point at a button and press it to see them."
        >
          <Specimens columns={3}>
            <Specimen label="Primary: the one thing the view is for">
              <Button variant="primary">Import statement</Button>
              <Button variant="primary" icon="send">
                Send answer
              </Button>
            </Specimen>
            <Specimen label="Secondary: everything else that matters">
              <Button variant="secondary">Snooze 1 day</Button>
              <Button variant="secondary" icon="download">
                Export
              </Button>
            </Specimen>
            <Specimen label="Ghost: low-key, beside other controls">
              <Button variant="ghost">Not needed</Button>
              <Button variant="ghost" icon="refresh-cw">
                Check again
              </Button>
            </Specimen>
            <Specimen label="Small, repeated on every row" note="28px with a mouse, 32 on touch inside a 44px area.">
              <Button variant="secondary" size="sm">
                Answer
              </Button>
              <Button variant="ghost" size="sm">
                Later
              </Button>
              <Button variant="primary" size="sm" icon="plus">
                Add food
              </Button>
            </Specimen>
            <Specimen label="Focus, drawn as it looks" note="Tab to any button to see the real ring.">
              <Button variant="primary" className={RING_AS_DRAWN}>
                Send answer
              </Button>
              <Button variant="secondary" className={RING_AS_DRAWN}>
                Snooze 1 day
              </Button>
            </Specimen>
            <Specimen label="Disabled, with the reason nearby" note="Import a statement first.">
              <Button variant="primary" disabled>
                Categorise all
              </Button>
              <Button variant="secondary" size="sm" disabled>
                Answer
              </Button>
            </Specimen>
            <Specimen label="Loading: same size, same words" note="Press Save to see it go.">
              <Button variant="primary" loading>
                Saving
              </Button>
              <Button variant="secondary" size="sm" loading>
                Sending
              </Button>
              <LoadingButton />
            </Specimen>
            <Specimen label="As a link: a call to action that goes somewhere">
              <Button variant="secondary" to="/kit#forms" icon="arrow-down">
                Go to the forms
              </Button>
              <Button variant="secondary" href="https://lucide.dev/icons/" external>
                Open Lucide
              </Button>
            </Specimen>
            <Specimen label="Block: full width, for phone forms and dialogs" stack>
              <Button variant="primary" block>
                Save
              </Button>
            </Specimen>
            <Specimen
              label="Danger outside a dialog, as old code draws it"
              note="The solid danger button is only the confirm inside a dialog (see Dialog). The button that opens the dialog is secondary."
            >
              <Button variant="danger">Delete 3 payments</Button>
              <Calm>
                <Button variant="danger">Remove the plan</Button>
              </Calm>
            </Specimen>
          </Specimens>
        </Sample>

        <Sample id="icon-button" title="IconButton" about="An icon-only button for well-known secondary actions: close, more, refresh, previous, next. Its label is required; it is the name and the tooltip.">
          <Specimens columns={3}>
            <Specimen label="Ghost, the default" note="Point at it or Tab to it for the tooltip.">
              <IconButton icon="refresh-cw" label="Refresh" />
              <IconButton icon="chevron-left" label="Previous month" />
              <IconButton icon="chevron-right" label="Next month" />
            </Specimen>
            <Specimen label="Secondary">
              <IconButton icon="ellipsis" label="More" variant="secondary" />
              <IconButton icon="pencil" label="Rename" variant="secondary" />
            </Specimen>
            <Specimen label="Small, in rows" note="28px with a mouse, 32 on touch inside a 44px area.">
              <IconButton icon="ellipsis" label="More for Corner Shop" size="sm" />
              <IconButton icon="x" label="Remove Corner Shop" size="sm" />
              <IconButton icon="pencil" label="Rename Corner Shop" size="sm" variant="secondary" />
            </Specimen>
            <Specimen label="Disabled and loading">
              <IconButton icon="chevron-right" label="Next month" disabled />
              <IconButton icon="refresh-cw" label="Refresh" loading />
            </Specimen>
          </Specimens>
        </Sample>

        <Sample
          id="file-button"
          title="FileButton"
          about="A button that opens the file picker and hands the file over at once. Only where the label says what happens with the file and it can be done again. Anything that sends uses FileField and a separate button."
        >
          <Specimens columns={2}>
            <Specimen label="At rest and while the file is sent">
              <FileButton accept=".xml" icon="upload" onFile={(file) => toast({ title: `${file.name} picked`, description: 'Nothing was sent: this is the gallery.' })}>
                Import bank XML
              </FileButton>
              <FileButton accept=".xml" icon="upload" loading onFile={() => undefined}>
                Importing
              </FileButton>
            </Specimen>
          </Specimens>
        </Sample>

        <Sample
          id="menu"
          title="Menu"
          about="Actions on one row, or a page's overflow. A disabled item stays in the list with one quiet line that says why. Items may be links, and an item may open the file picker."
        >
          <Specimens columns={2}>
            <Specimen label="Open it" note="Arrow keys move, Esc gives focus back to the button.">
              <MenuSample />
            </Specimen>
          </Specimens>
        </Sample>

        <Sample id="present-toggle" title="PresentToggle" about="The eye button of Present mode, the Hub's one switch that hides amounts. It goes last in a page's actions.">
          <PresentSample />
        </Sample>

        <Sample id="text-link" title="TextLink" about="A link in running text or at the end of a header: accent ink, medium, underlined on hover. A link goes somewhere; nothing that does something wears the link look.">
          <Specimens columns={2}>
            <Specimen label="In a sentence">
              <p className="text-body text-fg">
                Payments without a category wait in the <TextLink href="#data-table">payments table</TextLink> until you pick one.
              </p>
            </Specimen>
            <Specimen label="Standing alone: at the end of a header, and back one level" note="standalone gives a link outside a sentence a 24px box and a 44px hit area on touch.">
              <TextLink href="#rows" standalone>
                Show all
              </TextLink>
              <TextLink href="#page-header" icon="arrow-left" aria-label="Back to Page header" standalone>
                Page header
              </TextLink>
            </Specimen>
            <Specimen label="Leaving the Hub" note="Adds the icon and says opens in a new tab.">
              <TextLink href="https://lucide.dev/icons/" external standalone>
                Lucide icons
              </TextLink>
            </Specimen>
          </Specimens>
        </Sample>
      </Sheet>
    </Family>
  )
}
