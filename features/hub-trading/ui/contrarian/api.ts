// Data hooks of the Contrarian screens: one per route the UI reads. No polling: data
// loads on open and when stale (the SDK's 60 s); after a filter, sort or tab change the old data
// stays on screen (`keepPreviousData`) so no block unmounts (8.2).
import { useApi, useApiMutation } from '@homehub/sdk'
import { keepPreviousData, useQueryClient, type QueryClient } from '@tanstack/react-query'
import type {
  BuyPlan,
  Candidates,
  CompanyDetail,
  CompanyJournal,
  FlagRow,
  Health,
  Holdings,
  JournalPage,
  JournalStats,
  LookupRow,
  NewsRow,
  Prices,
  ProposalRow,
  Research,
  Rows,
  Summary,
  ValuationVersion,
  Watchlist,
} from './types'

export const BASE = '/api/trading/contrarian'

const keep = { placeholderData: keepPreviousData } as const

export const useSummary = () => useApi<Summary>(`${BASE}/summary`, keep)
export const useHoldings = (enabled = true) => useApi<Holdings>(`${BASE}/holdings`, { ...keep, enabled })
export const useWatchlist = () => useApi<Watchlist>(`${BASE}/watchlist`, keep)
export const useHealth = (enabled = true) => useApi<Health>(`${BASE}/health`, { ...keep, enabled })
export const useJournalStats = () => useApi<JournalStats>(`${BASE}/journal/stats`, keep)
export const useOpenFlags = () => useApi<Rows<FlagRow>>(`${BASE}/flags`, { ...keep, query: { status: 'open' } })
export const useOpenProposals = () => useApi<Rows<ProposalRow>>(`${BASE}/proposals`, { ...keep, query: { status: 'open' } })

export type CandidateQuery = { tier?: string; q?: string; offset?: number }

export function useCandidates({ tier, q, offset = 0 }: CandidateQuery = {}) {
  const query: Record<string, string | number> = { limit: 20, offset }
  if (tier) query.tier = tier
  if (q) query.q = q
  return useApi<Candidates>(`${BASE}/candidates`, { ...keep, query })
}

export type JournalQuery = { kind?: string; limit: number }

export function useJournal({ kind, limit }: JournalQuery) {
  const query: Record<string, string | number> = { limit }
  if (kind) query.kind = kind
  return useApi<JournalPage>(`${BASE}/journal`, { ...keep, query })
}

/** A company by its ticker: the registry's exact match (the URL carries the symbol, the API an id). */
export function useCompanyId(symbol: string) {
  const found = useApi<Rows<LookupRow>>(`${BASE}/lookup`, { query: { q: symbol } })
  const rows = found.data?.rows ?? []
  const match = rows.find((r) => r.symbol.toUpperCase() === symbol.toUpperCase())
  return { ...found, id: match?.id ?? null, missing: found.isSuccess && !match }
}

const company = (id: number | null, tail = '') => `${BASE}/companies/${id ?? 0}${tail}`

export const useCompany = (id: number | null) => useApi<CompanyDetail>(company(id), { ...keep, enabled: id !== null })
export const useValuations = (id: number | null, enabled = true) =>
  useApi<Rows<ValuationVersion>>(company(id, '/valuations'), { ...keep, enabled: enabled && id !== null })
export const usePrices = (id: number | null, enabled = true) =>
  useApi<Prices>(company(id, '/prices'), { ...keep, query: { range: '5y' }, enabled: enabled && id !== null })
export const useCompanyNews = (id: number | null, enabled = true) =>
  useApi<Rows<NewsRow>>(company(id, '/news'), { ...keep, enabled: enabled && id !== null })
export const useCompanyJournal = (id: number | null, enabled = true) =>
  useApi<CompanyJournal>(company(id, '/journal'), { ...keep, enabled: enabled && id !== null })
export const useResearch = (id: number | null, enabled = true) =>
  useApi<Research>(company(id, '/research'), { ...keep, enabled: enabled && id !== null })

export function useLookup(q: string) {
  const text = q.trim()
  return useApi<Rows<LookupRow>>(`${BASE}/lookup`, { ...keep, query: { q: text }, enabled: text.length > 0 })
}

/* ------------------------------------------------------------------------- writes */

/** Refetch what a write changed: every query whose path starts with one of `prefixes`. */
export function refresh(client: QueryClient, ...prefixes: string[]) {
  return client.invalidateQueries({
    predicate: (q) => {
      const path = q.queryKey[0]
      return typeof path === 'string' && prefixes.some((p) => path.startsWith(`${BASE}${p}`))
    },
  })
}

/** What a record of the owner touches: the book, the journal and that company. */
export const AFTER_RECORD = ['/summary', '/holdings', '/journal', '/watchlist', '/companies', '/candidates']

export function useWrite<TBody, TData = unknown>(
  method: 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  path: string | ((body: TBody) => string),
  touches: string[],
) {
  const client = useQueryClient()
  return useApiMutation<TData, TBody>(method, typeof path === 'string' ? `${BASE}${path}` : (b) => `${BASE}${path(b)}`, {
    onSuccess: () => refresh(client, ...touches),
  })
}

export type PlanBody = { company_id: number; price: number; size: 'full' | 'half' }

export const usePlan = () => useApiMutation<BuyPlan, PlanBody>('POST', `${BASE}/plan`)
