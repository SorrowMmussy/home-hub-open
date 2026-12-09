import {
  Button,
  Calm,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  DialogTrigger,
  EmptyState,
  ErrorState,
  Field,
  IconButton,
  Input,
  Notice,
  Sheet,
  Skeleton,
  SkeletonRows,
  SkeletonStat,
  Spinner,
  Tooltip,
  toast,
} from '@homehub/sdk'
import * as React from 'react'
import { Family, Preview, Sample, Specimen, Specimens } from './gallery'

/*
 * Feedback: what the Hub says back. Notices stay while they are true, a toast says that
 * something worked, a dialog asks, and loading, empty and failed views each say what comes next.
 */

function ConfirmDialog({ calm }: { calm?: boolean }) {
  const dialog = (
    <Dialog>
      <DialogTrigger asChild>
        <Button variant="secondary">{calm ? 'Remove the plan' : 'Delete 3 payments'}</Button>
      </DialogTrigger>
      <DialogContent
        size="sm"
        title={calm ? 'Remove the evening plan?' : 'Delete 3 payments?'}
        description={
          calm
            ? 'The plan and its 12 steps go for good. Your journal stays.'
            : 'They go for good, with their categories and notes. The statement they came from stays, so you can import them again.'
        }
      >
        <DialogActions>
          <DialogClose asChild>
            <Button variant="secondary">Cancel</Button>
          </DialogClose>
          <DialogClose asChild>
            <Button variant="danger" onClick={() => toast({ title: calm ? 'Plan removed' : '3 payments deleted' })}>
              {calm ? 'Remove' : 'Delete'}
            </Button>
          </DialogClose>
        </DialogActions>
      </DialogContent>
    </Dialog>
  )
  return calm ? <Calm>{dialog}</Calm> : dialog
}

function FormDialog() {
  const [open, setOpen] = React.useState(false)
  const [name, setName] = React.useState('Lisbon weekend')
  const [amount, setAmount] = React.useState('450')
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="secondary">Edit the trip</Button>
      </DialogTrigger>
      <DialogContent title="Edit the trip">
        <div className="flex flex-col gap-4">
          <Field label="Name">
            <Input value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label="Set aside" hint="In euros">
            <Input inputMode="decimal" private value={amount} onChange={(e) => setAmount(e.target.value)} />
          </Field>
        </div>
        <DialogActions>
          <DialogClose asChild>
            <Button variant="secondary">Cancel</Button>
          </DialogClose>
          <Button
            variant="primary"
            onClick={() => {
              setOpen(false)
              toast({ title: 'Trip saved' })
            }}
          >
            Save
          </Button>
        </DialogActions>
      </DialogContent>
    </Dialog>
  )
}

function StepsDialog() {
  const [open, setOpen] = React.useState(false)
  const [step, setStep] = React.useState(1)
  const [who, setWho] = React.useState('ana@example.com')
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (!next) setStep(1)
      }}
    >
      <DialogTrigger asChild>
        <Button variant="secondary">Invite someone</Button>
      </DialogTrigger>
      <DialogContent title="Invite someone" step={`Step ${step} of 2`} size="lg">
        {step === 1 ? (
          <Field label="Email" hint="They get a link that works for 7 days">
            <Input type="email" value={who} onChange={(e) => setWho(e.target.value)} />
          </Field>
        ) : (
          <p className="max-w-2xl text-body text-fg-2">{`${who} will see the Home space: the budget, the shopping list and the calendar. They cannot see your private space.`}</p>
        )}
        <DialogActions
          back={
            step === 2 ? (
              <Button variant="ghost" icon="arrow-left" onClick={() => setStep(1)}>
                Back
              </Button>
            ) : undefined
          }
        >
          <DialogClose asChild>
            <Button variant="secondary">Cancel</Button>
          </DialogClose>
          {step === 1 ? (
            <Button variant="primary" onClick={() => setStep(2)}>
              Next
            </Button>
          ) : (
            <Button
              variant="primary"
              icon="send"
              onClick={() => {
                setOpen(false)
                setStep(1)
                toast({ title: 'Invitation sent' })
              }}
            >
              Send invitation
            </Button>
          )}
        </DialogActions>
      </DialogContent>
    </Dialog>
  )
}

export function FeedbackFamily() {
  return (
    <Family id="feedback" aside="Every view has four states: loaded, loading, empty and failed">
      <Sheet>
        <Sample
          id="notice"
          title="Notice"
          about="An inline message that stays while it is true: a soft fill, the state's icon in its colour, plain text. A problem is an alert; the rest are status. A refusal that explains why nothing happened is info, not a problem."
        >
          <Specimens columns={2}>
            <Specimen label="Info, the default" stack>
              <Notice>Sent by hand earlier. Nothing was sent.</Notice>
            </Specimen>
            <Specimen label="Good" stack>
              <Notice tone="in">The December statement is in. 48 payments were added.</Notice>
            </Specimen>
            <Specimen label="Needs attention, with an action" stack>
              <Notice
                tone="warn"
                action={
                  <Button variant="secondary" size="sm" onClick={() => toast({ title: 'Opens the payments in a real module' })}>
                    Review
                  </Button>
                }
              >
                9 payments need a category
              </Notice>
            </Specimen>
            <Specimen label="Problem, with a title" stack>
              <Notice tone="out" title="Couldn't import the statement">
                The file is not a bank statement. Download it again as CSV from your bank.
              </Notice>
            </Specimen>
            <Specimen label="Waiting: matches the badge that says the same" stack>
              <Notice state="waiting">Until you answer, the trip holds back 21% of the plan.</Notice>
            </Specimen>
            <Specimen label="Problem inside Calm" note="Drawn in the warning colours; the words do not change." stack>
              <Calm>
                <Notice tone="out">The plan could not be saved. Try again in a minute.</Notice>
              </Calm>
            </Specimen>
          </Specimens>
        </Sample>

        <Sample
          id="toast"
          title="Toast"
          about="For it worked. Bottom right on a desktop, above the dock on a phone. One at a time, 5 seconds, paused while the pointer or focus is on it. A failure that needs action is a Notice where it happened."
        >
          <Specimen label="Fire one">
            <Button variant="secondary" onClick={() => toast('Saved')}>
              Just a title
            </Button>
            <Button variant="secondary" onClick={() => toast({ title: 'Answer sent', description: 'Ana sees it in Tasks.' })}>
              With a second line
            </Button>
            <Button
              variant="secondary"
              onClick={() =>
                toast({
                  title: 'Weigh-in of 30 Nov deleted',
                  action: { label: 'Undo', onClick: () => toast({ title: 'Weigh-in put back' }) },
                })
              }
            >
              With Undo
            </Button>
          </Specimen>
        </Sample>

        <Sample
          id="dialog"
          title="Dialog"
          about="A box over the page with a scrim behind it; on a phone it is a bottom sheet by itself. Focus goes in, is trapped and comes back on close; Esc closes. Actions sit bottom right, cancel first; on a phone they stack, confirm on top."
        >
          <Specimens columns={2}>
            <Specimen label="Small: a confirm with the one danger button" note="Undo beats asking. Ask only when the Hub cannot put the thing back. First focus goes to Cancel.">
              <ConfirmDialog />
            </Specimen>
            <Specimen label="The same confirm inside Calm" note="The danger button of a confirm stays red there: it is the one alarm those modules have.">
              <ConfirmDialog calm />
            </Specimen>
            <Specimen label="Medium: a short form" note="First focus goes to the first field.">
              <FormDialog />
            </Specimen>
            <Specimen label="Large, with steps" note="The step sits beside the title, Back on the left. On a phone a large dialog fills the screen.">
              <StepsDialog />
            </Specimen>
          </Specimens>
        </Sample>

        <Sample
          id="tooltip"
          title="Tooltip"
          about="Names an icon button or shows a full, shortened text. It opens on hover and on keyboard focus, never on a tap, so it is never the only place for information."
        >
          <Specimen label="Point at them or Tab to them">
            <IconButton icon="refresh-cw" label="Refresh" />
            <IconButton icon="settings" label="Settings" variant="secondary" />
            <Tooltip content="Budget for the Lisbon weekend in January, with the train and two nights">
              <Button variant="ghost">
                <span className="max-w-44 truncate">Budget for the Lisbon weekend in January, with the train and two nights</span>
              </Button>
            </Tooltip>
          </Specimen>
        </Sample>

        <Sample id="spinner" title="Spinner" about="Inside a button and for a wait under a second, always beside its words. A wait over 10 seconds says how long. With reduced motion it stands still.">
          <Specimens columns={3}>
            <Specimen label="20px, beside its words">
              <span className="inline-flex items-center gap-2 text-body text-fg-2">
                <Spinner /> Loading
              </span>
            </Specimen>
            <Specimen label="16px, in small things">
              <span className="inline-flex items-center gap-1.5 text-meta text-fg-2">
                <Spinner size={16} /> Saving
              </span>
            </Specimen>
            <Specimen label="A long wait gets words">
              {/* Top-aligned, so the spinner stays by the first line when the words wrap. */}
              <span className="inline-flex items-start gap-2 text-body text-fg-2">
                <span className="mt-px shrink-0">
                  <Spinner />
                </span>
                Reading the statement, about a minute
              </span>
            </Specimen>
          </Specimens>
        </Sample>

        <Sample
          id="skeleton"
          title="Skeleton"
          about="The shape of what is coming, at the same heights, so nothing jumps. It shows after 300 ms and pulses its opacity. A refetch the person asked for keeps the old content at 60% instead."
        >
          <Specimens columns={3}>
            <Specimen label="A block, sized to fit" stack>
              <Skeleton className="h-6 w-40" />
              <Skeleton className="h-4 w-64 max-w-full" />
            </Specimen>
            <Specimen label="Rows" stack>
              <SkeletonRows count={3} />
            </Specimen>
            <Specimen label="Stats: sm, md and hero" stack>
              <SkeletonStat size="sm" />
              <SkeletonStat />
              <SkeletonStat size="hero" />
            </Specimen>
          </Specimens>
        </Sample>

        <Sample
          id="empty-state"
          title="EmptyState"
          about="Says what will show here and the one way to make it show. No illustration, one icon at most. In a section it is left-aligned; when it fills a whole page it is centred."
        >
          <Specimens columns={2}>
            <Specimen label="In a section, with an action" stack>
              <EmptyState title="No payments in December" body="Import a statement to see them here." action={<Button variant="secondary">Import statement</Button>} />
            </Specimen>
            <Specimen label="In a section, with an icon" stack>
              <EmptyState icon="moon" title="No evening plan yet" body="Plans you make in Morning show here." />
            </Specimen>
            <Specimen label="Filling a page" note="Drawn here as a picture: its title is a heading of the page." wide stack>
              <Preview>
                <EmptyState
                  size="page"
                  icon="inbox"
                  title="Nothing needs you"
                  body="Questions from agents and approvals show here."
                  action={<Button variant="secondary">Open Tasks</Button>}
                />
              </Preview>
            </Specimen>
          </Specimens>
        </Sample>

        <Sample
          id="error-state"
          title="ErrorState"
          about="Something could not load. Same place and size as what it replaces; plain words, Try again, no codes. Drawn in the neutral inks, never in red: a page that could not load is not an alarm."
        >
          <Specimens columns={2}>
            <Specimen label="In a section, with Try again" stack>
              <ErrorState title="Couldn't load payments" body="Check the connection and try again." onRetry={() => toast({ title: 'Trying again' })} />
            </Specimen>
            <Specimen label="Without a retry" stack>
              <ErrorState title="Couldn't read the file" body="It is not a bank statement." />
            </Specimen>
            <Specimen label="Filling a page" note="It takes focus only when it stands in for a page the person just opened." wide stack>
              <ErrorState size="page" title="Cannot reach the Hub" body="Check your connection, then try again." onRetry={() => toast({ title: 'Trying again' })} />
            </Specimen>
          </Specimens>
        </Sample>
      </Sheet>
    </Family>
  )
}
