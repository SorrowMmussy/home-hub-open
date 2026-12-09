// The one place for the breakpoints in code. Each hook follows one media query
// through `matchMedia`; without `matchMedia` (a unit test) they answer as a wide desktop window
// with a mouse.
import { useSyncExternalStore } from 'react'

/** Under 768px. */
const PHONE = '(width < 48rem)'
/** 1024px and up. */
const DESKTOP = '(width >= 64rem)'
/** 1280px and up. */
const XL = '(width >= 80rem)'
/** The same condition as the CSS variant `touch`. */
const TOUCH = '(pointer: coarse), (width < 48rem)'

function mediaList(query: string): MediaQueryList | null {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function' ? window.matchMedia(query) : null
}

type Store = { subscribe: (onChange: () => void) => () => void; read: () => boolean; fallback: () => boolean }

/** One store per query, made once, so React never resubscribes on a render. */
function store(query: string, fallback: boolean): Store {
  return {
    subscribe: (onChange) => {
      const list = mediaList(query)
      if (!list) return () => {}
      if (typeof list.addEventListener === 'function') {
        list.addEventListener('change', onChange)
        return () => list.removeEventListener('change', onChange)
      }
      // Safari before 14 only knows the old pair.
      list.addListener(onChange)
      return () => list.removeListener(onChange)
    },
    read: () => mediaList(query)?.matches ?? fallback,
    fallback: () => fallback,
  }
}

const phone = store(PHONE, false)
const desktop = store(DESKTOP, true)
const xl = store(XL, true)
const touch = store(TOUCH, false)

function useMedia({ subscribe, read, fallback }: Store): boolean {
  return useSyncExternalStore(subscribe, read, fallback)
}

/**
 * True on a phone-width window (under 768px).
 *
 * @example const phone = useIsPhone() // false in a 1024px window
 */
export function useIsPhone(): boolean {
  return useMedia(phone)
}

/**
 * True from 1024px up (split views side by side).
 *
 * @example const desktop = useIsDesktop() // true in a 1024px window
 */
export function useIsDesktop(): boolean {
  return useMedia(desktop)
}

/**
 * True from 1280px up (the sidebar shows its labels).
 *
 * @example const xl = useIsXl() // false in a 1024px window
 */
export function useIsXl(): boolean {
  return useMedia(xl)
}

/**
 * True on touch: a coarse pointer, or a window under 768px (the same condition as the `touch` variant).
 *
 * @example const touch = useIsTouch() // true on a phone
 */
export function useIsTouch(): boolean {
  return useMedia(touch)
}
