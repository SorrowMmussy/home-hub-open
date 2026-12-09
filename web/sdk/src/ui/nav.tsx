import * as TabsPrimitive from '@radix-ui/react-tabs'
import * as React from 'react'
import { NavLink, type To } from 'react-router-dom'
import { focusRing } from './actions'
import { cn } from './cn'
import { Count, type CountTone } from './data'
import { Tooltip } from './feedback'
import { Icon } from './icons'
import { MARK, useStateLook, type StateName } from './states'

/*
 * Tabs and the view switch. `TabNav` is for routes, `Tabs` for panels in place; they
 * look the same: text tabs on a hairline with a 2px accent bar under the current one.
 */

/** What a tab may carry besides its label. */
export type TabExtras = {
  /** A number after the label. With no `countLabel` it is a plain total read after the name. */
  count?: number
  /** The whole phrase, read with the tab's name: "1 suggestion to review". */
  countLabel?: string
  /** `quiet` by default; `accent` when the count needs the person. */
  countTone?: CountTone
  /** Attributes for the count's element, so a test id that tests already read can stay. */
  countProps?: { [key: `data-${string}`]: string | undefined }
  /** One small state icon after the label; its words are read with the tab's name and show as its tooltip. */
  mark?: { state: StateName; label: string }
}

function TabExtra({ count, countLabel, countTone, countProps, mark }: TabExtras) {
  const look = useStateLook()
  const state = mark ? look.state(mark.state) : null
  // The spaces keep the parts of the tab's name apart ("Payments 9", not "Payments9"); a flex row drops them from sight.
  return (
    <>
      {count !== undefined ? (
        <>
          {' '}
          <Count value={count} label={countLabel} tone={countTone ?? 'quiet'} {...countProps} />
        </>
      ) : null}
      {mark && state ? (
        <>
          {' '}
          <Tooltip content={mark.label}>
            <span className={cn('inline-flex', MARK[state.tone])}>
              <Icon name={state.icon} size={16} />
              <span className="sr-only">{mark.label}</span>
            </span>
          </Tooltip>
        </>
      ) : null}
    </>
  )
}

const tabRow = 'flex gap-6 border-b border-line'
const tabItem = cn(
  '-mb-px inline-flex h-10 shrink-0 cursor-pointer items-center gap-1.5 border-b-2 border-transparent font-medium whitespace-nowrap text-fg-2 touch:h-11',
  'rounded-t-sm transition-colors hover:text-fg',
  // A tab that cannot be opened now: dimmed, no hover, no pointer (the states table).
  'disabled:cursor-default disabled:opacity-50 disabled:hover:text-fg-2',
  focusRing,
)

/**
 * A row that may scroll sideways on a phone: no scrollbar, a 24px fade on the side that
 * has more, and the current item scrolled into view on load.
 */
function ScrollRow({ className, children, current }: { className?: string; children: React.ReactNode; current: string }) {
  const ref = React.useRef<HTMLDivElement | null>(null)
  const [more, setMore] = React.useState({ left: false, right: false })
  const measure = React.useCallback(() => {
    const el = ref.current
    if (!el) return
    const left = el.scrollLeft > 1
    const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 1
    setMore((was) => (was.left === left && was.right === right ? was : { left, right }))
  }, [])
  React.useEffect(() => {
    const el = ref.current
    if (!el) return
    const item = el.querySelector<HTMLElement>(current)
    if (item && el.scrollWidth > el.clientWidth) el.scrollLeft = Math.max(0, item.offsetLeft - 24)
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => observer.disconnect()
  }, [current, measure])
  return (
    <div
      ref={ref}
      onScroll={measure}
      className={cn(
        'overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden',
        more.left && more.right && 'mask-x-from-[calc(100%-1.5rem)]',
        more.left && !more.right && 'mask-l-from-[calc(100%-1.5rem)]',
        !more.left && more.right && 'mask-r-from-[calc(100%-1.5rem)]',
        className,
      )}
    >
      {children}
    </div>
  )
}

export type TabNavItem = TabExtras & {
  to: To
  label: React.ReactNode
  /** Current only on exactly this address (the module's first tab). */
  end?: boolean
} & { [key: `data-${string}`]: string | undefined }

/** `id`, `data-*` and `aria-*` for a root element ("Hooks pass through"). */
type Hooks = { id?: string; [key: `data-${string}`]: string | undefined } & React.AriaAttributes

/** The tabs of a module's pages: a `nav` with that name and links with `aria-current="page"`. */
export function TabNav({ label, items, ...props }: { label: string; items: TabNavItem[] } & Hooks) {
  return (
    <nav aria-label={label} {...props}>
      <ScrollRow current='[aria-current="page"]'>
        <div className={cn(tabRow, 'w-max min-w-full')}>
          {items.map(({ to, label: text, end, count, countLabel, countTone, countProps, mark, ...hooks }, i) => (
            <NavLink
              key={i}
              to={to}
              end={end}
              className={({ isActive }) => cn(tabItem, isActive && 'border-accent text-fg')}
              {...hooks}
            >
              {text}
              <TabExtra count={count} countLabel={countLabel} countTone={countTone} countProps={countProps} mark={mark} />
            </NavLink>
          ))}
        </div>
      </ScrollRow>
    </nav>
  )
}

/* ---------- Tabs (panels in place) ---------- */

/** Panels in place. May be driven by a URL parameter (`value`, `onValueChange`). */
export const Tabs = TabsPrimitive.Root

export function TabsList({ className, ...props }: React.ComponentPropsWithoutRef<typeof TabsPrimitive.List>) {
  return (
    <ScrollRow current='[data-state="active"]'>
      <TabsPrimitive.List className={cn(tabRow, 'w-max min-w-full', className)} {...props} />
    </ScrollRow>
  )
}

export function TabsTrigger({
  className,
  children,
  count,
  countLabel,
  countTone,
  countProps,
  mark,
  ...props
}: React.ComponentPropsWithoutRef<typeof TabsPrimitive.Trigger> & TabExtras) {
  return (
    <TabsPrimitive.Trigger className={cn(tabItem, 'data-[state=active]:border-accent data-[state=active]:text-fg', className)} {...props}>
      {children}
      <TabExtra count={count} countLabel={countLabel} countTone={countTone} countProps={countProps} mark={mark} />
    </TabsPrimitive.Trigger>
  )
}

export function TabsContent({ className, ...props }: React.ComponentPropsWithoutRef<typeof TabsPrimitive.Content>) {
  return <TabsPrimitive.Content className={cn('mt-4 rounded-sm', focusRing, className)} {...props} />
}

/* ---------- Segmented ---------- */

export type SegmentedOption<T extends string = string> = {
  value: T
  label: React.ReactNode
  /** A plain total after the label ("Needs a category 9"). */
  count?: number
  /** The whole phrase read in place of the number: "9 to check". */
  countLabel?: string
  disabled?: boolean
}

export type SegmentedProps<T extends string = string> = {
  /** Names the group for screen readers. Not drawn. */
  label: string
  value: T
  onValueChange: (value: T) => void
  options: SegmentedOption<T>[]
  className?: string
} & Hooks

/**
 * A switch between 2 to 4 views of the same data: a radiogroup where the arrow keys move and pick.
 * The chosen one is a `surface` box with a border (a shape, not only a shade). An answer in a form is a
 * `RadioGroup` or a `ChipGroup type="single"` instead.
 */
export function Segmented<T extends string = string>({ label, value, onValueChange, options, className, ...props }: SegmentedProps<T>) {
  const ref = React.useRef<HTMLDivElement | null>(null)
  // One tab stop: the chosen option, or the first usable one when none is chosen, so the group is never skipped.
  const stop = options.find((o) => o.value === value && !o.disabled)?.value ?? options.find((o) => !o.disabled)?.value
  const onKeyDown = (e: React.KeyboardEvent) => {
    const step = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0
    if (!step) return
    const usable = options.filter((o) => !o.disabled)
    const at = usable.findIndex((o) => o.value === value)
    const next = usable[(at + step + usable.length) % usable.length]
    if (!next) return
    e.preventDefault()
    onValueChange(next.value)
    const buttons = [...(ref.current?.querySelectorAll<HTMLElement>('[role="radio"]') ?? [])]
    buttons.find((button) => button.dataset.value === next.value)?.focus()
  }
  return (
    <div
      ref={ref}
      role="radiogroup"
      aria-label={label}
      onKeyDown={onKeyDown}
      className={cn('inline-flex max-w-full gap-0.5 rounded-lg border border-line bg-surface-2 p-0.5', className)}
      {...props}
    >
      {options.map((option) => {
        const on = option.value === value
        return (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={on}
            data-value={option.value}
            // Drawn inside the track's padding; on touch its hit area fills the 44px track.
            data-hit-area=""
            disabled={option.disabled}
            tabIndex={option.value === stop ? 0 : -1}
            onClick={() => onValueChange(option.value)}
            className={cn(
              'relative inline-flex h-[calc(var(--control-h)-6px)] min-w-0 cursor-pointer items-center justify-center gap-1.5 rounded-md border border-transparent px-3 text-meta font-medium whitespace-nowrap text-fg-2 touch:min-w-11',
              "touch:after:absolute touch:after:inset-x-0 touch:after:-inset-y-0.75 touch:after:content-['']",
              'transition-colors hover:text-fg disabled:cursor-default disabled:opacity-50',
              on && 'border-line-strong bg-surface text-fg',
              focusRing,
            )}
          >
            {option.label}
            {option.count !== undefined ? (
              <>
                {' '}
                {/* `aria-label` needs a role to count: a bare span's label is ignored by screen readers. */}
                <span className="tabular-nums text-fg-3" {...(option.countLabel ? { role: 'img', 'aria-label': option.countLabel } : null)}>
                  {option.count}
                </span>
              </>
            ) : null}
          </button>
        )
      })}
    </div>
  )
}
