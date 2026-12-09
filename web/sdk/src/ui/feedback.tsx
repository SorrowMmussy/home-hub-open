import * as DialogPrimitive from '@radix-ui/react-dialog'
import * as TooltipPrimitive from '@radix-ui/react-tooltip'
import * as React from 'react'
import { Button, IconButton } from './actions'
import { cn } from './cn'
import { InDialogContext, TooltipReadyContext } from './context'
import { Icon } from './icons'
import { focusOrigin } from './return-focus'
import { MARK, SOFT, STATES, TONE_STATE, useStateLook, type Tone } from './states'

/*
 * Feedback: what the Hub says back. Spinner and the skeletons are the only things in
 * the kit that move by themselves, and they stand still under reduced motion.
 */

/* ---------- Spinner ---------- */

/** A wait under a second, and the loading mark inside a button. Decorative: the words beside it say what waits. */
export function Spinner({
  size = 20,
  className,
  ...props
}: { size?: 16 | 20; className?: string } & Omit<React.HTMLAttributes<HTMLSpanElement>, 'children'>) {
  return (
    <span data-spinner="" aria-hidden="true" className={cn('inline-flex shrink-0 motion-safe:animate-spin', className)} {...props}>
      <Icon name="loader-circle" size={size} />
    </span>
  )
}

/* ---------- Skeletons ---------- */

/**
 * A block in the shape of what is coming. It shows only after 300 ms, pulses its opacity, and prints
 * `data-skeleton` so a spec can wait until none is left. Size it with `className` (`h-6 w-24`).
 */
export function Skeleton({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      aria-hidden="true"
      data-skeleton=""
      className={cn('rounded-md bg-surface-2 animate-skeleton motion-reduce:animate-none', className)}
      {...props}
    />
  )
}

/** `count` list rows of the usual height: an icon, a title, a value. */
export function SkeletonRows({ count = 3, className, ...props }: { count?: number } & Omit<React.HTMLAttributes<HTMLDivElement>, 'children'>) {
  return (
    <div aria-hidden="true" data-skeleton="" className={cn('flex flex-col', className)} {...props}>
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="flex min-h-(--row-h) items-center gap-3 border-line not-first:border-t">
          <Skeleton className="size-5 rounded-sm" />
          <Skeleton className={cn('h-4', i % 3 === 0 ? 'w-2/5' : i % 3 === 1 ? 'w-1/2' : 'w-1/3')} />
          <Skeleton className="ml-auto h-4 w-14" />
        </div>
      ))}
    </div>
  )
}

/** A label and a number, the shape of a `Stat`. */
export function SkeletonStat({
  size = 'md',
  className,
  ...props
}: { size?: 'sm' | 'md' | 'hero' } & Omit<React.HTMLAttributes<HTMLDivElement>, 'children'>) {
  return (
    <div aria-hidden="true" data-skeleton="" className={cn('flex flex-col gap-1.5', className)} {...props}>
      <Skeleton className="h-4 w-20" />
      <Skeleton className={size === 'hero' ? 'h-12 w-48' : size === 'md' ? 'h-8 w-32' : 'h-6 w-24'} />
    </div>
  )
}

/* ---------- Tooltip ---------- */

/** One per app, around everything (the shell has it). A `Tooltip` outside one brings its own. */
export function TooltipProvider(props: React.ComponentPropsWithoutRef<typeof TooltipPrimitive.Provider>) {
  return (
    <TooltipReadyContext.Provider value={true}>
      <TooltipPrimitive.Provider delayDuration={400} {...props} />
    </TooltipReadyContext.Provider>
  )
}

/**
 * Names an icon button or shows a full, shortened text. It opens on hover and on keyboard focus,
 * never on a tap, so it is never the only place for information. Wraps one focusable child.
 */
export function Tooltip({
  content,
  children,
  side,
}: {
  content: React.ReactNode
  children: React.ReactNode
  side?: 'top' | 'right' | 'bottom' | 'left'
}) {
  const ready = React.useContext(TooltipReadyContext)
  const tip = (
    <TooltipPrimitive.Root>
      <TooltipPrimitive.Trigger asChild>{children}</TooltipPrimitive.Trigger>
      <TooltipPrimitive.Portal>
        <TooltipPrimitive.Content
          side={side}
          sideOffset={6}
          collisionPadding={8}
          // It fades in and leaves at once. Closed, it must name no animation: Radix keeps a closing part in
          // the page while it takes an animation for a way out, and a tooltip still in the page closes the
          // next one that opens, which is its own when focus comes straight back.
          className="z-50 max-w-64 animate-fade-in rounded-md bg-surface px-2 py-1 text-meta font-medium text-fg shadow-elev-2 data-[state=closed]:animate-none"
        >
          {content}
        </TooltipPrimitive.Content>
      </TooltipPrimitive.Portal>
    </TooltipPrimitive.Root>
  )
  return ready ? tip : <TooltipProvider>{tip}</TooltipProvider>
}

/* ---------- Dialog ---------- */

export const Dialog = DialogPrimitive.Root
export const DialogTrigger = DialogPrimitive.Trigger
export const DialogClose = DialogPrimitive.Close

const dialogSizes = { sm: 'md:max-w-sm', md: 'md:max-w-md', lg: 'md:max-w-2xl' }

export type DialogContentProps = Omit<React.ComponentPropsWithoutRef<typeof DialogPrimitive.Content>, 'title'> & {
  /** Required: the heading and the accessible name of the dialog. A confirm names the thing ("Delete 3 payments?"). */
  title: string
  /** One or two sentences under the title: what happens, what is lost and what stays. */
  description?: React.ReactNode
  /** `sm` for a confirm, `md` (the default) for a short form, `lg` for a long one. */
  size?: 'sm' | 'md' | 'lg'
  /** Quiet text beside the title for a dialog with steps: "Step 1 of 2". */
  step?: string
  /** On a phone a dialog is a bottom sheet up to 90% high; `full` fills the screen (the default for `lg`). */
  phone?: 'sheet' | 'full'
}

/**
 * The dialog box. On a phone it is a bottom sheet by itself. Focus goes in, is trapped and returns on
 * close; `Esc`, the scrim and the close button close it. Put the buttons in `DialogActions`.
 */
export const DialogContent = React.forwardRef<HTMLDivElement, DialogContentProps>(function DialogContent(
  { className, children, title, description, size = 'md', step, phone, onOpenAutoFocus, onCloseAutoFocus, ...props },
  ref,
) {
  const full = (phone ?? (size === 'lg' ? 'full' : 'sheet')) === 'full'
  const local = React.useRef<HTMLDivElement | null>(null)
  // Radix gives focus back to a `DialogTrigger` only. A dialog opened from code (a table row, a menu item)
  // remembers what had focus and gives it back on close, so the keyboard never lands on the page's top.
  // For a menu item, which is gone by then, that is the button that opened the menu (`focusOrigin`).
  const opener = React.useRef<Element | null>(null)
  const setRef = (node: HTMLDivElement | null) => {
    local.current = node
    if (typeof ref === 'function') ref(node)
    else if (ref) ref.current = node
  }
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className="fixed inset-0 z-40 animate-fade-in bg-scrim data-[state=closed]:animate-fade-out" />
      <DialogPrimitive.Content
        ref={setRef}
        tabIndex={-1}
        data-size={size}
        // A dialog with no description has none: Radix would otherwise ask for one.
        {...(description ? null : { 'aria-describedby': undefined })}
        onOpenAutoFocus={(e) => {
          opener.current = focusOrigin()
          onOpenAutoFocus?.(e)
        }}
        onCloseAutoFocus={(e) => {
          onCloseAutoFocus?.(e)
          const was = opener.current
          opener.current = null
          // Nothing had focus (Safari does not focus a clicked button), or it is gone: Radix's own rule applies.
          if (e.defaultPrevented || !(was instanceof HTMLElement) || was === document.body || !was.isConnected) return
          e.preventDefault()
          was.focus()
        }}
        className={cn(
          // phone: a sheet from the bottom edge
          'fixed inset-x-0 bottom-0 z-50 flex flex-col bg-surface text-fg shadow-elev-3 outline-none',
          'animate-sheet-in data-[state=closed]:animate-sheet-out',
          full ? 'top-0' : 'max-h-[90dvh] rounded-t-2xl',
          // from md: a box in the middle of the window
          'md:inset-auto md:top-1/2 md:left-1/2 md:max-h-[calc(100dvh-4rem)] md:w-[calc(100%-2rem)] md:-translate-x-1/2 md:-translate-y-1/2 md:rounded-xl',
          'md:animate-dialog-in md:data-[state=closed]:animate-dialog-out',
          dialogSizes[size],
          className,
        )}
        {...props}
      >
        <InDialogContext.Provider value={true}>
          {full ? null : <SheetGrab sheetRef={local} />}
          <div className="flex shrink-0 items-start gap-3 px-(--card-pad) pt-(--card-pad) pr-14 max-md:pt-1">
            <div className="min-w-0 flex-1">
              <DialogPrimitive.Title className="text-heading wrap-break-word">{title}</DialogPrimitive.Title>
              {step ? <p className="mt-0.5 text-meta text-fg-3">{step}</p> : null}
              {description ? <DialogPrimitive.Description className="mt-1 text-body text-fg-2">{description}</DialogPrimitive.Description> : null}
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-(--card-pad) pt-4 pb-[max(var(--card-pad),env(safe-area-inset-bottom))]">
            {children}
          </div>
          {/* Last in the page order, so first focus goes to the first field or the least harmful button. */}
          <DialogPrimitive.Close asChild>
            <IconButton icon="x" label="Close" tooltip={false} className={cn('absolute top-3 right-3', !full && 'max-md:top-4')} />
          </DialogPrimitive.Close>
        </InDialogContext.Provider>
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  )
})

/** The grab area of a phone sheet: drag it down to close. Hidden from md up, where the dialog is a box. */
function SheetGrab({ sheetRef }: { sheetRef: React.RefObject<HTMLDivElement | null> }) {
  const start = React.useRef<number | null>(null)
  const close = React.useRef<HTMLButtonElement | null>(null)
  const move = (y: number) => {
    sheetRef.current?.style.setProperty('translate', y > 0 ? `0 ${y}px` : '')
  }
  return (
    <div
      aria-hidden="true"
      className="flex h-5 shrink-0 cursor-grab touch-none items-center justify-center md:hidden"
      onPointerDown={(e) => {
        start.current = e.clientY
        e.currentTarget.setPointerCapture?.(e.pointerId)
      }}
      onPointerMove={(e) => {
        if (start.current !== null) move(e.clientY - start.current)
      }}
      onPointerUp={(e) => {
        const dragged = start.current === null ? 0 : e.clientY - start.current
        start.current = null
        if (dragged > 80) close.current?.click()
        else move(0)
      }}
      onPointerCancel={() => {
        start.current = null
        move(0)
      }}
    >
      <span className="h-1 w-9 rounded-full bg-line-strong" />
      <DialogPrimitive.Close ref={close} tabIndex={-1} className="hidden" />
    </div>
  )
}

/**
 * The buttons of a dialog: bottom right, cancel first, the confirm last. On a phone they stack with
 * the confirm on top. `back` sits on the left, for a dialog with steps.
 */
export function DialogActions({ back, children, className, ...props }: { back?: React.ReactNode } & React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      data-dialog-actions=""
      className={cn(
        'mt-6 flex flex-col-reverse gap-2 md:flex-row md:items-center md:justify-end',
        '*:max-md:w-full',
        className,
      )}
      {...props}
    >
      {back ? <div className="md:mr-auto">{back}</div> : null}
      {children}
    </div>
  )
}

/* ---------- Notice ---------- */

export type NoticeProps = Omit<React.HTMLAttributes<HTMLDivElement>, 'title'> & {
  /** `info` (the default), `in`, `warn` or `out`. */
  tone?: 'info' | 'in' | 'warn' | 'out'
  /** A notice about something that waits takes this in place of a tone, and matches the badge that says so. */
  state?: 'waiting'
  /** A first line in medium weight. */
  title?: React.ReactNode
  /** One small button on the right. */
  action?: React.ReactNode
}

/** An inline message that stays while it is true. A status region; an alert when the tone is `out`. */
export const Notice = React.forwardRef<HTMLDivElement, NoticeProps>(function Notice(
  { tone = 'info', state, title, action, role, className, children, ...props },
  ref,
) {
  const look = useStateLook()
  const asked: Tone = tone === 'info' ? 'accent' : tone
  const drawn = state ? look.state(state) : { ...look.state(TONE_STATE[asked]), tone: look.tone(asked) }
  return (
    <div
      ref={ref}
      role={role ?? (tone === 'out' && !state ? 'alert' : 'status')}
      data-tone={state ?? tone}
      className={cn('flex items-start gap-2.5 rounded-lg px-3.5 py-2.5 text-body text-fg', SOFT[drawn.tone], className)}
      {...props}
    >
      <span className={cn('mt-px shrink-0', MARK[drawn.tone])}>
        <Icon name={state ? STATES[state].icon : drawn.icon} />
      </span>
      <div className="min-w-0 flex-1">
        {title ? <p className="font-medium">{title}</p> : null}
        {children}
      </div>
      {action ? <div className="shrink-0 self-center">{action}</div> : null}
    </div>
  )
})

/* ---------- Toast ---------- */

export type ToastOptions = {
  /** What happened, in the words of the button that did it: "Answer sent", "Copied". */
  title: string
  /** One more line, when the title is not enough. */
  description?: string
  /** One action, usually Undo. */
  action?: { label: string; onClick: () => void }
  /** Milliseconds on screen. 5000 by default. */
  duration?: number
}

type ToastEntry = ToastOptions & { id: number }

let current: ToastEntry | null = null
let serial = 0
const toastListeners = new Set<() => void>()
const emit = () => {
  for (const listener of [...toastListeners]) listener()
}

/**
 * Says "it worked". One at a time: a new toast replaces the one on screen. The shell renders the one
 * `<Toaster />`. A failure that needs action is not a toast: show a `Notice` where it happened.
 */
export function toast(options: ToastOptions | string): void {
  serial += 1
  current = { ...(typeof options === 'string' ? { title: options } : options), id: serial }
  emit()
}

/** Takes the toast off the screen (tests, and a page that leaves). */
export function dismissToast(): void {
  current = null
  emit()
}

/** Where toasts show: bottom right on desktop, above the dock on a phone. One per app, in the shell. */
export function Toaster() {
  const entry = React.useSyncExternalStore(
    (listener) => {
      toastListeners.add(listener)
      return () => toastListeners.delete(listener)
    },
    () => current,
    () => null,
  )
  // Paused for one toast only: a toast closed under the pointer gets no mouseleave, and the next must still go.
  const [pausedId, setPausedId] = React.useState<number | null>(null)
  const paused = entry !== null && pausedId === entry.id
  React.useEffect(() => {
    if (!entry || paused) return
    const timer = setTimeout(() => {
      if (current?.id === entry.id) dismissToast()
    }, entry.duration ?? 5000)
    return () => clearTimeout(timer)
  }, [entry, paused])

  return (
    <div
      role="status"
      aria-live="polite"
      data-toaster=""
      className="pointer-events-none fixed inset-x-4 bottom-[calc(var(--shell-bottom)+1rem)] z-50 flex justify-center md:inset-x-auto md:right-6 md:bottom-6"
    >
      {entry ? (
        <div
          key={entry.id}
          data-toast=""
          onMouseEnter={() => setPausedId(entry.id)}
          onMouseLeave={() => setPausedId(null)}
          onFocus={() => setPausedId(entry.id)}
          onBlur={() => setPausedId(null)}
          className="pointer-events-auto flex w-full max-w-sm animate-dialog-in items-center gap-3 rounded-xl bg-surface py-2 pr-2 pl-4 text-body text-fg shadow-elev-2"
        >
          <div className="min-w-0 flex-1 py-1.5">
            <p className="font-medium">{entry.title}</p>
            {entry.description ? <p className="text-meta text-fg-2">{entry.description}</p> : null}
          </div>
          {entry.action ? (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                entry.action?.onClick()
                dismissToast()
              }}
            >
              {entry.action.label}
            </Button>
          ) : null}
          <IconButton icon="x" label="Dismiss" size="sm" tooltip={false} onClick={dismissToast} />
        </div>
      ) : null}
    </div>
  )
}

/* ---------- Empty and error states ---------- */

export type EmptyStateProps = {
  /** What is not here yet: "No payments in December". */
  title: React.ReactNode
  /** What will appear here and the one way to make it appear. */
  body?: React.ReactNode
  /** One button or link. `secondary` when the page header already has the same action as its primary. */
  action?: React.ReactNode
  /** `section` (the default) is left-aligned in a section; `page` is centred and fills a page. */
  size?: 'section' | 'page'
  /** For `page`: the title is an `h2`, or the `h1` with `level={1}` when it stands where the page title would be. */
  level?: 1 | 2
  /** A key of the icon registry (`icon="moon"`). A node keeps working for old callers. */
  icon?: React.ReactNode
  className?: string
} & Omit<React.HTMLAttributes<HTMLDivElement>, 'title'>

/** Nothing here yet. No illustration; one icon at most. */
export function EmptyState({ title, body, action, size = 'section', level = 2, icon, className, ...props }: EmptyStateProps) {
  const mark = typeof icon === 'string' ? <Icon name={icon} size={24} /> : icon
  if (size === 'page') {
    const Heading = level === 1 ? 'h1' : 'h2'
    return (
      <div className={cn('mx-auto flex max-w-md flex-col items-center gap-2 px-4 py-16 text-center', className)} {...props}>
        {mark ? <span className="mb-2 text-fg-3">{mark}</span> : null}
        <Heading className={level === 1 ? 'text-title' : 'text-heading'}>{title}</Heading>
        {body ? <p className="text-body text-fg-2">{body}</p> : null}
        {action ? <div className="mt-4">{action}</div> : null}
      </div>
    )
  }
  return (
    <div className={cn('flex max-w-2xl flex-col items-start gap-1', className)} {...props}>
      {mark ? <span className="mb-1 text-fg-3">{mark}</span> : null}
      <p className="font-medium text-fg">{title}</p>
      {body ? <p className="text-body text-fg-2">{body}</p> : null}
      {action ? <div className="mt-3">{action}</div> : null}
    </div>
  )
}

export type ErrorStateProps = {
  /** What failed, in plain words: "Couldn't load payments". No codes. */
  title: React.ReactNode
  /** One more sentence, when it helps. */
  body?: React.ReactNode
  /** Draws "Try again". */
  onRetry?: () => void
  retryLabel?: string
  /** Same place and size as what it replaces. */
  size?: 'section' | 'page'
  /**
   * For `page`, as on `EmptyState`: the title is an `h2`, or the `h1` with `level={1}` when it stands where
   * the page title would be (the app could not start). A `section` title is a paragraph.
   */
  level?: 1 | 2
  /** Take focus on mount. Only when it stands in for a whole page the person just opened. */
  focus?: boolean
  className?: string
} & Omit<React.HTMLAttributes<HTMLDivElement>, 'title' | 'children'>

/** Something could not load. Neutral inks, never red: a page that could not load is not an alarm. */
export function ErrorState({ title, body, onRetry, retryLabel = 'Try again', size = 'section', level = 2, focus, className, ...props }: ErrorStateProps) {
  const ref = React.useRef<HTMLDivElement | null>(null)
  React.useEffect(() => {
    if (focus) ref.current?.focus()
  }, [focus])
  const page = size === 'page'
  const Title = page ? (level === 1 ? 'h1' : 'h2') : 'p'
  return (
    <div
      ref={ref}
      role="alert"
      tabIndex={focus ? -1 : undefined}
      data-error-state=""
      className={cn(
        'flex flex-col gap-1 outline-none',
        page ? 'mx-auto max-w-md items-center px-4 py-16 text-center' : 'max-w-2xl items-start',
        className,
      )}
      {...props}
    >
      <span className="mb-1 text-fg-3">
        <Icon name="circle-exclamation-point" size={page ? 24 : 20} />
      </span>
      <Title className={cn('text-fg', page ? (level === 1 ? 'text-title' : 'text-heading') : 'font-medium')}>{title}</Title>
      {body ? <p className="text-body text-fg-2">{body}</p> : null}
      {onRetry ? (
        <div className="mt-3">
          <Button variant="secondary" size={page ? 'md' : 'sm'} icon="refresh-cw" onClick={onRetry}>
            {retryLabel}
          </Button>
        </div>
      ) : null}
    </div>
  )
}
