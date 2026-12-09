"""Every number sleeve D's rules use, in one frozen object, and the hash that names a set of them.

Pure: no environment, no clock. The values come from ``HUB_TRADING_D_*`` through
:func:`homehub_trading.settings.contrarian_settings`; the defaults are below.

:func:`params_version` hashes the groups that feed a valuation or a screen result. It is stored
on every valuation version, so a changed setting shows as a re-valuation with trigger ``params``.
"""

import hashlib
import itertools
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Mode = Literal["hard", "score"]
UniverseMode = Literal["auto", "us-wide", "sp500", "custom"]
Range = tuple[float, float]


def canonical_json(value: Any) -> str:
    """The one JSON text of a value: sorted keys, no spaces. What every hash here is taken of."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha256(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


@dataclass(frozen=True)
class ValuationParams:
    """The valuation model."""

    tax_rate: float = 0.21  # t: tax on one-offs
    tax_normal_range: Range = (0.10, 0.40)  # outside it the tax is normalized
    tax_norm_clamp: Range = (0.15, 0.30)
    rare_years: int = 2  # a charge is a one-off when non-zero in at most this many ...
    rare_window: int = 5  # ... of the last fiscal years
    cycle_years: int = 5  # m5: median margin over this many fiscal years
    cycle_min_years: int = 3
    cash_years: int = 3  # CC3
    cash_ok: float = 0.8  # at or above: earnings count in full
    cash_floor: float = 0.5  # q never below it; under it C10 fails
    peak_factor: float = 1.5  # base earnings above this multiple of the cycle value ...
    peak_share: float = 0.5  # ... count only this share of the excess
    dilution_years: int = 3
    dilution_flag: float = 0.03
    growth_floor: float = -0.05
    growth_cap: float = 0.12
    growth_cap_cons: float = 0.06
    guidance_factor: float = 0.75
    cons_factor: float = 0.5
    pe_base: Range = (8.0, 22.0)
    pe_cons: Range = (6.0, 16.0)
    pe_default: Range = (15.0, 12.0)  # base, conservative: without an own band
    pe_growth_cap: Range = (8.0, 150.0)  # cap = 8 + 150 x growth
    pe_cons_haircut: float = 0.85
    required_return: float = 0.10  # r
    horizon_years: int = 5
    mos: float = 0.15
    mos_caution: float = 0.25
    near_target: float = 0.90
    min_fiscal_years: int = 3
    max_fiscal_age_days: int = 550
    interim_due_days: int = 135  # a 10-Q is expected this long after the fiscal year end

    def __post_init__(self) -> None:
        if not 0 <= self.tax_rate < 1:
            raise ValueError("HUB_TRADING_D_TAX_RATE must be between 0 and 1")
        if not 0 < self.required_return < 1:
            raise ValueError("HUB_TRADING_D_REQUIRED_RETURN must be between 0 and 1")
        for name in ("mos", "mos_caution"):
            if not 0 < getattr(self, name) < 1:
                raise ValueError("HUB_TRADING_D_MOS and _MOS_CAUTION must be between 0 and 1")
        if not 0 < self.near_target < 1:
            raise ValueError("HUB_TRADING_D_NEAR_TARGET must be between 0 and 1")
        if not self.growth_floor <= 0 <= self.growth_cap_cons <= self.growth_cap:
            raise ValueError("HUB_TRADING_D_GROWTH_*: floor <= 0 <= conservative cap <= cap")
        for name in ("pe_base", "pe_cons"):
            low, high = getattr(self, name)
            if not 0 < low <= high:
                raise ValueError(f"HUB_TRADING_D_{name.upper()} must be LOW,HIGH with 0 < LOW")
        if min(self.pe_default) <= 0 or self.pe_growth_cap[0] <= 0 or self.pe_growth_cap[1] < 0:
            raise ValueError("HUB_TRADING_D_PE_DEFAULT and _PE_GROWTH_CAP must be positive")
        if not 0 < self.guidance_factor <= 1 or not 0 < self.cons_factor <= 1:
            raise ValueError("HUB_TRADING_D_GUIDANCE_FACTOR and _CONS_FACTOR: above 0, at most 1")


@dataclass(frozen=True)
class BandParams:
    """The company's own P/E band."""

    years: int = 10
    min_points: int = 36
    pe_range: Range = (3.0, 60.0)
    split_jump: float = 1.4  # a share count up by this factor in a quarter is a likely split


@dataclass(frozen=True)
class Criterion:
    threshold: float
    mode: Mode


DEFAULT_CRITERIA: dict[str, Criterion] = {
    "C1": Criterion(0.40, "hard"),  # drawdown from the 5-year high, lower bound
    "C2": Criterion(0.03, "hard"),  # 3-year revenue growth a year
    "C3": Criterion(0.0, "hard"),  # free cash flow, last 12 months
    "C3b": Criterion(1.0, "score"),  # operating cash flow now / 3 fiscal years back
    "C4": Criterion(4.0, "hard"),  # fiscal years with positive free cash flow, of the last 5
    "C5": Criterion(2.5, "hard"),  # net debt / EBITDA
    "C6": Criterion(1.0, "score"),  # cash and short-term investments / total debt
    "C7": Criterion(1.15, "score"),  # total debt / total debt two years ago
    "C8": Criterion(60.0, "hard"),  # price / base EPS
    "C9": Criterion(1.5, "score"),  # revenue multiple since the old price
    "C10": Criterion(0.5, "hard"),  # cash conversion CC3
    "C11": Criterion(1.0, "hard"),  # valued
    "C12": Criterion(0.0, "hard"),  # distress signals
    "C13": Criterion(0.10, "score"),  # return on invested capital
}


@dataclass(frozen=True)
class ScorePart:
    """Points that grow in a straight line from ``zero_at`` to ``full_at`` and stop there."""

    points: float
    zero_at: float
    full_at: float

    def of(self, value: float | None) -> float:
        if value is None or self.full_at == self.zero_at:
            return 0.0
        share = (value - self.zero_at) / (self.full_at - self.zero_at)
        return self.points * min(1.0, max(0.0, share))


@dataclass(frozen=True)
class ScreenParams:
    """The screen and its score."""

    criteria: Mapping[str, Criterion] = field(default_factory=lambda: dict(DEFAULT_CRITERIA))
    drawdown_max: float = 0.80  # deeper is distress
    approaching: float = 0.30  # tier "approaching" from this drawdown
    high_sessions: int = 1260
    high_min_sessions: int = 252
    fcf_window: int = 5  # C4
    ocf_years_back: int = 3  # C3b
    debt_years_back: int = 2  # C7
    growth_years: int = 3  # C2
    old_price_years: float = 3.0  # C9 and its score part need this many years back
    caution_sic: tuple[tuple[int, int], ...] = (
        (2300, 2399),
        (3021, 3021),
        (3140, 3149),
        (5600, 5699),
    )
    caution_countries: tuple[str, ...] = ("CN", "HK")
    cheapness: ScorePart = ScorePart(30.0, 1.20, 0.60)  # price / conservative fair value
    old_price: ScorePart = ScorePart(20.0, 1.0, 3.0)  # revenue multiple
    fcf_yield: ScorePart = ScorePart(10.0, 0.02, 0.10)
    balance: ScorePart = ScorePart(10.0, 2.5, 0.0)  # net debt / EBITDA
    returns: ScorePart = ScorePart(10.0, 0.05, 0.25)  # return on invested capital
    growth: ScorePart = ScorePart(10.0, 0.0, 0.12)
    cash: ScorePart = ScorePart(5.0, 0.5, 1.0)  # CC3
    timing_points: float = 5.0
    penalty: float = 5.0
    unusual_move: float = 0.30  # a daily move above it with no split is checked first

    def __post_init__(self) -> None:
        unknown = set(self.criteria) - set(DEFAULT_CRITERIA)
        missing = set(DEFAULT_CRITERIA) - set(self.criteria)
        if unknown or missing:
            raise ValueError(
                f"HUB_TRADING_D_CRITERIA: unknown {sorted(unknown)}, missing {sorted(missing)}"
            )
        low = self.criteria["C1"].threshold
        if not 0 < self.approaching <= low < self.drawdown_max <= 1:
            raise ValueError("HUB_TRADING_D_DRAWDOWN must be MIN,MAX with 0.3 <= MIN < MAX <= 1")


@dataclass(frozen=True)
class TimingParams:
    """The timing flags (hints only)."""

    capitulation_window: int = 10
    capitulation_drop: float = 0.07
    capitulation_drop_3d: float = 0.12
    capitulation_volume: float = 2.5
    volume_average: int = 50
    low_sessions: int = 252
    pivot_side: int = 5
    bottom_window: int = 120
    bottom_gap: Range = (15, 90)
    bottom_tolerance: float = 0.04
    bottom_rebound: float = 0.10
    bottom_lift: float = 0.03
    channel_sessions: int = 756
    channel_min_sessions: int = 504
    channel_z: float = -1.75
    near_low: float = 0.05
    knife_low_sessions: int = 20
    knife_window: int = 3
    knife_return_sessions: int = 5
    knife_return: float = -0.08
    average_sessions: int = 200
    average_test: float = 0.02
    average_test_window: int = 5


@dataclass(frozen=True)
class UniverseParams:
    """Not part of :func:`params_version`: it decides who is scanned, not a value."""

    mode: UniverseMode = "auto"
    revenue_floor: float = 300e6
    market_value_floor: float = 500e6
    turnover_floor: float = 2e6
    price_floor: float = 3.0
    turnover_sessions: int = 60
    min_fiscal_years: int = 3
    exclude_sic: tuple[tuple[int, int], ...] = ((6000, 6799),)
    grace_days: int = 364  # 52 weeks under a floor before a member leaves
    exchanges: tuple[str, ...] = ("NYSE", "Nasdaq")

    def __post_init__(self) -> None:
        if self.mode not in ("auto", "us-wide", "sp500", "custom"):
            raise ValueError("HUB_TRADING_D_UNIVERSE must be auto, us-wide, sp500 or custom")
        floors = (
            self.revenue_floor,
            self.market_value_floor,
            self.turnover_floor,
            self.price_floor,
        )
        if min(floors) < 0:
            raise ValueError("HUB_TRADING_D_FLOORS must not be negative")


DEFAULT_RISK_DISCOUNTS: dict[str, float] = {
    "accounting": 0.25,
    "debt": 0.25,  # debt distress
    "delisting": 0.25,
    "trial": 0.15,  # failed trial
    "guidance": 0.10,  # guidance cut
    "management": 0.10,  # the CEO or CFO leaves
    "legal": 0.10,  # regulator or criminal case
    "dilution": 0.10,
    "short_report": 0.10,
    "dividend": 0.05,  # dividend cut
}


@dataclass(frozen=True)
class PlanParams:
    """The position plan. Not part of :func:`params_version`: a plan stores the
    settings it was made with."""

    max_positions: int = 8
    tranches: tuple[float, ...] = (1.0, 0.85, 0.70)  # levels as factors of the first entry
    stop: float = 0.55  # the hard stop as a factor of the first entry
    half_size: float = 0.5  # risk budget of a half-size position, as a share of the full one
    size_tolerance: float = 0.05  # how far a recorded fill may exceed its planned size
    reentry_sessions: int = 60  # wait after a stop or thesis-break exit
    add_spacing: int = 10  # sessions between tranches
    max_weight: float = 0.20  # "large position" above this share of the sleeve
    hype_high: float = 0.10  # a buy within this share of the 5-year high is against the rules

    def __post_init__(self) -> None:
        if not 1 <= self.max_positions <= 10:
            raise ValueError("HUB_TRADING_D_MAX_POSITIONS must be between 1 and 10")
        t = self.tranches
        if not t or t[0] != 1.0 or any(b >= a for a, b in itertools.pairwise(t)):
            raise ValueError(
                "HUB_TRADING_D_TRANCHES must start at 1.0 and fall, e.g. 1.0,0.85,0.70"
            )
        if not 0 < self.stop < min(t):
            raise ValueError("HUB_TRADING_D_STOP must be above 0 and under the lowest tranche")
        if not 0 < self.half_size <= 1:
            raise ValueError("HUB_TRADING_D_HALF_SIZE must be above 0 and at most 1")
        if not 0 <= self.size_tolerance < 1:
            raise ValueError("HUB_TRADING_D_SIZE_TOLERANCE must be between 0 and 1")
        if self.reentry_sessions < 0 or self.add_spacing < 0:
            raise ValueError("HUB_TRADING_D_REENTRY_SESSIONS and _ADD_SPACING must not be negative")
        if not 0 < self.max_weight <= 1:
            raise ValueError("HUB_TRADING_D_MAX_WEIGHT must be above 0 and at most 1")


@dataclass(frozen=True)
class LifecycleParams:
    """Stage bands, reminders, proposals, the take-profit check."""

    band: float = 0.03  # a stage is left only this far past the level it was entered at
    reentry_sessions: int = 5  # a buy-zone re-entry alerts after this many sessions outside
    target_change: float = 0.05  # "target changed" alerts from this move
    reminder_sessions: int = 5  # sell signals are repeated every this many sessions ...
    reminders: int = 3  # ... at most this often
    proposal_days: int = 30  # an unanswered proposal expires
    untrack_days: int = 28  # a system-tracked company outside every tier this long is let go
    stale_sessions: int = 3  # a price older than this is marked stale
    tb_leverage: float = 4.0  # TB3: net debt / EBITDA above it
    tb_revenue_drop: float = 0.15  # TB4: revenue this far below a year ago
    take_profit_gain: float = 0.20  # the position is at least this far in profit
    take_profit_atr_sessions: int = 20
    take_profit_atr: float = 0.04  # volatile: average true range / price
    take_profit_spike: float = 0.25  # close this far above the lowest close of the window
    take_profit_spike_sessions: int = 15
    take_profit_near: float = 0.03  # "at resistance": within this share of the level
    take_profit_high_sessions: int = 250
    take_profit_repeat_days: int = 30  # once per level in this many days

    def __post_init__(self) -> None:
        if not 0 <= self.band < 0.5:
            raise ValueError("the stage band must be between 0 and 0.5")


@dataclass(frozen=True)
class NewsParams:
    """Tracked companies, thesis checks and the proposals they carry."""

    max_tracked: int = 60
    risk_discounts: Mapping[str, float] = field(
        default_factory=lambda: dict(DEFAULT_RISK_DISCOUNTS)
    )
    check_window_days: int = 7  # further stories attach to a check opened this recently
    refreshes_per_run: int = 20  # companies whose filings one events run reads again
    feed_minutes: int = 15  # how often the SEC's XBRL feed is read
    company_news: str = ""  # "", "eodhd" or "finnhub": the optional keyed source

    def __post_init__(self) -> None:
        if self.max_tracked < 1:
            raise ValueError("HUB_TRADING_D_MAX_TRACKED must be at least 1")
        if any(not 0 <= v < 1 for v in self.risk_discounts.values()):
            raise ValueError("HUB_TRADING_D_RISK_DISCOUNTS values must be between 0 and 1")
        if self.company_news not in ("", "eodhd", "finnhub"):
            raise ValueError("HUB_TRADING_D_COMPANY_NEWS must be eodhd or finnhub")


@dataclass(frozen=True)
class AlertParams:
    """Quiet hours, the daily cap, retries."""

    tz: str = "UTC"
    quiet_start: tuple[int, int] = (22, 0)  # local hour and minute
    quiet_end: tuple[int, int] = (7, 0)
    max_per_day: int = 6  # non-essential contrarian lines
    stale_days: int = 3
    max_attempts: int = 5

    def __post_init__(self) -> None:
        for hour, minute in (self.quiet_start, self.quiet_end):
            if not (0 <= hour < 24 and 0 <= minute < 60):
                raise ValueError("HUB_TRADING_QUIET_HOURS must be HH:MM-HH:MM")
        if self.max_per_day < 0:
            raise ValueError("HUB_TRADING_D_MAX_ALERTS_DAY must not be negative")


@dataclass(frozen=True)
class HealthParams:
    """When the scanner counts as late or failing."""

    events_late_minutes: int = 20
    events_failing_minutes: int = 120
    daily_late_hours: int = 20  # a session not done this long after its close


@dataclass(frozen=True)
class ResearchParams:
    """The optional research note (reading material, never a signal)."""

    enabled: bool = False
    per_day: int = 2
    per_week: int = 8


@dataclass(frozen=True)
class ContrarianParams:
    valuation: ValuationParams = field(default_factory=ValuationParams)
    band: BandParams = field(default_factory=BandParams)
    screen: ScreenParams = field(default_factory=ScreenParams)
    timing: TimingParams = field(default_factory=TimingParams)
    universe: UniverseParams = field(default_factory=UniverseParams)
    plan: PlanParams = field(default_factory=PlanParams)
    lifecycle: LifecycleParams = field(default_factory=LifecycleParams)
    news: NewsParams = field(default_factory=NewsParams)
    alerts: AlertParams = field(default_factory=AlertParams)
    health: HealthParams = field(default_factory=HealthParams)
    research: ResearchParams = field(default_factory=ResearchParams)


def in_ranges(value: int | None, ranges: tuple[tuple[int, int], ...]) -> bool:
    return value is not None and any(low <= value <= high for low, high in ranges)


def versioned(p: ContrarianParams) -> dict[str, Any]:
    """The settings a valuation or a screen result depends on, as plain JSON values."""
    return {
        "valuation": asdict(p.valuation),
        "band": asdict(p.band),
        "screen": asdict(p.screen),
        "timing": asdict(p.timing),
    }


def params_version(p: ContrarianParams) -> str:
    """A short, stable name for the settings in force (16 hex digits of their SHA-256)."""
    return sha256(versioned(p))[:16]
