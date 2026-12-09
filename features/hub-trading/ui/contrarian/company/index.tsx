// The Company page: everything about one company, one level down
// from the Contrarian tabs. Its own kit `Page`: back to where the owner came from, the name as the
// `h1`, the ticker, exchange, price and day with the status badges under it; the actions (the one
// primary, Watch when not held, the More menu with Refresh, then Present mode). Then the value ladder
// and the sections as kit `Tabs` in `?s=`. Changing section never moves the header or the ladder;
// each section loads and fails on its own.
import {
  Badge,
  Button,
  ErrorState,
  IconButton,
  Menu,
  MenuItem,
  Notice,
  Page,
  PresentToggle,
  Sheet,
  SheetSection,
  SkeletonRows,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  useIsPhone,
  usePageTitle,
} from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { useLocation, useParams, useSearchParams } from 'react-router-dom'
import { refresh, useCompany, useCompanyId, useCompanyJournal, useCompanyNews, usePrices, useResearch, useValuations, useWrite } from '../api'
import { ChangedBack, MetaLine, StatusBadge, stageChip, useAnnounce } from '../blocks'
import { ChangeInputDialog } from '../dialogs/change-input'
import { NamesDialog } from '../dialogs/names'
import { RecordBuyDialog } from '../dialogs/record-buy'
import { RecordSaleDialog } from '../dialogs/record-sale'
import { SplitDialog } from '../dialogs/split'
import { TypePriceDialog } from '../dialogs/type-price'
import { day, price } from '../format'
import { ROOT } from '../frame'
import type { CompanyDetail } from '../types'
import { BusinessSection } from './business'
import { FairValueSection } from './fair-value'
import { JournalSection } from './journal'
import { Ladder, LadderSkeleton } from './ladder'
import { NewsSection } from './news'
import { ThesisSection } from './thesis'

export type SectionId = 'thesis' | 'fair-value' | 'business' | 'news' | 'journal'

export const SECTIONS: { id: SectionId; label: string }[] = [
  { id: 'thesis', label: 'Thesis' },
  { id: 'fair-value', label: 'Fair value' },
  { id: 'business', label: 'Business' },
  { id: 'news', label: 'News' },
  { id: 'journal', label: 'Journal' },
]

export function sectionOf(param: string | null): SectionId {
  return SECTIONS.find((s) => s.id === param)?.id ?? 'thesis'
}

const BACK: Record<string, { label: string; to: string }> = {
  holdings: { label: 'Holdings', to: ROOT },
  candidates: { label: 'Candidates', to: `${ROOT}/candidates` },
  journal: { label: 'Journal', to: `${ROOT}/journal` },
}

/** Where the back link goes: the tab the owner came from (`location.state.from`), Holdings by default. */
function useBack(): { label: string; to: string } {
  const location = useLocation()
  const from = (location.state as { from?: string } | null)?.from
  return BACK[from ?? ''] ?? { label: 'Holdings', to: ROOT }
}

/** The section in `?s=`, and a setter that replaces the entry and keeps `location.state` (the back link). */
function useSection(): [SectionId, (s: SectionId) => void] {
  const [params, setParams] = useSearchParams()
  const location = useLocation()
  const set = (s: SectionId) => setParams(s === 'thesis' ? {} : { s }, { replace: true, state: location.state })
  return [sectionOf(params.get('s')), set]
}

/* ------------------------------------------------------------------ header */

/**
 * Under the name: ticker, exchange, price and its day, then the badges (stage, Caution, Results
 * out). An old price shows its day as a warning. Phrasing content only: the kit draws it in a `<p>`.
 */
function Meta({ d }: { d: CompanyDetail }) {
  const c = d.company
  const chip = stageChip(d.stage, d.signal)
  const p = d.price
  return (
    <span data-testid="company-header" className="inline-flex flex-wrap items-center gap-x-3 gap-y-1.5">
      <MetaLine
        items={[
          <span key="symbol" className="font-medium text-fg">
            {c.symbol}
          </span>,
          c.exchange,
          p ? (
            <span key="price" className="text-fg tabular-nums" data-testid="header-price">
              {price(p.value, c.currency)}
            </span>
          ) : (
            'No price yet'
          ),
          p ? (
            p.stale ? (
              <Badge key="day" state="warning" data-testid="price-day">
                Price of {day(p.as_of)}
              </Badge>
            ) : (
              <span key="day" data-testid="price-day">
                {day(p.as_of)}
              </span>
            )
          ) : null,
        ]}
      />
      {chip || d.screen.badges.caution || d.valuation.results_out ? (
        <span className="inline-flex flex-wrap items-center gap-1.5">
          {chip ? <StatusBadge kind={chip} /> : null}
          {d.screen.badges.caution ? <StatusBadge kind="caution" /> : null}
          {d.valuation.results_out ? <StatusBadge kind="results_out" /> : null}
        </span>
      ) : null}
    </span>
  )
}

type DialogId = 'buy' | 'sale' | 'price' | 'split' | 'names' | 'input' | null

/** Watch a company not held: optimistic, a toast, and changed back with a notice on failure. */
function useWatch(d: CompanyDetail, onFail: (failed: boolean) => void) {
  const c = d.company
  const client = useQueryClient()
  const announce = useAnnounce()
  const [watching, setWatching] = useState<boolean | null>(null)
  const write = useWrite<{ watch: boolean }>('PATCH', `/companies/${c.id}`, [])
  const on = watching ?? c.tracking === 'owner'
  const toggle = () => {
    const next = !on
    onFail(false)
    setWatching(next)
    write.mutate(
      { watch: next },
      {
        onSuccess: () => {
          announce(next ? `Watching ${c.symbol}` : `Stopped watching ${c.symbol}`)
          void refresh(client, '/watchlist', '/candidates', `/companies/${c.id}`).then(() => setWatching(null))
        },
        onError: () => {
          setWatching(null)
          onFail(true)
        },
      },
    )
  }
  return { on, toggle }
}

function Actions({ d, onOpen, onWatchFail, onAskFail }: { d: CompanyDetail; onOpen: (which: DialogId) => void; onWatchFail: (f: boolean) => void; onAskFail: (f: boolean) => void }) {
  const c = d.company
  const phone = useIsPhone()
  const client = useQueryClient()
  const announce = useAnnounce()
  const research = useResearch(c.id)
  const ask = useWrite<undefined>('POST', `/research/${c.id}`, [`/companies/${c.id}/research`])
  const watch = useWatch(d, onWatchFail)
  const sell = d.held && d.stage === 'sell_signal'
  const researchOn = research.data?.enabled ?? false

  // the label says the state ("Watching"): no aria-pressed on top, which would say it twice
  const watchProps = { onClick: watch.toggle, 'data-testid': 'watch-toggle' }
  return (
    <>
      {sell ? (
        <Button onClick={() => onOpen('sale')} data-testid="primary-action">
          Record a sale
        </Button>
      ) : (
        <Button onClick={() => onOpen('buy')} data-testid="primary-action">
          Record a buy
        </Button>
      )}
      {d.held ? null : phone ? (
        <IconButton variant="secondary" icon={watch.on ? 'tick' : 'plus'} label={watch.on ? 'Watching' : 'Watch'} {...watchProps} />
      ) : (
        <Button variant="secondary" icon={watch.on ? 'tick' : 'plus'} {...watchProps}>
          {watch.on ? 'Watching' : 'Watch'}
        </Button>
      )}
      <Menu trigger={<IconButton icon="ellipsis" label={`More for ${c.symbol}`} variant={phone ? 'secondary' : 'ghost'} data-testid="company-more" />}>
        <MenuItem onSelect={() => void refresh(client, `/companies/${c.id}`)}>
          Refresh
        </MenuItem>
        <MenuItem onSelect={() => onOpen('price')}>
          Type a price
        </MenuItem>
        <MenuItem onSelect={() => onOpen('split')}>
          Record a split
        </MenuItem>
        <MenuItem onSelect={() => onOpen('names')}>
          Edit names and keywords
        </MenuItem>
        <MenuItem
          disabled={!researchOn || ask.isPending}
          reason={researchOn ? undefined : 'Turned off in the settings'}
          onSelect={() => {
            onAskFail(false)
            ask.mutate(undefined, { onSuccess: () => announce('Research note asked for'), onError: () => onAskFail(true) })
          }}
        >
          Ask for a research note
        </MenuItem>
      </Menu>
      <PresentToggle />
    </>
  )
}

/* --------------------------------------------------------------------- page */

/** Loads every section's data when the company opens, so a section change shows no skeleton (8.2). */
function SectionData({ id }: { id: number }) {
  useValuations(id)
  usePrices(id)
  useCompanyNews(id)
  useCompanyJournal(id)
  useResearch(id)
  return null
}

/** The header while the company loads: the ticker from the link as the title, a skeleton for the line under it. */
function LoadingPage({ symbol }: { symbol: string }) {
  const back = useBack()
  usePageTitle(symbol.toUpperCase(), 'Contrarian')
  return (
    <Page
      title={symbol.toUpperCase()}
      back={back}
      subtitle={
        // A kit `Skeleton` is a block and the subtitle is a paragraph, so the line is drawn here, in a
        // box as high as the loaded line (its badges), so nothing below moves when the company comes.
        <span className="inline-flex h-6 max-w-full items-center align-middle">
          <span
            role="status"
            aria-label="Loading the company"
            data-testid="header-skeleton"
            data-first-load=""
            className="inline-block h-4 w-64 max-w-full animate-skeleton rounded-md bg-surface-2 motion-reduce:animate-none"
          />
        </span>
      }
      actions={<PresentToggle />}
    >
      <LadderSkeleton />
      <Sheet>
        <SheetSection data-block="">
          <SkeletonRows count={5} data-first-load="" data-testid="section-skeleton" />
        </SheetSection>
      </Sheet>
    </Page>
  )
}

function ErrorPage({ symbol, onRetry }: { symbol: string; onRetry: () => void }) {
  const back = useBack()
  usePageTitle(symbol.toUpperCase(), 'Contrarian')
  return (
    <Page title={symbol.toUpperCase()} back={back} actions={<PresentToggle />}>
      <Sheet>
        <SheetSection data-block="">
          <ErrorState title="Couldn't load the company" onRetry={onRetry} />
        </SheetSection>
      </Sheet>
    </Page>
  )
}

function MissingPage() {
  const back = useBack()
  usePageTitle('No such company', 'Contrarian')
  return (
    <Page title="No such company" back={back}>
      <Sheet>
        <SheetSection data-block="" data-testid="no-company">
          <div className="flex flex-col items-start gap-3">
            <p className="text-body text-fg">It may have left the scanner, or the link is wrong.</p>
            <Button variant="secondary" to={ROOT}>
              Go to Holdings
            </Button>
          </div>
        </SheetSection>
      </Sheet>
    </Page>
  )
}

function CompanyScreen({ id, symbol }: { id: number; symbol: string }) {
  const company = useCompany(id)
  const d = company.data ?? null
  if (d) return <Loaded d={d} />
  if (company.isError) return <ErrorPage symbol={symbol} onRetry={() => void company.refetch()} />
  return <LoadingPage symbol={symbol} />
}

function Loaded({ d }: { d: CompanyDetail }) {
  const back = useBack()
  const [section, setSection] = useSection()
  const [dialog, setDialog] = useState<DialogId>(null)
  const [watchFailed, setWatchFailed] = useState(false)
  const [askFailed, setAskFailed] = useState(false)
  usePageTitle(d.company.name, 'Contrarian')

  const open = (which: DialogId) => setDialog(which)
  const close = (o: boolean) => !o && setDialog(null)
  const changeInput = () => open('input')

  const sections: Record<SectionId, ReactNode> = {
    thesis: <ThesisSection d={d} onChangeInput={changeInput} onJournal={() => setSection('journal')} />,
    'fair-value': <FairValueSection d={d} onChangeInput={changeInput} />,
    business: <BusinessSection d={d} />,
    news: <NewsSection d={d} />,
    journal: <JournalSection d={d} />,
  }

  return (
    <Page
      title={d.company.name}
      back={back}
      subtitle={<Meta d={d} />}
      actions={<Actions d={d} onOpen={open} onWatchFail={setWatchFailed} onAskFail={setAskFailed} />}
      data-testid="company-screen"
    >
      {watchFailed ? <ChangedBack /> : null}
      {askFailed ? <Notice tone="out">Couldn&apos;t ask for a research note.</Notice> : null}
      <Ladder d={d} onSetByHand={changeInput} />
      <Tabs value={section} onValueChange={(v) => setSection(sectionOf(v))}>
        <TabsList aria-label="Company sections">
          {SECTIONS.map((s) => (
            <TabsTrigger key={s.id} value={s.id}>
              {s.label}
            </TabsTrigger>
          ))}
        </TabsList>
        {SECTIONS.map((s) => (
          <TabsContent key={s.id} value={s.id} data-testid={`section-${s.id}`}>
            {s.id === section ? sections[s.id] : null}
          </TabsContent>
        ))}
      </Tabs>
      <RecordBuyDialog open={dialog === 'buy'} onOpenChange={close} company={d.company} />
      <RecordSaleDialog open={dialog === 'sale'} onOpenChange={close} company={d.company} signal={d.signal} />
      <TypePriceDialog
        open={dialog === 'price'}
        onOpenChange={close}
        company={d.company}
        stop={d.position?.plan?.stop ?? d.levels.stop}
        providerPrice={d.price}
        sellPoint={d.held ? d.levels.sell_point : null}
      />
      <SplitDialog open={dialog === 'split'} onOpenChange={close} company={d} />
      <NamesDialog
        open={dialog === 'names'}
        onOpenChange={close}
        companyId={d.company.id}
        symbol={d.company.symbol}
        aliases={d.company.aliases}
        negativeKeywords={d.company.negative_keywords}
      />
      <ChangeInputDialog open={dialog === 'input'} onOpenChange={close} company={d} />
    </Page>
  )
}

export function CompanyPage() {
  const { symbol = '' } = useParams()
  const found = useCompanyId(symbol)
  if (found.missing) return <MissingPage />
  if (found.id === null) {
    if (found.isError) return <ErrorPage symbol={symbol} onRetry={() => void found.refetch()} />
    return <LoadingPage symbol={symbol} />
  }
  return (
    <>
      <SectionData id={found.id} />
      <CompanyScreen id={found.id} symbol={symbol} />
    </>
  )
}
