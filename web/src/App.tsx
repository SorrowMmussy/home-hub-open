import { ErrorState, Skeleton, TooltipProvider, api, onActiveSpaceChange, usePageTitle } from '@homehub/sdk'
import type { FeatureModule } from '@homehub/sdk'
import { QueryClient, QueryClientProvider, useQueryClient } from '@tanstack/react-query'
import { Suspense, lazy, useEffect, useMemo, useState } from 'react'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { meKey, resetSession, useMe } from './auth'
import { features as generated } from './features.generated'
import AccountPage from './pages/Account'
import Home from './pages/Home'
import HouseholdPage from './pages/Household'
import JoinPage from './pages/Join'
import LoginPage from './pages/Login'
import NotFound from './pages/NotFound'
import { buildRegistry } from './registry'
import Shell from './shell/Shell'
import { ThemeProvider } from './theme'

// The kit gallery is a reference page, not in the menu: its code loads only when someone opens /kit.
const KitPage = lazy(() => import('./pages/Kit'))

/** What a whole page shows while it is not there yet. */
function PageLoading() {
  return (
    <div role="status" aria-label="Loading" className="flex flex-col gap-3">
      <Skeleton className="h-8 w-48" />
      <Skeleton className="h-4 w-72 max-w-full" />
    </div>
  )
}

export function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        // No polling, no surprise refetches: data refreshes on mount when stale or on user action.
        refetchOnWindowFocus: false,
        refetchOnReconnect: false,
        staleTime: 60_000,
        retry: false,
      },
    },
  })
}

/**
 * The app could not ask who is signed in. It stands where the whole page would be, so its title is the
 * page's `h1` and the tab says it too (WCAG 2.4.2, one `h1` per page).
 */
function CannotReach({ onRetry }: { onRetry: () => void }) {
  usePageTitle('Cannot reach the Hub')
  return (
    <ErrorState size="page" level={1} focus title="Cannot reach the Hub" body="Check your connection and try again." onRetry={onRetry} />
  )
}

function Protected({ registry }: { registry: ReturnType<typeof buildRegistry> }) {
  const me = useMe()
  const location = useLocation()
  if (me.isPending) {
    return (
      <div className="px-(--page-x) pt-8 max-md:pt-4">
        <PageLoading />
      </div>
    )
  }
  if (me.isError) {
    return <CannotReach onRetry={() => void me.refetch()} />
  }
  if (!me.data) {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  }
  return <Shell user={me.data} nav={registry.nav} />
}

export function AppRoutes({ modules }: { modules: FeatureModule[] }) {
  const qc = useQueryClient()
  const me = useMe()
  const allowedList = me.data?.modules
  // Feature ids equal the server's module names. A server without `modules` (older than the
  // family API) does not filter.
  const registry = useMemo(
    () => buildRegistry(modules, allowedList ? new Set(allowedList.map((m) => m.name)) : undefined),
    [modules, allowedList],
  )

  // Names for the owner's module ticks: every installed feature, not only the ones the owner opens.
  const moduleNames = useMemo(() => Object.fromEntries(modules.map((m) => [m.id, m.name])), [modules])

  // A 401 from any call means the session ended: drop cached data and show the login page.
  // A space switch in a module drops every cached module answer, so nothing crosses spaces.
  useEffect(() => {
    api.setUnauthorizedHandler(() => resetSession(qc, null))
    onActiveSpaceChange(() => qc.removeQueries({ predicate: (q) => q.queryKey[0] !== meKey[0] }))
    return () => {
      api.setUnauthorizedHandler(undefined)
      onActiveSpaceChange(undefined)
    }
  }, [qc])

  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/join/:token" element={<JoinPage />} />
      <Route element={<Protected registry={registry} />}>
        <Route index element={<Home widgets={registry.widgets} />} />
        <Route path="/account" element={<AccountPage />} />
        <Route path="/household" element={<HouseholdPage moduleNames={moduleNames} />} />
        <Route
          path="/kit"
          element={
            <Suspense fallback={<PageLoading />}>
              <KitPage />
            </Suspense>
          }
        />
        {registry.routes.map((r) => (
          <Route key={r.path} path={r.path} element={<r.component />} />
        ))}
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  )
}

export default function App({ modules = generated }: { modules?: FeatureModule[] }) {
  const client = useState(makeQueryClient)[0]
  return (
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <TooltipProvider delayDuration={300}>
          <BrowserRouter>
            <AppRoutes modules={modules} />
          </BrowserRouter>
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>
  )
}
