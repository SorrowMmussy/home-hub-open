import * as React from 'react'
import { Link, type To } from 'react-router-dom'
import { Button, focusRingInset } from './actions'
import { cn } from './cn'
import { MetaList } from './data'
import { useIsDesktop } from './hooks'
import { Icon } from './icons'

/*
 * The split view: a list pane and a detail pane inside a sheet. From 1024 the two
 * sit side by side; under 1024 it is one pane at a time, the list and then the detail with a Back link.
 * Single-key shortcuts work only while focus is inside the split, never from `window`.
 */

type Hooks = { id?: string; [key: `data-${string}`]: string | undefined } & React.AriaAttributes

type SplitState = { selected: string | null; narrow: boolean }

const SplitContext = React.createContext<SplitState>({ selected: null, narrow: false })

/** Fields where a letter is typing, not a shortcut. A checkbox or a radio is not one of them. */
const TYPING = new Set(['text', 'search', 'email', 'url', 'tel', 'password', 'number', 'date', 'time', 'datetime-local', 'month', 'week'])

function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (target.isContentEditable || target instanceof HTMLTextAreaElement || target instanceof HTMLSelectElement) return true
  if (target instanceof HTMLInputElement) return TYPING.has(target.type)
  return ['textbox', 'searchbox', 'combobox', 'spinbutton'].includes(target.getAttribute('role') ?? '')
}

/** The items a key can move to: in the list pane and not folded away. */
function itemsOf(pane: HTMLElement | null): HTMLElement[] {
  if (!pane) return []
  return [...pane.querySelectorAll<HTMLElement>('[data-split-item]')].filter((item) => !item.closest('[hidden], [inert]'))
}

/* ---------- Split ---------- */

type SplitBack =
  /** The list has no address of its own: Back is a button that calls this, and the module clears `selected`. */
  | { onBack: () => void; backTo?: To }
  /** The list has its own address: Back is a link there. */
  | { backTo: To; onBack?: () => void }

export type SplitProps = {
  /** The list pane: `SplitItem`s, with any head, group or foot the module draws around them. */
  list: React.ReactNode
  /** The detail pane: what the selected item opens. */
  detail: React.ReactNode
  /** The `id` of the open item. Under 1024 the detail shows while it is set, so leave it empty to show the list. */
  selected?: string | null
  /** The words of the Back link that starts the detail under 1024: "All 3", "Settings". */
  backLabel?: string
} & SplitBack &
  Hooks

/**
 * A list and the detail of the item picked from it, on one sheet: the Tasks inbox, the Budget settings.
 * Put it in a `Sheet`. `J` and `K` move between items while focus is in the split and not in a field
 * (the arrows too, inside the list); `Enter` opens. For a list that opens in place, use `Rows` instead.
 */
export const Split = React.forwardRef<HTMLDivElement, SplitProps>(function Split(
  { list, detail, selected = null, backLabel = 'Back', onBack, backTo, ...hooks },
  ref,
) {
  const narrow = !useIsDesktop()
  const root = React.useRef<HTMLDivElement | null>(null)
  React.useImperativeHandle(ref, () => root.current as HTMLDivElement, [])
  const listPane = React.useRef<HTMLDivElement | null>(null)
  const detailPane = React.useRef<HTMLDivElement | null>(null)
  const back = React.useRef<HTMLButtonElement | null>(null)
  const view = narrow ? (selected !== null ? 'detail' : 'list') : 'both'
  const context = React.useMemo(() => ({ selected, narrow }), [selected, narrow])

  // Under 1024 one pane replaces the other, which takes focus with it: Back returns focus to the item
  // that was open, and an item that opens the detail hands focus to Back unless the detail took it.
  const shown = React.useRef({ view, open: selected })
  React.useEffect(() => {
    const was = shown.current
    shown.current = { view, open: selected ?? was.open }
    if (was.view === view) return
    if (view === 'list' && was.view === 'detail') {
      itemsOf(listPane.current)
        .find((item) => item.id === was.open)
        ?.focus()
    } else if (view === 'detail' && was.view === 'list' && !detailPane.current?.contains(document.activeElement)) {
      back.current?.focus()
    }
  }, [view, selected])

  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    // A portal (a dialog opened from a row) bubbles through React but is not in the split.
    if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || isTyping(e.target)) return
    if (!(e.target instanceof Node) || !root.current?.contains(e.target)) return
    const inList = Boolean(listPane.current?.contains(e.target))
    const key = e.key.toLowerCase()
    const step = key === 'j' || (inList && e.key === 'ArrowDown') ? 1 : key === 'k' || (inList && e.key === 'ArrowUp') ? -1 : 0
    if (step === 0) return
    const items = itemsOf(listPane.current)
    if (items.length === 0) return
    const at = items.findIndex((item) => item === (e.target as HTMLElement).closest('[data-split-item]'))
    const from = at >= 0 ? at : items.findIndex((item) => item.hasAttribute('aria-current'))
    const next = from < 0 ? (step > 0 ? 0 : items.length - 1) : Math.min(items.length - 1, Math.max(0, from + step))
    e.preventDefault()
    items[next]?.focus()
  }

  return (
    <SplitContext.Provider value={context}>
      <div
        ref={root}
        data-split=""
        data-view={view}
        onKeyDown={onKeyDown}
        className="grid min-w-0 grid-cols-1 lg:grid-cols-[minmax(17rem,23rem)_minmax(0,1fr)]"
        {...hooks}
      >
        {/* Every item draws a hairline above it; the pane moves up one pixel so the first line sits on
            the edge above (the sheet's border, or the line before the split) instead of doubling it. */}
        <div ref={listPane} data-split-list="" hidden={view === 'detail'} className="-mt-px min-w-0">
          {list}
        </div>
        <div ref={detailPane} data-split-detail="" hidden={view === 'list'} className="min-w-0 lg:border-l lg:border-line">
          {narrow ? (
            <div className="px-(--card-pad) pt-3">
              {/* A link with `backTo`, a button without; the icon lines up with the detail's left edge. */}
              <Button ref={back} variant="ghost" size="sm" icon="arrow-left" to={backTo} onClick={onBack} className="-ml-2.5">
                {backLabel}
              </Button>
            </div>
          ) : null}
          {detail}
        </div>
      </div>
    </SplitContext.Provider>
  )
})

/* ---------- SplitItem ---------- */

export type SplitItemProps = {
  /** Which item this is: `Split selected` names it, and it is the element's `id`. */
  id: string
  /** The item's name, in full: it wraps and is never cut. */
  title: React.ReactNode
  /** Up to two lines under the title. */
  description?: React.ReactNode
  /** The facts of one `MetaList` line: ["Family dashboard", "2 hours ago"]. */
  meta?: React.ReactNode[]
  /** At most one `Badge`, on a line of its own. */
  badge?: React.ReactNode
  /** The item has an address of its own: it is a link, and the open one is the current page. */
  to?: To
  /** Handed to the router as it is. Goes with `to`. */
  state?: unknown
  /** What picking the item does: usually the module sets `Split selected` to this item's `id`. */
  onClick?: (event: React.MouseEvent<HTMLElement>) => void
} & React.AriaAttributes & { [key: `data-${string}`]: string | undefined }

/**
 * One item of a `Split` list. It is a button, or a link with `to` when each item has an address. The
 * open item has the `accent-soft` fill, `accent-ink` title, a 3px `accent` bar on its left edge and
 * `aria-current`. Its `id`, `data-*` and `aria-*` land on that link or button.
 */
export const SplitItem = React.forwardRef<HTMLElement, SplitItemProps>(function SplitItem(
  { id, title, description, meta, badge, to, state, onClick, ...hooks },
  ref,
) {
  const { selected, narrow } = React.useContext(SplitContext)
  const current = selected === id
  const classes = cn(
    'relative flex w-full cursor-pointer items-center gap-3 border-t border-line px-(--card-pad) py-3 text-left text-body transition-colors',
    current ? 'bg-accent-soft before:absolute before:inset-y-0 before:left-0 before:w-0.75 before:bg-accent' : 'hover:bg-hover',
    'active:bg-press',
    focusRingInset,
    // One pixel further in than the kit's inset ring, so the first item's ring is whole where the
    // sheet's edge hides the item's top pixel.
    'focus-visible:-outline-offset-3',
  )
  const content = (
    <>
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className={cn('font-medium', current ? 'text-accent-ink' : 'text-fg')}>{title}</span>
        {description ? <span className="line-clamp-2 text-meta text-fg-2">{description}</span> : null}
        {meta && meta.length > 0 ? <MetaList items={meta} /> : null}
        {badge ? <span className="mt-1 flex">{badge}</span> : null}
      </span>
      {/* Under 1024 an item opens a view of its own, so it shows where it goes. */}
      {narrow ? (
        <span className="shrink-0 text-fg-3">
          <Icon name="chevron-right" size={16} />
        </span>
      ) : null}
    </>
  )
  if (to !== undefined) {
    return (
      <Link
        ref={ref as React.Ref<HTMLAnchorElement>}
        to={to}
        state={state}
        onClick={onClick}
        data-split-item=""
        className={classes}
        {...hooks}
        id={id}
        aria-current={current ? 'page' : undefined}
      >
        {content}
      </Link>
    )
  }
  return (
    <button
      ref={ref as React.Ref<HTMLButtonElement>}
      type="button"
      onClick={onClick}
      data-split-item=""
      className={classes}
      {...hooks}
      id={id}
      aria-current={current ? 'true' : undefined}
    >
      {content}
    </button>
  )
})
