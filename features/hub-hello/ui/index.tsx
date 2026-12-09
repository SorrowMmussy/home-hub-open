// What the Hub's web app takes from this widget: the default export below. The Hub builds it in
// when the folder name is in HUB_FEATURES (`hub-hello`).
import type { FeatureModule } from '@homehub/sdk'
import { lazy } from 'react'
import HelloPage from './page'

const hello: FeatureModule = {
  id: 'hello', // the same as the entry point name in pyproject.toml
  name: 'Hello',
  spaces: 'personal', // a hint for the widget picker; the server's ModuleSpec decides
  // One menu item. `icon` is a name from the kit's icon list (`iconNames`).
  nav: [{ label: 'Hello', path: '/hello', icon: 'book' }],
  routes: [{ path: '/hello', component: HelloPage }],
  // Widgets people can add to Home. The id is saved in their layout as `hello:notes`: keep it stable.
  panels: [
    {
      id: 'notes',
      title: 'Hello notes',
      description: 'Your three newest notes.',
      component: lazy(() => import('./panel')),
      icon: 'book',
      href: '/hello',
    },
  ],
}

export default hello
