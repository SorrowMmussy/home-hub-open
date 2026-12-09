// What sleeve D's REST API answers (built in src/homehub_trading/contrarian/views.py).
// Money is a number with its currency next to it (`*_eur` is EUR), a quantity is a decimal
// string, a day is YYYY-MM-DD and a time is UTC ISO. The mock data in mock/api/*.json is what
// the real API answers (tests/test_contrarian_ui_fixtures.py), and mock.ts assigns it to these
// types, so tsc fails when the two drift apart.

export type CompanyRef = { id: number; symbol: string; name: string; exchange: string; currency: string }

export type Stage = 'candidate' | 'watching' | 'buy_zone' | 'held' | 'near_target' | 'sell_signal' | 'closed'
export type SellReason = 'sell_point' | 'stop' | 'thesis_break'
export type Tier = 'gem' | 'near' | 'on_sale' | 'approaching'

export type Quote = { value: number; as_of: string | null; source: string; stale: boolean }

export type Sleeve = {
  has_budget: boolean
  budget_eur: number | null
  value_eur: number | null
  cash_eur: number | null
  cash_weight: number | null
  invested_eur: number | null
  cost_eur: number | null
  pnl_eur: number | null
  pnl_pct: number | null
  positions: number
  max_positions: number
  unpriced: number
  paused: boolean
  paused_reason: string | null
  peak_eur: number | null
  budget_hint: string | null
  note: string | null
}

export type FlagRef = { id: number; tag: string; severity: string; label: string }

export type Tranches = {
  filled: number
  planned: number
  next: number | null
  next_at: number | null
  next_open: boolean
  blocked_by: string | null
}

export type HoldingRow = {
  company: CompanyRef
  position_id: number
  stage: string | null
  signal: string | null
  quantity: string
  avg_cost: number | null
  cost_eur: number | null
  price: Quote | null
  value_eur: number | null
  weight: number | null
  pnl_eur: number | null
  pnl_pct: number | null
  realized_eur: number | null
  sell_point: number | null
  to_sell_pct: number | null
  to_sell_abs: number | null
  progress: number | null
  sell_under_cost: boolean
  stop: number | null
  to_stop_pct: number | null
  tranches: Tranches
  flags: FlagRef[]
  proposals: number
  valuation_version_no: number | null
  plan_version_no: number | null
  size: string | null
  outside_plan: string[]
  large: boolean
  unusual_move: boolean
  results_out: string | null
  opened_at: string | null
}

export type Holdings = { as_of: string | null; sleeve: Sleeve; rows: HoldingRow[] }

export type Gauge = {
  value: number
  month: string | null
  percentile_all: number
  percentile_recent: number
  regime: string
  stale: boolean
  source: string
  typed_in?: boolean
  cash_is_fine?: boolean
  line: string
}

export type Attention = { kind: string; company: CompanyRef | null; text: string }

export type ScannerState = 'idle' | 'ok' | 'late' | 'failing' | string

export type Summary = {
  sleeve: Sleeve
  counts: { holdings: number; sell_signals: number; buy_zone: number; candidates: number; watchlist: number }
  attention: Attention[]
  gauge: Gauge | null
  scanner: {
    state: ScannerState
    line: string
    prices: { provider: string; note: string }
    sec_contact: boolean
  }
}

export type Funnel = {
  universe: number
  crashed: number
  growing: number
  cash_and_debt: number
  below_conservative: number
  buy_zone: number
}

export type CandidateRow = {
  company: CompanyRef
  tier: string | null
  rank: number | null
  score: number
  badges: { caution: boolean; net_cash: boolean }
  drawdown: number | null
  the_fall: string | null
  years_back: number | null
  revenue_multiple: number | null
  price: number | null
  price_as_of: string | null
  buy_price: number | null
  fair_cons: number | null
  sell_point: number | null
  vs_buy_price: number | null
  upside: number | null
  timing: string | null
  valuation_status: string
  tracking: string
  stage: string | null
  signal: string | null
  growth_3y: number | null
  roic: number | null
  unusual_move: boolean
  screen_fails: string[]
}

export type Candidates = {
  as_of: string | null
  priced: boolean
  funnel: Funnel
  counts: Record<string, number>
  total: number
  limit: number
  offset: number
  rows: CandidateRow[]
  gauge: Gauge | null
}

/** A watched company: a candidate row when it has a snapshot, else only the company. */
export type WatchRow = Partial<CandidateRow> & {
  company: CompanyRef
  tracking: string
  stage: string | null
  checks: number
  price_stale: boolean
}

export type Watchlist = { rows: WatchRow[]; max_tracked: number }

export type LookupRow = CompanyRef & { tracking: string; in_universe: boolean }

export type ValuationVersion = {
  id: number
  version_no: number
  trigger: string
  source: string
  actor: string
  accession: string
  filing_date: string | null
  status: string
  eps_cons: number | null
  eps_base: number | null
  growth_cons: number | null
  growth_base: number | null
  band: number[] | null
  pe_cons: number | null
  pe_base: number | null
  fair_cons: number | null
  fair_base: number | null
  buy_price: number | null
  sell_point: number | null
  flags: string[]
  currency: string
  fx_rate: number | null
  params_version: string
  inputs_hash: string
  reason: string
  created_at: string | null
}

export type ExplainRow = { label: string; formula: string; result: string }

export type OverrideRow = {
  id: number
  field: string
  value: unknown
  reason: string
  source_url: string
  applies_until: string
  created_by: string
  created_at: string | null
  cleared_at: string | null
  cleared_by: string | null
}

export type Thesis = {
  id: number
  version_no: number
  versions: number
  thesis: string
  fear_narrative: string
  management_note: string
  created_by: string
  created_at: string | null
}

export type PlanOut = {
  size: string
  first_entry: number | null
  stop: number | null
  stop_exact: string
  tranche_levels: (number | null)[]
  tranche_levels_exact: string[]
  planned_position_eur: number | null
  tranche_eur: number | null
  risk_budget_eur: number | null
  worst_loss_eur: number | null
  worst_loss_share: number | null
  capped_by: string | null
  version_no?: number
  trigger?: string
  source?: string
  created_at?: string | null
}

export type RiskCheck = { allowed: boolean; rule: string; reason: string } | null

export type ChecklistAnswer = { item: number; answer: string; evidence?: string }

export type Fill = {
  tranche_no: number | null
  trade_date: string | null
  price: number | null
  quantity: string | null
  risk_check: RiskCheck
}

export type PositionOut = {
  id: number
  company_id: number
  status: string
  opened_at: string | null
  closed_at: string | null
  exit_reason: string | null
  lesson: string | null
  quantity: string
  cost_eur: number | null
  realized_eur: number | null
  result_pct: number | null
  dividends_eur: number | null
  plan: PlanOut | null
  plan_versions: PlanOut[]
  fills: Fill[]
  last_checklist: ChecklistAnswer[] | null
}

export type Story = {
  id: number
  title: string
  url: string
  published_at: string | null
  seen_at: string | null
  dismissed: boolean
}

export type FlagRow = {
  id: number
  company: CompanyRef | null
  tag: string
  severity: string
  label: string
  source: string
  status: string
  opened_at: string | null
  stories: Story[]
  story_count: number
  resolved_at: string | null
  resolved_by: string | null
  outcome: string | null
  note: string | null
}

export type ProposalRow = {
  id: number
  company: CompanyRef | null
  kind: string
  status: string
  flag_id: number | null
  valuation_version_no: number | null
  current_value: number | null
  proposed_value: number | null
  basis: Record<string, unknown>
  created_at: string | null
  expires_at: string | null
  decided_at: string | null
  decided_by: string | null
  decision: string | null
  decided_value: number | null
  note: string | null
  expired_at: string | null
}

export type ChecklistItem = { item: number; question: string; evidence: string; prefill: string | null }

export type BuyPlan = {
  company_id: number
  has_budget: boolean
  tranche_no: number | null
  size: string
  planned_position_eur: number | null
  tranche_eur: number | null
  quantity: string | null
  stop: number | null
  tranche_levels: (number | null)[]
  worst_loss_eur: number | null
  worst_loss_pct_capital: number
  decision: { allowed: boolean; rule: string; reason: string; words: string }
  checklist: ChecklistItem[]
}

export type Criterion = {
  id: string
  name: string
  value: number | null
  threshold: number | null
  mode: string
  passed: boolean
  note: string
}

export type YearRow = {
  end: string
  revenue: number | null
  earnings: number | null
  fcf: number | null
  operating_cash_flow: number | null
}

export type Financials = {
  years?: YearRow[]
  ttm?: YearRow & { end: string | null; annual_only: boolean }
  balance?: {
    cash_and_investments: number | null
    total_debt: number | null
    net_debt: number | null
    net_debt_to_ebitda: number | null
    shares: number | null
    dilution: number | null
  }
}

export type Levels = {
  stop: number | null
  buy_price: number | null
  fair_cons: number | null
  fair_base: number | null
  near_target: number | null
  sell_point: number | null
  high_5y: number | null
  sma200: number | null
}

export type CompanyDetail = {
  company: CompanyRef & {
    cik: number | null
    sic: number | null
    country: string
    tracking: string
    in_universe: boolean
    aliases: string[]
    negative_keywords: string[]
    former_names: string[]
  }
  stage: string | null
  signal: string | null
  held: boolean
  price: Quote | null
  fx_per_eur: number | null
  levels: Levels
  implied_growth: number | null
  implied_sentence: string | null
  valuation: {
    status: string
    missing: string[]
    newer_filing_not_valued: boolean
    results_out: string | null
    current: ValuationVersion | null
    explain: ExplainRow[]
    versions: number
  }
  overrides: OverrideRow[]
  screen: {
    tier: string | null
    rank: number | null
    score: number | null
    criteria: Criterion[]
    the_fall: string | null
    drawdown: number | null
    timing_flags: string[]
    badges: { caution: boolean; net_cash: boolean }
  }
  financials: Financials
  thesis: Thesis | null
  flags: FlagRow[]
  proposals: ProposalRow[]
  position: PositionOut | null
  plan_preview: BuyPlan | null
}

export type StageEvent = {
  id: number
  from_stage: string | null
  from_reason: string | null
  to_stage: string | null
  reason: string | null
  cause: string
  ref: string
  price: number | null
  session: string | null
  offline: boolean
  created_at: string | null
}

export type Prices = {
  currency: string
  range: string
  weekly: [string, number][]
  typed: { id: number; day: string | null; price: number; reason: string; entered_by: string; created_at: string | null }[]
  splits: { id: number; ex_date: string | null; ratio: number; source: string; reason: string }[]
  stage_events: StageEvent[]
}

export type NewsTag = { tag: string; severity: string; label: string }

export type NewsRow = {
  id: number
  company_id: number
  origin: string
  kind: string
  relevance: number
  matched_by: string[]
  title: string
  summary: string
  url: string
  published_at: string | null
  form: string | null
  accession: string | null
  items: string[]
  tags: NewsTag[]
  dismissed: boolean
}

export type Transaction = {
  id: number
  kind: string
  company: CompanyRef | null
  position_id: number | null
  trade_date: string | null
  quantity: string | null
  price: number | null
  currency: string
  fx: number | null
  fees_eur: number
  amount_eur: number | null
  tranche_no: number | null
  reasoning: string
  checklist: ChecklistAnswer[] | null
  rule_breaks: string[]
  sale_reason: string | null
  lesson: string | null
  valuation_version_id: number | null
  thesis_version_id: number | null
  stage_at_trade: string | null
  risk_check: RiskCheck
  corrects_id: number | null
  created_by: string
  created_at: string | null
  void: boolean
  voided_at: string | null
  voided_by: string | null
  voided_reason: string | null
}

export type JournalPage = { total: number; limit: number; offset: number; rows: Transaction[] }
export type CompanyJournal = JournalPage & { positions: PositionOut[]; theses: (Thesis | null)[] }

export type Group = { count: number; winners: number; result_eur: number | null; average_pct: number | null }

export type ClosedRow = {
  position_id: number
  company: CompanyRef | null
  opened_at: string | null
  closed_at: string | null
  days_held: number | null
  result_eur: number | null
  result_pct: number | null
  dividends_eur: number | null
  exit_reason: string | null
  lesson: string | null
  rule_breaks: string[]
}

export type JournalStats = {
  count: number
  winners: number
  win_share: number | null
  average_gain_pct: number | null
  average_loss_pct: number | null
  average_days_held: number | null
  realized_eur: number | null
  by_exit_reason: Record<string, Group>
  full_checklist: Group
  with_rule_breaks: Group
  note: string | null
  closed: ClosedRow[]
}

export type AlertRow = {
  id: number
  kind: string
  text: string
  priority: number
  essential: boolean
  company_id?: number | null
  status: string
  attempts: number
  created_at: string | null
  not_before: string | null
  sent_at: string | null
}

export type RunOut = {
  key: string
  status: string
  started_at: string
  duration_s: number | null
  counts: Record<string, unknown>
  error: string | null
}

export type Health = {
  as_of: string
  state: ScannerState
  checks: { name: string; state: string; words: string }[]
  runs: Record<string, RunOut>
  prices: { provider: string; note: string }
  sec_contact: boolean
  universe: Record<string, number | string>
  funnel: Funnel
  tracked: { held: number; owner: number; system: number; max: number }
  requests_today: Record<string, { used: number; budget: number }>
  queue: Record<string, number>
  sources: Record<string, { last_fetch?: string | null; status?: string; error?: string | null } & Record<string, unknown>>
  alerts: AlertRow[]
  gauge: Gauge | null
}

export type Research = { enabled: boolean; rows: { id: number; status: string; text: string | null; label: string; created_at: string | null }[] }

export type Settings = {
  capital_eur: number
  d_pct: number | null
  budget_eur: number | null
  prices: { provider: string; asked: string; note: string }
  research: { enabled: boolean; per_day: number; per_week: number }
  sec_contact_set: boolean
  max_tracked: number
} & Record<string, unknown>

export type Rows<T> = { rows: T[] }
