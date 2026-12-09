import * as React from 'react'
import { PresentBadge, TextLink } from './actions'
import { cn } from './cn'
import { CalmContext, HeadingLevelContext, nextLevel } from './context'

/*
 * Page structure. Every page is a page header, optional tabs, then one sheet
 * (or a few, each under a section header). Layout components take no `className`: a page that needs
 * another shape is asking for a new component.
 */

type Hooks = { id?: string; [key: `data-${string}`]: string | undefined } & React.AriaAttributes
// Each root spreads its hooks first, so a `className` or `style` that slips past the types cannot replace the kit's own.

const headings = { 2: 'h2', 3: 'h3', 4: 'h4', 5: 'h5', 6: 'h6' } as const

/* ---------- Page ---------- */

export type PageHeaderProps = {
  /** The one `h1` of the page. */
  title: React.ReactNode
  /** One line under the title. */
  subtitle?: React.ReactNode
  /** On a page one level down: a link above the title, named "Back to <label>". */
  back?: { to: string; label: string; state?: unknown }
  /** Beside the title (below it on a phone): a `SpaceSwitcher`. */
  switcher?: React.ReactNode
  /** A quiet badge beside the title. "Present mode" comes by itself. */
  badge?: React.ReactNode
  /** At most one primary button and two other actions; more go in a `Menu`. `PresentToggle` goes last. */
  actions?: React.ReactNode
}

/** The head of a page. `Page` draws it; a screen that cannot use `Page` yet may place it by hand. */
export function PageHeader({ title, subtitle, back, switcher, badge, actions }: PageHeaderProps) {
  return (
    // A plain element: the shell owns the page's one banner.
    <div data-page-header="" className="flex flex-wrap items-end justify-between gap-x-4 gap-y-3">
      <div className="min-w-0">
        {back ? (
          <div className="mb-1 text-meta">
            <TextLink
              to={back.to}
              state={back.state}
              icon="arrow-left"
              aria-label={`Back to ${back.label}`}
              standalone
              // Its 24px box takes the 18px of the line it sits on, so the title does not move.
              className="-my-0.75"
            >
              {back.label}
            </TextLink>
          </div>
        ) : null}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <h1 className="min-w-0 text-title wrap-break-word text-fg">{title}</h1>
          {badge}
          <PresentBadge />
          {switcher ? <div className="max-md:w-full">{switcher}</div> : null}
        </div>
        {subtitle ? <p className="mt-0.5 text-body text-fg-2">{subtitle}</p> : null}
      </div>
      {actions ? <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  )
}

export type PageProps = PageHeaderProps & {
  /** The module's tab row: one shared `TabNav`. */
  tabs?: React.ReactNode
  /** `default` is up to 1200 wide; `narrow` (42rem) is for forms and reading pages. */
  width?: 'default' | 'narrow'
  children?: React.ReactNode
} & Hooks

/** One screen: its header, its tabs and its sheets. Each screen renders its own `Page`. */
export function Page({ title, subtitle, back, switcher, badge, actions, tabs, width = 'default', children, ...hooks }: PageProps) {
  return (
    <div {...hooks} data-page="" data-width={width} className={cn('flex w-full flex-col', width === 'narrow' && 'max-w-2xl')}>
      <PageHeader title={title} subtitle={subtitle} back={back} switcher={switcher} badge={badge} actions={actions} />
      {tabs ? <div className="mt-3">{tabs}</div> : null}
      <div className={cn('flex flex-col gap-(--grid-gap)', tabs ? 'mt-4' : 'mt-6 max-md:mt-4')}>{children}</div>
    </div>
  )
}

/* ---------- Section ---------- */

export type SectionHeadProps = {
  title?: React.ReactNode
  /** Quiet text on the title's baseline: a count or a short summary. */
  aside?: React.ReactNode
  /** One link or small button on the right. */
  action?: React.ReactNode
  /** One quiet line under the title: what this part is for, or a rule that holds for all of it. */
  description?: React.ReactNode
}

/**
 * A section title: the heading that replaces the capital-letter eyebrow. No icon, no rule under it.
 * On a phone the aside drops under the title and the action stays on the title's line.
 */
export function SectionHeader({
  title,
  aside,
  action,
  description,
  level = 2,
  id,
}: SectionHeadProps & {
  level?: 2 | 3 | 4 | 5 | 6
  /** The heading's id, for a section that is named by it. */
  id?: string
}) {
  const Heading = headings[level]
  return (
    <div data-section-header="">
      <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5">
        <Heading id={id} className="min-w-0 text-heading wrap-break-word text-fg">
          {title}
        </Heading>
        {action ? <div className="ml-auto text-meta md:order-last">{action}</div> : null}
        {aside ? <p className="text-meta text-fg-3 max-md:w-full">{aside}</p> : null}
      </div>
      {description ? <p className="mt-1 max-w-2xl text-meta text-fg-2">{description}</p> : null}
    </div>
  )
}

const narrow = 'max-w-2xl'

/** A titled section is a region named by its heading, so a screen reader can jump between the parts of a page. A name the caller gave wins. */
function namedBy(title: React.ReactNode, headingId: string, hooks: React.AriaAttributes): { 'aria-labelledby'?: string } {
  if (!title || hooks['aria-label'] !== undefined || hooks['aria-labelledby'] !== undefined) return {}
  return { 'aria-labelledby': headingId }
}

/** A titled part of a page that holds one sheet or a few. Its title is an `h2`. */
export function Section({ title, aside, action, description, width, children, ...hooks }: SectionHeadProps & { width?: 'narrow'; children?: React.ReactNode } & Hooks) {
  const headingId = React.useId()
  return (
    <section {...hooks} {...namedBy(title, headingId, hooks)} data-section="" className="flex flex-col gap-3 not-first:pt-4">
      {title ? <SectionHeader id={headingId} title={title} aside={aside} action={action} description={description} level={2} /> : null}
      <HeadingLevelContext.Provider value={title ? 3 : 2}>
        <div className={cn('flex flex-col gap-(--grid-gap)', width === 'narrow' && narrow)}>{children}</div>
      </HeadingLevelContext.Provider>
    </section>
  )
}

/* ---------- Sheet ---------- */

/**
 * The one surface a page's content sits on: `surface`, a hairline border, 12 radius; its parts stack
 * with a hairline between them. On a phone it runs edge to edge. It clips to its corners with
 * `overflow: clip`, so a sticky `Toolbar` inside still sticks.
 */
export const Sheet = React.forwardRef<HTMLDivElement, { children?: React.ReactNode } & Hooks>(function Sheet({ children, ...hooks }, ref) {
  return (
    <div
      {...hooks}
      ref={ref}
      data-sheet=""
      className="flex min-w-0 flex-col divide-y divide-line overflow-clip rounded-xl border border-line bg-surface max-md:-mx-(--page-x) max-md:rounded-none max-md:border-x-0"
    >
      {children}
    </div>
  )
})

/** One part of a sheet, with the section head when it has a title. */
export function SheetSection({ title, aside, action, description, width, children, ...hooks }: SectionHeadProps & { width?: 'narrow'; children?: React.ReactNode } & Hooks) {
  const level = React.useContext(HeadingLevelContext)
  const headingId = React.useId()
  return (
    <section {...hooks} {...namedBy(title, headingId, hooks)} data-sheet-section="" className="min-w-0 p-(--card-pad)">
      {title ? (
        <div className="mb-3.5">
          <SectionHeader id={headingId} title={title} aside={aside} action={action} description={description} level={level} />
        </div>
      ) : null}
      <HeadingLevelContext.Provider value={title ? nextLevel(level) : level}>
        <div className={cn(width === 'narrow' && narrow)}>{children}</div>
      </HeadingLevelContext.Provider>
    </section>
  )
}

export type SheetGridProps = {
  /** `2` to `6` equal columns, or a ratio like `"5-7"`. */
  columns: 2 | 3 | 4 | 5 | 6 | `${number}-${number}`
  /** One column on a phone, or two for small cells (four gauges, six funnel steps). */
  phoneColumns?: 1 | 2
  children?: React.ReactNode
} & Hooks

/**
 * Splits a section into cells with hairlines. Cells in a row share one height; an empty last cell stays
 * plain. In one column on a phone an empty cell is left out, so it never shows as a blank band.
 */
export function SheetGrid({ columns, phoneColumns = 1, children, ...hooks }: SheetGridProps) {
  const template = typeof columns === 'number' ? `repeat(${columns}, minmax(0, 1fr))` : columns.split('-').map((part) => `minmax(0, ${part}fr)`).join(' ')
  return (
    <div
      {...hooks}
      data-sheet-grid=""
      // The gaps show the line colour behind the cells: one hairline between any two, none doubled. With
      // two columns on a phone an empty cell still fills its row, or the line colour would show there.
      className={cn(
        'grid gap-px bg-line md:grid-cols-(--sheet-grid)',
        phoneColumns === 2 ? 'grid-cols-2' : 'grid-cols-1 max-md:[&>[data-cell]:empty]:hidden',
      )}
      style={{ '--sheet-grid': template } as React.CSSProperties}
    >
      {children}
    </div>
  )
}

export type CellProps = SectionHeadProps & {
  /** How many columns of its grid the cell takes. */
  span?: 1 | 2 | 3 | 4
  children?: React.ReactNode
} & Hooks

const spans = { 1: '', 2: 'md:col-span-2', 3: 'md:col-span-3', 4: 'md:col-span-4' }

/** One cell of a `SheetGrid`. Its title is one level under the nearest section title above it. */
export const Cell = React.forwardRef<HTMLDivElement, CellProps>(function Cell({ title, aside, action, span = 1, children, ...hooks }, ref) {
  const level = React.useContext(HeadingLevelContext)
  const Heading = headings[level]
  return (
    <div {...hooks} ref={ref} data-cell="" className={cn('flex min-w-0 flex-col bg-surface p-(--card-pad)', spans[span])}>
      {title ? (
        <div className="mb-3.5 flex min-h-6 items-center gap-2">
          <Heading className="min-w-0 text-body font-semibold text-fg">{title}</Heading>
          {aside ? <span className="ml-auto shrink-0 text-meta text-fg-3">{aside}</span> : null}
          {action ? <span className={cn('shrink-0', !aside && 'ml-auto')}>{action}</span> : null}
        </div>
      ) : null}
      <HeadingLevelContext.Provider value={title ? nextLevel(level) : level}>{children}</HeadingLevelContext.Provider>
    </div>
  )
})

/* ---------- Toolbar ---------- */

/**
 * The first row of a sheet: its controls scope everything in the sheet (a period, a filter, the view
 * switch last). Controls and at most a short count, never a sentence. With `sticky` it stays in view
 * with a light shadow while content scrolls under it, and tells the sheet where its bottom edge is
 * (`--sticky-top`), so a second sticky layer stacks under it.
 */
export function Toolbar({ sticky, children, ...hooks }: { sticky?: boolean; children?: React.ReactNode } & Hooks) {
  const ref = React.useRef<HTMLDivElement | null>(null)
  const [stuck, setStuck] = React.useState(false)
  React.useEffect(() => {
    const bar = ref.current
    const sheet = bar?.closest<HTMLElement>('[data-sheet]')
    if (!sticky || !bar || !sheet || typeof ResizeObserver === 'undefined') return
    const measure = () => sheet.style.setProperty('--sticky-top', `calc(var(--shell-top) + ${bar.offsetHeight}px)`)
    measure()
    const resize = new ResizeObserver(measure)
    resize.observe(bar)
    const onScroll = () => {
      const top = parseFloat(getComputedStyle(bar).top) || 0
      setStuck(bar.getBoundingClientRect().top <= top + 0.5 && sheet.getBoundingClientRect().top < top)
    }
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => {
      resize.disconnect()
      window.removeEventListener('scroll', onScroll)
      sheet.style.removeProperty('--sticky-top')
    }
  }, [sticky])
  return (
    <div
      {...hooks}
      ref={ref}
      data-toolbar=""
      data-stuck={stuck ? '' : undefined}
      className={cn(
        'flex min-h-14 flex-wrap items-center gap-x-3 gap-y-2 bg-surface px-(--card-pad) py-2.5',
        sticky && 'sticky top-(--shell-top) z-10 transition-shadow data-stuck:shadow-elev-1',
      )}
    >
      {children}
    </div>
  )
}

/** Pushes what follows it to the right end of a `Toolbar` (the view switch). */
export function ToolbarSpacer() {
  return <span aria-hidden="true" className="flex-1" />
}

/* ---------- Card ---------- */

/** One separate thing on the page background, such as the sign-in box. Never on a sheet. */
export const Card = React.forwardRef<HTMLDivElement, React.HTMLAttributes<HTMLDivElement>>(function Card({ className, ...props }, ref) {
  return <div ref={ref} className={cn('min-w-0 rounded-xl border border-line bg-surface p-5 text-fg', className)} {...props} />
})

/** A card's title. Kept for old code; a new cell or section draws its own title. */
export function CardTitle({ className, as: Tag = 'h2', ...props }: React.HTMLAttributes<HTMLHeadingElement> & { as?: 'h2' | 'h3' }) {
  return <Tag className={cn('text-body font-semibold text-fg', className)} {...props} />
}

/* ---------- Calm ---------- */

/**
 * For modules that never show red (Morning, Gifts): inside it the kit draws error states in the warning
 * colours and prints no `out` class. It has no markup of its own. The solid `danger` button of a
 * confirm dialog stays red.
 */
export function Calm({ children }: { children: React.ReactNode }) {
  return <CalmContext.Provider value={true}>{children}</CalmContext.Provider>
}
