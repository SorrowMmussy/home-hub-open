// The Fitness module for the Hub: one menu item, one route
// for everything under /fitness, and the Home card. The screens are their own chunk, loaded when
// /fitness is first opened (like hub-trading's spider page); the Home card is another, loaded only
// when the widget is on Home (the core renders every widget inside Suspense).
import type { FeatureModule } from '@homehub/sdk'
import { Skeleton } from '@homehub/sdk'
import { Suspense, lazy } from 'react'

const App = lazy(() => import('./app'))
const FitnessSummary = lazy(() => import('./summary'))

/** Everything under /fitness. */
export function FitnessApp() {
  return (
    <Suspense
      fallback={
        <div role="status" aria-label="Loading Fitness" className="flex flex-col gap-6">
          <Skeleton className="h-[34px] w-32" />
          <Skeleton className="h-11 w-full" />
          <Skeleton className="h-[330px] w-full" />
        </div>
      }
    >
      <App />
    </Suspense>
  )
}

const fitness: FeatureModule = {
  id: 'fitness',
  name: 'Fitness',
  nav: [{ label: 'Fitness', path: '/fitness', icon: 'dumbbell' }],
  routes: [{ path: '/fitness/*', component: FitnessApp }],
  panels: [
    {
      id: 'fitness-today',
      title: 'Fitness',
      description: "Today's calories and protein, your next meal, workout and weight.",
      component: FitnessSummary,
      order: 20,
      icon: 'dumbbell',
      href: '/fitness',
      size: 'normal',
    },
  ],
}

export default fitness
