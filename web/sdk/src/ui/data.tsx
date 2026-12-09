import * as React from 'react'
import { Link, type To } from 'react-router-dom'
import { usePresentMode } from '../present'
import { Button, focusRing, focusRingInset, touchHitArea } from './actions'
import { cn } from './cn'
import { useCalm } from './context'
import { toast } from './feedback'
import { Field, fieldProps, inputBox, useField, type FieldTexts } from './field'
import { formatCents, formatMoney, type MoneyOptions } from './format'
import { Icon } from './icons'
import { Mask } from './spoiler'
import { FILL, INK, SOFT, useStateLook, type StateName, type Tone } from './states'

/*
 * Text and data: how the Hub writes a number, a state, a list and a fact.
 * `Kbd` and `Code` here are the only monospace in the Hub.
 */

/* ---------- Present mode: Private, Money ---------- */

const MASK = '••••'
const INTERACTIVE =
  'a, button, summary, label, [role="button"], [role="link"], [role="tab"], [role="radio"], [role="option"], [role="menuitem"], [data-clickable]'

/**
 * For a string that holds something private (an accessible name, a `valueText`, a sentence in a toast):
 * `const hide = usePrivateText()`, then `hide('€1,284 of €2,985')` gives the text, or the mask while
 * Present mode is on.
 */
export function usePrivateText(): (text: string) => string {
  const present = usePresentMode()
  return React.useCallback((text: string) => (present.on ? MASK : text), [present.on])
}

/**
 * Inside it a hidden value is never a button that shows it: for content only screen readers get (a
 * chart's table twin), where a button would be a tab stop nobody can see. Kit-internal.
 */
export const NoRevealContext = React.createContext(false)

export type PrivateProps = {
  /** Lets a press show this one value for about 3 seconds. */
  reveal?: boolean
  className?: string
  children: React.ReactNode
} & { [key: `data-${string}`]: string | undefined }

/**
 * Anything Present mode must hide. While the mode is on it draws the mask (four dots, with moving dots
 * over them in a browser; still with reduced motion) and leaves the value out of the page altogether:
 * not in text, not in a `title`, not in a name. Inside a link, a button or a clickable row the mask is
 * plain text, because a button cannot sit inside another.
 */
export function Private(props: PrivateProps) {
  // The mode is read here and the state lives below: React 18 loses the next store change of a component
  // that reads the store and also sets state during render, and the value then stayed in the page.
  return <PrivateValue {...props} on={usePresentMode().on} />
}

function PrivateValue({ on, reveal: asked, className, children, ...props }: PrivateProps & { on: boolean }) {
  const plain = React.useContext(NoRevealContext)
  const reveal = asked && !plain
  const [shown, setShown] = React.useState(false)
  const [nested, setNested] = React.useState(true)
  // Turning the mode off forgets a value that was being shown, so the next time everything is hidden again.
  if (!on && shown) setShown(false)
  const masked = on && !shown
  // Values fade in when the mode turns off (and when one is shown), never when a page opens.
  const [was, setWas] = React.useState(masked)
  const [fade, setFade] = React.useState(false)
  if (was !== masked) {
    setWas(masked)
    setFade(was && !masked)
  }

  // A button cannot sit inside a link or another button: look where the mask landed, once it is in the page.
  const measure = React.useCallback((node: HTMLElement | null) => {
    if (node) setNested(Boolean(node.parentElement?.closest(INTERACTIVE)))
  }, [])
  React.useEffect(() => {
    if (!shown) return
    const timer = setTimeout(() => setShown(false), 3000)
    return () => clearTimeout(timer)
  }, [shown])

  if (!masked) {
    return (
      <span className={cn(fade && 'animate-fade-in [animation-duration:var(--dur-3)]', className)} {...props}>
        {children}
      </span>
    )
  }
  const mask = (
    <>
      <Mask />
      <span className="sr-only">Hidden</span>
    </>
  )
  if (reveal && !nested) {
    return (
      <button
        type="button"
        data-masked=""
        title="Show for 3 seconds"
        onClick={(e) => {
          // A tap shows this one amount and does not reach the row around it.
          e.preventDefault()
          e.stopPropagation()
          setShown(true)
        }}
        className={cn('cursor-pointer rounded-sm text-fg-3 hover:text-fg-2', focusRing, className)}
        {...props}
      >
        {mask}
      </button>
    )
  }
  return (
    <span ref={reveal ? measure : undefined} data-masked="" className={cn('text-fg-3', className)} {...props}>
      {mask}
    </span>
  )
}

export type MoneyProps = MoneyOptions & {
  /** Whole minor units (what Budget and Accounting store). Pass this or `amount`, never both. */
  cents?: number
  /** Major units (what Trading and Fitness hold). */
  amount?: number
  className?: string
} & { [key: `data-${string}`]: string | undefined }

/**
 * The one way the Hub writes money: "€1,284.50", `whole` "€1,285", `sign="always"` "+€2,116".
 * It is hidden in Present mode, and a press shows it for about 3 seconds.
 */
export function Money({ cents, amount, currency, whole, sign, symbol, digits, className, ...props }: MoneyProps) {
  const options = { currency, whole, sign, symbol, digits }
  const text = cents !== undefined ? formatCents(cents, options) : formatMoney(amount ?? 0, options)
  return (
    <Private reveal className={className} {...props}>
      {text}
    </Private>
  )
}

/* ---------- Stat, Delta ---------- */

export type StatProps = Omit<React.HTMLAttributes<HTMLDivElement>, 'title'> & {
  /** What the number is: "Income". */
  label: React.ReactNode
  /** The number: a `Money`, a `Private` or plain text. */
  value: React.ReactNode
  /** One quiet line under the value. */
  note?: React.ReactNode
  /** `hero` is the one big number of a page; `md` a widget's main number; `sm` a small one in a row of stats. */
  size?: 'sm' | 'md' | 'hero'
  /** Colours the value with the tone's ink. It needs a word or a sign too ("+€2,116"). */
  tone?: 'neutral' | 'in' | 'out' | 'warn'
  /** Keeps the label for screen readers and draws none (the cell's own title already says it). */
  labelHidden?: boolean
}

const statSizes = { sm: 'text-heading proportional-nums', md: 'text-figure', hero: 'text-display' }

/** A label above and its number below. */
export const Stat = React.forwardRef<HTMLDivElement, StatProps>(function Stat(
  { label, value, note, size = 'md', tone = 'neutral', labelHidden, className, ...props },
  ref,
) {
  const look = useStateLook()
  return (
    <div ref={ref} data-stat="" className={cn('min-w-0', className)} {...props}>
      <p className={cn('text-meta font-medium text-fg-2', labelHidden && 'sr-only')}>{label}</p>
      <p className={cn('mt-0.5', statSizes[size], tone === 'neutral' ? 'text-fg' : INK[look.tone(tone)])}>{value}</p>
      {note ? <div className="mt-1 text-meta text-fg-2">{note}</div> : null}
    </div>
  )
})

const deltaIcons = { up: 'trending-up', down: 'trending-down', flat: 'minus' }

/**
 * A change in words with an icon, never an arrow character and never a bare percentage. The tone says
 * good or bad, the direction says up or down; they are independent (spending going down is good).
 */
export function Delta({
  direction,
  tone = 'neutral',
  className,
  children,
  ...props
}: Omit<React.HTMLAttributes<HTMLSpanElement>, 'children'> & {
  direction: 'up' | 'down' | 'flat'
  tone?: 'neutral' | 'in' | 'out' | 'warn'
  children: React.ReactNode
}) {
  const look = useStateLook()
  return (
    <span
      data-direction={direction}
      className={cn('font-medium whitespace-nowrap', tone === 'neutral' ? 'text-fg' : INK[look.tone(tone)], className)}
      {...props}
    >
      <span className={cn('mr-1 inline-block align-[-0.1875em]', tone === 'neutral' && 'text-fg-2')}>
        <Icon name={deltaIcons[direction]} size={16} />
      </span>
      {children}
    </span>
  )
}

/* ---------- MetaList, Facts ---------- */

/**
 * Several short facts on one line, split by space and a hairline, never by a dot character.
 * At most four; a sentence is written as a sentence.
 */
export function MetaList({ items, className, ...props }: { items: React.ReactNode[]; className?: string } & React.HTMLAttributes<HTMLUListElement>) {
  const shown = items.filter((item) => item !== null && item !== undefined && item !== false && item !== '')
  if (shown.length === 0) return null
  return (
    // The negative margin plus the clip hides the rule of whichever item starts a line.
    <ul
      className={cn('-ml-[calc(0.625rem+1px)] flex flex-wrap gap-y-0.5 text-meta text-fg-3 [clip-path:inset(0_0_0_calc(0.625rem+1px))]', className)}
      {...props}
    >
      {shown.map((item, i) => (
        <li key={i} className="border-l border-line px-2.5">
          {item}
        </li>
      ))}
    </ul>
  )
}

export type Fact = { label: React.ReactNode; value?: React.ReactNode }

/** The details of one thing as label and value pairs. A missing value reads "Not set". */
export function Facts({ items, columns = 1, className, ...props }: { items: Fact[]; columns?: 1 | 2; className?: string } & React.HTMLAttributes<HTMLDListElement>) {
  return (
    <dl className={cn(columns === 2 ? 'grid grid-cols-2 gap-x-6 gap-y-3' : 'flex flex-col gap-2', className)} {...props}>
      {items.map((fact, i) => {
        const missing = fact.value === null || fact.value === undefined || fact.value === ''
        return (
          <div key={i} className={cn('min-w-0', columns === 1 && 'md:grid md:grid-cols-[minmax(7rem,2fr)_5fr] md:items-baseline md:gap-4')}>
            <dt className="text-meta text-fg-2">{fact.label}</dt>
            <dd className={cn('text-body tabular-nums', missing ? 'text-fg-3' : 'text-fg')}>{missing ? 'Not set' : fact.value}</dd>
          </div>
        )
      })}
    </dl>
  )
}

/* ---------- Rows ---------- */

const RowsSizeContext = React.createContext<'md' | 'lg'>('md')

/** A list of rows with a hairline between them and none after the last. `lg` draws 64px rows for lists used on the move. */
export const Rows = React.forwardRef<HTMLUListElement, React.HTMLAttributes<HTMLUListElement> & { size?: 'md' | 'lg' }>(function Rows(
  { size = 'md', className, ...props },
  ref,
) {
  return (
    <RowsSizeContext.Provider value={size}>
      <ul ref={ref} className={cn('flex flex-col divide-y divide-line', className)} {...props} />
    </RowsSizeContext.Provider>
  )
})

export type RowProps = {
  /** An icon, a thumbnail, or a `Checkbox` or `Switch` that the title labels. */
  leading?: React.ReactNode
  title: React.ReactNode
  /** One quiet line under the title. */
  description?: React.ReactNode
  /** Right-aligned and tabular. It never wraps or shortens. */
  value?: React.ReactNode
  /** A second line under the row's content: a short note or a `MetaList`. */
  below?: React.ReactNode
  /** The row navigates: it is a link with a chevron at its end. */
  href?: string
  /** Handed to the router as it is. Goes with `href`. */
  state?: unknown
  /** With `href`: opens a new tab and shows the external icon instead of the chevron. */
  external?: boolean
  /** The row opens something in place: it is a button with the same chevron. */
  onClick?: () => void
  /** The row carries its own controls: one or two small ones on the right. The row itself is then not clickable. */
  action?: React.ReactNode
  /** On a row with its own controls: makes the title a link. */
  titleHref?: string
  titleState?: unknown
  className?: string
} & React.AriaAttributes & { id?: string; [key: `data-${string}`]: string | undefined }

/**
 * One row of a list. It does one of three things: it navigates (`href`), it opens something in place
 * (`onClick`), or it carries its own controls (`action`, a `Checkbox` in `leading`). A clickable row
 * holds text only. Hooks land on its link or button, or on its `li` when it carries controls.
 */
export const Row = React.forwardRef<HTMLLIElement, RowProps>(function Row(
  { leading, title, description, value, below, href, state, external, onClick, action, titleHref, titleState, className, ...hooks },
  ref,
) {
  const size = React.useContext(RowsSizeContext)
  const height = size === 'lg' ? 'min-h-16' : 'min-h-(--row-h)'
  const isControl = React.isValidElement(leading) && Boolean((leading.type as { hubRowControl?: boolean }).hubRowControl)

  const text = (
    <span className="min-w-0 flex-1">
      <span className="block font-medium text-fg">
        {titleHref !== undefined ? (
          // A link of its own beside the row's controls: 24 high with a mouse, a 44px hit area on touch.
          <Link
            to={titleHref}
            state={titleState}
            data-hit-area=""
            className={cn('inline-flex min-h-6 items-center rounded-sm underline-offset-3 hover:underline', touchHitArea, focusRing)}
          >
            {title}
          </Link>
        ) : (
          title
        )}
      </span>
      {description ? <span className="block text-meta text-fg-3">{description}</span> : null}
      {below ? <span className="mt-1 block text-meta text-fg-3">{below}</span> : null}
    </span>
  )
  const lead = leading && !isControl ? <span className="shrink-0 text-fg-3">{leading}</span> : leading
  const amount = value !== undefined && value !== null ? <span className="ml-auto shrink-0 pl-2 font-medium whitespace-nowrap tabular-nums text-fg">{value}</span> : null

  if (href !== undefined || onClick) {
    const clickable = cn(
      'flex items-center gap-3 py-2 text-left text-body',
      height,
      // The hover layer reaches a little past the text, and the ring is drawn inside. An action sits beside
      // the link, never in it: a button cannot live inside a link.
      'cursor-pointer rounded-lg px-2 transition-colors hover:bg-hover active:bg-press',
      action ? '-ml-2 min-w-0 flex-1' : '-mx-2 w-[calc(100%+1rem)]',
      focusRingInset,
    )
    const end = (
      <span className="shrink-0 text-fg-3">
        <Icon name={external ? 'external-link' : 'chevron-right'} size={16} />
        {external ? <span className="sr-only">(opens in a new tab)</span> : null}
      </span>
    )
    const inner = (
      <>
        {lead}
        {text}
        {amount}
        {/* A text node of its own, so the name reads "Docs (opens in a new tab)"; the flex row drops it from sight. */}{' '}
        {end}
      </>
    )
    return (
      <li ref={ref} className={cn(action && 'flex items-center gap-2', className)}>
        {href === undefined ? (
          <button type="button" onClick={onClick} className={clickable} {...hooks}>
            {inner}
          </button>
        ) : external || /^[a-z][a-z0-9+.-]*:/i.test(href) ? (
          <a href={href} className={clickable} {...(external ? { target: '_blank', rel: 'noreferrer' } : null)} {...hooks}>
            {inner}
          </a>
        ) : (
          <Link to={href as To} state={state} className={clickable} {...hooks}>
            {inner}
          </Link>
        )}
        {action ? <span className="flex shrink-0 items-center gap-2">{action}</span> : null}
      </li>
    )
  }

  const main = (
    <>
      {lead}
      {text}
      {amount}
    </>
  )
  return (
    <li ref={ref} className={cn('flex items-center gap-3 py-2 text-body', height, className)} {...hooks}>
      {isControl ? (
        // The whole row except its action is the control's label, so a tap anywhere on it ticks.
        <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-3 self-stretch">{main}</label>
      ) : (
        main
      )}
      {action ? <span className="flex shrink-0 items-center gap-2">{action}</span> : null}
    </li>
  )
})

/* ---------- Badge, Count, StatusDot ---------- */

export type BadgeProps = React.HTMLAttributes<HTMLSpanElement> & {
  /** The badge says a state: the kit picks the icon and the colour, the same in every module. */
  state?: StateName
  /** The badge is only a label: `neutral` (the default) or `accent`. `in`, `warn` and `out` stay for old code. */
  tone?: Tone
  /** One plain icon for a label ("Only you can do this" with `user`). Never a state icon. */
  icon?: string
}

/** A 22px label, always a word. */
export const Badge = React.forwardRef<HTMLSpanElement, BadgeProps>(function Badge({ state, tone = 'neutral', icon, className, children, ...props }, ref) {
  const look = useStateLook()
  const drawn = state ? look.state(state) : { icon, tone: look.tone(tone) }
  return (
    <span
      ref={ref}
      data-state={state}
      data-tone={state ? undefined : tone}
      className={cn(
        'inline-flex h-5.5 shrink-0 items-center gap-1 rounded-md px-2 text-micro font-semibold whitespace-nowrap',
        SOFT[drawn.tone],
        INK[drawn.tone],
        className,
      )}
      {...props}
    >
      {drawn.icon ? <Icon name={drawn.icon} size={16} /> : null}
      {children}
    </span>
  )
})

export type CountTone = 'quiet' | 'accent' | 'out'

export type CountProps = Omit<React.HTMLAttributes<HTMLSpanElement>, 'children'> & {
  value: number
  /** The whole phrase for screen readers: "3 waiting for you". A count that calls for the person always has one. */
  label?: string
  /** `quiet` (the default) is a plain total; `accent` waits for the person; `out` is down or failed. */
  tone?: CountTone
}

const countTones: Record<CountTone, string> = {
  quiet: 'bg-surface-2 text-fg-2',
  accent: 'bg-accent text-accent-fg',
  out: 'bg-out text-out-fg',
}

/** A 20px pill with a number. Above 99 it shows "99+" and the label keeps the real number. */
export const Count = React.forwardRef<HTMLSpanElement, CountProps>(function Count({ value, label, tone = 'quiet', className, ...props }, ref) {
  // Inside `Calm` nothing is red: a count of things that failed takes the warning colours there.
  const calm = useCalm()
  return (
    <span
      ref={ref}
      data-count=""
      data-tone={tone}
      {...(label ? { role: 'img', 'aria-label': label } : null)}
      className={cn(
        'inline-grid h-5 min-w-5 shrink-0 place-items-center rounded-full px-1.5 text-micro font-semibold tabular-nums',
        calm && tone === 'out' ? 'bg-warn-soft text-warn-ink' : countTones[tone],
        className,
      )}
      {...props}
    >
      {value > 99 ? '99+' : value}
    </span>
  )
})

/** A dot and its words. The dot is never alone. */
export function StatusDot({
  tone = 'neutral',
  className,
  children,
  ...props
}: React.HTMLAttributes<HTMLSpanElement> & { tone?: Tone | 'info' }) {
  const look = useStateLook()
  const drawn = look.tone(tone === 'info' ? 'accent' : tone)
  return (
    <span data-tone={tone} className={cn('inline-flex items-start gap-2 text-body', className)} {...props}>
      <span className={cn('mt-1.75 size-2 shrink-0 rounded-full', FILL[drawn])} />
      <span className="min-w-0">{children}</span>
    </span>
  )
}

/* ---------- Meter ---------- */

export type MeterProps = Omit<React.HTMLAttributes<HTMLDivElement>, 'children'> & {
  /** The meter's name: "Plan". Visible unless `labelHidden`. */
  label: React.ReactNode
  value: number
  max: number
  /** What the bar says in words: "€1,284 of €2,985". Goes through `usePrivateText()` when it holds an amount. */
  valueText?: string
  /** `accent` (the default) or `neutral`; `in`, `warn` and `out` come with a word (`aside`). */
  tone?: Tone
  /** A 4px bar. */
  thin?: boolean
  /** A node right after the value text, such as a state badge. */
  aside?: React.ReactNode
  /** One quiet line under the bar. */
  note?: React.ReactNode
  /** A tick on the bar, in the same unit as `value`. */
  target?: number
  /** In Present mode the fill is not drawn. */
  private?: boolean
  /** A `Stat` right above already shows the label: keep the name for screen readers only. */
  labelHidden?: boolean
  /** That `Stat` shows the same value too: draw only the bar. */
  valueHidden?: boolean
}

/** A bar that shows how much of something is used: 8px on a `track`, square at the start, 4px at the data end. */
export const Meter = React.forwardRef<HTMLDivElement, MeterProps>(function Meter(
  { label, value, max, valueText, tone = 'accent', thin, aside, note, target, private: isPrivate, labelHidden, valueHidden, className, ...props },
  ref,
) {
  const present = usePresentMode()
  const look = useStateLook()
  const labelId = React.useId()
  const hidden = Boolean(isPrivate) && present.on
  const share = max > 0 ? Math.min(Math.max(value / max, 0), 1) : 0
  const at = target !== undefined && max > 0 ? Math.min(Math.max(target / max, 0), 1) : null
  const showText = valueText !== undefined && !valueHidden
  return (
    <div ref={ref} data-meter="" className={cn('min-w-0', className)} {...props}>
      <div className={cn('mb-1.5 flex items-baseline gap-2 text-meta', labelHidden && !showText && !aside && 'sr-only')}>
        <span id={labelId} className={cn('font-medium text-fg', labelHidden && 'sr-only')}>
          {label}
        </span>
        {showText ? (
          // A private meter never prints its words in Present mode, even if the module forgot `usePrivateText()`.
          <span className={cn('tabular-nums text-fg-2', !labelHidden && 'ml-auto')}>{isPrivate ? <Private>{valueText}</Private> : valueText}</span>
        ) : null}
        {aside ? <span className={cn(!showText && !labelHidden && 'ml-auto')}>{aside}</span> : null}
      </div>
      <div
        role="meter"
        aria-labelledby={labelId}
        aria-valuemin={0}
        aria-valuemax={hidden ? 1 : max}
        aria-valuenow={hidden ? 0 : value}
        aria-valuetext={hidden ? 'Hidden' : valueText}
        className={cn('relative rounded-sm bg-track', thin ? 'h-1' : 'h-2')}
      >
        {hidden ? null : (
          <span className={cn('block h-full rounded-r-sm', FILL[look.tone(tone)])} style={{ width: `${share * 100}%` }} />
        )}
        {at !== null && !hidden ? <span data-target="" className="absolute -inset-y-0.5 w-0.5 bg-fg" style={{ left: `${at * 100}%` }} /> : null}
      </div>
      {note ? <p className="mt-1.5 text-meta text-fg-3">{note}</p> : null}
    </div>
  )
})

/* ---------- Disclosure ---------- */

export type DisclosureProps = {
  title: React.ReactNode
  leading?: React.ReactNode
  /** One line while closed (it shortens); in full when open. */
  description?: React.ReactNode
  value?: React.ReactNode
  below?: React.ReactNode
  /** How many things are folded away: a quiet total after the title. */
  count?: number
  /** The words for the count when the number needs them. */
  countLabel?: string
  /** Quiet text on the title's line. */
  aside?: React.ReactNode
  /** One small control on the right, drawn beside the opening button, not inside it. */
  action?: React.ReactNode
  /** Attributes for the opening button itself (an `id` that a link jumps to). */
  buttonProps?: React.ButtonHTMLAttributes<HTMLButtonElement> & { [key: `data-${string}`]: string | undefined }
  /** Open it from code. With none it keeps its own state. */
  open?: boolean
  onOpenChange?: (open: boolean) => void
  defaultOpen?: boolean
  className?: string
  children: React.ReactNode
} & { [key: `data-${string}`]: string | undefined }

/** A row with a chevron that opens in place, for things most people skip. Closed content is not in the page. */
export function Disclosure({
  title,
  leading,
  description,
  value,
  below,
  count,
  countLabel,
  aside,
  action,
  buttonProps,
  open: controlled,
  onOpenChange,
  defaultOpen = false,
  className,
  children,
  ...props
}: DisclosureProps) {
  const [own, setOwn] = React.useState(defaultOpen)
  const open = controlled ?? own
  const panelId = React.useId()
  const toggle = () => {
    setOwn(!open)
    onOpenChange?.(!open)
  }
  return (
    <div data-disclosure="" data-open={open ? '' : undefined} className={className} {...props}>
      <div className="flex items-center gap-2">
        <button
          {...buttonProps}
          // `buttonProps` adds hooks; it cannot take the toggle or the open state away from the button.
          type="button"
          aria-expanded={open}
          aria-controls={open ? panelId : undefined}
          onClick={(e) => {
            buttonProps?.onClick?.(e)
            toggle()
          }}
          className={cn(
            '-mx-2 flex min-h-(--row-h) min-w-0 flex-1 cursor-pointer items-center gap-3 rounded-lg px-2 py-2 text-left text-body transition-colors hover:bg-hover active:bg-press',
            focusRingInset,
            buttonProps?.className,
          )}
        >
          <span className={cn('shrink-0 text-fg-3 transition-transform duration-(--dur-2)', open && 'rotate-90')}>
            <Icon name="chevron-right" size={16} />
          </span>
          {leading ? <span className="shrink-0 text-fg-3">{leading}</span> : null}
          <span className="min-w-0 flex-1">
            <span className="flex items-baseline gap-2">
              <span className="font-medium text-fg">{title}</span>
              {count !== undefined ? (
                <span className="text-meta tabular-nums text-fg-3" {...(countLabel ? { role: 'img', 'aria-label': countLabel } : null)}>
                  {count}
                </span>
              ) : null}
              {aside ? <span className="text-meta text-fg-3">{aside}</span> : null}
            </span>
            {description ? <span className={cn('block text-meta text-fg-3', !open && 'truncate')}>{description}</span> : null}
            {below ? <span className="mt-1 block text-meta text-fg-3">{below}</span> : null}
          </span>
          {value !== undefined && value !== null ? <span className="ml-auto shrink-0 font-medium whitespace-nowrap tabular-nums text-fg">{value}</span> : null}
        </button>
        {action ? <span className="flex shrink-0 items-center">{action}</span> : null}
      </div>
      {open ? (
        <div id={panelId} className="grid animate-open">
          <div className="min-h-0 overflow-hidden pt-1 pb-3 pl-7">{children}</div>
        </div>
      ) : null}
    </div>
  )
}

/* ---------- Kbd, Code, CopyField ---------- */

/** A shortcut hint. Not drawn on touch, where there is no keyboard. */
export function Kbd({ className, ...props }: React.HTMLAttributes<HTMLElement>) {
  return (
    <kbd
      className={cn(
        'inline-grid h-5.5 min-w-5.5 shrink-0 place-items-center rounded-sm border border-line-strong bg-surface px-1 font-mono text-micro font-semibold text-fg-2 touch:hidden',
        className,
      )}
      {...props}
    />
  )
}

/** A command, a file name or an id the person may need to type. Never for numbers, labels or status. */
export function Code({ className, ...props }: React.HTMLAttributes<HTMLElement>) {
  return <code className={cn('rounded-sm bg-surface-2 px-1 py-0.5 font-mono text-meta text-fg', className)} {...props} />
}

export type CopyFieldProps = FieldTexts & {
  /** The value the person copies. */
  value: string
  /** A read-only `textarea` that shows a long value in full, breaking anywhere. */
  multiline?: boolean
  /** What the toast says. "Copied" by default. */
  copiedLabel?: string
  id?: string
  className?: string
} & { [key: `data-${string}`]: string | undefined }

/** A read-only value with a "Copy" button. The value sits in a real input named by the label. */
export function CopyField({ label, hint, error, optional, labelHidden, value, multiline, copiedLabel = 'Copied', id, className, ...props }: CopyFieldProps) {
  return (
    <Field label={label} hint={hint} error={error} optional={optional} labelHidden={labelHidden} id={id} className={className}>
      <CopyBox value={value} multiline={multiline} copiedLabel={copiedLabel} hooks={props} />
    </Field>
  )
}

function CopyBox({ value, multiline, copiedLabel, hooks }: { value: string; multiline?: boolean; copiedLabel: string; hooks: object }) {
  const field = useField()
  const calm = useCalm()
  const ref = React.useRef<HTMLInputElement & HTMLTextAreaElement>(null)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value)
    } catch {
      // No clipboard permission: select the value, so Ctrl+C still works.
      ref.current?.select()
      return
    }
    toast(copiedLabel)
  }
  const box = cn(inputBox(calm), 'min-w-0 flex-1 font-mono text-meta touch:text-meta')
  const wiring = fieldProps(field, {})
  return (
    <div className={cn('flex gap-2', multiline ? 'items-start' : 'items-center')}>
      {multiline ? (
        <textarea ref={ref} readOnly value={value} rows={3} className={cn(box, 'h-auto resize-none py-2 break-all')} onFocus={(e) => e.target.select()} {...wiring} {...hooks} />
      ) : (
        <input ref={ref} readOnly value={value} className={box} onFocus={(e) => e.target.select()} {...wiring} {...hooks} />
      )}
      <Button variant="secondary" icon="copy" onClick={copy}>
        Copy
      </Button>
    </div>
  )
}

/* ---------- Table primitives, List ---------- */

// Placed like `DataTable`: inside a padded part (a SheetSection, a Cell, a dialog) the table reaches out
// to the part's edges, so the hairlines run edge to edge while the text of its first and last columns
// lines up with the heading above; straight in a Sheet it takes the sheet's padding itself. Anywhere
// else (old code in a `Card`) it keeps its own 12px, as before.
const tablePlace = cn(
  '[--table-out:0px] [--table-edge:0.75rem]',
  'in-data-sheet-section:[--table-out:var(--card-pad)] in-data-cell:[--table-out:var(--card-pad)] in-[[role=dialog]]:[--table-out:var(--card-pad)]',
  'in-data-sheet:[--table-edge:var(--card-pad)] in-[[role=dialog]]:[--table-edge:var(--card-pad)]',
)

/** The classes of a hand-built `table`: its first and last cells, and its caption, take the edge padding. */
function tableClasses(className?: string) {
  return cn(
    'w-full border-collapse text-left text-body',
    '[&_tr>*:first-child]:pl-(--table-edge) [&_tr>*:last-child]:pr-(--table-edge) [&>caption]:px-(--table-edge)',
    className,
  )
}

/** A hand-built table. It scrolls sideways inside its own box, never the page. New lists of records use `DataTable`. */
export function Table({ className, ...props }: React.TableHTMLAttributes<HTMLTableElement>) {
  return (
    <div data-table-box="" className={cn(tablePlace, '-mx-(--table-out) overflow-x-auto')}>
      <table className={tableClasses(className)} {...props} />
    </div>
  )
}

/**
 * `Table` without its scroll box, for a table that only screen readers get (a chart's table twin while the
 * chart shows). Chromium makes a scroll box a tab stop, and an invisible tab stop is a trap. Kit-internal.
 */
export function ScreenReaderTable({ className, ...props }: React.TableHTMLAttributes<HTMLTableElement>) {
  return <table className={tableClasses(className)} {...props} />
}
export function THead(props: React.HTMLAttributes<HTMLTableSectionElement>) {
  return <thead {...props} />
}
export function TBody(props: React.HTMLAttributes<HTMLTableSectionElement>) {
  return <tbody {...props} />
}
export function TR({ className, ...props }: React.HTMLAttributes<HTMLTableRowElement>) {
  return <tr className={cn('border-b border-line last:border-0', className)} {...props} />
}
export function TH({ className, numeric, ...props }: React.ThHTMLAttributes<HTMLTableCellElement> & { numeric?: boolean }) {
  return (
    <th
      scope="col"
      className={cn('px-3 py-2 text-meta font-medium whitespace-nowrap text-fg-2', numeric && 'text-right tabular-nums', className)}
      {...props}
    />
  )
}
export function TD({ className, numeric, ...props }: React.TdHTMLAttributes<HTMLTableCellElement> & { numeric?: boolean }) {
  return <td className={cn('px-3 py-2.5 align-middle', numeric && 'text-right whitespace-nowrap tabular-nums', className)} {...props} />
}

/** A simple list with hairlines. New code uses `Rows` and `Row`. */
export function List({ className, ...props }: React.HTMLAttributes<HTMLUListElement>) {
  return <ul className={cn('divide-y divide-line', className)} {...props} />
}
export function ListItem({ className, ...props }: React.LiHTMLAttributes<HTMLLIElement>) {
  return <li className={cn('flex min-h-11 items-center gap-3 py-2', className)} {...props} />
}
