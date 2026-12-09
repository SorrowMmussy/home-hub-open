// What the three tab screens share ("Common to the three tab screens"): the page
// header with the scanner sentence, Refresh and Present mode, the Contrarian tabs with the progress
// line under them, and the app wrapper around every route (shared data, the busy report). Each screen
// renders its own kit `Page` through `TabPage`; the company page, one level down, renders its own.
import { Badge, Button, IconButton, Page, PresentToggle, TabNav, usePageTitle } from '@homehub/sdk'
import { useIsFetching, useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'
import { BASE, refresh, useCandidates, useHealth, useHoldings, useJournal, useJournalStats, useSummary, useWatchlist } from './api'
import { BUSY_DELAY, BusyContext, useDelayed } from './blocks'
import { ScannerDialog } from './dialogs/scanner'
import { scannedSentence, scannerLook } from './words'

export const ROOT = '/trading/contrarian'

export type TabId = 'holdings' | 'candidates' | 'journal'

export const TABS: { id: TabId; label: string; path: string }[] = [
  { id: 'holdings', label: 'Holdings', path: ROOT },
  { id: 'candidates', label: 'Candidates', path: `${ROOT}/candidates` },
  { id: 'journal', label: 'Journal', path: `${ROOT}/journal` },
]

/** The tab a path belongs to; a company page has none. */
export function tabFor(pathname: string): TabId | null {
  const path = pathname.replace(/\/+$/, '')
  if (path === ROOT) return 'holdings'
  if (path.startsWith(`${ROOT}/candidates`)) return 'candidates'
  if (path.startsWith(`${ROOT}/journal`)) return 'journal'
  return null
}

/** The icon of the Hub menu item and the widget. */
export const MODULE_ICON = 'scale'

/* -------------------------------------------------------------- progress line */

/** True while some part has been loading after a change for 200 ms. */
const ProgressContext = createContext(false)

/** The 2px line under the tabs while a part loads after a change: opacity only, no movement. */
function ProgressLine() {
  const busy = useContext(ProgressContext)
  return (
    <div className="relative h-0.5" aria-hidden="true">
      <div
        data-testid="progress-line"
        className={busy ? 'absolute inset-0 bg-accent opacity-100 transition-opacity duration-(--dur-2)' : 'absolute inset-0 bg-accent opacity-0 transition-opacity duration-(--dur-2)'}
      />
    </div>
  )
}

/* -------------------------------------------------------------------- tabs */

/** The Contrarian tabs: Holdings counts open sell signals (they need you), Candidates the buy zone. */
export function ContrarianTabs() {
  const summary = useSummary()
  const counts = summary.data?.counts
  const signals = counts?.sell_signals ?? 0
  const buyZone = counts?.buy_zone ?? 0
  return (
    <div>
      <TabNav
        label="Contrarian"
        items={[
          {
            to: ROOT,
            end: true,
            label: 'Holdings',
            ...(signals > 0 ? { count: signals, countTone: 'accent' as const, countLabel: `${signals} ${signals === 1 ? 'sell signal' : 'sell signals'}` } : {}),
          },
          {
            to: `${ROOT}/candidates`,
            label: 'Candidates',
            ...(buyZone > 0 ? { count: buyZone, countLabel: `${buyZone} in the buy zone` } : {}),
          },
          { to: `${ROOT}/journal`, label: 'Journal' },
        ]}
      />
      <ProgressLine />
    </div>
  )
}

/* ---------------------------------------------------------- scanner subtitle */

/**
 * "Scanned 35 companies today at 05:12", the scanner's state as a badge, and "Scanner details",
 * which opens the Scanner dialog. Phrasing content only: the kit draws the subtitle in a `<p>`.
 */
function ScannerSubtitle() {
  const summary = useSummary()
  const [open, setOpen] = useState(false)
  const health = useHealth(open)
  const scanner = summary.data?.scanner
  const look = scannerLook(scanner?.state)
  return (
    <span className="inline-flex min-h-8 flex-wrap items-center gap-x-2.5 gap-y-1">
      {summary.isError && !scanner ? (
        <>
          <span>Couldn&apos;t load the scanner</span>
          <Button variant="ghost" size="sm" onClick={() => void summary.refetch()}>
            Try again
          </Button>
        </>
      ) : !scanner ? (
        // Keeps the line's height until the sentence comes (no skeleton: it is one short line, and a
        // block cannot sit in the subtitle's paragraph).
        <span aria-hidden="true">&nbsp;</span>
      ) : (
        <>
          <span>{scannedSentence(scanner.line)}</span>
          <Badge state={look.state} data-testid="scanner-state">
            {look.label}
          </Badge>
          <Button variant="ghost" size="sm" onClick={() => setOpen(true)} data-testid="scanner-line" aria-haspopup="dialog">
            Scanner details
          </Button>
        </>
      )}
      <ScannerDialog open={open} onOpenChange={setOpen} health={health} />
    </span>
  )
}

/** Refetches every Contrarian part on the screen; spins while any of them loads. */
function RefreshButton() {
  const client = useQueryClient()
  const [asked, setAsked] = useState(false)
  const fetching = useIsFetching({ predicate: (q) => typeof q.queryKey[0] === 'string' && q.queryKey[0].startsWith(BASE) }) > 0
  return (
    <IconButton
      icon="refresh-cw"
      label="Refresh"
      loading={asked && fetching}
      data-testid="scanner-refresh"
      onClick={() => {
        setAsked(true)
        void refresh(client, '').finally(() => setAsked(false))
      }}
    />
  )
}

/* -------------------------------------------------------------------- page */

/** One tab screen's page: "Contrarian", the scanner subtitle, Refresh and Present mode, the tabs. */
export function TabPage({ screen, children }: { screen: string; children: ReactNode }) {
  usePageTitle(screen, 'Contrarian')
  return (
    <Page
      title="Contrarian"
      subtitle={<ScannerSubtitle />}
      actions={
        <>
          <RefreshButton />
          <PresentToggle />
        </>
      }
      tabs={<ContrarianTabs />}
    >
      {children}
    </Page>
  )
}

/* ----------------------------------------------------------------- the tabs' data */

/**
 * Loads the first view of every tab once the app is open (one request each, no polling), so a tab
 * change never shows a skeleton: the screen has its data when the owner gets there.
 */
function TabData() {
  useHoldings()
  useCandidates()
  useWatchlist()
  useJournal({ limit: 20 })
  useJournalStats()
  return null
}

/* -------------------------------------------------------------------- app frame */

/** The one wrapper around every Contrarian route: the tabs' data and the busy report behind the progress line. */
export function AppFrame({ children }: { children: ReactNode }) {
  const [busyIds, setBusyIds] = useState<ReadonlySet<string>>(new Set())
  const report = useCallback((id: string, busy: boolean) => {
    setBusyIds((was) => {
      if (busy === was.has(id)) return was
      const next = new Set(was)
      if (busy) next.add(id)
      else next.delete(id)
      return next
    })
  }, [])
  const busy = useDelayed(busyIds.size > 0, BUSY_DELAY)
  return (
    <BusyContext.Provider value={report}>
      <ProgressContext.Provider value={busy}>
        <div className="flex min-w-0 flex-col" data-testid="contrarian-frame">
          <TabData />
          {children}
        </div>
      </ProgressContext.Provider>
    </BusyContext.Provider>
  )
}
