// Present mode's mask and the way its engine arrives: the engine is a chunk of its own, asked for
// by the first mask in a browser that can show it, never while the mode is off and never in a test
// page (jsdom reads no pictures), where the mask is its four still dots.
import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setPresentMode } from '../present'
import type * as Engine from './spoiler-engine'

/** What the engine chunk would do: each call is one mask handed over, each stop one taken back. */
const engine = { loads: 0, fail: false, watched: [] as HTMLElement[], stopped: [] as HTMLElement[] }

/** Stands in for the chunk: `loads` counts how often the page asked for it. */
function chunk() {
  engine.loads += 1
  if (engine.fail) throw new Error('chunk not found')
  return {
    watchSpoiler: (host: HTMLElement) => {
      engine.watched.push(host)
      return () => engine.stopped.push(host)
    },
  }
}

class FakeImage {
  decode() {
    return Promise.resolve()
  }
}

/** A browser that can read the engine's picture. */
function browser() {
  vi.stubGlobal('Image', FakeImage)
}

/** The idle moment passes and the chunk arrives (or fails to). */
async function arrive() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(600)
  })
}

/** The kit as a page loads it: the loader starts without an engine. */
async function kit() {
  const { Mask } = await import('./spoiler')
  const { Private, Money } = await import('./data')
  const { Input } = await import('./forms')
  return { Mask, Private, Money, Input }
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.resetModules()
  vi.doMock('./spoiler-engine', chunk)
  engine.loads = 0
  engine.fail = false
  engine.watched = []
  engine.stopped = []
  localStorage.clear()
})

afterEach(() => {
  act(() => setPresentMode(false))
  vi.doUnmock('./spoiler-engine')
  vi.useRealTimers()
  vi.unstubAllGlobals()
  localStorage.clear()
})

describe('Mask', () => {
  it('is four dots that screen readers skip, and still where the dots cannot be shown', async () => {
    const { Mask } = await kit()
    render(<Mask className="text-fg-3" />)
    const mask = screen.getByText('••••')
    expect(mask).toHaveAttribute('aria-hidden', 'true')
    // What the engine's one style rule finds; the mask itself is text and nothing else.
    expect(mask).toHaveAttribute('data-spoiler', '')
    expect(mask).toHaveClass('inline-block', 'whitespace-nowrap', 'text-fg-3')
    expect(mask.children).toHaveLength(0)
    expect(document.querySelector('canvas')).toBeNull()
    // Its window of the engine's picture, in whole pixels.
    expect(mask.style.getPropertyValue('mask-position')).toMatch(/^-\d+px -\d+px$/)
    await arrive()
    // jsdom reads no pictures: the engine is never asked for.
    expect(engine.loads).toBe(0)
  })

  it('gives every mask its own window of the picture, neighbours far apart', async () => {
    const { TILE_W, TILE_H } = await vi.importActual<typeof Engine>('./spoiler-engine')
    const { Mask } = await kit()
    render(
      <>
        {Array.from({ length: 40 }, (_, i) => (
          <Mask key={i} />
        ))}
      </>,
    )
    const places = screen.getAllByText('••••').map((el) => el.style.getPropertyValue('mask-position'))
    expect(new Set(places).size).toBe(40)
    const at = places.map((place) => place.split(' ').map((v) => -parseInt(v, 10)) as [number, number])
    for (const [x, y] of at) {
      // Inside the engine's tile.
      expect(x).toBeGreaterThanOrEqual(0)
      expect(x).toBeLessThanOrEqual(TILE_W)
      expect(y).toBeGreaterThanOrEqual(0)
      expect(y).toBeLessThanOrEqual(TILE_H)
    }
    // Never the same dots side by side (the picture repeats, so distances go round).
    for (let i = 1; i < at.length; i += 1) {
      const dx = Math.min(Math.abs(at[i]![0] - at[i - 1]![0]), TILE_W - Math.abs(at[i]![0] - at[i - 1]![0]))
      const dy = Math.min(Math.abs(at[i]![1] - at[i - 1]![1]), TILE_H - Math.abs(at[i]![1] - at[i - 1]![1]))
      expect(dx + dy).toBeGreaterThan(20)
    }
  })

  it('asks for the engine in an idle moment, once, and hands every mask over', async () => {
    browser()
    const { Mask } = await kit()
    render(
      <>
        <Mask />
        <Mask />
      </>,
    )
    // Not during the render: the page's own work goes first.
    expect(engine.loads).toBe(0)
    await arrive()
    expect(engine.loads).toBe(1)
    expect(engine.watched).toEqual(screen.getAllByText('••••'))

    // A mask that mounts later goes straight to the engine.
    const late = render(<Mask className="late" />)
    expect(engine.loads).toBe(1)
    expect(engine.watched).toHaveLength(3)
    expect(engine.watched[2]).toHaveClass('late')
    // Leaving the page stops that one mask.
    late.unmount()
    expect(engine.stopped).toEqual([engine.watched[2]])
  })

  it('a mask gone before the engine arrives is never handed over', async () => {
    browser()
    const { Mask } = await kit()
    const first = render(<Mask />)
    render(<Mask className="stays" />)
    first.unmount()
    await arrive()
    expect(engine.watched).toHaveLength(1)
    expect(engine.watched[0]).toHaveClass('stays')
    expect(engine.stopped).toEqual([])
  })

  it('keeps the still dots when the chunk does not arrive, and does not ask again on this visit', async () => {
    browser()
    engine.fail = true
    const { Mask } = await kit()
    const first = render(<Mask />)
    await arrive()
    expect(engine.loads).toBe(1)
    expect(screen.getByText('••••')).toBeInTheDocument()
    first.unmount()
    render(<Mask />)
    await arrive()
    expect(engine.loads).toBe(1)
    expect(engine.watched).toEqual([])
  })
})

describe('the engine and Present mode', () => {
  it('is not asked for while the mode is off', async () => {
    browser()
    const { Private, Money, Input } = await kit()
    render(
      <>
        <Private>12.5 shares</Private>
        <Money cents={128450} />
        <Input private aria-label="Amount" value="12.50" onChange={() => {}} />
      </>,
    )
    await arrive()
    expect(engine.loads).toBe(0)
    expect(document.querySelector('[aria-hidden="true"]')).toBeNull()
  })

  it('arrives when the mode turns on, for hidden values and masked fields alike; off again stops them', async () => {
    browser()
    const { Private, Money, Input } = await kit()
    render(
      <>
        <Private>12.5 shares</Private>
        <Money cents={128450} />
        <Input private aria-label="Amount" value="12.50" onChange={() => {}} />
      </>,
    )
    act(() => setPresentMode(true))
    expect(engine.loads).toBe(0)
    await arrive()
    expect(engine.loads).toBe(1)
    expect(engine.watched).toHaveLength(3)
    for (const mask of engine.watched) expect(mask).toHaveTextContent('••••')
    // The values are nowhere in the page.
    expect(document.body.innerHTML).not.toMatch(/12\.5|1,284/)

    act(() => setPresentMode(false))
    expect(engine.stopped).toHaveLength(3)
    expect(screen.getByText('12.5 shares')).toBeInTheDocument()
  })
})
