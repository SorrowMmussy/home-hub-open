// What a block's body measured the last time it showed its content on this device
// its skeleton and its error take that height on the next first load, so a list
// whose names wrap, or a section only some people have, is drawn at the height it had instead of a
// guess. The skeletons are still drawn with the content's parts (same rows, stats and chart frames);
// this is only the floor under them. No number is reserved: a body that was never seen here has none.
// Per person (`userStorage('fitness')`), per layout (phone, tablet, desktop, wide), the last 80 bodies.
import { Skeleton, useIsDesktop, useIsPhone, useIsXl, userStorage } from '@homehub/sdk'
import { useLayoutEffect, useMemo, useRef, type ReactNode, type RefObject } from 'react'

export const HELD_KEY = 'held'
const MAX = 80
const store = userStorage('fitness')

type Heights = Record<string, number>

function read(): Heights {
  try {
    const value: unknown = JSON.parse(store.get(HELD_KEY) ?? '{}')
    return value && typeof value === 'object' && !Array.isArray(value) ? (value as Heights) : {}
  } catch {
    return {}
  }
}

function write(key: string, px: number) {
  const all = read()
  if (all[key] === px) return
  // The newest last: the oldest go first once there are more than MAX.
  delete all[key]
  all[key] = px
  const keys = Object.keys(all)
  for (const old of keys.slice(0, Math.max(0, keys.length - MAX))) delete all[old]
  store.set(HELD_KEY, JSON.stringify(all))
}

/** The kit's breakpoints: the same body wraps differently on a phone and on a wide window. */
function useLayoutName(): string {
  const phone = useIsPhone()
  const desktop = useIsDesktop()
  const wide = useIsXl()
  return phone ? 'phone' : wide ? 'wide' : desktop ? 'desktop' : 'tablet'
}

/**
 * `content` true: the body's height is kept while it shows. `content` false (skeleton or error):
 * the floor is the height the body had the last time here (none if it was never seen here).
 * The ref goes on the body; the floor is its `minHeight`.
 */
export function useHeld(name: string, content: boolean): [RefObject<HTMLDivElement>, number | undefined] {
  const key = `${name}:${useLayoutName()}`
  const ref = useRef<HTMLDivElement>(null)
  const floor = useMemo(() => (content ? undefined : read()[key]), [content, key])
  useLayoutEffect(() => {
    const el = ref.current
    if (!content || !el) return
    // A part the person opened (a disclosure, a menu) is not how the body loads next time.
    const save = () => {
      if (el.offsetHeight > 0 && !el.querySelector('[aria-expanded="true"]')) write(key, el.offsetHeight)
    }
    save()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(save)
    observer.observe(el)
    return () => observer.disconnect()
  }, [content, key])
  return [ref, floor]
}

/**
 * A block's body (everything under its head). `fill` in a `Cell`, whose body is a column: the body
 * takes the rest of the cell, so a link pushed to its bottom (`mt-auto`) stays there.
 */
export function Held({ name, content, fill, children }: { name: string; content: boolean; fill?: boolean; children: ReactNode }) {
  const [ref, floor] = useHeld(name, content)
  return (
    <div ref={ref} style={floor ? { minHeight: floor } : undefined} className={fill ? 'flex flex-1 flex-col' : undefined} data-held={name}>
      {children}
    </div>
  )
}

/** Where a head's small Edit button stands once the data is in (a `sm` button): the head keeps its height. */
export function EditSkeleton() {
  return <Skeleton className="inline-flex h-7 w-11 items-center touch:h-8">{'\u200b'}</Skeleton>
}
