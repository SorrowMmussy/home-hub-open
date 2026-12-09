import { userStorage } from '@homehub/sdk'
import { useEffect } from 'react'

// Shift+P flips Present mode on every page. A person can turn the shortcut off on the Account page
// (WCAG 2.1.4 asks for a way to turn a letter shortcut off); the choice is kept per person on this device.
const store = userStorage('core')
const NAME = 'present-shortcut'

export const presentShortcut = {
  /** On unless the person turned it off. */
  on: (): boolean => store.get(NAME) !== 'off',
  set: (on: boolean): void => {
    if (on) store.remove(NAME)
    else store.set(NAME, 'off')
  },
}

function typing(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (target.isContentEditable) return true
  return target.closest('input, textarea, select, [contenteditable=""], [contenteditable="true"]') !== null
}

/**
 * The shell's Shift+P. A module may still listen for the key itself: its listener is added after the
 * shell's, so it runs after it, flips the mode and prevents the default. The shell therefore waits one task and flips only when nobody took the key: one press,
 * one flip.
 */
export function usePresentShortcut(toggle: () => void): void {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== 'p' || !e.shiftKey || e.ctrlKey || e.metaKey || e.altKey || e.repeat) return
      if (typing(e.target) || !presentShortcut.on()) return
      setTimeout(() => {
        if (!e.defaultPrevented) toggle()
      }, 0)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [toggle])
}
