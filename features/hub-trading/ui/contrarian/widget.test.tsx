// The Home widget "Contrarian" on the mock API.
import { setPresentMode } from '@homehub/sdk'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SCENES } from './mock'
import { leakedAmounts, renderWith } from './testing'
import Widget, { widgetOrder } from './widget'

afterEach(() => setPresentMode(false))

// The first case also loads the kit; give it room on a busy machine.
vi.setConfig({ testTimeout: 15_000 })

/** A copy of the showroom a test may change (`SCENES` hands out the recorded answers themselves). */
const fresh = () => structuredClone(SCENES.showroom())

describe('Home widget', () => {
  it('shows the value, cash and profit or loss, 5 rows, sell signals first, then "1 more"', async () => {
    const { requests } = renderWith(<Widget />)
    const summary = await screen.findByTestId('widget-summary', undefined, { timeout: 4000 })
    expect(summary).toHaveTextContent('Value')
    expect(summary).toHaveTextContent('€3,219')
    expect(within(summary).getByText('Cash 63%')).toBeInTheDocument()
    expect(summary).toHaveTextContent('+€392 (+50.0%)')
    expect(summary.querySelector('[data-direction="up"]')).not.toBeNull()
    // the count is in the widget's aside (core's head; alone it prints above the body)
    expect(document.querySelector('[data-widget-aside]')).toHaveTextContent('6 holdings')
    const rows = screen.getAllByTestId('widget-row')
    expect(rows).toHaveLength(5)
    expect(rows[0]).toHaveAttribute('href', '/trading/contrarian/company/BWHL')
    expect(rows[1]).toHaveAttribute('href', '/trading/contrarian/company/CRSN')
    expect(within(rows[1]!).getByText('8% to go')).toBeInTheDocument()
    expect(within(rows[1]!).getByText('Weight 14%')).toBeInTheDocument()
    expect(within(rows[1]!).getByRole('meter', { name: 'CRSN, to the sell point' })).toHaveAttribute('aria-valuetext', '8% to go')
    // a sell signal: its badge in place of the distance, and no meter
    expect(within(rows[0]!).getByText('Sell point reached', { selector: '[data-chip] *, [data-chip]' })).toBeInTheDocument()
    expect(within(rows[0]!).queryByRole('meter')).toBeNull()
    expect(screen.getByRole('link', { name: '1 more' })).toHaveAttribute('href', '/trading/contrarian')
    expect(requests.map((r) => r.path)).toEqual(['/api/trading/contrarian/holdings'])
    expect(screen.queryByTestId('present-pill')).toBeNull()
  })

  it('a gain is in-ink with a plus, a loss plain ink with a real minus and the neutral tone', async () => {
    const scene = fresh()
    Object.assign(scene.holdings.sleeve, { pnl_eur: -120, pnl_pct: -0.085 })
    renderWith(<Widget />, { scene })
    const summary = await screen.findByTestId('widget-summary', undefined, { timeout: 4000 })
    expect(summary).toHaveTextContent('−€120 (−8.5%)')
    const delta = summary.querySelector('[data-direction]')!
    expect(delta).toHaveAttribute('data-direction', 'down')
    expect(delta.className).not.toMatch(/text-out|text-in/)
    const rows = screen.getAllByTestId('widget-row')
    expect(within(rows[1]!).getByText('+134.8%').className).toContain('text-in-ink')
    const plmr = rows.find((r) => r.getAttribute('href')?.endsWith('/PLMR'))!
    expect(within(plmr).getByText('−2.8%').className).toContain('text-fg')
    expect(within(plmr).getByText('−2.8%').className).not.toContain('text-out')
  })

  it('hides amounts in Present mode and shows no pill of its own', async () => {
    renderWith(<Widget />, { present: true })
    const summary = await screen.findByTestId('widget-summary', undefined, { timeout: 4000 })
    expect(summary.querySelectorAll('[data-masked]').length).toBeGreaterThanOrEqual(2)
    expect(summary).toHaveTextContent('+50.0%')
    expect(screen.queryByTestId('present-pill')).toBeNull()
    expect(leakedAmounts(document.body)).toEqual([])
  })

  it('first load: the kit skeleton, busy', () => {
    renderWith(<Widget />)
    const widget = document.querySelector('[data-widget]')!
    expect(widget).toHaveAttribute('aria-busy', 'true')
    expect(widget).toHaveAttribute('data-first-load')
    expect(widget.querySelectorAll('[data-skeleton]').length).toBeGreaterThan(0)
  })

  it('empty: "No holdings yet" and Open Contrarian', async () => {
    renderWith(<Widget />, { scene: SCENES.empty() })
    expect(await screen.findByText('No holdings yet', undefined, { timeout: 4000 })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open Contrarian' })).toHaveAttribute('href', '/trading/contrarian')
    expect(document.querySelector('[data-widget-aside]')).toBeNull()
  })

  it('error: a message and Try again', async () => {
    let fail = true
    const { requests } = renderWith(<Widget />, { handler: () => (fail ? { status: 500, body: { detail: 'boom' } } : undefined) })
    expect(await screen.findByText("Couldn't load holdings", undefined, { timeout: 4000 })).toBeInTheDocument()
    fail = false
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByTestId('widget-summary')).toBeInTheDocument()
    await waitFor(() => expect(requests).toHaveLength(2))
  })

  it('orders sell signals first, then nearest to the sell point', () => {
    expect(widgetOrder(SCENES.showroom().holdings.rows).map((r) => r.company.symbol)).toEqual(['BWHL', 'CRSN', 'NWTL', 'OKVL', 'PLMR', 'HLDS'])
  })

  it('is its own chunk: it imports no screen and not the app', () => {
    const source = readFileSync(path.join(path.dirname(new URL(import.meta.url).pathname), 'widget.tsx'), 'utf8')
    const imports = [...source.matchAll(/from '(\.[^']+)'/g)].map((m) => m[1])
    expect(imports.filter((p) => !['./api', './blocks', './format', './words', './types'].includes(p!))).toEqual([])
  })
})
