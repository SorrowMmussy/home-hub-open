// A mock of sleeve D's API from the recorded answers of the real one (mock/api/*.json, written by
// tests/test_contrarian_ui_fixtures.py). The UI tests stub `fetch` with it, and a
// screenshot script can serve it the same way. Every company and number in
// it is made up. Writes answer like the API would, without changing the data, unless a test
// passes its own handler.
import empty from './mock/api/empty.json'
import showroom from './mock/api/showroom.json'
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

/** The answers of one scene, typed: tsc checks the recorded JSON against types.ts here. */
export type Scene = {
  summary: Summary
  holdings: Holdings
  candidates: Record<'all' | 'gem' | 'near' | 'on_sale', Candidates>
  watchlist: Watchlist
  journal: JournalPage
  stats: JournalStats
  flags: Rows<FlagRow>
  proposals: Rows<ProposalRow>
  health: Health
  companies: Record<number, CompanyDetail>
  valuations: Record<number, Rows<ValuationVersion>>
  prices: Record<number, Prices>
  news: Record<number, Rows<NewsRow>>
  companyJournal: Record<number, CompanyJournal>
  research: Record<number, Research>
  plans: Record<number, BuyPlan>
}

type Recorded = Record<string, unknown>

function perCompany<T>(raw: Recorded, tail: string): Record<number, T> {
  const out: Record<number, T> = {}
  for (const [key, value] of Object.entries(raw)) {
    const m = /^GET \/companies\/(\d+)(.*)$/.exec(key)
    if (m && m[2] === tail) out[Number(m[1])] = value as T
  }
  return out
}

function plans(raw: Recorded): Record<number, BuyPlan> {
  const out: Record<number, BuyPlan> = {}
  for (const [key, value] of Object.entries(raw)) {
    const m = /^POST \/plan (\d+)$/.exec(key)
    if (m) out[Number(m[1])] = value as BuyPlan
  }
  return out
}

function scene(raw: Recorded): Scene {
  const get = <T>(path: string): T => {
    if (!(`GET ${path}` in raw)) throw new Error(`mock: no recorded answer for GET ${path}`)
    return raw[`GET ${path}`] as T
  }
  const all = get<Candidates>('/candidates')
  const tier = (t: string) => (`GET /candidates?tier=${t}` in raw ? get<Candidates>(`/candidates?tier=${t}`) : all)
  return {
    summary: get<Summary>('/summary'),
    holdings: get<Holdings>('/holdings'),
    candidates: { all, gem: tier('gem'), near: tier('near'), on_sale: tier('on_sale') },
    watchlist: get<Watchlist>('/watchlist'),
    journal: get<JournalPage>('/journal'),
    stats: get<JournalStats>('/journal/stats'),
    flags: get<Rows<FlagRow>>('/flags?status=open'),
    proposals: get<Rows<ProposalRow>>('/proposals?status=open'),
    health: get<Health>('/health'),
    companies: perCompany<CompanyDetail>(raw, ''),
    valuations: perCompany<Rows<ValuationVersion>>(raw, '/valuations'),
    prices: perCompany<Prices>(raw, '/prices?range=5y'),
    news: perCompany<Rows<NewsRow>>(raw, '/news'),
    companyJournal: perCompany<CompanyJournal>(raw, '/journal'),
    research: perCompany<Research>(raw, '/research'),
    plans: plans(raw),
  }
}

// The typed views of the recorded answers. The assignments below are the contract check: a
// field the API dropped or retyped fails tsc here.
const checks: [Summary, Holdings, Candidates, Watchlist, JournalPage, JournalStats, Health] = [
  showroom['GET /summary'],
  showroom['GET /holdings'],
  showroom['GET /candidates'],
  showroom['GET /watchlist'],
  showroom['GET /journal'],
  showroom['GET /journal/stats'],
  showroom['GET /health'],
]
const detailCheck: CompanyDetail = showroom['GET /companies/1']
// JSON has no tuples: the weekly closes are checked as pairs where they are read
const pricesCheck: Omit<Prices, 'weekly'> = showroom['GET /companies/1/prices?range=5y']
const planCheck: BuyPlan = showroom['POST /plan 7']
void checks
void detailCheck
void pricesCheck
void planCheck

/** A fresh copy each call: a test that changes its scene changes no other test's. */
export const SCENES = {
  empty: () => scene(structuredClone(empty) as Recorded),
  showroom: () => scene(structuredClone(showroom) as Recorded),
}

export type SceneName = keyof typeof SCENES

/* ----------------------------------------------------------------- variants */

const clone = <T>(v: T): T => structuredClone(v)

/** The showroom with one holding without a price (8.3 partial). */
export function withUnpriced(s: Scene, symbol = 'OKVL'): Scene {
  const next = clone(s)
  const row = next.holdings.rows.find((r) => r.company.symbol === symbol)
  if (row) {
    Object.assign(row, { price: null, value_eur: null, weight: null, pnl_eur: null, pnl_pct: null, to_sell_pct: null, to_sell_abs: null, progress: null })
    next.holdings.sleeve.unpriced = 1
  }
  return next
}

/** The showroom with sleeve D's budget unset (8.3 "No budget set"). */
export function withoutBudget(s: Scene): Scene {
  const next = clone(s)
  for (const sleeve of [next.holdings.sleeve, next.summary.sleeve]) {
    Object.assign(sleeve, {
      has_budget: false,
      budget_eur: null,
      cash_eur: null,
      cash_weight: null,
      note: "Set the sleeve's budget to see cash, sizes and risk checks.",
    })
    sleeve.value_eur = sleeve.invested_eur
  }
  const invested = next.holdings.sleeve.invested_eur ?? 0
  for (const r of next.holdings.rows) r.weight = r.value_eur !== null && invested > 0 ? r.value_eur / invested : null
  return next
}

/** The showroom with the sleeve paused by its kill switch (8.3). */
export function withPaused(s: Scene): Scene {
  const next = clone(s)
  for (const sleeve of [next.holdings.sleeve, next.summary.sleeve]) {
    sleeve.paused = true
    sleeve.paused_reason = 'down 25 % from its peak'
  }
  return next
}

/** No price source: the quality list, ranked on fundamentals only (8.4). */
export function withoutPrices(s: Scene): Scene {
  const next = clone(s)
  for (const key of ['all', 'gem', 'near', 'on_sale'] as const) {
    const c = next.candidates[key]
    c.priced = false
    c.rows = c.rows.map((r) => ({ ...r, price: null, price_as_of: null, vs_buy_price: null, upside: null, timing: null }))
  }
  return next
}

/* ------------------------------------------------------------------ requests */

export type MockRequest = { method: string; path: string; query: URLSearchParams; body: unknown }
export type MockAnswer = { status: number; body: unknown }
export type Handler = (req: MockRequest) => MockAnswer | undefined

const BASE = '/api/trading/contrarian'
const ok = (body: unknown): MockAnswer => ({ status: 200, body })
const notFound = (): MockAnswer => ({ status: 404, body: { detail: 'Not found' } })

function companyRefs(s: Scene): LookupRow[] {
  const seen = new Map<number, LookupRow>()
  for (const d of Object.values(s.companies)) {
    const c = d.company
    seen.set(c.id, { id: c.id, symbol: c.symbol, name: c.name, exchange: c.exchange, currency: c.currency, tracking: c.tracking, in_universe: c.in_universe })
  }
  for (const r of s.candidates.all.rows) {
    if (!seen.has(r.company.id)) seen.set(r.company.id, { ...r.company, tracking: r.tracking, in_universe: true })
  }
  return [...seen.values()]
}

/** A plan for any company and price, scaled from the recorded one nearest to it. */
function planFor(s: Scene, body: { company_id?: number; price?: number; size?: string }): BuyPlan | undefined {
  const recorded = s.plans[body.company_id ?? -1] ?? Object.values(s.plans)[0]
  if (!recorded) return undefined
  const price = body.price ?? 1
  const half = body.size === 'half'
  const tranche = (recorded.tranche_eur ?? 0) * (half ? 0.5 : 1)
  const quantity = price > 0 ? (Math.floor((tranche / price) * 10_000) / 10_000).toFixed(4) : null
  const levels = [price, price * 0.85, price * 0.7].map((x) => Math.round(x * 100) / 100)
  return {
    ...recorded,
    company_id: body.company_id ?? recorded.company_id,
    size: half ? 'half' : 'full',
    planned_position_eur: (recorded.planned_position_eur ?? 0) * (half ? 0.5 : 1),
    tranche_eur: tranche,
    quantity,
    stop: Math.round(price * 0.55 * 100) / 100,
    tranche_levels: levels,
  }
}

/** The answer of the mock API for one request. */
export function answer(s: Scene, req: MockRequest): MockAnswer {
  const path = req.path.startsWith(BASE) ? req.path.slice(BASE.length) : req.path
  const m = /^\/companies\/(\d+)(\/[a-z]+)?$/.exec(path)
  if (req.method === 'GET') {
    if (path === '/summary') return ok(s.summary)
    if (path === '/holdings') return ok(s.holdings)
    if (path === '/watchlist') return ok(s.watchlist)
    if (path === '/journal/stats') return ok(s.stats)
    if (path === '/health') return ok(s.health)
    if (path === '/flags') return ok(s.flags)
    if (path === '/proposals') return ok(s.proposals)
    if (path === '/alerts') return ok({ rows: s.health.alerts })
    if (path === '/market') return ok({ gauge: s.summary.gauge })
    if (path === '/candidates') {
      const tier = req.query.get('tier') as 'gem' | 'near' | 'on_sale' | null
      const base = clone(tier ? s.candidates[tier] : s.candidates.all)
      const q = (req.query.get('q') ?? '').trim().toLowerCase()
      let rows = base.rows
      if (q) rows = rows.filter((r) => r.company.symbol.toLowerCase().includes(q) || r.company.name.toLowerCase().includes(q))
      const offset = Number(req.query.get('offset') ?? 0)
      const limit = Number(req.query.get('limit') ?? 20)
      return ok({ ...base, total: rows.length, offset, limit, rows: rows.slice(offset, offset + limit) })
    }
    if (path === '/journal') {
      const kind = req.query.get('kind')
      const groups: Record<string, string[]> = { buys: ['buy', 'add'], sales: ['trim', 'sell'], notes: ['note'], cash: ['cash_in', 'cash_out', 'dividend'] }
      let rows = s.journal.rows
      if (kind === 'lessons') rows = rows.filter((r) => r.lesson && !r.void)
      else if (kind) rows = rows.filter((r) => (groups[kind] ?? [kind]).includes(r.kind))
      const limit = Number(req.query.get('limit') ?? 20)
      return ok({ total: rows.length, limit, offset: 0, rows: rows.slice(0, limit) })
    }
    if (path === '/lookup') {
      const q = (req.query.get('q') ?? '').trim().toLowerCase()
      const exact = q.toUpperCase()
      const rows = companyRefs(s)
        .filter((c) => q && (c.symbol.toLowerCase().includes(q) || c.name.toLowerCase().includes(q)))
        .sort((a, b) => Number(a.symbol !== exact) - Number(b.symbol !== exact) || a.symbol.localeCompare(b.symbol))
      return ok({ rows: rows.slice(0, 20) })
    }
    if (m) {
      const id = Number(m[1])
      const tail = m[2] ?? ''
      const table: Record<string, Record<number, unknown>> = {
        '': s.companies,
        '/valuations': s.valuations,
        '/prices': s.prices,
        '/news': s.news,
        '/journal': s.companyJournal,
        '/research': s.research,
      }
      const found = table[tail]?.[id]
      if (found !== undefined) return ok(found)
      if (tail === '/news' || tail === '/valuations') return ok({ rows: [] })
      if (tail === '/research') return ok({ enabled: false, rows: [] })
      return notFound()
    }
    return notFound()
  }
  // writes: answer as the API would (the data stays as recorded)
  const body = (req.body ?? {}) as Record<string, unknown>
  if (path === '/plan') {
    const plan = planFor(s, body as { company_id?: number; price?: number; size?: string })
    return plan ? ok(plan) : { status: 422, body: { detail: [{ loc: ['body', 'company_id'], msg: 'No such company', type: 'value_error' }] } }
  }
  if (path === '/transactions' || path === '/notes' || /^\/transactions\/\d+\/correct$/.test(path)) return { status: 201, body: { record: { id: 999, ...body }, position: null, risk_check: { allowed: true, rule: 'ok', reason: 'within the plan' }, closed: false, stage_events: [], alerts: [] } }
  if (/^\/(flags|proposals)\/\d+\/(resolve|accept|reject)$/.test(path)) return ok({ ok: true })
  if (path === '/companies') return { status: 201, body: Object.values(s.companies)[0] }
  if (m || /^\/companies\/\d+\//.test(path) || path.startsWith('/company-news/')) return { status: req.method === 'POST' ? 201 : 200, body: { ok: true } }
  return notFound()
}

/**
 * A `fetch` that answers every `/api/trading/contrarian/*` call from `scene`. `handler` may
 * answer first (a test's error or slow answer); `delayMs` delays every answer ("throttled").
 */
export function mockFetch(get: () => Scene, { handler, delayMs = 0 }: { handler?: Handler; delayMs?: number } = {}): typeof fetch {
  return async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(typeof input === 'string' ? input : input instanceof URL ? input.href : input.url, 'http://hub.test')
    const method = (init?.method ?? 'GET').toUpperCase()
    const body = typeof init?.body === 'string' && init.body ? (JSON.parse(init.body) as unknown) : undefined
    const req = { method, path: url.pathname, query: url.searchParams, body }
    const res = handler?.(req) ?? answer(get(), req)
    if (delayMs > 0) await new Promise((r) => setTimeout(r, delayMs))
    return new Response(res.body === undefined ? null : JSON.stringify(res.body), {
      status: res.status,
      headers: { 'Content-Type': 'application/json' },
    })
  }
}
