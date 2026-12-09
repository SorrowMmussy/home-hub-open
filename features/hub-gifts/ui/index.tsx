import { iconNames, type FeatureModule } from '@homehub/sdk'
import { lazy } from 'react'
import { GiftsApp } from './frame'

// `gift` is in the SDK icon registry on newer cores; older ones fall back to the heart.
const icon = iconNames.includes('gift') ? 'gift' : 'heart'

// A Home widget's code loads only when the widget is on Home.
const HomePanel = lazy(() => import('./home-panel'))
const BirthdaysPanel = lazy(() => import('./birthdays-panel'))

const gifts: FeatureModule = {
  id: 'gifts',
  name: 'Gifts',
  nav: [{ label: 'Gifts', path: '/gifts', icon }],
  routes: [{ path: '/gifts/*', component: GiftsApp }],
  panels: [
    {
      id: 'gifts-today',
      title: 'Gifts',
      description: "Today's gift to give and how many things to buy now.",
      component: HomePanel,
      icon,
      href: '/gifts',
    },
    {
      id: 'gifts-birthdays',
      title: 'Upcoming birthdays',
      description: 'The next birthdays, with a tick for each gift you have bought.',
      component: BirthdaysPanel,
      icon,
      href: '/gifts?tab=birthdays',
    },
  ],
}

export default gifts
