import type { FeatureModule } from '@homehub/sdk'
import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { features as generated } from './features.generated'
import { buildRegistry } from './registry'

const C = () => null
const mod = (id: string, extra: Partial<FeatureModule> = {}): FeatureModule => ({
  id,
  name: id,
  nav: [{ label: id, path: `/${id}`, icon: 'home' }],
  routes: [{ path: `/${id}`, component: C }],
  ...extra,
})

describe('buildRegistry', () => {
  it('is empty for a core-only build', () => {
    expect(buildRegistry([])).toMatchObject({ nav: [], routes: [], widgets: [] })
  })

  it('collects nav and routes in feature order', () => {
    const r = buildRegistry([mod('a'), mod('b')])
    expect(r.nav.map((n) => n.label)).toEqual(['a', 'b'])
    expect(r.routes.map((x) => x.path)).toEqual(['/a', '/b'])
  })

  it('lists widgets feature by feature, ordered inside each feature', () => {
    const r = buildRegistry([
      mod('a', { name: 'Alpha', panels: [{ id: 'p1', title: 'A1', component: C, order: 20 }] }),
      mod('b', { panels: [{ id: 'p2', title: 'B1', component: C }, { id: 'p3', title: 'B2', component: C, order: 1 }] }),
      mod('c', { panels: [{ id: 'p4', title: 'C1', component: C }] }),
    ])
    expect(r.widgets.map((w) => w.key)).toEqual(['a:p1', 'b:p3', 'b:p2', 'c:p4'])
    expect(r.widgets[0]).toMatchObject({ featureId: 'a', featureName: 'Alpha', title: 'A1' })
  })

  it('ignores a second widget with the same id in one feature', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    const r = buildRegistry([
      mod('a', { panels: [{ id: 'p', title: 'First', component: C }, { id: 'p', title: 'Second', component: C }] }),
    ])
    expect(r.widgets.map((w) => w.title)).toEqual(['First'])
    expect(warn).toHaveBeenCalled()
    warn.mockRestore()
  })

  it('ignores a second feature with the same id', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    const r = buildRegistry([mod('a'), mod('a')])
    expect(r.features).toHaveLength(1)
    expect(warn).toHaveBeenCalled()
    warn.mockRestore()
  })

  it('with an allow-list, keeps only those features: nav, routes and widgets shrink together', () => {
    const r = buildRegistry(
      [mod('a', { panels: [{ id: 'p', title: 'A', component: C }] }), mod('b', { panels: [{ id: 'p', title: 'B', component: C }] })],
      new Set(['b', 'not-installed']),
    )
    expect(r.features.map((f) => f.id)).toEqual(['b'])
    expect(r.nav.map((n) => n.path)).toEqual(['/b'])
    expect(r.routes.map((x) => x.path)).toEqual(['/b'])
    expect(r.widgets.map((w) => w.key)).toEqual(['b:p'])
    expect(buildRegistry([mod('a')], new Set()).nav).toEqual([])
  })
})

// The menu filter compares feature ids with the server's module names (`me.modules`), which are the
// entry-point names in each module's pyproject.toml. Checked for every module in this build.
describe('feature ids equal server module names', () => {
  const source = readFileSync(join(process.cwd(), 'src', 'features.generated.ts'), 'utf8')
  const folders = [...source.matchAll(/from '\.\.\/\.\.\/features\/([^/]+)\/ui\/index\.tsx'/g)].map((m) => m[1]!)

  it('the generated list and the folders line up', () => {
    expect(folders).toHaveLength(generated.length)
  })

  // A core-only build has no module to check.
  it.skipIf(folders.length === 0).each(folders.map((folder, i) => [folder, i] as const))('%s', (folder, i) => {
    const pyproject = readFileSync(join(process.cwd(), '..', 'features', folder, 'pyproject.toml'), 'utf8')
    const section = /\[project\.entry-points\.["']homehub\.modules["']\]\s*\n\s*([A-Za-z0-9_.-]+)\s*=/.exec(pyproject)
    expect(section, `${folder}: entry point`).not.toBeNull()
    expect(generated[i]!.id).toBe(section![1])
  })

  it('covers every module folder that is checked out', () => {
    const all = ['hub-tasks', 'hub-status', 'hub-trading', 'hub-morning', 'hub-fitness', 'hub-gifts', 'hub-hello']
    const present = all.filter((f) => existsSync(join(process.cwd(), '..', 'features', f, 'ui', 'index.tsx')))
    if (folders.length > 0) expect([...folders].sort()).toEqual(present.sort())
  })
})
