import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { PRESENT_MODE_KEY, setPresentMode, usePresentMode } from './present'

function Probe({ id }: { id: string }) {
  const { on, setOn, toggle } = usePresentMode()
  return (
    <div>
      <span data-testid={id}>{on ? 'on' : 'off'}</span>
      <button onClick={toggle}>toggle {id}</button>
      <button onClick={() => setOn(true)}>on {id}</button>
    </div>
  )
}

/** What the browser does in the other tabs when one tab writes the key. */
function otherTabWrites(on: boolean) {
  const oldValue = localStorage.getItem(PRESENT_MODE_KEY)
  if (on) localStorage.setItem(PRESENT_MODE_KEY, '1')
  else localStorage.removeItem(PRESENT_MODE_KEY)
  act(() => {
    window.dispatchEvent(new StorageEvent('storage', { key: PRESENT_MODE_KEY, oldValue, newValue: on ? '1' : null }))
  })
}

beforeEach(() => localStorage.clear())
afterEach(() => {
  vi.restoreAllMocks()
  vi.useRealTimers()
  localStorage.clear()
})

describe('usePresentMode', () => {
  it('uses the key Budget writes', () => {
    expect(PRESENT_MODE_KEY).toBe('budget.present')
  })

  it('reads the saved choice on the first render (a switch made in Budget, then a load)', () => {
    localStorage.setItem(PRESENT_MODE_KEY, '1')
    const seen: boolean[] = []
    function First() {
      seen.push(usePresentMode().on)
      return null
    }
    render(<First />)
    expect(seen[0]).toBe(true)
    expect(seen.every(Boolean)).toBe(true)
  })

  it('writes the same setting Budget reads, and every reader follows at once', () => {
    // Two separate React trees, like two widgets on Home.
    render(<Probe id="a" />)
    render(<Probe id="b" />)
    expect(screen.getByTestId('a')).toHaveTextContent('off')

    fireEvent.click(screen.getByText('toggle a'))
    expect(localStorage.getItem(PRESENT_MODE_KEY)).toBe('1')
    expect(screen.getByTestId('a')).toHaveTextContent('on')
    expect(screen.getByTestId('b')).toHaveTextContent('on')

    fireEvent.click(screen.getByText('toggle b'))
    expect(localStorage.getItem(PRESENT_MODE_KEY)).toBeNull()
    expect(screen.getByTestId('a')).toHaveTextContent('off')
    expect(screen.getByTestId('b')).toHaveTextContent('off')
  })

  it('tells this tab with a storage event, which Budget’s Home widgets listen for', () => {
    const events: StorageEvent[] = []
    const listen = (e: StorageEvent) => events.push(e)
    window.addEventListener('storage', listen)
    act(() => setPresentMode(true))
    act(() => setPresentMode(true)) // no change, no event
    act(() => setPresentMode(false))
    window.removeEventListener('storage', listen)
    expect(events.map((e) => [e.key, e.newValue])).toEqual([
      [PRESENT_MODE_KEY, '1'],
      [PRESENT_MODE_KEY, null],
    ])
  })

  it('follows a switch made in another open tab at once', () => {
    render(<Probe id="a" />)
    otherTabWrites(true)
    expect(screen.getByTestId('a')).toHaveTextContent('on')
    otherTabWrites(false)
    expect(screen.getByTestId('a')).toHaveTextContent('off')
  })

  it('follows a storage clear in another tab', () => {
    localStorage.setItem(PRESENT_MODE_KEY, '1')
    render(<Probe id="a" />)
    localStorage.clear()
    act(() => {
      window.dispatchEvent(new StorageEvent('storage', { key: null }))
    })
    expect(screen.getByTestId('a')).toHaveTextContent('off')
  })

  it('follows Budget’s Shift+P in this tab (Budget writes the key without an event)', () => {
    vi.useFakeTimers()
    render(<Probe id="a" />)
    fireEvent.keyDown(window, { key: 'P', shiftKey: true })
    localStorage.setItem(PRESENT_MODE_KEY, '1') // what Budget's handler does during the same key press
    act(() => vi.runAllTimers())
    expect(screen.getByTestId('a')).toHaveTextContent('on')
  })

  it('re-reads when the page comes back from the background', () => {
    render(<Probe id="a" />)
    localStorage.setItem(PRESENT_MODE_KEY, '1')
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'))
    })
    expect(screen.getByTestId('a')).toHaveTextContent('on')
  })

  it('stops listening when the last reader goes away', () => {
    const remove = vi.spyOn(window, 'removeEventListener')
    const one = render(<Probe id="a" />)
    const two = render(<Probe id="b" />)
    one.unmount()
    expect(remove.mock.calls.some(([type]) => type === 'storage')).toBe(false)
    two.unmount()
    expect(remove.mock.calls.filter(([type]) => type === 'storage')).toHaveLength(1)
  })

  it('still switches for this visit when storage is blocked', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new DOMException('blocked', 'SecurityError')
    })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('blocked', 'SecurityError')
    })
    vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => {
      throw new DOMException('blocked', 'SecurityError')
    })
    render(<Probe id="a" />)
    expect(screen.getByTestId('a')).toHaveTextContent('off')
    fireEvent.click(screen.getByText('on a'))
    expect(screen.getByTestId('a')).toHaveTextContent('on')
    fireEvent.click(screen.getByText('toggle a'))
    expect(screen.getByTestId('a')).toHaveTextContent('off')

    // Storage works again: the next write goes there and is read from there.
    vi.restoreAllMocks()
    act(() => setPresentMode(true))
    expect(localStorage.getItem(PRESENT_MODE_KEY)).toBe('1')
    expect(screen.getByTestId('a')).toHaveTextContent('on')
  })
})
