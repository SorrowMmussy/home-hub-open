import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'


// jsdom has no matchMedia. Every query answers "no" by default, so the kit's hooks see a window under
// 1024px with a mouse (useIsDesktop and useIsPhone false); a test that needs the desktop rows sets it.
export function mockMatchMedia(matches: (query: string) => boolean = () => false): void {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: matches(query),
    media: query,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  }))
}

mockMatchMedia()

afterEach(() => {
  cleanup()
  mockMatchMedia()
})
