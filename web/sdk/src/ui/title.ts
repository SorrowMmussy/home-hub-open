// The browser tab's title (`Page`). The one file in the kit allowed to hold the
// " · " separator: it is the browser tab title, not text on the page.
import { useEffect } from 'react'

const HUB = 'Home Hub'
const SEPARATOR = ' · '

/** The title `usePageTitle` writes for these parts: empty and missing parts are skipped. */
export function pageTitle(...parts: (string | null | undefined | false)[]): string {
  return [...parts.filter((p): p is string => typeof p === 'string' && p.trim() !== ''), HUB].join(SEPARATOR)
}

/**
 * Sets the browser tab's title from the most specific part to the module, then "Home Hub", and puts
 * the previous title back on unmount. Empty or undefined parts are skipped.
 *
 * @example usePageTitle('Payments', 'Budget') // document.title is "Payments · Budget · Home Hub"
 */
export function usePageTitle(...parts: (string | null | undefined | false)[]): void {
  const title = pageTitle(...parts)
  useEffect(() => {
    const previous = document.title
    document.title = title
    return () => {
      document.title = previous
    }
  }, [title])
}
