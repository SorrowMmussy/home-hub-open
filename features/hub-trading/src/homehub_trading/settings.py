"""Settings for data, signals, risk, paper ledger and alerts, from ``HUB_TRADING_*``.

Paper only. Nothing here can place an order: IBKR is used for market data only (read-only API).

Money is in EUR (the base currency). Prices stay in the instrument's currency and are turned
into EUR with the EUR/USD rate.

- ``HUB_TRADING_DATA_DIR``: module data dir (bar cache, fundamentals, ledger, outbox, backtests).
  Default ``~/.local/share/homehub-trading``.
- ``HUB_TRADING_CAPITAL_EUR``: paper capital, default 100000.
- ``HUB_TRADING_OH_PCT``: Opportunity Hunter pot, share of capital taken off the top (0.10).
- ``HUB_TRADING_SPLIT``: split of the rest, default ``A=0.34,B=0.33,C=0.33``.
- ``HUB_TRADING_C_STRATEGY``: ``breakout`` (Minervini, default) or ``magic`` (Greenblatt) for
  sleeve C's live alerts. Both are always backtested.
- ``HUB_TRADING_A_LEVERAGE``: sleeve A leverage, default 1.0, at most 2.0 (risky).
- ``HUB_TRADING_A_TREND_FILTER``: ``1`` = the chosen equity must also be above its 200-day SMA.
- ``HUB_TRADING_RISK_PER_TRADE`` (0.01, hard ceiling 0.02), ``HUB_TRADING_DAILY_LOSS`` (0.02),
  ``HUB_TRADING_WEEKLY_LOSS`` (0.04), ``HUB_TRADING_KILL_DRAWDOWN`` (0.10, per sleeve).
- ``HUB_TRADING_KILL_DRAWDOWN_BY_SLEEVE``: other thresholds for some sleeves, e.g. ``A=0.15,C=0.12``
  (empty by default: every sleeve uses ``HUB_TRADING_KILL_DRAWDOWN``).
- ``HUB_TRADING_IBKR_HOST`` / ``_PORT`` / ``_CLIENT_ID``: IB Gateway, default 127.0.0.1:4002
  (the paper gateway), client id 17.
- ``HUB_TRADING_PROVIDER``: where daily bars come from: ``ibkr`` (default), ``stooq``, ``csv``.
- ``HUB_TRADING_ALERT_CMD``: command that gets one alert on stdin
  (e.g. ``/usr/local/bin/send-message``). Empty = ``alerts send`` only prints.
- ``HUB_TRADING_MAX_ALERTS_DAY``: default 10.
- Costs: ``HUB_TRADING_COMMISSION_PER_SHARE`` (0.0035 USD), ``HUB_TRADING_COMMISSION_MIN``
  (0.35 USD), ``HUB_TRADING_ETF_FEE_EUR`` (3.0, UCITS ETF on LSE), ``HUB_TRADING_SLIPPAGE``
  (0.0005 = 0.05 %).
- ``HUB_TRADING_EURUSD``: fallback USD per EUR when no rate is cached (1.10).

Sleeve D (contrarian, :class:`ContrarianSettings`; all optional):

- ``HUB_TRADING_EOD_PROVIDER``: where sleeve D's end-of-day prices come from: ``manual``
  (default: prices the owner types), ``massive``, ``eodhd``, ``ibkr`` (reads the bars
  ``collect daily`` cached) or ``csv``. ``HUB_TRADING_PROVIDER`` above is not affected.
- ``HUB_TRADING_MASSIVE_API_KEY`` / ``HUB_TRADING_EODHD_API_KEY``: only ever sent to their own
  host, never logged or stored. Without the key the provider falls back to ``manual``.
- ``HUB_TRADING_D_UNIVERSE``: ``auto`` (default: ``us-wide`` with a whole-market price feed,
  else ``sp500``), ``us-wide``, ``sp500`` or ``custom``.
- ``HUB_TRADING_D_FLOORS``: ``revenue,market value,daily turnover,price`` (``300e6,500e6,2e6,3``).
- ``HUB_TRADING_D_EXCLUDE_SIC`` (``6000-6799``), ``HUB_TRADING_D_CAUTION_SIC``
  (``2300-2399,3021,3140-3149,5600-5699``), ``HUB_TRADING_D_CAUTION_COUNTRIES`` (``CN,HK``).
- Valuation: ``HUB_TRADING_D_MOS`` (0.15), ``_D_MOS_CAUTION`` (0.25), ``_D_REQUIRED_RETURN``
  (0.10), ``_D_TAX_RATE`` (0.21), ``_D_GROWTH_CAP`` (0.12), ``_D_GROWTH_CAP_CONS`` (0.06),
  ``_D_GROWTH_FLOOR`` (-0.05), ``_D_GUIDANCE_FACTOR`` (0.75), ``_D_CONS_FACTOR`` (0.5),
  ``_D_PE_BASE`` (``8,22``), ``_D_PE_CONS`` (``6,16``), ``_D_PE_DEFAULT`` (``15,12``),
  ``_D_PE_GROWTH_CAP`` (``8,150``), ``_D_NEAR_TARGET`` (0.90).
- Screen: ``HUB_TRADING_D_DRAWDOWN`` (``0.40,0.80``) and ``HUB_TRADING_D_CRITERIA``, e.g.
  ``C5=3.0,C13=0.12:hard,C9=score``: per criterion a threshold, a mode (``hard``/``score``) or
  both.
- ``HUB_TRADING_D_REQUEST_BUDGETS``: requests a day per host, e.g.
  ``data.sec.gov=10000,www.sec.gov=500,provider=5000`` (the provider's in its own call units).
- Money and the plan: ``HUB_TRADING_D_PCT`` (0: sleeve D's share of capital, off the top like
  the Opportunity Hunter pot; with 0 nothing is sized or checked), ``_D_MAX_POSITIONS`` (8, 1 to
  10), ``_D_TRANCHES`` (``1.0,0.85,0.70``), ``_D_STOP`` (0.55), ``_D_HALF_SIZE`` (0.5),
  ``_D_SIZE_TOLERANCE`` (0.05), ``_D_REENTRY_SESSIONS`` (60), ``_D_ADD_SPACING`` (10),
  ``_D_MAX_WEIGHT`` (0.20). ``HUB_TRADING_KILL_DRAWDOWN_BY_SLEEVE`` knows the key ``D`` (code
  default 0.25).
- News: ``HUB_TRADING_D_MAX_TRACKED`` (60), ``HUB_TRADING_D_RISK_DISCOUNTS`` (per tag, e.g.
  ``guidance=0.10,accounting=0.25``), ``HUB_TRADING_D_COMPANY_NEWS`` (``eodhd`` or ``finnhub``:
  the optional keyed source; ``HUB_TRADING_FINNHUB_API_KEY`` for the latter).
- Alerts: ``HUB_TRADING_TZ`` (``UTC``), ``HUB_TRADING_QUIET_HOURS`` (``22:00-07:00``),
  ``HUB_TRADING_D_MAX_ALERTS_DAY`` (6 non-essential lines).
- Research notes: ``HUB_TRADING_D_RESEARCH`` (0), ``HUB_TRADING_D_RESEARCH_CAP`` (``2,8``: a
  day, a week). ``HUB_TRADING_D_BUDGET_HINT`` (1) is read by the UI.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from homehub_trading.contrarian.params import (
    DEFAULT_CRITERIA,
    DEFAULT_RISK_DISCOUNTS,
    AlertParams,
    ContrarianParams,
    Criterion,
    NewsParams,
    PlanParams,
    ResearchParams,
    ScreenParams,
    UniverseParams,
    ValuationParams,
)
from homehub_trading.signals.types import Sleeve

CStrategy = Literal["breakout", "magic"]
Provider = Literal["ibkr", "stooq", "csv"]

EodProviderName = Literal["manual", "massive", "eodhd", "ibkr", "csv"]
EOD_PROVIDERS: tuple[EodProviderName, ...] = ("manual", "massive", "eodhd", "ibkr", "csv")
DEFAULT_REQUEST_BUDGETS: dict[str, int] = {
    "data.sec.gov": 10_000,
    "www.sec.gov": 500,
    "api.gdeltproject.org": 300,
    "provider": 5_000,
}

RISK_PER_TRADE_CEILING = 0.02
MAX_LEVERAGE = 2.0
DEFAULT_SPLIT: dict[Sleeve, float] = {"A": 0.34, "B": 0.33, "C": 0.33}
# Sleeves whose kill switch has its own code default. D holds up to eight concentrated
# positions that may each lose a third: it cannot live under the module's 10 %.
KILL_DEFAULTS: dict[Sleeve, float] = {"D": 0.25}
MAX_D_PCT = 0.5


def _f(env: Mapping[str, str], name: str, default: float) -> float:
    raw = (env.get(name) or "").strip()
    try:
        return float(raw) if raw else default
    except ValueError:
        raise ValueError(f"{name} must be a number, got {raw!r}") from None


def _i(env: Mapping[str, str], name: str, default: int) -> int:
    raw = (env.get(name) or "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        raise ValueError(f"{name} must be a whole number, got {raw!r}") from None


def _split(
    raw: str, keys: tuple[str, ...] = ("A", "B", "C"), name_: str = "HUB_TRADING_SPLIT"
) -> dict[Sleeve, float]:
    out: dict[Sleeve, float] = {}
    for part in raw.split(","):
        name, sep, value = part.partition("=")
        key = name.strip().upper().replace("-", "_")
        if not sep or key not in keys:
            raise ValueError(f"{name_}: use NAME=0.x pairs with NAME in {', '.join(keys)}")
        out[key] = float(value)  # type: ignore[index]
    return out


@dataclass(frozen=True)
class CostModel:
    """IBKR-like costs. Stocks: tiered per share with a minimum. UCITS ETFs: fixed fee."""

    per_share_usd: float = 0.0035
    min_usd: float = 0.35
    max_pct: float = 0.01  # IBKR caps the per-share commission at 1 % of the trade value
    etf_fee_eur: float = 3.0
    slippage: float = 0.0005


@dataclass(frozen=True)
class SignalsSettings:
    data_dir: Path = field(
        default_factory=lambda: Path("~/.local/share/homehub-trading").expanduser()
    )
    capital_eur: float = 100_000.0
    oh_pct: float = 0.10
    d_pct: float = 0.0  # sleeve D (contrarian): off the top, like the Opportunity Hunter pot
    split: Mapping[Sleeve, float] = field(default_factory=lambda: dict(DEFAULT_SPLIT))
    c_strategy: CStrategy = "breakout"
    a_leverage: float = 1.0
    a_trend_filter: bool = False
    risk_per_trade: float = 0.01
    daily_loss: float = 0.02
    weekly_loss: float = 0.04
    kill_drawdown: float = 0.10
    kill_by_sleeve: Mapping[Sleeve, float] = field(default_factory=dict)
    ibkr_host: str = "127.0.0.1"
    ibkr_port: int = 4002
    ibkr_client_id: int = 17
    provider: Provider = "ibkr"
    alert_cmd: str = ""
    max_alerts_day: int = 10
    costs: CostModel = field(default_factory=CostModel)
    eurusd_fallback: float = 1.10
    sec_contact: str = field(default="", repr=False)
    bot_contact: str = field(default="", repr=False)  # Wikipedia's User-Agent (universe update)

    def __post_init__(self) -> None:
        if self.capital_eur <= 0:
            raise ValueError("HUB_TRADING_CAPITAL_EUR must be positive")
        if not 0 <= self.oh_pct <= 0.2:
            raise ValueError("HUB_TRADING_OH_PCT must be between 0 and 0.2")
        if not 0 <= self.d_pct <= MAX_D_PCT:
            raise ValueError(f"HUB_TRADING_D_PCT must be between 0 and {MAX_D_PCT}")
        if abs(sum(self.split.values()) - 1.0) > 1e-6 or any(v < 0 for v in self.split.values()):
            raise ValueError("HUB_TRADING_SPLIT must add up to 1")
        if not 0 < self.risk_per_trade <= RISK_PER_TRADE_CEILING:
            raise ValueError(
                f"HUB_TRADING_RISK_PER_TRADE must be above 0 and at most {RISK_PER_TRADE_CEILING}"
            )
        if not 1.0 <= self.a_leverage <= MAX_LEVERAGE:
            raise ValueError(f"HUB_TRADING_A_LEVERAGE must be between 1.0 and {MAX_LEVERAGE}")
        for name in ("daily_loss", "weekly_loss", "kill_drawdown"):
            if not 0 < getattr(self, name) < 1:
                raise ValueError(f"{name} must be between 0 and 1")
        if any(not 0 < v < 1 for v in self.kill_by_sleeve.values()):
            raise ValueError("HUB_TRADING_KILL_DRAWDOWN_BY_SLEEVE values must be between 0 and 1")
        if self.c_strategy not in ("breakout", "magic"):
            raise ValueError("HUB_TRADING_C_STRATEGY must be breakout or magic")
        if self.provider not in ("ibkr", "stooq", "csv"):
            raise ValueError("HUB_TRADING_PROVIDER must be ibkr, stooq or csv")
        if self.max_alerts_day < 1:
            raise ValueError("HUB_TRADING_MAX_ALERTS_DAY must be at least 1")

    def kill_for(self, sleeve: Sleeve) -> float:
        default = KILL_DEFAULTS.get(sleeve, self.kill_drawdown)
        return float(self.kill_by_sleeve.get(sleeve, default))

    def budget(self, sleeve: Sleeve) -> float:
        """Starting budget of a sleeve in EUR. OH and D are taken off the top, the split shares
        the rest (with ``HUB_TRADING_D_PCT`` unset D has no budget and nothing else changes).

        C_ALT (Magic Formula) shares sleeve C's budget: only one of them alerts live.
        """
        if sleeve == "OH":
            return self.capital_eur * self.oh_pct
        if sleeve == "D":
            return self.capital_eur * self.d_pct
        core = self.capital_eur * (1.0 - self.oh_pct - self.d_pct)
        key: Sleeve = "C" if sleeve == "C_ALT" else sleeve
        return core * float(self.split.get(key, 0.0))

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def config_dir(self) -> Path:
        return self.data_dir / "config"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "SignalsSettings":
        e = os.environ if env is None else env
        data_dir = (e.get("HUB_TRADING_DATA_DIR") or "").strip()
        split_raw = (e.get("HUB_TRADING_SPLIT") or "").strip()
        kill_raw = (e.get("HUB_TRADING_KILL_DRAWDOWN_BY_SLEEVE") or "").strip()
        costs = CostModel(
            per_share_usd=_f(e, "HUB_TRADING_COMMISSION_PER_SHARE", 0.0035),
            min_usd=_f(e, "HUB_TRADING_COMMISSION_MIN", 0.35),
            etf_fee_eur=_f(e, "HUB_TRADING_ETF_FEE_EUR", 3.0),
            slippage=_f(e, "HUB_TRADING_SLIPPAGE", 0.0005),
        )
        return cls(
            data_dir=Path(data_dir).expanduser()
            if data_dir
            else Path("~/.local/share/homehub-trading").expanduser(),
            capital_eur=_f(e, "HUB_TRADING_CAPITAL_EUR", 100_000.0),
            oh_pct=_f(e, "HUB_TRADING_OH_PCT", 0.10),
            d_pct=_f(e, "HUB_TRADING_D_PCT", 0.0),
            split=_split(split_raw) if split_raw else dict(DEFAULT_SPLIT),
            c_strategy=(e.get("HUB_TRADING_C_STRATEGY") or "breakout").strip().lower(),  # type: ignore[arg-type]
            a_leverage=_f(e, "HUB_TRADING_A_LEVERAGE", 1.0),
            a_trend_filter=(e.get("HUB_TRADING_A_TREND_FILTER") or "0").strip() == "1",
            risk_per_trade=_f(e, "HUB_TRADING_RISK_PER_TRADE", 0.01),
            daily_loss=_f(e, "HUB_TRADING_DAILY_LOSS", 0.02),
            weekly_loss=_f(e, "HUB_TRADING_WEEKLY_LOSS", 0.04),
            kill_drawdown=_f(e, "HUB_TRADING_KILL_DRAWDOWN", 0.10),
            kill_by_sleeve=_split(
                kill_raw, ("A", "B", "C", "C_ALT", "OH", "D"), "HUB_TRADING_KILL_DRAWDOWN_BY_SLEEVE"
            )
            if kill_raw
            else {},
            ibkr_host=(e.get("HUB_TRADING_IBKR_HOST") or "127.0.0.1").strip(),
            ibkr_port=_i(e, "HUB_TRADING_IBKR_PORT", 4002),
            ibkr_client_id=_i(e, "HUB_TRADING_IBKR_CLIENT_ID", 17),
            provider=(e.get("HUB_TRADING_PROVIDER") or "ibkr").strip().lower(),  # type: ignore[arg-type]
            alert_cmd=(e.get("HUB_TRADING_ALERT_CMD") or "").strip(),
            max_alerts_day=_i(e, "HUB_TRADING_MAX_ALERTS_DAY", 10),
            costs=costs,
            eurusd_fallback=_f(e, "HUB_TRADING_EURUSD", 1.10),
            sec_contact=(e.get("HUB_TRADING_SEC_CONTACT") or "").strip(),
            bot_contact=(e.get("HUB_TRADING_BOT_CONTACT") or "").strip(),
        )


# ------------------------------------------------------------------------- sleeve D


def _numbers(env: Mapping[str, str], name: str, default: tuple[float, ...]) -> tuple[float, ...]:
    """A comma list of numbers of the same length as the default."""
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        values = tuple(float(part) for part in raw.split(","))
    except ValueError:
        values = ()
    if len(values) != len(default):
        raise ValueError(f"{name} must be {len(default)} numbers separated by commas, got {raw!r}")
    return values


def _pair(env: Mapping[str, str], name: str, default: tuple[float, float]) -> tuple[float, float]:
    low, high = _numbers(env, name, default)
    return low, high


def _sic_ranges(
    env: Mapping[str, str], name: str, default: tuple[tuple[int, int], ...]
) -> tuple[tuple[int, int], ...]:
    """``6000-6799,3021``: ranges and single industry codes."""
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    out = []
    try:
        for part in raw.split(","):
            low, _, high = part.strip().partition("-")
            out.append((int(low), int(high or low)))
    except ValueError:
        raise ValueError(f"{name}: use codes and ranges like 6000-6799,3021") from None
    return tuple(out)


def _criteria(raw: str) -> dict[str, Criterion]:
    """``C5=3.0,C13=0.12:hard,C9=score`` on top of the default table."""
    out = dict(DEFAULT_CRITERIA)
    for part in (p.strip() for p in raw.split(",") if p.strip()):
        name, sep, spec = part.partition("=")
        cid = next((c for c in DEFAULT_CRITERIA if c.lower() == name.strip().lower()), None)
        if not sep or cid is None:
            raise ValueError(f"HUB_TRADING_D_CRITERIA: unknown criterion in {part!r}")
        threshold, mode = out[cid].threshold, out[cid].mode
        for word in (t.strip().lower() for t in spec.split(":") if t.strip()):
            if word == "hard":
                mode = "hard"
            elif word == "score":
                mode = "score"
            else:
                try:
                    threshold = float(word)
                except ValueError:
                    raise ValueError(
                        f"HUB_TRADING_D_CRITERIA: {part!r} needs a number, hard or score"
                    ) from None
        out[cid] = Criterion(threshold, mode)
    return out


def contrarian_params(env: Mapping[str, str]) -> ContrarianParams:
    """:class:`ContrarianParams` from ``HUB_TRADING_D_*`` (unset = the default)."""
    d = ValuationParams()
    valuation = ValuationParams(
        tax_rate=_f(env, "HUB_TRADING_D_TAX_RATE", d.tax_rate),
        growth_floor=_f(env, "HUB_TRADING_D_GROWTH_FLOOR", d.growth_floor),
        growth_cap=_f(env, "HUB_TRADING_D_GROWTH_CAP", d.growth_cap),
        growth_cap_cons=_f(env, "HUB_TRADING_D_GROWTH_CAP_CONS", d.growth_cap_cons),
        guidance_factor=_f(env, "HUB_TRADING_D_GUIDANCE_FACTOR", d.guidance_factor),
        cons_factor=_f(env, "HUB_TRADING_D_CONS_FACTOR", d.cons_factor),
        pe_base=_pair(env, "HUB_TRADING_D_PE_BASE", d.pe_base),
        pe_cons=_pair(env, "HUB_TRADING_D_PE_CONS", d.pe_cons),
        pe_default=_pair(env, "HUB_TRADING_D_PE_DEFAULT", d.pe_default),
        pe_growth_cap=_pair(env, "HUB_TRADING_D_PE_GROWTH_CAP", d.pe_growth_cap),
        required_return=_f(env, "HUB_TRADING_D_REQUIRED_RETURN", d.required_return),
        mos=_f(env, "HUB_TRADING_D_MOS", d.mos),
        mos_caution=_f(env, "HUB_TRADING_D_MOS_CAUTION", d.mos_caution),
        near_target=_f(env, "HUB_TRADING_D_NEAR_TARGET", d.near_target),
    )
    s = ScreenParams()
    criteria = _criteria(env.get("HUB_TRADING_D_CRITERIA") or "")
    low, high = _pair(env, "HUB_TRADING_D_DRAWDOWN", (criteria["C1"].threshold, s.drawdown_max))
    criteria["C1"] = Criterion(low, criteria["C1"].mode)
    countries = (env.get("HUB_TRADING_D_CAUTION_COUNTRIES") or "").strip()
    screen = ScreenParams(
        criteria=criteria,
        drawdown_max=high,
        approaching=min(s.approaching, low),
        caution_sic=_sic_ranges(env, "HUB_TRADING_D_CAUTION_SIC", s.caution_sic),
        caution_countries=tuple(c.strip().upper() for c in countries.split(",") if c.strip())
        if countries
        else s.caution_countries,
    )
    u = UniverseParams()
    revenue, market_value, turnover, price = _numbers(
        env,
        "HUB_TRADING_D_FLOORS",
        (u.revenue_floor, u.market_value_floor, u.turnover_floor, u.price_floor),
    )
    universe = UniverseParams(
        mode=(env.get("HUB_TRADING_D_UNIVERSE") or "auto").strip().lower(),  # type: ignore[arg-type]
        revenue_floor=revenue,
        market_value_floor=market_value,
        turnover_floor=turnover,
        price_floor=price,
        exclude_sic=_sic_ranges(env, "HUB_TRADING_D_EXCLUDE_SIC", u.exclude_sic),
    )
    return ContrarianParams(
        valuation=valuation,
        screen=screen,
        universe=universe,
        plan=_plan(env),
        news=_news(env),
        alerts=_alerts(env),
        research=_research(env),
    )


def _plan(env: Mapping[str, str]) -> PlanParams:
    d = PlanParams()
    raw = (env.get("HUB_TRADING_D_TRANCHES") or "").strip()
    try:
        tranches = tuple(float(part) for part in raw.split(",")) if raw else d.tranches
    except ValueError:
        raise ValueError(
            f"HUB_TRADING_D_TRANCHES must be numbers separated by commas, got {raw!r}"
        ) from None
    return PlanParams(
        max_positions=_i(env, "HUB_TRADING_D_MAX_POSITIONS", d.max_positions),
        tranches=tranches,
        stop=_f(env, "HUB_TRADING_D_STOP", d.stop),
        half_size=_f(env, "HUB_TRADING_D_HALF_SIZE", d.half_size),
        size_tolerance=_f(env, "HUB_TRADING_D_SIZE_TOLERANCE", d.size_tolerance),
        reentry_sessions=_i(env, "HUB_TRADING_D_REENTRY_SESSIONS", d.reentry_sessions),
        add_spacing=_i(env, "HUB_TRADING_D_ADD_SPACING", d.add_spacing),
        max_weight=_f(env, "HUB_TRADING_D_MAX_WEIGHT", d.max_weight),
    )


def _discounts(raw: str) -> dict[str, float]:
    """``guidance=0.10,accounting=0.3`` on top of the default table."""
    out = dict(DEFAULT_RISK_DISCOUNTS)
    for part in (p.strip() for p in raw.split(",") if p.strip()):
        tag, sep, value = part.partition("=")
        key = tag.strip().lower()
        try:
            discount = float(value)
        except ValueError:
            discount = -1.0
        if not sep or key not in DEFAULT_RISK_DISCOUNTS or not 0 <= discount < 1:
            raise ValueError(
                "HUB_TRADING_D_RISK_DISCOUNTS: use TAG=0.x pairs with TAG in "
                + ", ".join(DEFAULT_RISK_DISCOUNTS)
            )
        out[key] = discount
    return out


def _news(env: Mapping[str, str]) -> NewsParams:
    return NewsParams(
        max_tracked=_i(env, "HUB_TRADING_D_MAX_TRACKED", NewsParams().max_tracked),
        risk_discounts=_discounts(env.get("HUB_TRADING_D_RISK_DISCOUNTS") or ""),
        company_news=(env.get("HUB_TRADING_D_COMPANY_NEWS") or "").strip().lower(),
    )


def _clock(text: str) -> tuple[int, int]:
    hour, _, minute = text.strip().partition(":")
    return int(hour), int(minute or 0)


def _alerts(env: Mapping[str, str]) -> AlertParams:
    d = AlertParams()
    start, end = d.quiet_start, d.quiet_end
    raw = (env.get("HUB_TRADING_QUIET_HOURS") or "").strip()
    if raw:
        try:
            first, _, last = raw.partition("-")
            start, end = _clock(first), _clock(last)
        except ValueError:
            raise ValueError("HUB_TRADING_QUIET_HOURS must be HH:MM-HH:MM") from None
    return AlertParams(
        tz=(env.get("HUB_TRADING_TZ") or d.tz).strip(),
        quiet_start=start,
        quiet_end=end,
        max_per_day=_i(env, "HUB_TRADING_D_MAX_ALERTS_DAY", d.max_per_day),
    )


def _research(env: Mapping[str, str]) -> ResearchParams:
    d = ResearchParams()
    per_day, per_week = _numbers(
        env, "HUB_TRADING_D_RESEARCH_CAP", (float(d.per_day), float(d.per_week))
    )
    return ResearchParams(
        enabled=(env.get("HUB_TRADING_D_RESEARCH") or "0").strip() == "1",
        per_day=int(per_day),
        per_week=int(per_week),
    )


def _budgets(raw: str) -> dict[str, int]:
    out = dict(DEFAULT_REQUEST_BUDGETS)
    for part in (p.strip() for p in raw.split(",") if p.strip()):
        host, sep, value = part.partition("=")
        try:
            limit = int(float(value))
        except ValueError:
            limit = -1
        if not sep or not host.strip() or limit < 0:
            raise ValueError("HUB_TRADING_D_REQUEST_BUDGETS: use HOST=NUMBER pairs")
        out[host.strip().lower()] = limit
    return out


@dataclass(frozen=True)
class ContrarianSettings:
    """Sleeve D's own settings. Data dir, SEC contact and the EUR/USD fallback are the
    module's (:class:`SignalsSettings`)."""

    params: ContrarianParams = field(default_factory=ContrarianParams)
    eod_provider: EodProviderName = "manual"
    massive_api_key: str = field(default="", repr=False)
    eodhd_api_key: str = field(default="", repr=False)
    finnhub_api_key: str = field(default="", repr=False)
    request_budgets: Mapping[str, int] = field(
        default_factory=lambda: dict(DEFAULT_REQUEST_BUDGETS)
    )
    budget_hint: bool = True  # the hint against Budget's Investments tab (read by the UI)

    def __post_init__(self) -> None:
        if self.eod_provider not in EOD_PROVIDERS:
            raise ValueError("HUB_TRADING_EOD_PROVIDER must be one of " + ", ".join(EOD_PROVIDERS))
        try:
            ZoneInfo(self.params.alerts.tz)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(
                f"HUB_TRADING_TZ: unknown time zone {self.params.alerts.tz!r}"
            ) from None

    @property
    def zone(self) -> ZoneInfo:
        """The zone of the quiet hours and the alert day (``HUB_TRADING_TZ``, default UTC)."""
        return ZoneInfo(self.params.alerts.tz)

    def company_news_key(self) -> str:
        """The key of the optional ``company-news`` source, or "" when it is off or unkeyed."""
        keys = {"eodhd": self.eodhd_api_key, "finnhub": self.finnhub_api_key}
        return keys.get(self.params.news.company_news, "")

    def provider_in_use(self) -> tuple[EodProviderName, str]:
        """(the provider that will run, a note when it is not the one asked for)."""
        key = {"massive": self.massive_api_key, "eodhd": self.eodhd_api_key}
        if self.eod_provider in key and not key[self.eod_provider]:
            name = self.eod_provider.upper()
            return "manual", f"HUB_TRADING_{name}_API_KEY is not set: prices are typed in"
        return self.eod_provider, ""

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "ContrarianSettings":
        e = os.environ if env is None else env
        return cls(
            params=contrarian_params(e),
            eod_provider=(e.get("HUB_TRADING_EOD_PROVIDER") or "manual").strip().lower(),  # type: ignore[arg-type]
            massive_api_key=(e.get("HUB_TRADING_MASSIVE_API_KEY") or "").strip(),
            eodhd_api_key=(e.get("HUB_TRADING_EODHD_API_KEY") or "").strip(),
            finnhub_api_key=(e.get("HUB_TRADING_FINNHUB_API_KEY") or "").strip(),
            budget_hint=(e.get("HUB_TRADING_D_BUDGET_HINT") or "1").strip() != "0",
            request_budgets=_budgets(e.get("HUB_TRADING_D_REQUEST_BUDGETS") or ""),
        )
