// Helpers of the UI tests (not a test file): render a screen inside the Contrarian app with the
// mock API of mock.ts behind `fetch`.
import { Toaster, TooltipProvider, dismissToast, setPresentMode } from '@homehub/sdk'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { vi } from 'vitest'
import { ContrarianApp } from './app'
import { SCENES, mockFetch, type Handler, type MockRequest, type Scene } from './mock'

export type Setup = { scene?: Scene; handler?: Handler; present?: boolean }

/** Every request the app made, in order (method and path with query). */
export const requests: MockRequest[] = []

/** Stubs `fetch` with the mock API and returns the request log. */
export function stubApi({ scene, handler }: Setup = {}) {
  const current = scene ?? SCENES.showroom()
  requests.length = 0
  const fetcher = mockFetch(() => current, {
    handler: (req) => {
      requests.push(req)
      return handler?.(req)
    },
  })
  vi.stubGlobal('fetch', fetcher)
  return requests
}

function LocationProbe() {
  const location = useLocation()
  return <output data-testid="location" hidden>{`${location.pathname}${location.search}`}</output>
}

/** The whole Contrarian app at `path` (default Holdings) on the showroom scene. */
export function renderApp(path = '/trading/contrarian', setup: Setup = {}) {
  setPresentMode(Boolean(setup.present))
  dismissToast()
  const log = stubApi(setup)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path="/trading/contrarian/*" element={<ContrarianApp />} />
            <Route path="*" element={<p>Outside Contrarian</p>} />
          </Routes>
          <LocationProbe />
        </MemoryRouter>
        <Toaster />
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return { ...view, client, requests: log }
}

/** Renders any element with the query client, tooltips and a router (the widget). */
export function renderWith(element: React.ReactElement, setup: Setup = {}) {
  setPresentMode(Boolean(setup.present))
  dismissToast()
  const log = stubApi(setup)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter>{element}</MemoryRouter>
        <Toaster />
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return { ...view, client, requests: log }
}

export function currentUrl(): string {
  return document.querySelector('[data-testid="location"]')?.textContent ?? ''
}

/**
 * Every digit that sits next to a "€" or before "shares" in the text, the accessible names, the
 * titles and the screen-reader text (table twins, meter values): none in Present mode.
 */
export function leakedAmounts(root: HTMLElement): string[] {
  const texts = [root.textContent ?? '']
  for (const el of root.querySelectorAll('[aria-label],[title]')) {
    texts.push(el.getAttribute('aria-label') ?? '', el.getAttribute('title') ?? '')
  }
  const out: string[] = []
  for (const t of texts) {
    for (const m of t.matchAll(/€\s?[−-]?\d|\d\s?€|EUR\s?\d|\d[\d.,]*\s?shares?\b/g)) out.push(m[0])
  }
  return out
}
