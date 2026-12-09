import type { FeatureModule } from '@homehub/sdk'
import { lazy } from 'react'
import { MorningApp } from './frame'

// The Home widget's code loads only when the widget is on Home.
const TodayPanel = lazy(() => import('./today-panel'))

const morning: FeatureModule = {
  id: 'morning',
  name: 'Morning',
  // Every person has their own mornings; never shared, so no space switcher.
  spaces: 'personal',
  nav: [{ label: 'Morning', path: '/morning', icon: 'sun' }],
  routes: [{ path: '/morning/*', component: MorningApp }],
  // First on Home: the day's one thing is what the Home screen opens with.
  panels: [
    {
      id: 'morning-today',
      title: 'Today',
      description: "Today's one thing to tick off, with a gentle two-minute start.",
      component: TodayPanel,
      order: -1,
      icon: 'sun',
      href: '/morning',
    },
  ],
}

export default morning
