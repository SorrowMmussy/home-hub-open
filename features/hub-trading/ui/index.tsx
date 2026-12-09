import type { FeatureModule } from '@homehub/sdk'
import { Skeleton } from '@homehub/sdk'
import { Suspense, lazy } from 'react'
import { Navigate } from 'react-router-dom'

// The spider page (canvas engine, panels, styles) is its own chunk: nothing of it loads until
// someone opens /trading/spider.
const SpiderPage = lazy(() => import('./spider/page'))
// Contrarian (sleeve D) is its own chunk too, and so is its Home
// widget: its code loads only when the widget is on Home.
const ContrarianApp = lazy(() => import('./contrarian/app'))
const ContrarianWidget = lazy(() => import('./contrarian/widget'))

function SpiderRoute() {
  return (
    <Suspense
      fallback={
        <div role="status" aria-label="Loading the spider" className="flex flex-col gap-3">
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-[520px] w-full" />
        </div>
      }
    >
      <SpiderPage />
    </Suspense>
  )
}

function ContrarianRoute() {
  return (
    <Suspense
      fallback={
        // The shape of a Contrarian page while its chunk loads: the title, the scanner line, the tabs, the sheet.
        <div role="status" aria-label="Loading Contrarian" data-first-load="" className="flex flex-col gap-3">
          <Skeleton className="h-9 w-48" />
          <Skeleton className="h-5 w-72 max-w-full" />
          <Skeleton className="h-10 w-80 max-w-full" />
          <Skeleton className="h-[520px] w-full rounded-xl" />
        </div>
      }
    >
      <ContrarianApp />
    </Suspense>
  )
}

/** `/trading` opens the spider. */
function TradingHome() {
  return <Navigate to="/trading/spider" replace />
}

const trading: FeatureModule = {
  id: 'trading',
  name: 'Trading',
  nav: [
    { label: 'Spider', path: '/trading/spider', icon: 'activity' },
    { label: 'Contrarian', path: '/trading/contrarian', icon: 'scale' },
  ],
  routes: [
    { path: '/trading', component: TradingHome },
    { path: '/trading/spider', component: SpiderRoute },
    { path: '/trading/contrarian/*', component: ContrarianRoute },
  ],
  panels: [
    {
      id: 'contrarian-holdings',
      title: 'Contrarian',
      description: 'Your holdings: weight, profit or loss, and how far each is from its sell point.',
      component: ContrarianWidget,
      icon: 'scale',
      size: 'wide',
      href: '/trading/contrarian',
    },
  ],
}

export default trading
