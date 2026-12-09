import * as React from 'react'
import { createPortal } from 'react-dom'
import type { To } from 'react-router-dom'
import { Button } from './actions'
import { Count, type CountTone } from './data'
import { EmptyState, ErrorState, SkeletonRows, SkeletonStat } from './feedback'

/*
 * Home widgets. Core draws the cell and its head from the module's `panels` entry, so the
 * head is there before the widget's code has loaded. The module's panel returns a `Widget`, which hands
 * its count and aside to that head and draws loading, error and empty the same way for every module.
 */

/** How core's cell lets a `Widget` fill the head: the element where the count and the aside go. */
export type WidgetFrame = { headSlot: HTMLElement | null }

export const WidgetFrameContext = React.createContext<WidgetFrame | null>(null)

type WidgetLink = { label: string; to: To; onClick?: undefined } | { label: string; onClick: () => void; to?: undefined }

export type WidgetProps = {
  /** Quiet text on the right of the head: "3 this week". Never the space; core adds that. */
  aside?: React.ReactNode
  /** Beside the title, only for "this many things wait for you". 0 shows nothing. */
  count?: { value: number; label: string; tone?: CountTone }
  /** The widget's one action, small and secondary. */
  action?: WidgetLink
  /** Draws the skeleton in the space the content will take. */
  loading?: boolean
  /** Draws the error with "Try again". */
  error?: { title: string; onRetry?: () => void }
  /** Draws the empty state: what will show here and the one way to make it. */
  empty?: { title: string; body?: string; action?: WidgetLink }
  children?: React.ReactNode
} & { id?: string; [key: `data-${string}`]: string | undefined } & React.AriaAttributes

function LinkButton({ link }: { link: WidgetLink }) {
  return link.to !== undefined ? (
    <Button variant="secondary" size="sm" to={link.to}>
      {link.label}
    </Button>
  ) : (
    <Button variant="secondary" size="sm" onClick={link.onClick}>
      {link.label}
    </Button>
  )
}

/**
 * What a module's Home panel returns. At most one figure and three to five rows, or one small chart
 * with its legend. No tabs, no scrolling inside, no skeleton or error text of its own.
 */
export function Widget({ aside, count, action, loading, error, empty, children, ...hooks }: WidgetProps) {
  const frame = React.useContext(WidgetFrameContext)
  const head = (
    <>
      {count && count.value > 0 ? <Count value={count.value} label={count.label} tone={count.tone ?? 'accent'} /> : null}
      {aside ? (
        <span data-widget-aside="" className="ml-auto min-w-0 truncate text-meta text-fg-3">
          {aside}
        </span>
      ) : null}
    </>
  )
  return (
    // `aria-busy` while the skeleton stands in (the loading state); the skeleton itself is hidden from screen readers.
    <div {...hooks} data-widget="" aria-busy={(loading && !error) || undefined} className="flex min-w-0 flex-1 flex-col gap-3">
      {frame ? (
        frame.headSlot ? (
          createPortal(head, frame.headSlot)
        ) : null
      ) : count || aside ? (
        // Rendered alone (a module's own test): the head parts print above the body.
        <div className="flex items-center gap-2">{head}</div>
      ) : null}
      {error ? (
        <ErrorState title={error.title} onRetry={error.onRetry} />
      ) : loading ? (
        <>
          <SkeletonStat />
          <SkeletonRows count={3} />
        </>
      ) : empty ? (
        <EmptyState title={empty.title} body={empty.body} action={empty.action ? <LinkButton link={empty.action} /> : undefined} />
      ) : (
        children
      )}
      {action && !error && !loading && !empty ? (
        <div className="mt-auto pt-1">
          <LinkButton link={action} />
        </div>
      ) : null}
    </div>
  )
}
