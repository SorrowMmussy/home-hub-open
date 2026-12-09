"""The sell-point lifecycle and the thesis-break rules.

One stage per company the scanner lists or the owner tracks. :func:`next_stage` is the whole
state machine: given the stage and today's facts it returns the next transition, or ``None``.
The caller applies transitions until none is left (a first buy at a price above the sell point
goes ``held`` and then ``sell_signal``), and writes one stage event for each.

- The stage follows the price and the levels; the tier follows the screen.
- Bands (3 %) stop a price that sits on a level from flapping: a stage is left only that far
  past the level it was entered at.
- A ``stop`` or ``thesis_break`` signal never clears by a later price: only the sale ends it,
  or a correction of the fact that caused it (:func:`corrected_stage`).
- Buy-zone stages apply only while there is no position, target stages only while there is
  one, so the two sets of levels are never compared with each other.

Also here: the five thesis-break rules, the take-profit check and the reminder schedule. Pure.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from homehub_trading.contrarian.params import LifecycleParams
from homehub_trading.contrarian.sizing import dec
from homehub_trading.data.bars import BarSeries
from homehub_trading.signals.indicators import sma

CANDIDATE, WATCHING, BUY_ZONE = "candidate", "watching", "buy_zone"
HELD, NEAR_TARGET, SELL_SIGNAL, CLOSED = "held", "near_target", "sell_signal", "closed"
STAGES = (CANDIDATE, WATCHING, BUY_ZONE, HELD, NEAR_TARGET, SELL_SIGNAL, CLOSED)
HELD_STAGES = (HELD, NEAR_TARGET, SELL_SIGNAL)
SELL_POINT, THESIS_BREAK, STOP = "sell_point", "thesis_break", "stop"
SELL_REASONS = (SELL_POINT, THESIS_BREAK, STOP)
EXIT_DUE = (THESIS_BREAK, STOP)  # the sell signals a later price cannot clear
LISTED_TIERS = ("gem", "near", "on_sale")


@dataclass(frozen=True)
class Stage:
    """Where a company stands. ``name`` ``None`` = not listed; ``reason`` only for a sell signal."""

    name: str | None = None
    reason: str = ""

    def __post_init__(self) -> None:
        if self.name is not None and self.name not in STAGES:
            raise ValueError(f"unknown stage {self.name!r}")
        if (self.name == SELL_SIGNAL) != (self.reason in SELL_REASONS) or (
            self.name != SELL_SIGNAL and self.reason
        ):
            raise ValueError("a sell signal has a reason (and only a sell signal has one)")

    @property
    def is_held(self) -> bool:
        return self.name in HELD_STAGES

    @property
    def exit_due(self) -> bool:
        """The position must be sold: adds are blocked and no price clears it."""
        return self.name == SELL_SIGNAL and self.reason in EXIT_DUE

    @property
    def text(self) -> str:
        return f"{self.name} ({self.reason})" if self.reason else (self.name or "none")


@dataclass(frozen=True)
class Facts:
    """What :func:`next_stage` reads. Prices and levels in the instrument's currency."""

    held: bool = False  # an open position
    tracked: bool = False  # watched by the owner or by the system
    can_track: bool = True  # the tracked list has room for one more the system picks itself
    tier: str | None = None  # the screen's tier now ...
    tier_before: str | None = None  # ... and at the scan before
    price: float | None = None  # the close (or the typed price)
    buy_price: float | None = None
    sell_point: float | None = None
    near_target: float | None = None  # 0.90 x sell point
    stop: Decimal | float | None = None
    thesis_break: str = ""  # why the thesis is broken: a rule of 1.4, or the owner said so


@dataclass(frozen=True)
class Transition:
    stage: Stage
    cause: str  # what moved it: tier, price, levels, first_buy, sold, watch, unwatch, ...
    alert: str | None = None  # the alert kind this change sends, if any
    track: bool = False  # a new gem: the app starts tracking the company


def _held_step(stage: Stage, f: Facts, band: float) -> Transition | None:
    price, sell = f.price, f.sell_point
    stopped = stage == Stage(SELL_SIGNAL, STOP)
    if stopped:
        return None  # only the sale or a correction ends it
    if price is not None and f.stop is not None and dec(price) <= dec(f.stop):
        return Transition(Stage(SELL_SIGNAL, STOP), "stop", "stop")
    if stage == Stage(SELL_SIGNAL, THESIS_BREAK):
        return None
    if f.thesis_break:
        return Transition(Stage(SELL_SIGNAL, THESIS_BREAK), "thesis_break", "thesis_break")
    if not stage.is_held:
        return Transition(Stage(HELD), "first_buy")
    if sell is None or sell <= 0:
        # no target (fair values by hand, none set): target stages have nothing to stand on
        return None if stage.name == HELD else Transition(Stage(HELD), "levels")
    if price is None:
        return None
    near = f.near_target if f.near_target is not None else sell
    if stage == Stage(SELL_SIGNAL, SELL_POINT):
        if price < (1.0 - band) * sell:
            return Transition(Stage(NEAR_TARGET), "price")
        return None
    if price >= sell:
        return Transition(Stage(SELL_SIGNAL, SELL_POINT), "sell_point", "sell_point")
    if stage.name == HELD and price >= near:
        return Transition(Stage(NEAR_TARGET), "price", "near_target")
    if stage.name == NEAR_TARGET and price < near - band * sell:
        return Transition(Stage(HELD), "price")
    return None


def _open_step(stage: Stage, f: Facts, band: float) -> Transition | None:
    """A company without a position."""
    if stage.is_held:
        return Transition(Stage(CLOSED), "sold")
    if stage.name == CLOSED:
        return Transition(Stage(WATCHING), "closed")
    price, buy = f.price, f.buy_price
    listed = Stage(CANDIDATE) if f.tier in LISTED_TIERS else Stage()
    if not f.tracked:
        if stage.name in (WATCHING, BUY_ZONE):
            return Transition(listed, "unwatch")
        if f.tier == "gem" and f.tier_before != "gem" and f.can_track:
            return Transition(Stage(BUY_ZONE), "tier", "new_gem", track=True)
        if stage != listed:
            return Transition(listed, "tier")
        return None
    if stage.name in (None, CANDIDATE):
        return Transition(Stage(WATCHING), "watch")
    if buy is None or buy <= 0:  # not valued (any more): no buy zone to stand in
        return Transition(Stage(WATCHING), "levels") if stage.name == BUY_ZONE else None
    if price is None:  # no price (the feed is late): the stage keeps its last state (7.10)
        return None
    if stage.name == WATCHING and price <= buy:
        return Transition(Stage(BUY_ZONE), "price", "buy_zone")
    if stage.name == BUY_ZONE and price > (1.0 + band) * buy:
        return Transition(Stage(WATCHING), "price")
    return None


def next_stage(stage: Stage, f: Facts, p: LifecycleParams) -> Transition | None:
    """The next transition from ``stage`` given ``f``, or ``None`` when the stage stands."""
    step = _held_step if f.held else _open_step
    return step(stage, f, p.band)


def settle(stage: Stage, f: Facts, p: LifecycleParams) -> list[Transition]:
    """Every transition from ``stage`` until the stage stands (at most a handful)."""
    out: list[Transition] = []
    for _ in range(len(STAGES)):
        step = next_stage(stage, f, p)
        if step is None:
            break
        out.append(step)
        stage = step.stage
        if step.track:
            f = replace(f, tracked=True)
    return out


def corrected_stage(f: Facts, p: LifecycleParams) -> Stage:
    """The stage a held position has when its stop signal turns out to rest on a wrong fact (a
    bad price, a missed split, a mistyped first buy): worked out from ``held`` with today's
    facts, as if the signal had never been."""
    stage = Stage(HELD)
    for step in settle(stage, f, p):
        stage = step.stage
    return stage


def buy_zone_alert(first_time: bool, sessions_outside: int | None, p: LifecycleParams) -> str:
    """Which buy-zone alert an entry sends: ``first`` (never there before), ``again`` (back
    after at least five sessions outside) or "" (a shorter absence alerts nothing)."""
    if first_time:
        return "first"
    if sessions_outside is not None and sessions_outside >= p.reentry_sessions:
        return "again"
    return ""


def reminder_due(sessions_since_signal: int, p: LifecycleParams) -> int:
    """Which reminder (1..3) of a sell signal is due after this many sessions; 0 = none yet.
    Past the last one it stays at the last (its dedupe key stops a repeat)."""
    if p.reminder_sessions <= 0:
        return 0
    return max(0, min(p.reminders, sessions_since_signal // p.reminder_sessions))


def target_moved(
    old: float | None, new: float | None, price: float | None, p: LifecycleParams
) -> bool:
    """Does a changed sell point deserve the "target changed" alert: it moved by 5 % or more,
    or it crossed the price."""
    if old is None or new is None or old <= 0 or old == new:
        return False
    if abs(new / old - 1.0) >= p.target_change:
        return True
    return price is not None and (old - price) * (new - price) < 0


# ------------------------------------------------------------------ thesis-break rules


@dataclass(frozen=True)
class Break:
    rule: str  # TB1..TB5, or "owner"
    text: str  # the words of the alert


def fundamental_breaks(
    net_debt: float | None,
    ebitda: float | None,
    revenue: float | None,
    revenue_year_ago: float | None,
    p: LifecycleParams,
) -> list[Break]:
    """TB3 and TB4, the two rules that need no history of the position: net debt above 4x
    EBITDA (or any net debt with no EBITDA), revenue more than 15 % below a year ago."""
    out: list[Break] = []
    if net_debt is not None and net_debt > 0 and ebitda is not None:
        if ebitda <= 0:
            out.append(Break("TB3", "net debt with no EBITDA to carry it"))
        elif net_debt / ebitda > p.tb_leverage:
            out.append(
                Break(
                    "TB3",
                    f"net debt is {net_debt / ebitda:.1f} times EBITDA (over {p.tb_leverage:g})",
                )
            )
    if (
        revenue is not None
        and revenue_year_ago is not None
        and revenue_year_ago > 0
        and revenue < (1.0 - p.tb_revenue_drop) * revenue_year_ago
    ):
        drop = 1.0 - revenue / revenue_year_ago
        out.append(Break("TB4", f"revenue {drop * 100:.0f}% below a year ago"))
    return out


def thesis_breaks(
    *,
    items: Sequence[str] = (),
    fcf: float | None = None,
    fcf_before: float | None = None,
    fcf_at_entry: float | None = None,
    net_debt: float | None = None,
    ebitda: float | None = None,
    revenue: float | None = None,
    revenue_year_ago: float | None = None,
    earnings: float | None = None,
    earnings_before: float | None = None,
    p: LifecycleParams,
) -> list[Break]:
    """The deterministic thesis-break rules that fire on these facts.

    ``items``: the 8-K item numbers filed (TB1). ``fcf`` / ``earnings``: free cash flow and
    normalized earnings of the last 12 months at the newest filing; ``*_before``: at the filing
    before it; ``fcf_at_entry``: when the position was opened. ``None`` = unknown: an unknown
    value never fires a rule.
    """
    out: list[Break] = []
    if "1.03" in items:
        out.append(Break("TB1", "bankruptcy filing (8-K item 1.03)"))
    if "4.02" in items:
        out.append(Break("TB1", "financial statements can't be relied on (8-K item 4.02)"))
    if (
        fcf is not None
        and fcf_before is not None
        and fcf < 0
        and fcf_before < 0
        and fcf_at_entry is not None
        and fcf_at_entry > 0
    ):
        out.append(Break("TB2", "free cash flow negative two filings in a row"))
    out += fundamental_breaks(net_debt, ebitda, revenue, revenue_year_ago, p)
    if earnings is not None and earnings_before is not None and earnings <= 0 >= earnings_before:
        out.append(Break("TB5", "normalized earnings at or below zero two filings in a row"))
    return out


# ------------------------------------------------------------------ take-profit check


@dataclass(frozen=True)
class TakeProfit:
    """A held position that spiked into resistance: an alert, never a stage."""

    level: str  # "sma200" or "prior_high"
    level_price: float
    rise: float  # from the low of the spike window to today's close
    sessions: int  # since that low

    @property
    def words(self) -> str:
        name = "the 200-day average" if self.level == "sma200" else "its earlier high"
        return f"+{self.rise * 100:.0f}% in {self.sessions} days into {name}"


def average_true_range(series: BarSeries, i: int, n: int) -> float | None:
    """The plain average of the true range over the ``n`` sessions ending at ``i``."""
    if i < n or n <= 0:
        return None
    total = 0.0
    for k in range(i - n + 1, i + 1):
        prev = series.close[k - 1]
        total += max(series.high[k], prev) - min(series.low[k], prev)
    return total / n


def take_profit(
    series: BarSeries, gain: float | None, p: LifecycleParams, i: int | None = None
) -> TakeProfit | None:
    """The take-profit check at bar ``i`` (default: the last): at least 20 % in profit
    (``gain``: the position's P/L as a share of its cost), volatile (20-day average true range
    at least 4 % of the price), after a spike (close 25 % above the lowest close of the last 15
    sessions) and at resistance: within 3 % of the 200-day average having been under it 15
    sessions ago, or within 3 % of the highest close of the 250 sessions before that low.

    Causal: reads bars up to ``i`` only. ``series`` is split-adjusted.
    """
    n = len(series)
    i = n - 1 if i is None else i
    window = p.take_profit_spike_sessions
    if gain is None or gain < p.take_profit_gain or not window <= i < n:
        return None
    close = series.close
    price = close[i]
    atr = average_true_range(series, i, p.take_profit_atr_sessions)
    if atr is None or price <= 0 or atr / price < p.take_profit_atr:
        return None
    start = i - window + 1
    low_at = min(range(start, i + 1), key=lambda k: (close[k], -k))  # the newest lowest close
    low = close[low_at]
    if low <= 0 or price < (1.0 + p.take_profit_spike) * low:
        return None
    rise, sessions = price / low - 1.0, i - low_at

    def near(level: float) -> bool:
        return level > 0 and abs(price / level - 1.0) <= p.take_profit_near

    then = i - window
    if then >= 199:
        averages = sma(close[: i + 1], 200)
        now_avg, then_avg = averages[i], averages[then]
        if (
            now_avg is not None
            and then_avg is not None
            and close[then] < then_avg
            and near(now_avg)
        ):
            return TakeProfit("sma200", now_avg, rise, sessions)
    before = close[max(0, low_at - p.take_profit_high_sessions) : low_at]
    if before and near(max(before)):
        return TakeProfit("prior_high", max(before), rise, sessions)
    return None
