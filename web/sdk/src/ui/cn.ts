import { clsx, type ClassValue } from 'clsx'
import { extendTailwindMerge } from 'tailwind-merge'

// tailwind-merge must know the Hub's own names, or it takes `text-title` for a text colour and drops it
// when a colour follows (`cn('text-meta', 'text-fg-2')`). The lists mirror `@theme` in web/src/index.css.
const merge = extendTailwindMerge({
  extend: {
    theme: {
      text: ['micro', 'meta', 'body', 'field', 'lead', 'heading', 'title', 'figure', 'display'],
      shadow: ['elev-1', 'elev-2', 'elev-3'],
      animate: ['fade-in', 'fade-out', 'dialog-in', 'dialog-out', 'sheet-in', 'sheet-out', 'menu-in', 'menu-out', 'open', 'skeleton'],
    },
  },
})

/** Joins class names; of two that set the same thing, the later one wins. */
export function cn(...inputs: ClassValue[]): string {
  return merge(clsx(inputs))
}
