import * as React from 'react'
import { Button, IconButton } from './actions'
import { cn } from './cn'
import { useIsTouch } from './hooks'
import { Icon } from './icons'

/*
 * Flows and the bar of actions that stays in view. `StepFlow` is a full page of steps
 * (the morning ritual, the fitness setup); `ActionBar` holds the buttons of a flow, a long form or a
 * running session at the bottom of the main column, above the dock on a phone.
 */

type Hooks = { id?: string; [key: `data-${string}`]: string | undefined } & React.AriaAttributes

/* ---------- ActionBar ---------- */

// The bars in the page and their heights. The page's scroll padding follows the tallest, and goes back
// to what it was when the last one leaves, whatever order they leave in.
const bars = new Map<HTMLElement, number>()
let padBefore: string | null = null

function padPage() {
  const page = document.documentElement.style
  if (bars.size === 0) {
    if (padBefore !== null) page.scrollPaddingBottom = padBefore
    padBefore = null
    return
  }
  padBefore ??= page.scrollPaddingBottom
  page.scrollPaddingBottom = `calc(var(--shell-bottom) + ${Math.max(...bars.values())}px)`
}

export type ActionBarProps = {
  /** One more row over the buttons: a live readout with its own small controls (a rest timer and "Skip rest"). */
  above?: React.ReactNode
  /** The left end of the row: Back, or a short readout (a `MetaList`). */
  start?: React.ReactNode
  /** The buttons on the right: at most one primary and two others, the primary last. */
  children?: React.ReactNode
} & Hooks

/**
 * The one row of actions that stays in view at the bottom of a flow, a long form or a running session.
 * It sticks to the bottom of what holds it, so put it last in the page or the form it acts on; on a
 * phone it sits above the dock. `StepFlow` brings its own. For the buttons of a dialog use `DialogActions`.
 */
export const ActionBar = React.forwardRef<HTMLDivElement, ActionBarProps>(function ActionBar({ above, start, children, ...hooks }, ref) {
  const bar = React.useRef<HTMLDivElement | null>(null)
  React.useImperativeHandle(ref, () => bar.current as HTMLDivElement, [])

  // A field that takes focus while the bar covers it scrolls clear of the bar (WCAG 2.4.11).
  React.useEffect(() => {
    const node = bar.current
    if (!node) return
    const measure = () => {
      bars.set(node, node.offsetHeight)
      padPage()
    }
    measure()
    const resize = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure)
    resize?.observe(node)
    return () => {
      resize?.disconnect()
      bars.delete(node)
      padPage()
    }
  }, [bar])

  return (
    <div
      ref={bar}
      data-action-bar=""
      className={cn(
        'sticky bottom-(--shell-bottom) z-10 flex flex-col gap-3 border-t border-line bg-surface px-3 pt-3',
        // The dock already holds the safe area; with no dock under it the bar keeps clear of it itself.
        'pb-[calc(0.75rem+max(0px,env(safe-area-inset-bottom)-var(--shell-bottom)))]',
        // On a phone it runs edge to edge like a sheet, unless a sheet already does.
        'not-in-data-sheet:max-md:-mx-(--page-x)',
        // As the last part of a sheet: the sheet's hairline is its top line, and it keeps the sheet's padding.
        '[[data-sheet]>&]:border-t-0 [[data-sheet]>&]:px-(--card-pad)',
      )}
      {...hooks}
    >
      {above ? <div className="flex min-h-(--control-h) flex-wrap items-center gap-x-3 gap-y-2">{above}</div> : null}
      <div className={cn('flex flex-wrap items-center gap-2', !start && 'justify-end')}>
        {start ? <div className="mr-auto flex min-w-0 items-center gap-2">{start}</div> : null}
        {children}
      </div>
    </div>
  )
})

/* ---------- StepFlow ---------- */

/** One-line fields, where `Enter` means Next. */
const ONE_LINE = new Set(['text', 'search', 'email', 'url', 'tel', 'password', 'number', 'date', 'time', 'datetime-local', 'month', 'week'])

const FOCUSABLE = 'input:not([type="hidden"]), textarea, select, button, [tabindex]:not([tabindex="-1"]), [contenteditable="true"]'

/**
 * Focus on the field a missing answer is about. A group (an `OptionGroup`, a `Scale`) cannot take focus
 * itself: its one tab stop inside does, else its first control that can.
 */
function focusField(id: string) {
  const field = document.getElementById(id)
  if (!field) return
  field.focus()
  if (document.activeElement === field) return
  const usable = [...field.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => !el.matches(':disabled, [tabindex="-1"]'))
  ;(field.querySelector<HTMLElement>('[tabindex="0"]') ?? usable[0])?.focus()
}

export type StepFlowProps = {
  /** The flow's name, in the top row: "Morning", "Set up Fitness". It shortens on a phone; the count never does. */
  label: string
  /** This step, from 1. */
  step: number
  /** How many steps there are. */
  of: number
  /** The step's one question: the page's `h1`. */
  title: React.ReactNode
  /** One quiet control in the top row, such as a "Switch to a short day" button. On a phone it gets a line of its own. */
  aside?: React.ReactNode
  /** Shows the close button. */
  onClose?: () => void
  /** The close button's name. */
  closeLabel?: string
  /** Shows Back, on the left. Leave it out on the first step. */
  onBack?: () => void
  /** Shows Skip, for a step that may be left out. */
  onSkip?: () => void
  /** Next, and `Enter` in a one-line field. With a missing answer, set `error` instead of moving on. */
  onNext: () => void
  /** The words on Next: "Next", "Start the day", "Create my plan". */
  nextLabel?: string
  /** Next shows the spinner, keeps its words and takes no second press. */
  nextLoading?: boolean
  /** What is missing, beside the buttons: "Pick one to go on". A nudge, drawn in the warning colours. */
  error?: string
  /** The `id` of the field the error is about: focus moves there and the message describes it. */
  errorField?: string
  children?: React.ReactNode
} & Hooks

/**
 * A full page of steps, one question each: a top row with the flow's name, "Step 3 of 8" and close, a
 * bar with a segment per step, the question as the `h1`, the step's content in the narrow column, and
 * an `ActionBar` with Back, Skip and Next. Next is never disabled: a missing answer is an `error`.
 *
 * Focus goes to the title on every step, so the question is read out. Off touch a field marked
 * `data-autofocus` takes it instead. `Enter` in a one-line field is Next, except in a field marked
 * `data-enter="own"` (it adds a line to a list). For a form of a few fields on one page, use a `Sheet`.
 */
export const StepFlow = React.forwardRef<HTMLDivElement, StepFlowProps>(function StepFlow(
  {
    label,
    step,
    of,
    title,
    aside,
    onClose,
    closeLabel = 'Close',
    onBack,
    onSkip,
    onNext,
    nextLabel = 'Next',
    nextLoading,
    error,
    errorField,
    children,
    ...hooks
  },
  ref,
) {
  const root = React.useRef<HTMLDivElement | null>(null)
  React.useImperativeHandle(ref, () => root.current as HTMLDivElement, [])
  const heading = React.useRef<HTMLHeadingElement | null>(null)
  const errorId = `${React.useId()}-error`
  const hasError = Boolean(error)

  // Read when a step opens, not a reason to move focus again when the window crosses the breakpoint.
  const touch = useIsTouch()
  const touchNow = React.useRef(touch)
  React.useEffect(() => {
    touchNow.current = touch
  }, [touch])

  // On every step focus goes to the title; off touch a field the module marked may take it instead.
  // On touch it never does, so the keyboard does not jump up by itself.
  const stepKey = `${label}\n${step}\n${of}`
  React.useEffect(() => {
    const marked = touchNow.current ? null : root.current?.querySelector<HTMLElement>('[data-autofocus]')
    const field = marked && (marked.matches(FOCUSABLE) ? marked : marked.querySelector<HTMLElement>(FOCUSABLE))
    ;(field ?? heading.current)?.focus()
  }, [stepKey, root])

  // A missing answer: focus moves to its field.
  React.useEffect(() => {
    if (error && errorField) focusField(errorField)
  }, [error, errorField])

  // ...and the message describes that field. The field is the module's, so the id is added to its own
  // `aria-describedby` and taken off again. Runs after every render, in case the field's own changed.
  React.useEffect(() => {
    const field = hasError && errorField ? document.getElementById(errorField) : null
    if (!field) return
    const ids = (field.getAttribute('aria-describedby') ?? '').split(/\s+/).filter(Boolean)
    if (ids.includes(errorId)) return
    field.setAttribute('aria-describedby', [...ids, errorId].join(' '))
    return () => {
      const rest = (field.getAttribute('aria-describedby') ?? '').split(/\s+/).filter((id) => id && id !== errorId)
      if (rest.length > 0) field.setAttribute('aria-describedby', rest.join(' '))
      else field.removeAttribute('aria-describedby')
    }
  })

  const next = () => {
    if (nextLoading) return
    // Pressed again with the answer still missing: the error does not change, so send focus back by hand.
    if (error && errorField) focusField(errorField)
    onNext()
  }

  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== 'Enter' || e.defaultPrevented || e.nativeEvent.isComposing) return
    if (e.shiftKey || e.altKey || e.ctrlKey || e.metaKey) return
    const target = e.target
    // Only a one-line field; a textarea and a button keep their own Enter, and so does a field marked "own".
    if (!(target instanceof HTMLInputElement) || !ONE_LINE.has(target.type)) return
    // A portal (a dialog opened from a step) bubbles through React but is not part of the step.
    if (!root.current?.contains(target) || target.closest('[data-enter="own"]')) return
    e.preventDefault()
    next()
  }

  const count = Math.max(1, of)
  return (
    <div ref={root} data-step-flow="" onKeyDown={onKeyDown} className="flex w-full max-w-2xl flex-col" {...hooks}>
      <div className="flex min-h-(--control-h) flex-wrap items-center gap-x-3 gap-y-1">
        <p className="flex min-w-0 flex-1 items-baseline gap-x-2 text-meta text-fg-2">
          <span className="min-w-0 truncate">{label}</span>
          <span className="shrink-0 whitespace-nowrap">{`Step ${step} of ${of}`}</span>
        </p>
        {aside ? <div className="flex items-center max-md:order-last max-md:basis-full">{aside}</div> : null}
        {onClose ? <IconButton icon="x" label={closeLabel} onClick={onClose} className="-mr-2" /> : null}
      </div>
      {/* The count above says the same in words. */}
      <div data-step-progress="" aria-hidden="true" className="mt-3 flex gap-1">
        {Array.from({ length: count }, (_, i) => (
          <span key={i} data-done={i < step ? '' : undefined} className={cn('h-1 flex-1 rounded-full', i < step ? 'bg-accent' : 'bg-track')} />
        ))}
      </div>
      {/* Code moves focus here on every step; nobody tabs to it, so it draws no ring. */}
      <h1 ref={heading} tabIndex={-1} className="mt-6 text-title text-fg outline-none max-md:mt-5">
        {title}
      </h1>
      <div data-step-content="" className="mt-4 mb-8">
        {children}
      </div>
      <ActionBar start={onBack ? <Button variant="secondary" onClick={onBack}>Back</Button> : undefined}>
        {hasError ? (
          <p id={errorId} role="alert" className="flex min-w-0 items-start gap-1.5 text-meta text-warn-ink max-md:order-first max-md:basis-full md:flex-1 md:justify-end">
            <span className="mt-px shrink-0 text-warn">
              <Icon name="triangle-exclamation-point" size={16} />
            </span>
            <span>{error}</span>
          </p>
        ) : null}
        {onSkip ? (
          <Button variant="ghost" onClick={onSkip}>
            Skip
          </Button>
        ) : null}
        <Button variant="primary" loading={nextLoading} onClick={next}>
          {nextLabel}
        </Button>
      </ActionBar>
    </div>
  )
})
