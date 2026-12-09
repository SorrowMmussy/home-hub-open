"""The risk layer: always on, independent of any loop.

Input: the account state and one proposed signal. Output: allow or deny, with the rule and a
reason, and the size it may have. The live run and the backtests call the very same
:func:`check`; every denial is logged by the caller and shown in the results.

Exits (SELL, TRIM) and HOLD/REVIEW are always allowed: reducing risk is never blocked.
For a BUY, in this order:

1. ``kill_switch``: the sleeve is paused (its equity fell 10 % below its peak) until the owner
   runs ``risk reset SLEEVE``.
2. ``daily_loss`` / ``weekly_loss``: the account lost 2 % since the last close / 4 % since the
   end of last week (of the capital): no new buys until the next day / week.
3. ``no_adding``: the symbol is already held in that sleeve (no averaging down, no pyramiding).
4. ``no_stop``: sleeves that trade with stops (C, OH) need a stop below the price.
5. ``max_positions``: sleeve position cap (A 1, B 15, C 6, C-alt 20, OH 2).
6. ``risk_per_trade``: size x stop distance must stay within 1 % of capital (hard ceiling 2 %).
   Sleeves without a stop (A, B, C-alt) are bounded by their budget and position cap instead.
7. ``size_cap`` (C, OH): never more than the fixed base size (budget / positions, from the
   configured capital, not from recent results): no size-up after losses or wins, no
   martingale. Allocation sleeves (A, B, C-alt) size from their own equity, capped by step 8.
8. ``budget``: the sleeve's own cash (plus what its pending sells free up). A sleeve never uses
   another sleeve's money, so the Opportunity Hunter pot is never refilled automatically. A
   buy may be cut down to the cash left, but not below half of what was asked.

Sleeve D (contrarian) plans a whole position before its first
buy: three equal tranches and one hard stop, sized so that the worst case costs at most the
risk budget. Its buys come with a :class:`Tranche` and go through :func:`check_tranche`:

- ``kill_switch``, ``daily_loss``, ``weekly_loss``: as above (the switch at 25 % for D).
- ``tranche_plan`` replaces ``no_adding``: an add is allowed only as the next tranche of the
  plan, and only through the thesis gate (no open major thesis check, the hard quality checks
  pass, the price is at or under the buy price and the tranche's level, enough sessions since
  the last tranche, the position is not due to be sold). There is no tranche after the last.
- ``reentry``: no new first tranche right after a stop or thesis-break exit in that company.
- ``no_stop``, ``max_positions`` (first tranches), ``risk_per_trade`` on the plan's worst case,
  ``size_cap`` (a suggested tranche is exactly its planned size; a recorded fill may be a
  little over), ``budget`` (sleeve D's own cash; below zero is denied: ``no_leverage``).
"""

from dataclasses import dataclass, field
from datetime import date

from homehub_trading.contrarian.params import PlanParams
from homehub_trading.contrarian.sizing import Plan, dec, risk_budget, shown
from homehub_trading.settings import RISK_PER_TRADE_CEILING, SignalsSettings
from homehub_trading.signals.types import Action, Position, Signal, Sleeve

STOP_SLEEVES: frozenset[Sleeve] = frozenset({"C", "OH", "D"})
MAX_POSITIONS: dict[Sleeve, int] = {"A": 1, "B": 15, "C": 6, "C_ALT": 20, "OH": 2, "D": 8}
MIN_FILL_SHARE = 0.5  # a buy cut to the cash left must keep at least half its size
EPS = 1e-6


@dataclass(frozen=True)
class RiskLimits:
    capital_eur: float = 100_000.0  # sizing base: the configured capital, never live equity
    risk_per_trade: float = 0.01
    daily_loss: float = 0.02
    weekly_loss: float = 0.04
    kill_drawdown: float = 0.10
    max_positions: dict[Sleeve, int] = field(default_factory=lambda: dict(MAX_POSITIONS))
    budgets: dict[Sleeve, float] = field(default_factory=dict)
    a_leverage: float = 1.0

    def __post_init__(self) -> None:
        if not 0 < self.risk_per_trade <= RISK_PER_TRADE_CEILING:
            raise ValueError(f"risk per trade must be in (0, {RISK_PER_TRADE_CEILING}]")

    @classmethod
    def from_settings(
        cls,
        s: SignalsSettings,
        capital_eur: float | None = None,
        d_max_positions: int | None = None,
    ) -> "RiskLimits":
        cap = capital_eur or s.capital_eur
        scale = cap / s.capital_eur
        positions = dict(MAX_POSITIONS)
        if d_max_positions is not None:
            positions["D"] = d_max_positions
        return cls(
            capital_eur=cap,
            risk_per_trade=s.risk_per_trade,
            daily_loss=s.daily_loss,
            weekly_loss=s.weekly_loss,
            kill_drawdown=s.kill_drawdown,
            max_positions=positions,
            budgets={k: s.budget(k) * scale for k in ("A", "B", "C", "C_ALT", "OH", "D")},
            a_leverage=s.a_leverage,
        )

    def max_risk_eur(self) -> float:
        return self.capital_eur * self.risk_per_trade

    def base_size(self, sleeve: Sleeve) -> float:
        """The fixed largest position of a sleeve (A: the whole budget times its leverage)."""
        budget = self.budgets.get(sleeve, 0.0)
        if sleeve == "A":
            return budget * self.a_leverage
        return budget / max(1, self.max_positions.get(sleeve, 1))


@dataclass
class SleeveRisk:
    """What the risk layer needs to know about one sleeve right now."""

    equity_eur: float
    cash_eur: float
    peak_eur: float
    paused: bool = False
    paused_reason: str = ""
    positions: dict[str, Position] = field(default_factory=dict)
    pending_release_eur: float = 0.0  # value of positions with a pending SELL
    pending_buys: int = 0
    pending_buy_eur: float = 0.0
    pending_sells: int = 0


@dataclass
class AccountRisk:
    day: date
    equity_eur: float
    day_start_eur: float  # total equity at the last close before ``day``
    week_start_eur: float  # total equity at the end of last week
    sleeves: dict[Sleeve, SleeveRisk]


@dataclass(frozen=True)
class Decision:
    allowed: bool
    rule: str  # "ok" or the rule that decided
    reason: str
    size_eur: float = 0.0


def size_for_risk(limits: RiskLimits, sleeve: Sleeve, stop_pct: float | None) -> float:
    """Largest size the rules allow for a buy with this stop distance (fixed, not compounding)."""
    base = limits.base_size(sleeve)
    if sleeve not in STOP_SLEEVES or stop_pct is None:
        return base
    if stop_pct <= 0:
        return 0.0
    return min(base, limits.max_risk_eur() / stop_pct)


@dataclass(frozen=True)
class Tranche:
    """What the risk layer is told about one sleeve D buy: the position's plan, which tranche
    this is, and the facts of the thesis gate. ``suggested``: the app proposes the buy (exact
    size); otherwise the owner recorded a fill (which may be a little over its planned size)."""

    plan: Plan
    params: PlanParams
    tranche_no: int  # 1 = the first buy
    suggested: bool = True
    filled_eur: float = 0.0  # what the tranches before this one cost
    half_only: bool = False  # caution flag: only a half-size plan is allowed
    reentry: str = ""  # first tranche: why a new position in this company must wait
    # the thesis gate of tranches 2 and 3
    open_major_check: bool = False
    failed_quality: tuple[str, ...] = ()  # hard quality criteria failing on the newest filing
    buy_price: float | None = None  # of the newest valuation; None = not valued
    sessions_since_last: int | None = None  # trading days since the tranche before
    exit_due: bool = False  # the position has a stop or thesis-break signal


def _loss_limits(acct: AccountRisk, limits: RiskLimits) -> Decision | None:
    """The account-level daily and weekly loss rules, shared by every sleeve."""
    cap = limits.capital_eur
    day_pnl = acct.equity_eur - acct.day_start_eur
    if day_pnl <= -limits.daily_loss * cap + EPS:
        return Decision(
            False, "daily_loss", f"account down {-day_pnl / cap * 100:.1f}% today: no new buys"
        )
    week_pnl = acct.equity_eur - acct.week_start_eur
    if week_pnl <= -limits.weekly_loss * cap + EPS:
        return Decision(
            False,
            "weekly_loss",
            f"account down {-week_pnl / cap * 100:.1f}% this week: no new buys",
        )
    return None


def _thesis_gate(signal: Signal, t: Tranche) -> str:
    """Why tranche 2 or 3 may not be bought now, or "" when the gate is open."""
    n, level = t.tranche_no, t.plan.level(t.tranche_no)
    price = dec(signal.price)
    if t.exit_due:
        return f"tranche {n} is blocked: the position is due to be sold"
    if t.open_major_check:
        return f"tranche {n} is blocked: a major thesis check is open"
    if t.failed_quality:
        return f"tranche {n} is blocked: quality check {', '.join(t.failed_quality)} fails"
    if t.buy_price is None:
        return f"tranche {n} is blocked: the company is not valued"
    if price > dec(t.buy_price):
        return f"tranche {n} needs a price at or below the buy price {shown(t.buy_price)}"
    if level is not None and price > level:
        return f"tranche {n} needs a price at or below {shown(level)}"
    spacing = t.params.add_spacing
    if t.sessions_since_last is not None and t.sessions_since_last < spacing:
        return (
            f"tranche {n} needs {spacing} sessions since the last one "
            f"({t.sessions_since_last} so far)"
        )
    return ""


def check_tranche(
    signal: Signal, acct: AccountRisk, limits: RiskLimits, tranche: Tranche | None
) -> Decision:
    """The rules for a sleeve D buy (see the module doc). The same call decides a suggested
    tranche and audits a recorded one; only the size tolerance differs."""
    sl = acct.sleeves.get("D")
    if sl is None or limits.budgets.get("D", 0.0) <= 0:
        return Decision(False, "budget", "Sleeve D has no budget")
    if sl.paused:
        return Decision(False, "kill_switch", sl.paused_reason or "sleeve paused")
    lost = _loss_limits(acct, limits)
    if lost is not None:
        return lost
    if tranche is None:
        return Decision(False, "tranche_plan", "no position plan: a sleeve D buy needs one")
    t, plan, n = tranche, tranche.plan, tranche.tranche_no
    if not 1 <= n <= plan.tranches:
        return Decision(
            False, "tranche_plan", f"the plan has {plan.tranches} tranches: there is no tranche {n}"
        )
    if n == 1 and t.reentry:
        return Decision(False, "reentry", t.reentry)
    if n > 1:
        blocked = _thesis_gate(signal, t)
        if blocked:
            return Decision(False, "tranche_plan", blocked)
    if plan.stop <= 0 or plan.stop >= dec(signal.price):
        return Decision(False, "no_stop", "no hard stop below the price")
    # a corrected first buy is audited while its own position is open: it counts once
    held = len([s for s in sl.positions if s != signal.symbol])
    if n == 1 and held >= limits.max_positions.get("D", 1):
        return Decision(False, "max_positions", f"sleeve already has {held} positions")
    if t.half_only and plan.size != "half":
        return Decision(
            False, "risk_per_trade", "caution flag: only a half-size position is allowed"
        )
    allowed = float(risk_budget(limits.capital_eur, limits.risk_per_trade, plan.size, t.params))
    if float(plan.worst_loss_eur) > allowed + 0.01:
        return Decision(
            False,
            "risk_per_trade",
            f"the plan's worst case EUR {float(plan.worst_loss_eur):.0f} is over the "
            f"risk budget EUR {allowed:.0f}",
        )
    size = signal.size_eur
    if size <= 0:
        return Decision(False, "size_cap", "no size")
    room = 1.0 if t.suggested else 1.0 + t.params.size_tolerance
    planned = float(plan.tranche_eur)
    if size > planned * room + 0.01:
        return Decision(
            False, "size_cap", f"EUR {size:.2f} above the planned tranche EUR {planned:.2f}"
        )
    if t.filled_eur + size > float(plan.planned_eur) * room + 0.01:
        return Decision(
            False,
            "size_cap",
            f"the position would be EUR {t.filled_eur + size:.2f}, above the planned "
            f"EUR {float(plan.planned_eur):.2f}",
        )
    if size > sl.cash_eur + 0.01:
        return Decision(
            False,
            "budget",
            f"no_leverage: sleeve cash EUR {max(sl.cash_eur, 0):.2f} < EUR {size:.2f} asked",
        )
    return Decision(True, "ok", "within the plan", size)


def check(
    signal: Signal, acct: AccountRisk, limits: RiskLimits, tranche: Tranche | None = None
) -> Decision:
    if signal.action != Action.BUY:
        return Decision(True, "ok", "exits and holds are always allowed", signal.size_eur)
    if signal.sleeve == "D":
        return check_tranche(signal, acct, limits, tranche)
    sl = acct.sleeves.get(signal.sleeve)
    if sl is None:
        return Decision(False, "budget", f"sleeve {signal.sleeve} has no budget")
    if sl.paused:
        return Decision(False, "kill_switch", sl.paused_reason or "sleeve paused")
    lost = _loss_limits(acct, limits)
    if lost is not None:
        return lost
    if signal.symbol in sl.positions:
        return Decision(False, "no_adding", f"{signal.symbol} already held: no adding")
    stop_pct = signal.stop_pct()
    if signal.sleeve in STOP_SLEEVES and (stop_pct is None or stop_pct <= 0):
        return Decision(False, "no_stop", "no hard stop below the price")
    held = len(sl.positions) - sl.pending_sells + sl.pending_buys
    if held >= limits.max_positions.get(signal.sleeve, 1):
        return Decision(False, "max_positions", f"sleeve already has {held} positions")
    size = signal.size_eur
    if size <= 0:
        return Decision(False, "size_cap", "no size")
    if signal.sleeve in STOP_SLEEVES and stop_pct is not None:
        risk = size * stop_pct
        if risk > limits.max_risk_eur() + 0.01:
            return Decision(
                False,
                "risk_per_trade",
                f"risk EUR {risk:.0f} over the {limits.risk_per_trade * 100:.0f}% limit "
                f"(EUR {limits.max_risk_eur():.0f})",
            )
    base = limits.base_size(signal.sleeve)
    if signal.sleeve in STOP_SLEEVES and size > base + 0.01:
        return Decision(False, "size_cap", f"EUR {size:.0f} above the fixed size EUR {base:.0f}")
    lev = limits.a_leverage if signal.sleeve == "A" else 1.0
    available = (
        sl.cash_eur + sl.pending_release_eur - sl.pending_buy_eur + (lev - 1.0) * sl.equity_eur
    )
    if size > available + 0.01:
        if available >= MIN_FILL_SHARE * size:
            return Decision(
                True, "ok", f"size cut to the sleeve's cash EUR {available:.0f}", available
            )
        return Decision(
            False, "budget", f"sleeve cash EUR {max(available, 0):.0f} < EUR {size:.0f} asked"
        )
    return Decision(True, "ok", "within limits", size)
