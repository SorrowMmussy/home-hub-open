import type { FeatureModule, FeaturePanel, FeatureRoute, FeatureNavItem } from '@homehub/sdk'

/** A widget a feature offers for Home. `key` is what the user's saved layout stores. */
export type HomeWidget = FeaturePanel & {
  /** `<feature id>:<widget id>`, unique across the hub. */
  key: string
  featureId: string
  featureName: string
  /** The feature's own hint; the picker prefers the server's `me.modules`. */
  featureSpaces?: FeatureModule['spaces']
}

export type Registry = {
  features: FeatureModule[]
  nav: FeatureNavItem[]
  routes: FeatureRoute[]
  /** Every widget the installed features offer, grouped by feature. Home shows only the user's picks. */
  widgets: HomeWidget[]
}

/**
 * Flattens feature modules for the shell. A feature whose id was already seen is ignored
 * (first wins), so two features can never silently replace each other's pages. With `allowed`
 * (the server's `me.modules` names; feature ids equal them), every other feature is dropped, so
 * the menu, the routes and the widget picker show only what this person may open.
 */
export function buildRegistry(modules: FeatureModule[], allowed?: ReadonlySet<string>): Registry {
  const seen = new Set<string>()
  const features: FeatureModule[] = []
  for (const mod of modules) {
    if (allowed && !allowed.has(mod.id)) continue
    if (seen.has(mod.id)) {
      console.warn(`[hub] duplicate feature id "${mod.id}" ignored`)
      continue
    }
    seen.add(mod.id)
    features.push(mod)
  }

  const keys = new Set<string>()
  const widgets = features.flatMap((f) =>
    (f.panels ?? [])
      .map((p) => ({ ...p, key: `${f.id}:${p.id}`, featureId: f.id, featureName: f.name, featureSpaces: f.spaces }))
      .filter((w) => {
        if (keys.has(w.key)) {
          console.warn(`[hub] duplicate widget "${w.key}" ignored`)
          return false
        }
        keys.add(w.key)
        return true
      })
      // Array.prototype.sort is stable, so equal orders keep the order the feature listed them in.
      .sort((a, b) => (a.order ?? 100) - (b.order ?? 100)),
  )

  return {
    features,
    nav: features.flatMap((f) => f.nav),
    routes: features.flatMap((f) => f.routes),
    widgets,
  }
}
