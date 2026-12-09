import {
  Button,
  Cell,
  Icon,
  Money,
  Row,
  Rows,
  Sheet,
  SheetGrid,
  Sparkline,
  Stat,
  Widget,
  WidgetFrameContext,
  toast,
  usePrivateText,
  type WidgetFrame,
} from '@homehub/sdk'
import * as React from 'react'
import { Family, Sample, Specimen, Specimens } from './gallery'

/*
 * Home widgets. On Home, core draws the cell and its head (icon, title, the count and
 * aside the widget hands over); the module's panel returns a `Widget`. Here a small stand-in for core's
 * cell draws that head, so each widget looks as it does on Home.
 */

/** Core's widget cell, as Home draws it: the icon and title, then the slot where the widget's count and aside land. */
function HomeCell({ id, icon, title, state, children }: { id: string; icon: string; title: string; state: string; children: React.ReactNode }) {
  const [slot, setSlot] = React.useState<HTMLElement | null>(null)
  const frame = React.useMemo<WidgetFrame>(() => ({ headSlot: slot }), [slot])
  return (
    <Cell id={id}>
      <div className="mb-3.5 flex min-h-6 items-center gap-2">
        <span className="text-fg-3">
          <Icon name={icon} />
        </span>
        <h4 className="min-w-0 truncate text-body font-semibold text-fg">{title}</h4>
        {/* No box of its own: the count sits right after the title and the aside goes to the right. */}
        <span ref={setSlot} className="contents" />
      </div>
      <WidgetFrameContext.Provider value={frame}>{children}</WidgetFrameContext.Provider>
      <p className="mt-4 border-t border-line pt-2 text-meta text-fg-3">{state}</p>
    </Cell>
  )
}

function Subscriptions() {
  return (
    <Widget aside="3 this week" action={{ label: 'Add a subscription', onClick: () => toast({ title: 'Opens Subscriptions in Budget' }) }}>
      <Stat label="A month" value={<Money cents={6497} whole />} />
      <Rows>
        <Row title="Music family plan" description="Fri 4 Dec" value={<Money cents={1799} />} />
        <Row title="Home internet" description="Tue 15 Dec" value={<Money cents={2490} />} />
        <Row title="iCloud" description="Sat 19 Dec" value={<Money cents={299} />} />
      </Rows>
    </Widget>
  )
}

function NeedsYou() {
  return (
    <Widget count={{ value: 3, label: '3 waiting for you', tone: 'accent' }} aside="oldest 2 days">
      <Rows>
        {['Budget for the Lisbon trip', 'Gift for Ben', 'Renew the car insurance'].map((title) => (
          <Row
            key={title}
            title={title}
            action={
              <Button variant="secondary" size="sm" onClick={() => toast({ title: 'Answer sent' })}>
                Answer
              </Button>
            }
          />
        ))}
      </Rows>
    </Widget>
  )
}

function NetWorth() {
  const hide = usePrivateText()
  return (
    <Widget aside="since June">
      <div className="flex items-end justify-between gap-4">
        <Stat label="Net worth" labelHidden value={<Money cents={6940200} whole />} note={hide('Up €5,300 since June')} />
        <Sparkline className="w-28" values={[64.1, 63.8, 65.2, 66.0, 65.4, 67.9, 69.4]} label="Net worth rose since June" />
      </div>
    </Widget>
  )
}

export function WidgetsFamily() {
  return (
    <Family id="home-widgets" aside="One figure and three to five rows, or one small chart">
      <Sheet>
        <Sample
          id="widget"
          title="Widget"
          about="What a module's Home panel returns. Core draws the cell and its head; the widget hands over a count (only for things that wait for the person) and an aside, and draws loading, error and empty the same way for every module. One small secondary action at most; no tabs, no scrolling inside."
        >
          <p className="text-meta text-fg-3">The six cells below are the same Widget in each of its states, on a ruled grid as on Home.</p>
        </Sample>
        <SheetGrid columns={3}>
          <HomeCell id="widget-content" icon="repeat" title="Subscriptions" state="Content, with an aside and an action">
            <Subscriptions />
          </HomeCell>
          <HomeCell id="widget-count" icon="square-check" title="Needs you" state="With a count: three things wait for you">
            <NeedsYou />
          </HomeCell>
          <HomeCell id="widget-chart" icon="wallet" title="Net worth" state="One figure with a sparkline">
            <NetWorth />
          </HomeCell>
          <HomeCell id="widget-loading" icon="repeat" title="Subscriptions" state="Loading: a skeleton in its place">
            <Widget loading aside="3 this week" />
          </HomeCell>
          <HomeCell id="widget-error" icon="repeat" title="Subscriptions" state="Error, with Try again">
            <Widget error={{ title: "Couldn't load subscriptions", onRetry: () => toast({ title: 'Trying again' }) }} />
          </HomeCell>
          <HomeCell id="widget-empty" icon="repeat" title="Subscriptions" state="Empty, with the one way to fill it">
            <Widget empty={{ title: 'No subscriptions yet', body: 'They show here after an import.', action: { label: 'Import a statement', to: '/kit#file-field' } }} />
          </HomeCell>
        </SheetGrid>
        <Sample id="widget-alone" title="A widget rendered alone" about="In a module's own test there is no Home cell around it: the widget then prints its count and aside above its body, so a test can read them.">
          <Specimens columns={2}>
            <Specimen label="Count and aside above the body" stack>
              <NeedsYou />
            </Specimen>
          </Specimens>
        </Sample>
      </Sheet>
    </Family>
  )
}
