import { cn, focusRing, focusRingInset } from '@homehub/sdk'

/*
 * The looks of the shell's entries, shared by the menu, the theme button and the person's row.
 * The current entry is never marked by colour alone: it also has a bar on its edge and `aria-current`.
 */

/** An entry of the sidebar: 36 high with a mouse, 44 on touch; an icon and a label, or the icon alone in the rail. */
export const sideItem = cn(
  'relative flex h-9 shrink-0 cursor-pointer items-center gap-3 rounded-lg px-3 font-medium transition-colors touch:h-11',
  'max-xl:justify-center max-xl:px-0',
  focusRing,
)
export const sideRest = 'text-fg-2 hover:bg-hover hover:text-fg active:bg-press'
export const sideCurrent =
  'bg-accent-soft text-accent-ink before:absolute before:inset-y-1.5 before:left-0 before:w-0.75 before:rounded-r-sm before:bg-accent'

/** A place in the phone dock: a 24px icon over a 12px label. */
export const dockItem = cn(
  'relative flex h-(--dock-h) min-w-0 cursor-pointer flex-col items-center justify-center gap-0.5 text-micro font-medium transition-colors',
  focusRingInset,
)
export const dockRest = 'text-fg-3 hover:text-fg active:bg-press'
export const dockCurrent =
  'text-accent-ink before:absolute before:top-0 before:left-1/2 before:h-0.5 before:w-6 before:-translate-x-1/2 before:bg-accent'

/** A row of the More sheet: 48 high. */
export const sheetRow = cn(
  'relative flex h-12 w-full cursor-pointer items-center gap-3 rounded-lg px-3 text-left font-medium transition-colors',
  focusRingInset,
)
export const sheetRest = 'text-fg hover:bg-hover active:bg-press'
