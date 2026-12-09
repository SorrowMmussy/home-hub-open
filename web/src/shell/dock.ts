import type { FeatureNavItem } from '@homehub/sdk'

/** The places of the phone dock: Home, three modules and "More", which is always the fifth. */
export const DOCK_SLOTS = 5

/**
 * Phone dock order: Home, then these modules, then the rest in nav order
 * (HUB_FEATURES order). Paths not in this build are skipped, so it works for any module count.
 * The desktop rail keeps the nav order.
 */
export const DOCK_PRIORITY: readonly string[] = ['/budget', '/fitness', '/tasks']

export type DockEntry = { item: FeatureNavItem; end: boolean }

/** Pair each item with NavLink `end`: exact match for Home (first) and for any parent of another item (Budget vs Review). */
export function dockEntries(items: FeatureNavItem[]): DockEntry[] {
  return items.map((item, i) => ({
    item,
    end: i === 0 || items.some((o) => o !== item && o.path.startsWith(`${item.path}/`)),
  }))
}

/** Home stays first; items whose path is in `priority` follow in that order; the rest keep their order. */
export function orderForDock(entries: DockEntry[], priority: readonly string[] = DOCK_PRIORITY): DockEntry[] {
  const [home, ...rest] = entries
  if (!home) return entries
  const rank = (e: DockEntry) => {
    const i = priority.indexOf(e.item.path)
    return i === -1 ? priority.length : i
  }
  // Array.prototype.sort is stable, so unranked items keep the nav order.
  return [home, ...rest.sort((a, b) => rank(a) - rank(b))]
}

/** Same rule React Router's NavLink uses, so the dock and the links agree on which item is active. */
export function isEntryActive({ item, end }: DockEntry, pathname: string): boolean {
  const path = item.path.replace(/\/+$/, '') || '/'
  const current = pathname.replace(/\/+$/, '') || '/'
  if (current === path) return true
  if (end) return false
  return current.startsWith(path === '/' ? '/' : `${path}/`)
}

/**
 * Split the nav into what the phone dock shows and what goes into the More sheet.
 * "More" always takes the last place, because the phone has no top bar and the sheet also holds Account,
 * Theme and Sign out. So the dock shows the first `slots - 1` items, and if the current page is one of the
 * others it takes the last of those places: the current page is always in the dock.
 */
export function splitDock(
  entries: DockEntry[],
  pathname: string,
  slots = DOCK_SLOTS,
): { dock: DockEntry[]; more: DockEntry[] } {
  const shown = slots - 1 // one place is the More button
  if (entries.length <= shown) return { dock: entries, more: [] }
  const active = entries.find((e) => isEntryActive(e, pathname))
  const dock = entries.slice(0, shown)
  if (active && !dock.includes(active)) dock[shown - 1] = active
  return { dock, more: entries.filter((e) => !dock.includes(e)) }
}
