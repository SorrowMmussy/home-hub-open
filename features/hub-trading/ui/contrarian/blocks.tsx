// The few module composites the Contrarian screens share. Everything else is the kit:
// this file holds only what the kit does not have — the status badges of one company, the busy
// report behind the progress line, the refetch dimming, a nullable euro amount, the meta line of a
// page subtitle — made of kit parts and tokens.
import { Badge, Money, Notice, Private, toast, usePrivateText, type MoneyProps } from '@homehub/sdk'
import { createContext, useCallback, useContext, useEffect, useId, useState, type ReactNode } from 'react'
import { NOT_SET } from './format'
import { holdsAmount, plain } from './words'

/* ------------------------------------------------------------------- busy state */

type BusyReport = (id: string, busy: boolean) => void

/** The app listens: any part loading after a change shows the progress line under the tabs. */
export const BusyContext = createContext<BusyReport>(() => {})

/** The progress line shows after 200 ms of loading after a change. */
export const BUSY_DELAY = 200

/** `value` after it has been true for `ms` (false again at once). */
export function useDelayed(value: boolean, ms: number): boolean {
  const [late, setLate] = useState(false)
  useEffect(() => {
    if (!value) return
    const timer = setTimeout(() => setLate(true), ms)
    return () => {
      clearTimeout(timer)
      setLate(false)
    }
  }, [value, ms])
  return value && late
}

/** Reports a part's "loading after a change" state to the app's progress line. Returns `busy` as it is. */
export function useBusy(busy: boolean): boolean {
  const id = useId()
  const report = useContext(BusyContext)
  useEffect(() => {
    report(id, busy)
  }, [id, busy, report])
  useEffect(() => () => report(id, false), [id, report])
  return busy
}

/** A keep-previous-data query that is fetching new data while the old stays on screen (a refetch). */
export function useStale(query: { isPlaceholderData: boolean; isFetching: boolean; isLoading?: boolean }): boolean {
  return useBusy((query.isPlaceholderData || !query.isLoading) && query.isFetching && !query.isLoading)
}

/**
 * The kit's refetch rule for a part drawn by the module: while new data loads after
 * a change, the old content stays at 60% and the part is `aria-busy`.
 */
export function Refetch({ busy, children }: { busy: boolean; children: ReactNode }) {
  return (
    <div aria-busy={busy || undefined} className={busy ? 'opacity-60 transition-opacity' : 'transition-opacity'}>
      {children}
    </div>
  )
}

/* ------------------------------------------------------------------- toasts */

/** "Buy recorded", "Proposal accepted": the kit's toast says it (role="status"). */
export function useAnnounce(): (title: string) => void {
  return announce
}

function announce(title: string) {
  toast({ title })
}

/* ------------------------------------------------------------------- amounts */

/** A euro amount that may be missing: the kit's `Money` (hidden in Present mode), or "Not set". */
export function Eur({ value, missing = NOT_SET, ...options }: { value: number | null | undefined; missing?: string } & Omit<MoneyProps, 'amount' | 'cents' | 'currency'>) {
  if (value === null || value === undefined || !Number.isFinite(value)) return <>{missing}</>
  return <Money amount={value} {...options} />
}

/* ------------------------------------------------------------- backend text */

/**
 * Text the owner or the backend wrote (a reasoning, a lesson, a risk reason) in the Hub's words. In
 * Present mode a text that holds an amount is hidden whole (a tap shows it), never amount by amount.
 */
export function BackendText({ text, currency }: { text: string | null | undefined; currency?: string }) {
  const words = plain(text, { currency })
  if (!words) return null
  return holdsAmount(words) ? <Private reveal>{words}</Private> : <>{words}</>
}

/** The string form of `BackendText` for an accessible name or a plain line: hidden whole in Present mode. */
export function useHideAmounts(): (text: string) => string {
  const hide = usePrivateText()
  return useCallback((text: string) => (holdsAmount(text) ? hide(text) : text), [hide])
}

/* ------------------------------------------------------------- status badges */

export type BadgeKind =
  | 'watching'
  | 'buy_zone'
  | 'held'
  | 'near_target'
  | 'large'
  | 'sell_point'
  | 'thesis_check'
  | 'thesis_break'
  | 'stop'
  | 'outside_plan'
  | 'caution'
  | 'net_cash'
  | 'results_out'
  | 'candidate'
  | 'closed'

type BadgeLook = { words: string; state?: 'warning' | 'error'; icon?: string }

/**
 * One look per status, the same on every screen. A status that asks for a look is a
 * kit state (`warning`, or `error` for a broken thesis); a label is a quiet neutral badge, with one
 * plain icon at most. A stop that fired is an event to look at, not a failure: a warning.
 */
export const BADGES: Record<BadgeKind, BadgeLook> = {
  held: { words: 'Held' },
  watching: { words: 'Watching' },
  candidate: { words: 'Candidate' },
  closed: { words: 'Closed' },
  buy_zone: { words: 'In the buy zone', icon: 'tick' },
  near_target: { words: 'Near target', state: 'warning' },
  large: { words: 'Large position', state: 'warning' },
  sell_point: { words: 'Sell point reached', state: 'warning' },
  thesis_check: { words: 'Thesis check', state: 'warning' },
  thesis_break: { words: 'Thesis broken: sell', state: 'error' },
  stop: { words: 'Stop hit: sell', state: 'warning' },
  outside_plan: { words: 'Outside the plan', state: 'warning' },
  caution: { words: 'Caution' },
  net_cash: { words: 'Net cash', icon: 'tick' },
  results_out: { words: 'Results out', icon: 'file-text' },
}

/** The badge of a status. `data-chip` names the kind (tests select it). */
export function StatusBadge({ kind, words }: { kind: BadgeKind; words?: string }) {
  const look = BADGES[kind]
  return look.state ? (
    <Badge state={look.state} data-chip={kind}>
      {words ?? look.words}
    </Badge>
  ) : (
    <Badge tone="neutral" icon={look.icon} data-chip={kind}>
      {words ?? look.words}
    </Badge>
  )
}

/** The status of a company from its stage and sell reason. */
export function stageChip(stage: string | null | undefined, signal: string | null | undefined): BadgeKind | null {
  if (stage === 'sell_signal') return signal === 'stop' ? 'stop' : signal === 'thesis_break' ? 'thesis_break' : 'sell_point'
  if (stage === 'near_target') return 'near_target'
  if (stage === 'buy_zone') return 'buy_zone'
  if (stage === 'held') return 'held'
  if (stage === 'watching') return 'watching'
  if (stage === 'closed') return 'closed'
  if (stage === 'candidate') return 'candidate'
  return null
}

/* ------------------------------------------------------------- small parts */

/** After a failed optimistic save: the old value is already back. */
export function ChangedBack() {
  return <Notice tone="out">Couldn&apos;t save. Changed back.</Notice>
}

/**
 * The kit's `MetaList` look (facts split by a hairline, never a dot) for a page subtitle, which the
 * kit draws inside a `<p>`: a list cannot sit there, so the items are spans. The kit could use a phrasing
 * form of `MetaList`.
 */
export function MetaLine({ items, ...props }: { items: ReactNode[] } & { [key: `data-${string}`]: string | undefined }) {
  const shown = items.filter((item) => item !== null && item !== undefined && item !== false && item !== '')
  return (
    <span {...props} className="-ml-[calc(0.625rem+1px)] inline-flex flex-wrap gap-y-0.5 [clip-path:inset(0_0_0_calc(0.625rem+1px))]">
      {shown.map((item, i) => (
        <span key={i} className="border-l border-line px-2.5">
          {item}
        </span>
      ))}
    </span>
  )
}

/** The value of `v` after it has stayed the same for `ms` (search fields, the planner). */
export function useDebounced<T>(v: T, ms: number): T {
  const [value, setValue] = useState(v)
  useEffect(() => {
    const timer = setTimeout(() => setValue(v), ms)
    return () => clearTimeout(timer)
  }, [v, ms])
  return value
}
