import * as MenuPrimitive from '@radix-ui/react-dropdown-menu'
import { Slot } from '@radix-ui/react-slot'
import { cva } from 'class-variance-authority'
import * as React from 'react'
import { Link, type To } from 'react-router-dom'
import { usePresentMode } from '../present'
import { cn } from './cn'
import { InDialogContext, useCalm } from './context'
import { Spinner, Tooltip } from './feedback'
import { Icon } from './icons'
import { noteMenuTrigger } from './return-focus'

/*
 * Actions: a button does something, a link goes somewhere.
 * Sizes are for a mouse; on touch every control is 44 high or gets a 44px hit area (`data-hit-area`).
 */

/** The Hub's focus ring: 2px `ring` outline, 2px offset, on every theme. */
export const focusRing = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring'

/** The same ring drawn inside the edge, for a row or link that runs the full width of a sheet. */
export const focusRingInset = 'focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring'

/** A 44px hit area around a control that is drawn 32 high on touch. Goes with `data-hit-area`. */
const hitArea = "touch:after:absolute touch:after:inset-x-0 touch:after:-inset-y-1.5 touch:after:content-['']"

/**
 * A 44px-high hit area centred on a control of any drawn height (a 22px badge, an 18px line of text) on
 * touch. The control is `relative` and prints `data-hit-area`.
 */
export const touchHitArea =
  "relative touch:after:absolute touch:after:inset-x-0 touch:after:top-1/2 touch:after:h-11 touch:after:-translate-y-1/2 touch:after:content-['']"

const buttonVariants = cva(
  [
    'relative inline-flex shrink-0 cursor-pointer items-center justify-center gap-2 border font-medium whitespace-nowrap select-none',
    'transition-colors',
    // Pressed: the press layer over whatever fill the variant has. No scale.
    'before:pointer-events-none before:absolute before:-inset-px before:transition-colors active:before:bg-press',
    // Off is dimmed. Busy is not: it ignores presses but keeps its full colour, so it never reads as switched off.
    'disabled:pointer-events-none disabled:opacity-50 aria-disabled:pointer-events-none aria-disabled:not-aria-busy:opacity-50',
    focusRing,
  ],
  {
    variants: {
      variant: {
        primary: 'border-accent bg-accent text-accent-fg hover:border-accent-hover hover:bg-accent-hover',
        secondary: 'border-line-strong bg-surface text-fg hover:bg-surface-2',
        ghost: 'border-transparent bg-transparent text-fg-2 hover:bg-hover hover:text-fg',
        // The confirm inside a dialog: the one solid red in the Hub.
        danger: 'border-out bg-out text-out-fg',
        // `danger` outside a dialog (old code): today's soft look, until each module moves it into a dialog.
        'danger-soft': 'border-transparent bg-out-soft text-out-ink hover:bg-out-soft',
        'danger-calm': 'border-transparent bg-warn-soft text-warn-ink hover:bg-warn-soft',
      },
      size: {
        md: 'h-(--control-h) rounded-lg px-3.5 text-body before:rounded-lg',
        sm: cn('h-7 rounded-md px-2.5 text-meta before:rounded-md touch:h-8 touch:min-w-11', hitArea),
        icon: 'h-(--control-h) w-(--control-h) rounded-lg px-0 text-body before:rounded-lg',
      },
      block: { true: 'flex w-full', false: '' },
    },
    defaultVariants: { variant: 'primary', size: 'md', block: false },
  },
)

export type ButtonProps = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  /** Name it in new code. With none it is `primary`, kept so unmigrated modules look as they do. */
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger' | null
  /** `sm` is 28 high with a mouse, for a button repeated on rows. `icon` is the old square size; new code uses `IconButton`. */
  size?: 'md' | 'sm' | 'icon' | null
  /** A key of the icon registry, drawn before the label (20px, 16px in `sm`). */
  icon?: string
  /** Keeps the size and the label, swaps the icon for a spinner, sets `aria-busy` and ignores presses. */
  loading?: boolean
  /** Full width, for phone forms and dialogs. */
  block?: boolean
  /** A place inside the Hub: renders a router link in the button look. */
  to?: To
  /** Handed to the router as it is, for a page that must know where the person came from. Goes with `to`. */
  state?: unknown
  /** A place outside the Hub: renders a plain link in the button look. */
  href?: string
  /** With `href`: opens a new tab and says so. */
  external?: boolean
  /** Render the one child with the button's look. */
  asChild?: boolean
}

/**
 * The Hub's button. One `primary` per view; everything else that matters is `secondary`; low-key actions
 * are `ghost`; `danger` is only the confirm inside a dialog. It prints `data-variant` and `data-size`.
 */
export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { className, variant, size, icon, loading, block, to, state, href, external, asChild, type, children, disabled, onClick, ...props },
  ref,
) {
  const inDialog = React.useContext(InDialogContext)
  const calm = useCalm()
  const named = variant ?? 'primary'
  const drawn = named === 'danger' && !inDialog ? (calm ? 'danger-calm' : 'danger-soft') : named
  const sized = size ?? 'md'
  const iconSize = sized === 'sm' ? 16 : 20
  const classes = cn(buttonVariants({ variant: drawn, size: sized, block: Boolean(block) }), className)
  const shared = {
    'data-variant': named,
    'data-size': sized,
    'data-hit-area': sized === 'sm' ? '' : undefined,
    'aria-busy': loading || undefined,
    className: classes,
  }
  const content = (
    <>
      {loading ? <Spinner size={iconSize} /> : icon ? <Icon name={icon} size={iconSize} /> : null}
      {children}
      {external && href ? (
        <>
          <Icon name="external-link" size={16} />
          {/* A text node of its own, so the name reads "Open PDF (opens in a new tab)", not "Open PDF(opens…". */}
          {' '}
          <span className="sr-only">(opens in a new tab)</span>
        </>
      ) : null}
    </>
  )

  if (asChild) {
    return (
      <Slot ref={ref} {...shared} {...props} onClick={onClick}>
        {children}
      </Slot>
    )
  }
  if (to !== undefined || href !== undefined) {
    const off = disabled || loading
    const linkProps = {
      ...(props as unknown as React.AnchorHTMLAttributes<HTMLAnchorElement>),
      ...shared,
      'aria-disabled': off || undefined,
      onClick: (off ? (e: React.MouseEvent) => e.preventDefault() : onClick) as unknown as React.MouseEventHandler<HTMLAnchorElement>,
      ref: ref as unknown as React.Ref<HTMLAnchorElement>,
    }
    if (to !== undefined) {
      return (
        <Link to={to} state={state} {...linkProps}>
          {content}
        </Link>
      )
    }
    const label = props['aria-label']
    return (
      <a
        href={href}
        {...(external ? { target: '_blank', rel: 'noreferrer' } : null)}
        {...linkProps}
        aria-label={external && label ? `${label}, opens in a new tab` : label}
      >
        {content}
      </a>
    )
  }
  return (
    <button
      ref={ref}
      type={type ?? 'button'}
      disabled={disabled}
      // Loading keeps focus where it is, so the button is not `disabled`: it just ignores presses.
      aria-disabled={loading || undefined}
      onClick={loading ? (e) => e.preventDefault() : onClick}
      {...shared}
      {...props}
    >
      {content}
    </button>
  )
})

/* ---------- IconButton ---------- */

export type IconButtonProps = Omit<ButtonProps, 'icon' | 'children' | 'size' | 'block' | 'asChild'> & {
  /** A key of the icon registry. */
  icon: string
  /** Required: the accessible name, and the tooltip on hover and keyboard focus. */
  label: string
  /** 36 with a mouse and 44 on touch; `sm` is 28, drawn 32 on touch inside a 44 hit area. */
  size?: 'md' | 'sm'
  /** Pass `false` where the words are already on screen beside the button. */
  tooltip?: boolean | string
  /** Which side the tooltip opens on. */
  tooltipSide?: 'top' | 'right' | 'bottom' | 'left'
}

/** An icon-only button for well-known secondary actions (close, more, refresh, previous, next). */
export const IconButton = React.forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { icon, label, size = 'md', variant = 'ghost', tooltip = true, tooltipSide, className, loading, ...props },
  ref,
) {
  const small = size === 'sm'
  const button = (
    <Button
      ref={ref}
      variant={variant}
      size={small ? 'sm' : 'icon'}
      aria-label={label}
      loading={loading}
      className={cn(small && 'w-7 px-0 touch:w-8 touch:after:-inset-x-1.5', className)}
      {...props}
    >
      {loading ? null : <Icon name={icon} size={small ? 16 : 20} />}
    </Button>
  )
  if (tooltip === false) return button
  return (
    <Tooltip content={typeof tooltip === 'string' ? tooltip : label} side={tooltipSide}>
      {button}
    </Tooltip>
  )
})

/* ---------- TextLink ---------- */

export type TextLinkProps = Omit<React.AnchorHTMLAttributes<HTMLAnchorElement>, 'href'> & {
  /** A place inside the Hub. */
  to?: To
  /** Handed to the router as it is. Goes with `to`. */
  state?: unknown
  /** A place outside the Hub. */
  href?: string
  /** Opens a new tab, shows the external icon and says "opens in a new tab". */
  external?: boolean
  /** An icon before the words (Back links use `arrow-left`). */
  icon?: string
  /**
   * A link that stands alone, not inside a sentence: a section header's "Show all", a Back link. Its box
   * is 24 high with a mouse, and on touch it gets a 44px hit area (`data-hit-area`). A link inside a
   * sentence leaves this out and stays the size of its words (WCAG 2.5.8, the inline exception).
   */
  standalone?: boolean
}

/** A link in running text or at the end of a header: `accent-ink`, medium, underlined on hover. */
export const TextLink = React.forwardRef<HTMLAnchorElement, TextLinkProps>(function TextLink(
  { to, state, href, external, icon, standalone, className, children, 'aria-label': ariaLabel, ...props },
  ref,
) {
  const classes = cn(
    'inline-flex items-center gap-1 rounded-sm font-medium text-accent-ink underline-offset-3 hover:underline',
    // A short word ("Edit") still gets 44 across on touch: the hit area reaches 8px past each side.
    standalone && cn('min-h-6', touchHitArea, 'touch:after:-inset-x-2'),
    focusRing,
    className,
  )
  const hit = standalone ? { 'data-hit-area': '' } : null
  const content = (
    <>
      {icon ? <Icon name={icon} size={16} /> : null}
      {children}
      {external ? (
        <>
          <Icon name="external-link" size={16} />
          {' '}
          <span className="sr-only">(opens in a new tab)</span>
        </>
      ) : null}
    </>
  )
  const label = external && ariaLabel ? `${ariaLabel}, opens in a new tab` : ariaLabel
  if (to !== undefined) {
    return (
      <Link ref={ref} to={to} state={state} className={classes} aria-label={label} {...hit} {...props}>
        {content}
      </Link>
    )
  }
  return (
    <a
      ref={ref}
      href={href}
      className={classes}
      aria-label={label}
      {...(external ? { target: '_blank', rel: 'noreferrer' } : null)}
      {...hit}
      {...props}
    >
      {content}
    </a>
  )
})

/* ---------- Files ---------- */

type FileInputProps = React.InputHTMLAttributes<HTMLInputElement> & { [key: `data-${string}`]: string | undefined }

/**
 * A hidden file input for a thing that is not a button of its own (a menu item). Render `input` once,
 * outside the menu, so it outlives it; call `open` to show the picker. Hidden from sight, never with
 * `display: none`, so every phone browser opens the picker.
 */
export function useFilePicker({
  accept,
  onFile,
  inputProps,
}: {
  accept?: string
  onFile: (file: File) => void
  inputProps?: FileInputProps
}): { open: () => void; input: React.ReactElement } {
  const ref = React.useRef<HTMLInputElement | null>(null)
  const input = (
    <input
      ref={ref}
      type="file"
      accept={accept}
      tabIndex={-1}
      aria-hidden="true"
      className="sr-only"
      {...inputProps}
      onChange={(e) => {
        const file = e.target.files?.[0]
        e.target.value = '' // the same file can be picked again
        if (file) onFile(file)
        inputProps?.onChange?.(e)
      }}
    />
  )
  return { open: () => ref.current?.click(), input }
}

export type FileButtonProps = Omit<ButtonProps, 'onClick' | 'to' | 'href' | 'external' | 'state' | 'asChild'> & {
  /** What the picker offers: ".xml", "image/*". */
  accept?: string
  /** Gets the picked file at once. */
  onFile: (file: File) => void
  /** Attributes for the real `input type="file"` inside (a `data-testid`, so a test can set a file). */
  inputProps?: FileInputProps
}

/**
 * A button that opens the file picker and hands the file over at once. Only where the label says what
 * happens with the file and it can be done again or undone; otherwise use `FileField` and a button.
 */
export const FileButton = React.forwardRef<HTMLButtonElement, FileButtonProps>(function FileButton(
  { accept, onFile, inputProps, variant = 'secondary', children, ...props },
  ref,
) {
  const picker = useFilePicker({ accept, onFile, inputProps })
  return (
    <>
      <Button ref={ref} variant={variant} onClick={picker.open} {...props}>
        {children}
      </Button>
      {picker.input}
    </>
  )
})

/* ---------- Menu ---------- */

export type MenuProps = {
  /** The control that opens the menu, usually an `IconButton icon="ellipsis"`. The menu is named by it. */
  trigger?: React.ReactElement
  /** Names the `role="menu"` element itself. A menu opened from code always has one. */
  'aria-label'?: string
  /** Open it from code, when the thing that opens it has another job too (a drag handle). */
  open?: boolean
  onOpenChange?: (open: boolean) => void
  /** With `open`: the element the menu hangs from and gives focus back to. */
  anchor?: React.RefObject<HTMLElement | null>
  /** Which edge of the trigger the menu lines up with. */
  align?: 'start' | 'end'
  children: React.ReactNode
}

/** Gives an item the element that opened its menu. */
const MenuOpenerContext = React.createContext<React.RefObject<HTMLElement | null> | null>(null)

/** Actions on one row, or a page's overflow. Its children are `MenuItem`s. */
export function Menu({ trigger, 'aria-label': ariaLabel, open, onOpenChange, anchor, align = 'end', children }: MenuProps) {
  const proxyRef = React.useRef<HTMLSpanElement | null>(null)
  const triggerRef = React.useRef<HTMLElement | null>(null)
  // What a dialog opened by one of the items gives focus back to: the thing that opened the menu.
  const opener = anchor ?? triggerRef
  // Opened from code: the anchor is somebody else's element, so a proxy laid over it holds the menu.
  React.useLayoutEffect(() => {
    const element = anchor?.current
    if (!element) return
    element.setAttribute('aria-haspopup', 'menu')
    element.setAttribute('aria-expanded', open ? 'true' : 'false')
    const proxy = proxyRef.current
    if (open && proxy) {
      const rect = element.getBoundingClientRect()
      proxy.style.left = `${rect.left}px`
      proxy.style.top = `${rect.top}px`
      proxy.style.width = `${rect.width}px`
      proxy.style.height = `${rect.height}px`
    }
    return () => {
      element.removeAttribute('aria-haspopup')
      element.removeAttribute('aria-expanded')
    }
  }, [anchor, open])

  return (
    <MenuPrimitive.Root open={open} onOpenChange={onOpenChange}>
      {trigger ? (
        <MenuPrimitive.Trigger asChild ref={triggerRef as React.Ref<HTMLButtonElement>}>
          {trigger}
        </MenuPrimitive.Trigger>
      ) : (
        <MenuPrimitive.Trigger asChild>
          <span ref={proxyRef} aria-hidden="true" tabIndex={-1} className="pointer-events-none fixed" />
        </MenuPrimitive.Trigger>
      )}
      <MenuPrimitive.Portal>
        <MenuPrimitive.Content
          align={align}
          sideOffset={6}
          collisionPadding={8}
          aria-label={ariaLabel}
          // Radix names the menu by its trigger; an `aria-label` must win over that (the proxy has no words).
          {...(ariaLabel ? { 'aria-labelledby': undefined } : null)}
          onCloseAutoFocus={(e) => {
            // Something an item started took focus while the menu was closing (a new field, a dialog): it
            // keeps it. Only when focus is nowhere, in the menu or on its button does the button get it back.
            const active = document.activeElement
            const own = active === document.body || active === triggerRef.current || active === proxyRef.current || active === anchor?.current
            if (active && !own && !(e.currentTarget instanceof Node && e.currentTarget.contains(active))) {
              e.preventDefault()
              return
            }
            if (!anchor?.current) return
            e.preventDefault()
            anchor.current.focus()
          }}
          className={cn(
            'z-50 max-w-80 min-w-44 origin-(--radix-dropdown-menu-content-transform-origin) rounded-xl bg-surface p-2 text-fg shadow-elev-2',
            'animate-menu-in data-[state=closed]:animate-menu-out',
          )}
        >
          <MenuOpenerContext.Provider value={opener}>{children}</MenuOpenerContext.Provider>
        </MenuPrimitive.Content>
      </MenuPrimitive.Portal>
    </MenuPrimitive.Root>
  )
}


export type MenuItemProps = {
  /** A key of the icon registry, before the words. */
  icon?: string
  /** What the item does. */
  onSelect?: () => void
  /** Makes the item a link inside the Hub. */
  to?: To
  state?: unknown
  /** Makes the item a link outside the Hub (a new tab). */
  href?: string
  /** The item stays in the list and cannot be used; `reason` says why. */
  disabled?: boolean
  /** One quiet line under a disabled item's label: "Turned off in the settings". */
  reason?: string
  children: React.ReactNode
} & { [key: `data-${string}`]: string | undefined }

/** One action of a `Menu`. 36 high with a mouse, 44 on touch. */
export function MenuItem({ icon, onSelect, to, state, href, disabled, reason, children, ...props }: MenuItemProps) {
  const classes = cn(
    'flex min-h-9 cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-body text-fg select-none touch:min-h-11',
    // A disabled item stays in the list and takes focus, but it has no hover: the ring alone shows where the keys are.
    disabled ? 'cursor-default text-fg-3' : 'data-highlighted:bg-hover',
    focusRingInset,
  )
  const inner = (
    <>
      {icon ? (
        <span className="text-fg-3">
          <Icon name={icon} />
        </span>
      ) : null}
      <span className="min-w-0 flex-1">
        {children}
        {disabled && reason ? <span className="block text-meta text-fg-3">{reason}</span> : null}
      </span>
    </>
  )
  const opener = React.useContext(MenuOpenerContext)
  // A disabled item stays reachable, so nobody meets a dead item without hearing why.
  const guard = (e: Event) => {
    if (disabled) {
      e.preventDefault()
      return
    }
    // The item is gone once the menu closes: a dialog it opens returns focus to the menu's trigger.
    noteMenuTrigger(opener?.current ?? null)
    onSelect?.()
  }
  if (!disabled && to !== undefined) {
    return (
      <MenuPrimitive.Item asChild onSelect={guard} className={classes} {...props}>
        <Link to={to} state={state}>
          {inner}
        </Link>
      </MenuPrimitive.Item>
    )
  }
  if (!disabled && href !== undefined) {
    return (
      <MenuPrimitive.Item asChild onSelect={guard} className={classes} {...props}>
        <a href={href} target="_blank" rel="noreferrer">
          {inner}
          <Icon name="external-link" size={16} />
          {' '}
          <span className="sr-only">(opens in a new tab)</span>
        </a>
      </MenuPrimitive.Item>
    )
  }
  return (
    <MenuPrimitive.Item onSelect={guard} aria-disabled={disabled || undefined} className={classes} {...props}>
      {inner}
    </MenuPrimitive.Item>
  )
}

/** A hairline between groups of items. */
export function MenuSeparator() {
  return <MenuPrimitive.Separator className="-mx-2 my-2 h-px bg-line" />
}

/* ---------- Present mode ---------- */

export type PresentToggleProps = Omit<IconButtonProps, 'icon' | 'label'> & {
  /** "Present mode (hide amounts)" unless the module has better words for what it hides. */
  label?: string
}

/**
 * The eye button of Present mode, the Hub's one switch that hides amounts. It takes no state: every
 * toggle on every page follows the same switch. It goes last in a page's actions.
 */
export const PresentToggle = React.forwardRef<HTMLButtonElement, PresentToggleProps>(function PresentToggle(
  { label = 'Present mode (hide amounts)', ...props },
  ref,
) {
  const present = usePresentMode()
  return (
    <IconButton
      ref={ref}
      data-testid="present-toggle"
      icon={present.on ? 'eye-off' : 'eye'}
      label={label}
      tooltip="Present mode (Shift+P)"
      aria-pressed={present.on}
      onClick={present.toggle}
      {...props}
    />
  )
})

/**
 * The quiet "Present mode" badge that every `Page` shows beside its title while the mode is on.
 * It is also the way out: pressing it turns the mode off, so a phone can leave on every page.
 */
export const PresentBadge = React.forwardRef<HTMLButtonElement, Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, 'onClick' | 'children'>>(function PresentBadge(
  { className, ...props },
  ref,
) {
  const present = usePresentMode()
  if (!present.on) return null
  return (
    <button
      ref={ref}
      type="button"
      data-testid="present-pill"
      onClick={() => present.setOn(false)}
      title="Turn off Present mode"
      className={cn(
        'inline-flex h-5.5 shrink-0 cursor-pointer items-center gap-1 rounded-md bg-surface-2 px-1.5 text-micro font-semibold text-fg-2',
        'transition-colors hover:bg-hover',
        // Drawn 22 high like every badge; on touch its hit area is 44.
        touchHitArea,
        focusRing,
        className,
      )}
      data-hit-area=""
      {...props}
    >
      <Icon name="eye-off" size={16} />
      <span>Present mode</span>
      {' '}
      <span className="sr-only">is on. Turn it off</span>
    </button>
  )
})
