import { ErrorState, Page, PresentToggle, Sheet, SheetSection, formatDate, formatTime, usePageTitle } from '@homehub/sdk'
import { useEffect, useState } from 'react'
import { nameOf, useMe } from '../auth'
import { Board, SkeletonCell } from '../home/Board'
import { useHomeLayout } from '../home/layout'
import WidgetBoard, { type HomeFrameProps } from '../home/WidgetBoard'
import type { HomeWidget } from '../registry'

export function greeting(hour: number): string {
  if (hour < 5) return 'Still up'
  if (hour < 12) return 'Good morning'
  if (hour < 18) return 'Good afternoon'
  return 'Good evening'
}

/** Re-renders every 30 s so the greeting and clock stay right without polling anything. */
function useNow(): Date {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 30_000)
    return () => window.clearInterval(id)
  }, [])
  return now
}

/**
 * Home's page: the greeting as its title, today's date under it, and on the right the clock, the
 * board's own actions and the Present mode switch (last, as on every page). The board renders it,
 * so its Edit, Add widget and Done buttons sit in the header.
 */
function HomeFrame({ actions, subtitle, children }: HomeFrameProps) {
  const me = useMe()
  const now = useNow()
  usePageTitle('Home')
  const name = me.data ? nameOf(me.data) : ''
  return (
    <Page
      // `home-heading` is how specs find the page's heading.
      title={<span id="home-heading">{name ? `${greeting(now.getHours())}, ${name}` : greeting(now.getHours())}</span>}
      subtitle={subtitle ?? formatDate(now, 'weekday')}
      actions={
        <>
          {/* For the eye only: the device already tells the time, so screen readers skip it. Hidden on a phone. */}
          <span aria-hidden="true" data-testid="home-clock" className="mr-2 text-lead text-fg-3 tabular-nums max-md:hidden">
            {formatTime(now)}
          </span>
          {actions}
          <PresentToggle />
        </>
      }
    >
      {children}
    </Page>
  )
}

/** Until the layout is known: the board's shape in grey, so no other layout ever flashes by. */
const LOADING = ['wide', 'normal', 'normal', 'normal', 'normal'] as const

/**
 * The landing page. Nothing is hard-coded here: it shows the widgets this user added, in the order
 * they saved (`/api/home/layout`), out of what the installed features offer. A new user sees an
 * empty Home with one "Add widget" action. Until the layout has loaded only a skeleton is shown,
 * so no other layout ever flashes by.
 */
export default function Home({ widgets }: { widgets: HomeWidget[] }) {
  const layout = useHomeLayout()
  if (layout.isPending) {
    return (
      <HomeFrame>
        <div role="status" aria-label="Loading your Home">
          <Board cells={LOADING.map((size, i) => ({ key: String(i), size, render: (span) => <SkeletonCell span={span} /> }))} />
        </div>
      </HomeFrame>
    )
  }
  if (layout.isError) {
    return (
      <HomeFrame>
        <Sheet>
          <SheetSection>
            <ErrorState
              title="Your Home could not be loaded."
              body="Check the connection and try again."
              onRetry={() => void layout.refetch()}
            />
          </SheetSection>
        </Sheet>
      </HomeFrame>
    )
  }
  return <WidgetBoard available={widgets} layout={layout.data} Frame={HomeFrame} />
}
