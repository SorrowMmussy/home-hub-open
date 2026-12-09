import type { FeatureNavItem } from '@homehub/sdk'
import { describe, expect, it } from 'vitest'
import { DOCK_SLOTS, dockEntries, isEntryActive, orderForDock, splitDock, type DockEntry } from './dock'

const nav = (...names: string[]) =>
  dockEntries([
    { label: 'Home', path: '/', icon: 'home' },
    ...names.map((n): FeatureNavItem => ({ label: n, path: `/${n.toLowerCase()}`, icon: 'wallet' })),
  ])
const labels = (es: DockEntry[]) => es.map((e) => e.item.label)

describe('phone dock split', () => {
  // Design v2: the phone has no top bar, so "More" is always the fifth place (it holds Account, Theme and
  // Sign out). Four items fill the dock; a fifth already goes into the sheet.
  it('keeps the last place for More: four items fill the dock', () => {
    const es = nav('A', 'B', 'C')
    expect(es).toHaveLength(DOCK_SLOTS - 1)
    expect(splitDock(es, '/')).toEqual({ dock: es, more: [] })
  })

  it('folds a fifth item into More even though five would fit', () => {
    const es = nav('A', 'B', 'C', 'D')
    expect(es).toHaveLength(DOCK_SLOTS)
    const { dock, more } = splitDock(es, '/')
    expect(labels(dock)).toEqual(['Home', 'A', 'B', 'C'])
    expect(labels(more)).toEqual(['D'])
    // ...and the current page still takes the fourth place.
    expect(labels(splitDock(es, '/d').dock)).toEqual(['Home', 'A', 'B', 'D'])
  })

  it('folds the rest into More: Home + 3 in the dock', () => {
    const { dock, more } = splitDock(nav('A', 'B', 'C', 'D', 'E', 'F'), '/')
    expect(labels(dock)).toEqual(['Home', 'A', 'B', 'C'])
    expect(labels(more)).toEqual(['D', 'E', 'F'])
  })

  it("uses the priority order: Home, Budget, Fitness, Tasks, More with the rest in nav order", () => {
    const es = orderForDock(nav('Budget', 'Tasks', 'Status', 'Invoicing', 'Trading', 'Morning', 'Fitness'))
    const { dock, more } = splitDock(es, '/')
    expect(labels(dock)).toEqual(['Home', 'Budget', 'Fitness', 'Tasks'])
    expect(labels(more)).toEqual(['Status', 'Invoicing', 'Trading', 'Morning'])
  })

  it('skips priority modules a build does not have and keeps Home first', () => {
    expect(labels(orderForDock(nav('Status', 'Tasks', 'Morning')))).toEqual(['Home', 'Tasks', 'Status', 'Morning'])
    expect(labels(orderForDock(nav()))).toEqual(['Home'])
    expect(orderForDock([])).toEqual([])
  })

  it('keeps the active item in the dock, including nested routes', () => {
    const { dock, more } = splitDock(nav('A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I'), '/g/settings')
    expect(labels(dock)).toEqual(['Home', 'A', 'B', 'G'])
    expect(labels(more)).toEqual(['C', 'D', 'E', 'F', 'H', 'I'])
  })

  it('scales to 10 items with every item in exactly one place', () => {
    const es = nav('A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I')
    const { dock, more } = splitDock(es, '/i')
    expect(dock).toHaveLength(DOCK_SLOTS - 1)
    expect(new Set([...dock, ...more])).toEqual(new Set(es))
    expect(dock.length + more.length).toBe(es.length)
  })

  it('matches Home and parent paths exactly', () => {
    const [home, budget, review] = dockEntries([
      { label: 'Home', path: '/', icon: 'home' },
      { label: 'Budget', path: '/budget', icon: 'wallet' },
      { label: 'Review', path: '/budget/review', icon: 'wallet' },
    ])
    expect(isEntryActive(home!, '/budget')).toBe(false)
    expect(isEntryActive(budget!, '/budget/review')).toBe(false)
    expect(isEntryActive(review!, '/budget/review/x')).toBe(true)
  })
})
