// The days as a grid. Drag a day onto another and the two trade everything but their number and
// date (gift, notes, shop, link, price, status, buy-by, photo). Shuffle as often as you like.
//
// - Mouse: drag the card or its handle. Phone: hold the card for a moment (or drag the handle);
//   a quick swipe still scrolls the page. The page scrolls by itself near the top and bottom.
// - Keyboard: on the handle, Space or Enter picks the day up, the arrow keys choose a day (left
//   and right: a day, up and down: a week), Space or Enter swaps, Escape cancels. Every step is
//   read out.
// - Clicking the handle opens a small menu with "Swap with day…", for anyone who would rather not
//   drag. Every swap shows "Swapped day 3 and day 17" with Undo for a few seconds.
// - Days that have begun swap too: a different gift may have been handed over that day. They stay
//   given and only what they hold moves; in such a swap no status moves (see `swapDoors`).
//
// The swap shows at once (optimistic); the server's answer replaces it, and a failure puts the
// days back with a calm note at the top of the sheet. Plain pointer events: the core ships no drag library.
//
// Layout: one sheet, a ruled grid of calendar weeks, Monday first. From 640 px a real month view
// (7 columns under a Mon…Sun row; the first day sits in its weekday's column, empty slots are plain
// and inert). On a phone the same weeks stack as "Week 1: 1–6 Dec" groups, two days a row.
import {
  Dialog,
  DialogContent,
  Icon,
  Menu,
  MenuItem,
  Money,
  Notice,
  Row,
  Rows,
  Sheet,
  SheetSection,
  StatusDot,
  cn,
  dismissToast,
  focusRing,
  toast,
} from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from 'react'
import { createPortal } from 'react-dom'
import { giftsApi, keys, type CalendarDetail, type DoorOut } from './api'
import { BuyBy } from './buy-row'
import {
  STATUS_LABEL,
  STATUS_TONE,
  WEEKDAYS,
  formatDay,
  hasBegun,
  isBought,
  isWeekend,
  moveTarget,
  spokenDay,
  swapDoors,
  tileLabel,
  weekLabel,
  weekdayDay,
  weeksOf,
  type MoveKey,
} from './lib'

/** How long a finger holds a card before it lifts (a quick swipe still scrolls). */
export const LONG_PRESS_MS = 250
/** How far a holding finger may wander, and how far a mouse moves before it is a drag (px). */
const TOUCH_SLOP = 8
const DRAG_START = 5
/** Near the top of the screen the page scrolls while dragging (px). The bottom zone is the dock plus 40 px. */
const EDGE_TOP = 56
const EDGE_BOTTOM = 40
const MAX_SCROLL = 18
/** A swap that did not go through is said at the top of the sheet for this long (ms). */
const FAILURE_MS = 10_000
const MOVE_KEYS: MoveKey[] = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End']
/** Up and down move a week, in both layouts (the phone's week groups stack the same weeks). */
const WEEK = WEEKDAYS.length

type Drag = {
  day: number
  /** The day under the pointer or the keyboard target; `null`: over nothing that takes a drop. */
  over: number | null
  mode: 'pointer' | 'keyboard'
  /** The card's size, for the lifted copy that follows the pointer. */
  size?: { width: number; height: number }
}

type Gesture = {
  id: number
  day: number
  touch: boolean
  fromHandle: boolean
  x0: number
  y0: number
  x: number
  y: number
  /** The height of the zone at the bottom of the screen that scrolls the page. */
  bottomZone: number
  /** Where the pointer holds the card, so the lifted copy does not jump. */
  dx: number
  dy: number
  width: number
  height: number
  timer: ReturnType<typeof setTimeout> | null
  active: boolean
}

const reducedMotion = () =>
  typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches

const nameOf = (door: DoorOut | undefined) => door?.gift_name || 'no gift yet'

/** While a card is lifted the whole page shows the grabbing hand and selects no text. */
function grabbing(on: boolean) {
  document.body.style.cursor = on ? 'grabbing' : ''
  document.body.style.userSelect = on ? 'none' : ''
}

/** How tall the shell's bottom bar is (the phone's dock; 0 on a wide screen), read from `--shell-bottom`. */
function shellBottom(): number {
  const probe = document.createElement('div')
  probe.style.cssText = 'position:fixed;visibility:hidden;pointer-events:none;height:var(--shell-bottom,0px)'
  document.body.appendChild(probe)
  const height = probe.getBoundingClientRect().height
  probe.remove()
  return height
}

/** The page, or the nearest box around the grid that scrolls. */
function scrollerOf(el: HTMLElement | null): HTMLElement | null {
  for (let node = el?.parentElement ?? null; node; node = node.parentElement) {
    const style = getComputedStyle(node)
    if (/(auto|scroll)/.test(style.overflowY) && node.scrollHeight > node.clientHeight) return node
  }
  return null
}

/* --------------------------------------------------------------------------------- swap */

/** Swaps two days: at once on screen, then on the server; a failure puts them back. */
function useSwap(calendarId: number, fail: (message: string | null) => void, after: (a: number, b: number) => void) {
  const qc = useQueryClient()
  const queue = useRef<Promise<void>>(Promise.resolve())
  const pending = useRef(0)
  return useCallback(
    (first: number, second: number) => {
      const key = keys.calendar(calendarId)
      const flip = (a: number, b: number) => {
        void qc.cancelQueries({ queryKey: key })
        qc.setQueryData<CalendarDetail>(key, (old) =>
          old ? { ...old, doors: swapDoors(old.doors, a, b, old.today.local_date) } : old,
        )
        after(a, b)
      }
      const go = (a: number, b: number, undo: boolean) => {
        flip(a, b)
        fail(null)
        if (undo) {
          // The kit's toast closes itself right after its action runs, so the next toast comes a tick later.
          queueMicrotask(() => toast({ title: `Day ${a} and day ${b} are back` }))
        } else {
          toast({ title: `Swapped day ${a} and day ${b}`, action: { label: 'Undo', onClick: () => go(a, b, true) } })
        }
        // One swap at a time, in the order they were made. Only the last answer replaces what is
        // on screen: an earlier one would briefly undo a later swap that is still on its way.
        pending.current += 1
        queue.current = queue.current.then(async () => {
          try {
            const out = await giftsApi.swapDays(calendarId, a, b)
            if (pending.current === 1) qc.setQueryData(key, out)
            void qc.invalidateQueries({ queryKey: keys.calendars })
            void qc.invalidateQueries({ queryKey: keys.ideas(calendarId) })
          } catch {
            flip(a, b) // the same swap again puts them back
            void qc.invalidateQueries({ queryKey: key })
            dismissToast() // its Undo would swap them again
            fail(`Day ${a} and day ${b} stay as they were. Check the connection and try again.`)
          } finally {
            pending.current -= 1
          }
        })
      }
      go(first, second, false)
    },
    [calendarId, qc, fail, after],
  )
}

/* --------------------------------------------------------------------------------- grid */

export function DaysGrid({ calendar, onOpenDay }: { calendar: CalendarDetail; onOpenDay: (day: number) => void }) {
  const hintId = useId()
  const today = calendar.today.local_date
  const doors = calendar.doors
  // A swap that did not go through, said at the top of the sheet until the next swap or for 10 s.
  const [failure, setFailure] = useState<string | null>(null)
  useEffect(() => {
    if (failure === null) return
    const timer = setTimeout(() => setFailure(null), FAILURE_MS)
    return () => clearTimeout(timer)
  }, [failure])
  const gridRef = useRef<HTMLOListElement>(null)
  const ghostRef = useRef<HTMLDivElement>(null)
  const handles = useRef(new Map<number, HTMLButtonElement>())
  const gesture = useRef<Gesture | null>(null)
  const suppressClick = useRef(false)
  const frame = useRef(0)
  const [drag, setDragState] = useState<Drag | null>(null)
  const dragRef = useRef<Drag | null>(null)
  // The day whose handle menu is open.
  const [menuDay, setMenu] = useState<number | null>(null)
  const [chooser, setChooser] = useState<number | null>(null)
  const [said, setSaid] = useState('')
  // Event handlers outlive a render; they read the current days through this.
  const live = useRef(doors)
  useEffect(() => {
    live.current = doors
  })

  const setDrag = (next: Drag | null) => {
    dragRef.current = next
    setDragState(next)
  }
  const door = (day: number) => live.current.find((d) => d.day === day)
  const tile = (day: number) => gridRef.current?.querySelector<HTMLElement>(`[data-day="${day}"]`) ?? null

  /** A short fade on the two days that traded places (none with reduced motion). */
  const settle = useCallback((a: number, b: number) => {
    if (reducedMotion()) return
    requestAnimationFrame(() => {
      for (const day of [a, b]) {
        const el = gridRef.current?.querySelector<HTMLElement>(`[data-day="${day}"] > button`)
        if (el && typeof el.animate === 'function') {
          el.animate([{ opacity: 0.5 }, { opacity: 1 }], { duration: 220, easing: 'cubic-bezier(.2,.8,.2,1)' })
        }
      }
    })
  }, [])
  const swap = useSwap(calendar.id, setFailure, settle)

  /* ---------------------------------------------------------------------- pointer drag */

  const overAt = (x: number, y: number) => {
    const hit = typeof document.elementFromPoint === 'function' ? document.elementFromPoint(x, y) : null
    const li = hit?.closest<HTMLElement>('[data-day]')
    if (!li || !gridRef.current?.contains(li)) return null
    return Number(li.dataset.day)
  }

  const placeGhost = () => {
    const g = gesture.current
    if (g && ghostRef.current) {
      ghostRef.current.style.transform = `translate3d(${g.x - g.dx}px, ${g.y - g.dy}px, 0)`
    }
  }

  const hover = (over: number | null) => {
    const current = dragRef.current
    if (!current || current.over === over) return
    setDrag({ ...current, over })
    if (over === null) return
    setSaid(over === current.day ? `Back on day ${over}.` : `Over day ${over}, ${nameOf(door(over))}. Let go to swap.`)
  }

  const scrollStep = () => {
    const g = gesture.current
    if (!g?.active) return
    const h = window.innerHeight
    const bottom = g.bottomZone
    const share = g.y < EDGE_TOP ? -(EDGE_TOP - g.y) / EDGE_TOP : g.y > h - bottom ? (g.y - (h - bottom)) / bottom : 0
    if (share !== 0) {
      const by = Math.max(-MAX_SCROLL, Math.min(MAX_SCROLL, share * MAX_SCROLL))
      const box = scrollerOf(gridRef.current)
      if (box) box.scrollTop += by
      else window.scrollBy(0, by)
      hover(overAt(g.x, g.y))
    }
    frame.current = requestAnimationFrame(scrollStep)
  }

  const blockTouchScroll = (event: TouchEvent) => {
    if (gesture.current?.active) event.preventDefault()
  }
  const blockMenu = (event: Event) => {
    if (gesture.current) event.preventDefault()
  }
  const onKeyWhileDragging = (event: KeyboardEvent) => {
    if (event.key === 'Escape' && gesture.current?.active) {
      event.preventDefault()
      endGesture(false)
    }
  }

  const activate = () => {
    const g = gesture.current
    if (!g || g.active) return
    if (g.timer !== null) clearTimeout(g.timer)
    g.timer = null
    g.active = true
    setMenu(null)
    setDrag({ day: g.day, over: g.day, mode: 'pointer', size: { width: g.width, height: g.height } })
    setSaid(`Picked up day ${g.day}, ${nameOf(door(g.day))}.`)
    if (g.touch) navigator.vibrate?.(10)
    grabbing(true)
    frame.current = requestAnimationFrame(scrollStep)
  }

  const onMove = (event: PointerEvent) => {
    const g = gesture.current
    if (!g || event.pointerId !== g.id) return
    g.x = event.clientX
    g.y = event.clientY
    if (!g.active) {
      const moved = Math.hypot(g.x - g.x0, g.y - g.y0)
      if (g.touch && !g.fromHandle) {
        if (moved > TOUCH_SLOP) endGesture(false) // a swipe: the page scrolls
      } else if (moved > DRAG_START) {
        activate()
      }
      return
    }
    placeGhost()
    hover(overAt(g.x, g.y))
  }
  const onUp = (event: PointerEvent) => {
    if (gesture.current && event.pointerId === gesture.current.id) endGesture(true)
  }
  const onCancel = (event: PointerEvent) => {
    if (gesture.current && event.pointerId === gesture.current.id) endGesture(false)
  }

  function endGesture(drop: boolean) {
    const g = gesture.current
    if (!g) return
    gesture.current = null
    if (g.timer !== null) clearTimeout(g.timer)
    cancelAnimationFrame(frame.current)
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
    window.removeEventListener('pointercancel', onCancel)
    window.removeEventListener('keydown', onKeyWhileDragging, true)
    window.removeEventListener('contextmenu', blockMenu, true)
    gridRef.current?.removeEventListener('touchmove', blockTouchScroll)
    grabbing(false)
    if (!g.active) return
    // The click that follows a drag must not open the day.
    suppressClick.current = true
    setTimeout(() => {
      suppressClick.current = false
    }, 0)
    const over = dragRef.current?.over ?? null
    const target = drop && over !== null && over !== g.day ? over : null
    const home = tile(target ?? g.day)?.getBoundingClientRect()
    const finish = () => {
      setDrag(null)
      if (target !== null) swap(g.day, target)
      else setSaid(`Cancelled. Day ${g.day} stays as it was.`)
    }
    const ghost = ghostRef.current
    if (!ghost || !home || reducedMotion() || typeof ghost.animate !== 'function') return finish()
    // The lifted card glides into its place, then the swap lands.
    const flight = ghost.animate(
      [{ transform: ghost.style.transform }, { transform: `translate3d(${home.left}px, ${home.top}px, 0)` }],
      { duration: 160, easing: 'cubic-bezier(.2,.8,.2,1)', fill: 'forwards' },
    )
    flight.onfinish = finish
    flight.oncancel = finish
  }

  const begin = (event: ReactPointerEvent<HTMLElement>, day: number, fromHandle: boolean) => {
    if (gesture.current || dragRef.current) return
    if (event.pointerType === 'mouse' && event.button !== 0) return
    const card = tile(day)?.getBoundingClientRect()
    const touch = event.pointerType !== 'mouse'
    gesture.current = {
      id: event.pointerId,
      day,
      touch,
      fromHandle,
      x0: event.clientX,
      y0: event.clientY,
      x: event.clientX,
      y: event.clientY,
      bottomZone: shellBottom() + EDGE_BOTTOM,
      dx: card ? event.clientX - card.left : 0,
      dy: card ? event.clientY - card.top : 0,
      width: card?.width ?? 160,
      height: card?.height ?? 112,
      timer: touch && !fromHandle ? setTimeout(activate, LONG_PRESS_MS) : null,
      active: false,
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
    window.addEventListener('pointercancel', onCancel)
    window.addEventListener('keydown', onKeyWhileDragging, true)
    window.addEventListener('contextmenu', blockMenu, true)
    // Not passive: once a card is lifted, the finger moves the card and not the page.
    gridRef.current?.addEventListener('touchmove', blockTouchScroll, { passive: false })
  }

  // The lifted copy appears exactly where the card was taken.
  // Only when a pointer drag starts; moves write the position directly.
  useLayoutEffect(() => {
    if (drag?.mode === 'pointer') placeGhost()
  }, [drag?.mode, drag?.day])

  // Leaving the page mid-drag tidies up.
  useEffect(
    () => () => {
      cancelAnimationFrame(frame.current)
      grabbing(false)
    },
    [],
  )

  /* --------------------------------------------------------------------- keyboard drag */

  const pickUp = (day: number) => {
    setMenu(null)
    setDrag({ day, over: day, mode: 'keyboard' })
    setSaid(
      `Picked up day ${day}, ${nameOf(door(day))}. Arrow keys choose a day, Space or Enter swaps, Escape cancels.`,
    )
  }

  const cancelKeyboard = () => {
    const current = dragRef.current
    if (!current || current.mode !== 'keyboard') return
    setDrag(null)
    setSaid(`Cancelled. Day ${current.day} stays as it was.`)
  }

  const dropKeyboard = () => {
    const current = dragRef.current
    if (!current) return
    if (current.over === null || current.over === current.day) return cancelKeyboard()
    const target = current.over
    setDrag(null)
    setSaid('')
    swap(current.day, target)
    // The gift moved: so does the focus, ready for its next move.
    handles.current.get(target)?.focus()
  }

  const keyHandled = useRef(false)
  const onHandleKey = (event: ReactKeyboardEvent<HTMLButtonElement>, day: number) => {
    const current = dragRef.current
    const lift = event.key === ' ' || event.key === 'Enter'
    if (current?.mode === 'keyboard' && current.day === day) {
      if (lift) {
        event.preventDefault()
        keyHandled.current = true
        dropKeyboard()
      } else if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        cancelKeyboard()
      } else if ((MOVE_KEYS as string[]).includes(event.key)) {
        event.preventDefault()
        const all = live.current.map((d) => d.day)
        const over = moveTarget(all, current.over ?? day, event.key as MoveKey, WEEK)
        setDrag({ ...current, over })
        setSaid(
          over === day
            ? `Back on day ${day}.`
            : `Over day ${over}, ${nameOf(door(over))}. Space or Enter swaps day ${day} and day ${over}.`,
        )
      } else if (event.key === 'Tab') {
        cancelKeyboard()
      }
      return
    }
    if (lift && !current) {
      event.preventDefault()
      keyHandled.current = true
      pickUp(day)
    }
  }

  /* ------------------------------------------------------------------------- rendering */

  const renderDay = (slot: DoorOut) => {
    const day = slot.day
    const isToday = slot.date === today
    const weekend = isWeekend(slot.date)
    const state =
      drag === null
        ? 'idle'
        : day === drag.day
          ? drag.over === null || drag.over === day
            ? 'lifted'
            : 'source'
          : day === drag.over
            ? 'target'
            : 'idle'
    return (
      <li
        key={day}
        data-day={day}
        data-weekend={weekend || undefined}
        data-today={isToday || undefined}
        className={cn('relative min-w-0', isToday ? 'bg-accent-soft' : weekend ? 'bg-surface-2' : 'bg-surface')}
      >
        <button
          type="button"
          draggable={false}
          onPointerDown={(e) => begin(e, day, false)}
          onClick={() => {
            if (suppressClick.current || dragRef.current) return
            onOpenDay(day)
          }}
          aria-label={[
            isToday && slot.gift_name ? `Day ${day}: ${slot.gift_name}, give today` : tileLabel(slot),
            spokenDay(slot.date),
            isToday && !slot.gift_name ? 'today' : null,
            slot.gift_name && !isBought(slot.status) ? `buy by ${formatDay(slot.buy_by)}` : null,
          ]
            .filter(Boolean)
            .join(', ')}
          className={cn(
            '@container flex h-full min-h-28 w-full min-w-0 flex-col gap-1.5 p-2.5 text-left transition-[opacity,background-color] duration-150 hover:bg-hover motion-reduce:transition-none',
            'cursor-grab select-none [-webkit-touch-callout:none]',
            (state === 'lifted' || state === 'source') && 'opacity-50 outline-2 -outline-offset-2 outline-line-strong outline-dashed',
            state === 'target' && 'outline-2 -outline-offset-2 outline-accent outline-dashed',
            focusRing,
          )}
        >
          <TileFace door={slot} currency={calendar.currency} today={today} />
        </button>
        <Handle
          day={day}
          hintId={hintId}
          pressed={drag?.mode === 'keyboard' && drag.day === day}
          menuOpen={menuDay === day}
          register={(el) => {
            if (el) handles.current.set(day, el)
            else handles.current.delete(day)
          }}
          onPointerDown={(e) => begin(e, day, true)}
          onKeyDown={(e) => onHandleKey(e, day)}
          onKeyUp={(e) => {
            if (e.key === ' ') e.preventDefault()
            setTimeout(() => {
              keyHandled.current = false
            }, 0)
          }}
          onBlur={() => {
            if (dragRef.current?.mode === 'keyboard' && dragRef.current.day === day) cancelKeyboard()
          }}
          onClick={() => {
            if (keyHandled.current || suppressClick.current || dragRef.current) {
              keyHandled.current = false
              return
            }
            setMenu((open) => (open === day ? null : day))
          }}
          onMenuChange={(open) => setMenu(open ? day : null)}
          onOpen={() => onOpenDay(day)}
          onSwap={() => setChooser(day)}
        />
      </li>
    )
  }

  const shown = drag && drag.over !== null && drag.over !== drag.day ? swapDoors(doors, drag.day, drag.over, today) : doors
  const dragged = drag ? doors.find((d) => d.day === drag.day) : undefined
  const source = chooser !== null ? doors.find((d) => d.day === chooser) : undefined

  return (
    <Sheet>
      {failure ? (
        <SheetSection>
          <Notice tone="warn">{failure}</Notice>
        </SheetSection>
      ) : null}
      <div>
        <p id={hintId} className="sr-only">
          Drag to swap with another day. Or press Space to pick the day up, the arrow keys to choose a day (up and down
          move a week), Space or Enter to swap, Escape to cancel. Click for more.
        </p>
        <div aria-hidden="true" data-testid="weekdays" className="hidden grid-cols-7 gap-px border-b border-line bg-line sm:grid">
          {WEEKDAYS.map((name, i) => (
            <span
              key={name}
              className={cn('truncate px-2.5 py-2 text-micro font-medium text-fg-3', i >= 5 ? 'bg-surface-2' : 'bg-surface')}
            >
              {name}
            </span>
          ))}
        </div>
        <ol ref={gridRef} aria-label="Days" className="flex flex-col sm:gap-px sm:bg-line" data-dragging={drag ? '' : undefined}>
          {weeksOf(shown).map((week) => {
            const count = week.slots.filter(Boolean).length
            return (
              <li key={week.number} className="flex min-w-0 flex-col">
                <h3
                  id={`${hintId}-week-${week.number}`}
                  className="px-(--card-pad) pt-4 pb-2 text-meta font-medium text-fg-2 sm:sr-only"
                >
                  {weekLabel(week)}
                </h3>
                <ul
                  aria-labelledby={`${hintId}-week-${week.number}`}
                  className={cn(
                    'grid grid-cols-2 gap-px bg-line max-sm:border-y max-sm:border-line sm:grid-cols-7',
                    // On a phone an odd last day leaves half a row: fill it with the sheet, not the rule colour.
                    count % 2 === 1 && "max-sm:after:bg-surface max-sm:after:content-['']",
                  )}
                >
                  {week.slots.map((slot, column) => (slot ? renderDay(slot) : <EmptySlot key={`empty-${column}`} />))}
                </ul>
              </li>
            )
          })}
        </ol>
        <p aria-live="assertive" className="sr-only">
          {said}
        </p>
      </div>

      {drag?.mode === 'pointer' && dragged && drag.size
        ? createPortal(
            <div
              ref={ghostRef}
              aria-hidden="true"
              data-testid="drag-ghost"
              className="pointer-events-none fixed top-0 left-0 z-50"
              style={{ width: drag.size.width, height: drag.size.height }}
            >
              <div
                className={cn(
                  '@container flex h-full w-full flex-col gap-1.5 rounded-lg border border-line p-2.5 shadow-elev-1',
                  isWeekend(dragged.date) ? 'bg-surface-2' : 'bg-surface',
                )}
              >
                <TileFace door={dragged} currency={calendar.currency} today={today} />
              </div>
            </div>,
            document.body,
          )
        : null}

      <SwapChooser
        source={source}
        doors={doors}
        today={today}
        onClose={() => setChooser(null)}
        onPick={(target) => {
          const from = chooser
          setChooser(null)
          if (from !== null) swap(from, target)
        }}
      />
    </Sheet>
  )
}

/* -------------------------------------------------------------------------------- pieces */

/** A weekday the calendar does not cover: plain and inert in the 7-day grid, left out on a phone. */
function EmptySlot() {
  return <li aria-hidden="true" data-empty="" className="hidden bg-surface sm:block" />
}

type HandleProps = {
  day: number
  hintId: string
  /** Picked up with the keyboard. */
  pressed: boolean
  menuOpen: boolean
  register: (el: HTMLButtonElement | null) => void
  onPointerDown: (event: ReactPointerEvent<HTMLButtonElement>) => void
  onKeyDown: (event: ReactKeyboardEvent<HTMLButtonElement>) => void
  onKeyUp: (event: ReactKeyboardEvent<HTMLButtonElement>) => void
  onBlur: () => void
  onClick: () => void
  onMenuChange: (open: boolean) => void
  onOpen: () => void
  onSwap: () => void
}

/**
 * The drag handle of a day, and its menu. The handle has its own job (pointerdown, Space and Enter
 * pick the day up), so the kit `Menu` is opened from code on a plain click and hangs from it.
 */
function Handle({ day, hintId, pressed, menuOpen, register, onMenuChange, onOpen, onSwap, ...events }: HandleProps) {
  const anchor = useRef<HTMLButtonElement | null>(null)
  // Opened by a click, a menu focuses itself; focus goes to the first item, as with the keyboard.
  useEffect(() => {
    if (!menuOpen) return
    const timer = setTimeout(() => {
      const menu = document.querySelector<HTMLElement>(`[role="menu"][aria-label="Day ${day}"]`)
      if (menu && menu.contains(document.activeElement) && document.activeElement !== menu) return
      menu?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
    }, 0)
    return () => clearTimeout(timer)
  }, [menuOpen, day])
  return (
    <>
      <button
        type="button"
        ref={(el) => {
          anchor.current = el
          register(el)
        }}
        aria-label={`Move day ${day}`}
        aria-describedby={hintId}
        aria-pressed={pressed ? true : undefined}
        {...events}
        className={cn(
          'absolute top-1 right-1 inline-flex h-8 w-7 cursor-grab touch-none items-center justify-center rounded-md text-fg-3 select-none active:cursor-grabbing touch:top-0 touch:right-0 touch:size-11',
          pressed ? 'bg-accent-soft text-accent-ink' : 'hover:bg-hover hover:text-fg',
          focusRing,
        )}
      >
        <Icon name="grip-vertical" size={16} />
      </button>
      <Menu open={menuOpen} onOpenChange={onMenuChange} anchor={anchor} aria-label={`Day ${day}`}>
        <MenuItem icon="pencil" onSelect={onOpen}>
          Open day {day}
        </MenuItem>
        <MenuItem icon="arrow-up-down" onSelect={onSwap}>
          Swap with day…
        </MenuItem>
      </Menu>
    </>
  )
}

function TileFace({ door, currency, today }: { door: DoorOut; currency: string; today: string }) {
  const waiting = Boolean(door.gift_name) && !isBought(door.status)
  const isToday = door.date === today
  return (
    <>
      {/* "1  Tue 1 Dec" on one line where the tile is wide enough (a phone). In the 7-day grid the
          date goes under the number, clear of the handle. The widths are the tile's inside
          (container queries measure the content box); they switch the layout only. */}
      <span className="flex min-w-0 flex-col gap-0.5 @min-[8.25rem]:flex-row @min-[8.25rem]:items-baseline @min-[8.25rem]:gap-2 @min-[8.25rem]:pr-7">
        <span className="text-heading tabular-nums text-fg">{door.day}</span>
        <span data-date="" className="min-w-0 text-micro text-fg-3">
          {weekdayDay(door.date)}
        </span>
      </span>
      {isToday ? <span className="-mt-1 text-micro font-medium text-accent-ink">Today</span> : null}
      <span
        className={cn(
          'line-clamp-2 min-w-0 text-meta hyphens-auto wrap-break-word',
          door.gift_name ? 'text-fg' : 'text-fg-3',
        )}
      >
        {door.gift_name || 'No gift yet'}
      </span>
      <span className="mt-auto flex flex-wrap items-center gap-x-2 gap-y-1">
        {door.gift_name && !isToday ? (
          <StatusDot tone={STATUS_TONE[door.status]} className="min-w-0 gap-1.5 text-micro text-fg-2 [&>span:first-child]:mt-1">
            {STATUS_LABEL[door.status]}
          </StatusDot>
        ) : null}
        {door.price_cents !== null ? (
          <span className="ml-auto text-micro tabular-nums text-fg-2">
            <Money cents={door.price_cents} currency={currency} />
          </span>
        ) : null}
      </span>
      {/* In the narrowest 7-day grid (640 to 800 px) the badge drops its icon so "by 30 Nov" fits the
          tile; the amber fill still marks it, and the tile's name says the date. */}
      {waiting ? (
        <BuyBy date={door.buy_by} due={door.buy_by <= today} className="w-fit max-w-full @max-[5.25rem]:[&_svg]:hidden" />
      ) : null}
    </>
  )
}

/** "Swap day 5 with day…": every other day, one row each. */
function SwapChooser({
  source,
  doors,
  today,
  onClose,
  onPick,
}: {
  source: DoorOut | undefined
  doors: DoorOut[]
  today: string
  onClose: () => void
  onPick: (day: number) => void
}) {
  const targets = source ? doors.filter((d) => d.day !== source.day) : []
  return (
    <Dialog open={source !== undefined} onOpenChange={(next) => (next ? null : onClose())}>
      {source ? (
        <DialogContent
          size="md"
          title={`Swap day ${source.day} with day…`}
          description={`${source.gift_name || 'No gift yet'}. ${whatTrades(source, targets, today)}`}
        >
          {targets.length === 0 ? (
            <p className="text-body text-fg-2">This calendar has one day, so there is nothing to swap with.</p>
          ) : (
            <Rows aria-label="Days to swap with">
              {targets.map((d) => (
                <Row
                  key={d.day}
                  title={`Day ${d.day}, ${weekdayDay(d.date)}`}
                  description={d.gift_name || 'No gift yet'}
                  onClick={() => onPick(d.day)}
                />
              ))}
            </Rows>
          )}
        </DialogContent>
      ) : null}
    </Dialog>
  )
}

/** What a swap from `source` moves, in a sentence or two. A day that has begun keeps its status. */
function whatTrades(source: DoorOut, targets: DoorOut[], today: string): string {
  if (hasBegun(source, today)) {
    return `The two days trade gift, notes, shop, link, price and photo. Day ${source.day} has begun, so it stays given.`
  }
  const trade = 'The two days trade gift, notes, shop, link, price, status and photo.'
  return targets.some((d) => hasBegun(d, today)) ? `${trade} A day that has begun stays given.` : trade
}
