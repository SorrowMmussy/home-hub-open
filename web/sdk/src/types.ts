import type { ComponentType } from 'react'

/** What a module's menu entry reports as waiting. `label` is the whole phrase for screen readers. */
export type FeatureNavCount = { value: number; label: string; tone?: 'quiet' | 'accent' | 'out' }

/** A navigation entry. `icon` is a name from {@link iconNames}; unknown names get a neutral dot. */
export type FeatureNavItem = {
  label: string
  path: string
  icon: string
  /**
   * A hook that reports how many things wait for the person behind this entry ("3 waiting for you"):
   * questions, approvals, things that are down (tone `out`). Never a plain total. The shell shows it in
   * the menu and the dock; 0 or `null` shows nothing. Use `useApi` and refresh at most once a minute.
   * The shell calls it inside an error boundary, so a failing hook cannot break the menu.
   */
  useCount?: () => FeatureNavCount | null
}

/** A page. `path` is absolute (for example `/budget` or `/budget/*`). */
export type FeatureRoute = { path: string; component: ComponentType }

/**
 * A widget the user can add to Home. Nothing is on Home by default: the user picks widgets in the
 * "Add widget" picker, and Home mounts only the ones they added (so a widget that is not on Home
 * loads no data). To keep its code out of the main bundle too, pass `React.lazy(() => import(...))`
 * as `component`; Home renders every widget inside Suspense.
 */
export type FeaturePanel = {
  /** Unique inside the feature. Saved in the user's layout as `<feature id>:<id>`, so keep it stable. */
  id: string
  /** Name on the card and in the picker. */
  title: string
  component: ComponentType
  /** One short sentence for the picker: what the widget shows. */
  description?: string
  /** Position in the picker inside the feature's group. Lower comes first; ties keep feature order. */
  order?: number
  /** Icon name from the SDK icon registry, shown next to the title and as the picker preview. */
  icon?: string
  /** Where the widget's "open" link goes. */
  href?: string
  /** Default size. `wide` spans two columns on large screens. Default `normal`. */
  size?: 'normal' | 'wide'
}

/** "Widget" is the user-facing name; `panels` stays the field name so existing features keep working. */
export type FeatureWidget = FeaturePanel

/**
 * What a feature's `ui/index.tsx` exports as its default export.
 * The core shell renders `nav` in the navigation and `routes` as pages, and offers `panels` as
 * widgets the user can add to Home.
 */
export type FeatureModule = {
  id: string
  name: string
  nav: FeatureNavItem[]
  routes: FeatureRoute[]
  panels?: FeaturePanel[]
  /**
   * How the module keeps data: `none` (not per person), `personal`, or `shared` (also in shared
   * spaces). Only a hint for the Home widget picker; the server's `me.modules` is the authority.
   */
  spaces?: 'none' | 'personal' | 'shared'
}
