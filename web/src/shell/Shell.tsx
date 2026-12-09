import {
  Count,
  Dialog,
  DialogContent,
  DialogTrigger,
  Icon,
  IconButton,
  Toaster,
  Tooltip,
  cn,
  focusRing,
  useIsPhone,
  useIsXl,
  usePresentMode,
} from '@homehub/sdk'
import type { FeatureNavCount, FeatureNavItem } from '@homehub/sdk'
import { Component, forwardRef, useId, useLayoutEffect, useState, type AnchorHTMLAttributes, type ReactNode } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { nameOf, useLogout, type Me } from '../auth'
import { dockEntries, orderForDock, splitDock, type DockEntry } from './dock'
import { dockCurrent, dockItem, dockRest, sheetRest, sheetRow, sideCurrent, sideItem, sideRest } from './items'
import Logo from './Logo'
import { usePresentShortcut } from './present-shortcut'
import ThemePicker from './ThemePicker'

/* ---------- counts: "this many things wait for you" ---------- */

/** A module's count hook may throw. The menu must not: a count that fails shows nothing. */
class CountBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  render() {
    return this.state.failed ? null : this.props.children
  }
}

/**
 * `pill` sits at the right of a labelled entry, `dot` on the corner of a rail icon, `badge` on a dock icon,
 * `moreDot` on the dock's More icon.
 */
type CountShape = 'pill' | 'dot' | 'badge' | 'moreDot'

const dotTone = { quiet: 'bg-fg-3', accent: 'bg-accent', out: 'bg-out' }

function CountOf({ useCount, shape }: { useCount: () => FeatureNavCount | null; shape: CountShape }) {
  const count = useCount()
  if (!count || count.value <= 0) return null
  const tone = count.tone ?? 'accent'
  if (shape === 'dot' || shape === 'moreDot') {
    const place = shape === 'dot' ? 'top-1.5 right-4' : '-top-0.5 -right-1'
    return <span role="img" aria-label={count.label} className={cn('absolute size-2 rounded-full', place, dotTone[tone])} />
  }
  return (
    <Count
      value={count.value}
      label={count.label}
      tone={tone}
      className={shape === 'badge' ? 'absolute -top-1.5 left-1/2 ml-1' : undefined}
    />
  )
}

/** The count of one menu entry, if its module reports one. 0 or nothing shows nothing. */
function NavCount({ item, shape }: { item: FeatureNavItem; shape: CountShape }) {
  if (!item.useCount) return null
  return (
    <CountBoundary>
      <CountOf useCount={item.useCount} shape={shape} />
    </CountBoundary>
  )
}

/* ---------- sidebar (from md): labels from xl, an icon rail below ---------- */

/**
 * One entry of the sidebar. Its own component with a plain `className`, because the rail wraps it in a
 * `Tooltip`, and a tooltip trigger merges class names as strings: NavLink's function form would be lost.
 */
const SideLink = forwardRef<HTMLAnchorElement, { entry: DockEntry; labels: boolean } & Omit<AnchorHTMLAttributes<HTMLAnchorElement>, 'href' | 'children'>>(
  function SideLink({ entry, labels, className, ...props }, ref) {
    const { item, end } = entry
    return (
      <NavLink ref={ref} to={item.path} end={end} {...props} className={({ isActive }) => cn(sideItem, isActive ? sideCurrent : sideRest, className)}>
        {({ isActive }) => (
          <>
            <span className={isActive ? undefined : 'text-fg-3'}>
              <Icon name={item.icon} />
            </span>
            <span className="min-w-0 flex-1 truncate max-xl:sr-only">{item.label}</span>
            <NavCount item={item} shape={labels ? 'pill' : 'dot'} />
          </>
        )}
      </NavLink>
    )
  },
)

function SideItem({ entry, labels }: { entry: DockEntry; labels: boolean }) {
  if (labels) return <SideLink entry={entry} labels />
  return (
    <Tooltip content={entry.item.label} side="right">
      <SideLink entry={entry} labels={false} />
    </Tooltip>
  )
}

function Avatar({ name }: { name: string }) {
  return (
    <span
      aria-hidden="true"
      className="grid size-6 shrink-0 place-items-center rounded-full border border-line bg-surface-2 text-micro font-semibold text-fg-2"
    >
      {(Array.from(name.trim())[0] ?? '?').toUpperCase()}
    </span>
  )
}

/**
 * The person's row: opens Account (name, password, sharing, log; the owner reaches Household from there).
 * Its name starts with where it goes and holds the words on screen, so "Account" and the person's name both find it.
 */
function AccountLink({ name, look, labels = true, onPick }: { name: string; look: 'side' | 'sheet'; labels?: boolean; onPick?: () => void }) {
  const { pathname } = useLocation()
  const here = pathname === '/account' || pathname === '/household'
  const link = (
    <Link
      to="/account"
      aria-current={pathname === '/account' ? 'page' : undefined}
      onClick={onPick}
      className={
        look === 'sheet'
          ? cn(sheetRow, here ? sideCurrent : sheetRest)
          : cn(sideItem, 'min-w-0 flex-1 max-xl:flex-none', here ? sideCurrent : sideRest)
      }
    >
      <Avatar name={name} />
      {/* Named by its own words ("Account, Ana"), so the name on screen is always part of it (WCAG 2.5.3). */}
      <span className="sr-only">Account,</span>{' '}
      <span className={cn('min-w-0 flex-1 truncate', look === 'side' && 'max-xl:sr-only')}>{name}</span>
    </Link>
  )
  if (look === 'sheet' || labels) return link
  return (
    <Tooltip content={`Account, ${name}`} side="right">
      {link}
    </Tooltip>
  )
}

function Sidebar({ entries, name, onSignOut, signingOut }: { entries: DockEntry[]; name: string; onSignOut: () => void; signingOut: boolean }) {
  const labels = useIsXl()
  return (
    <nav
      aria-label="Main"
      className="fixed inset-y-0 left-0 z-30 flex w-(--shell-left) flex-col gap-0.5 overflow-y-auto border-r border-line px-3 py-4"
    >
      {/* The banner landmark already says "Home Hub" to a screen reader. */}
      <div aria-hidden="true" className="mb-3 flex h-10 shrink-0 items-center gap-2.5 px-3 font-semibold max-xl:justify-center max-xl:px-0">
        <Logo />
        <span className="max-xl:hidden">Home Hub</span>
      </div>
      {entries.map((entry) => (
        <SideItem key={`${entry.item.path}:${entry.item.label}`} entry={entry} labels={labels} />
      ))}
      <div className="mt-auto flex shrink-0 flex-col gap-0.5 pt-3">
        <ThemePicker labels={labels} />
        <div className="flex items-center gap-1 max-xl:flex-col max-xl:items-stretch max-xl:gap-0.5">
          <AccountLink name={name} look="side" labels={labels} />
          <IconButton
            icon="log-out"
            label="Sign out"
            tooltipSide="right"
            onClick={onSignOut}
            disabled={signingOut}
            className="max-xl:w-full"
          />
        </div>
      </div>
    </nav>
  )
}

/* ---------- dock (phone): Home, three modules, More ---------- */

function DockLink({ entry }: { entry: DockEntry }) {
  const { item, end } = entry
  const id = useId()
  return (
    // The count sits on the icon, before the label. Named in reading order instead: "Tasks 3 waiting for you".
    <NavLink
      to={item.path}
      end={end}
      aria-labelledby={`${id}-label ${id}-count`}
      className={({ isActive }) => cn(dockItem, isActive ? dockCurrent : dockRest)}
    >
      <span className="relative">
        <Icon name={item.icon} size={24} />
        <span id={`${id}-count`}>
          <NavCount item={item} shape="badge" />
        </span>
      </span>
      <span id={`${id}-label`} className="max-w-full px-0.5 whitespace-nowrap">
        {item.label}
      </span>
    </NavLink>
  )
}

/** The fifth place: a sheet with every other module, then the person's row, Theme and Sign out. */
function MoreSheet({ items, name, onSignOut, signingOut }: { items: DockEntry[]; name: string; onSignOut: () => void; signingOut: boolean }) {
  const [open, setOpen] = useState(false)
  const close = () => setOpen(false)
  const id = useId()
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger aria-labelledby={`${id}-label ${id}-count`} className={cn(dockItem, dockRest, 'data-[state=open]:text-fg')}>
        <span className="relative">
          <Icon name="menu" size={24} />
          {/* What waits in a module under More still shows on the dock: one dot for all of them. */}
          <span id={`${id}-count`}>
            {items.map(({ item }) => (
              <NavCount key={`${item.path}:${item.label}`} item={item} shape="moreDot" />
            ))}
          </span>
        </span>
        <span id={`${id}-label`} className="max-w-full px-0.5 whitespace-nowrap">
          More
        </span>
      </DialogTrigger>
      <DialogContent
        title="More"
        // Radix skips links when it picks the first thing to focus, which would land on Theme, past every
        // module. The sheet is a list of places, so focus starts on the first one.
        onOpenAutoFocus={(event) => {
          // The first module, or the person's row when every module fits the dock.
          const first = (event.currentTarget as HTMLElement | null)?.querySelector<HTMLElement>('a[href]')
          if (!first) return
          event.preventDefault()
          first.focus()
        }}
      >
        {items.length > 0 ? (
          <>
            <nav aria-label="More modules">
              <ul className="-mx-3 flex flex-col">
                {items.map(({ item, end }) => (
                  <li key={`${item.path}:${item.label}`}>
                    <NavLink to={item.path} end={end} onClick={close} className={({ isActive }) => cn(sheetRow, isActive ? sideCurrent : sheetRest)}>
                      <span className="text-fg-3">
                        <Icon name={item.icon} />
                      </span>
                      <span className="min-w-0 flex-1 truncate">{item.label}</span>
                      <NavCount item={item} shape="pill" />
                    </NavLink>
                  </li>
                ))}
              </ul>
            </nav>
            <div className="my-2 h-px bg-line" />
          </>
        ) : null}
        <div className="-mx-3 flex flex-col">
          <AccountLink name={name} look="sheet" onPick={close} />
          <ThemePicker look="sheet" />
          <button type="button" onClick={onSignOut} disabled={signingOut} className={cn(sheetRow, sheetRest, 'disabled:opacity-50')}>
            <span className="text-fg-3">
              <Icon name="log-out" />
            </span>
            Sign out
          </button>
        </div>
      </DialogContent>
    </Dialog>
  )
}

function Dock({ entries, name, onSignOut, signingOut }: { entries: DockEntry[]; name: string; onSignOut: () => void; signingOut: boolean }) {
  const { pathname } = useLocation()
  const { dock, more } = splitDock(orderForDock(entries), pathname)
  return (
    <nav
      aria-label="Main"
      className="fixed inset-x-0 bottom-0 z-30 grid auto-cols-fr grid-flow-col border-t border-line bg-surface pb-[env(safe-area-inset-bottom)]"
    >
      {dock.map((entry) => (
        <DockLink key={`${entry.item.path}:${entry.item.label}`} entry={entry} />
      ))}
      <MoreSheet items={more} name={name} onSignOut={onSignOut} signingOut={signingOut} />
    </nav>
  )
}

/* ---------- the frame ---------- */

export default function Shell({ user, nav }: { user: Me; nav: FeatureNavItem[] }) {
  const logout = useLogout()
  const phone = useIsPhone()
  const present = usePresentMode()
  usePresentShortcut(present.toggle)
  // The sidebar shows every module in nav order; the phone dock uses DOCK_PRIORITY.
  const entries = dockEntries([{ label: 'Home', path: '/', icon: 'home' }, ...nav])
  const name = nameOf(user)
  const signOut = () => logout.mutate()

  // The frame's sizes live in CSS (`--shell-left`, `--shell-bottom`, `--shell-top`); they apply while the
  // shell is on screen, so the sign-in page has none. Before paint, so the first frame is already in place.
  useLayoutEffect(() => {
    document.documentElement.setAttribute('data-shell', '')
    return () => document.documentElement.removeAttribute('data-shell')
  }, [])

  return (
    <div className="min-h-dvh">
      <a
        href="#main"
        className={cn(
          'sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50',
          'focus:rounded-lg focus:bg-accent focus:px-4 focus:py-3 focus:font-medium focus:text-accent-fg',
          focusRing,
        )}
      >
        Skip to content
      </a>

      {/* There is no top bar: the page header is the top of the screen. One banner stays for screen readers. */}
      <header className="sr-only">Home Hub</header>

      {phone ? (
        <Dock entries={entries} name={name} onSignOut={signOut} signingOut={logout.isPending} />
      ) : (
        <Sidebar entries={entries} name={name} onSignOut={signOut} signingOut={logout.isPending} />
      )}

      <div className="pl-(--shell-left)">
        <main
          id="main"
          tabIndex={-1}
          className="mx-auto w-full max-w-[calc(var(--page-max)+2*var(--page-x))] px-(--page-x) pt-8 pb-16 outline-none max-md:pt-4 max-md:pb-[calc(var(--shell-bottom)+2rem)]"
        >
          <span className="sr-only" data-testid="user-name">
            {name}
          </span>
          <Outlet />
        </main>
      </div>
      <Toaster />
    </div>
  )
}
