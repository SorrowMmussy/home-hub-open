"""The desk: one trading day through the ledger, then signals through the risk layer.

Shared by the live run (:mod:`homehub_trading.engine`) and the backtests, so both apply the
same fills, the same sizing and the same risk rules. Nothing here talks to a broker.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date

from homehub_trading.data.bars import DailyBar
from homehub_trading.ledger import Ledger
from homehub_trading.risk import STOP_SLEEVES, Decision, RiskLimits, check, size_for_risk
from homehub_trading.signals.breakout import BreakoutParams
from homehub_trading.signals.dual_momentum import DualMomentumParams
from homehub_trading.signals.hunter import HunterParams
from homehub_trading.signals.magic import MagicParams
from homehub_trading.signals.quality import QualityParams
from homehub_trading.signals.types import Action, Signal

_ORDER = {Action.SELL: 0, Action.TRIM: 1, Action.HOLD: 2, Action.REVIEW: 3, Action.BUY: 4}


@dataclass(frozen=True)
class Params:
    a: DualMomentumParams = field(default_factory=DualMomentumParams)
    b: QualityParams = field(default_factory=QualityParams)
    c: BreakoutParams = field(default_factory=BreakoutParams)
    c_alt: MagicParams = field(default_factory=MagicParams)
    oh: HunterParams = field(default_factory=HunterParams)


@dataclass(frozen=True)
class Outcome:
    signal: Signal  # with the size the risk layer allowed
    decision: Decision


class Desk:
    def __init__(self, ledger: Ledger, limits: RiskLimits) -> None:
        self.ledger = ledger
        self.limits = limits

    def run_bars(self, day: date, bars: Mapping[str, DailyBar], fx: float) -> None:
        """Open (fills), intraday (stops, targets), close (marks, kill switch)."""
        self.ledger.open_session(day, bars, fx)
        self.ledger.intraday(day, bars, fx)
        self.ledger.close_session(day, {s: b.close for s, b in bars.items()}, fx)

    def size(self, sig: Signal) -> float:
        """Engines of trading sleeves leave the size to the desk: fixed risk, fixed cap."""
        if sig.size_eur > 0 and sig.sleeve not in STOP_SLEEVES:
            return sig.size_eur
        return size_for_risk(self.limits, sig.sleeve, sig.stop_pct())

    def apply(self, day: date, signals: Iterable[Signal]) -> list[Outcome]:
        """Exits first, then holds and reviews, then buys, each through the risk layer."""
        out: list[Outcome] = []
        for sig in sorted(signals, key=lambda s: (_ORDER[s.action], s.sleeve, s.symbol)):
            if sig.action == Action.HOLD:
                changed = self.ledger.apply_hold(sig)
                why = "stop raised" if changed else "hold"
                out.append(Outcome(sig, Decision(True, "ok", why, 0.0)))
                continue
            if sig.action == Action.REVIEW:
                self.ledger.mark_reviewed(sig.sleeve, sig.symbol)
                out.append(Outcome(sig, Decision(True, "ok", "review", 0.0)))
                continue
            if sig.is_exit:
                pos = self.ledger.held(sig.sleeve).get(sig.symbol)
                if pos is None:
                    continue
                value = pos.market_value(sig.price, self.ledger.fx) * sig.fraction
                sized = _with_size(sig, value)
                self.ledger.submit(sized, value)
                out.append(Outcome(sized, Decision(True, "ok", "exit", value)))
                continue
            sized = _with_size(sig, self.size(sig))
            acct = self.ledger.account_risk(day, replacing=(sig.sleeve, sig.symbol))
            decision = check(sized, acct, self.limits)
            if decision.allowed:
                final = _with_size(sized, decision.size_eur)
                max_risk = self.limits.max_risk_eur() if sig.sleeve in STOP_SLEEVES else 0.0
                self.ledger.submit(final, decision.size_eur, max_risk)
                out.append(Outcome(final, decision))
            else:
                self.ledger.block(sized, decision.rule, decision.reason)
                out.append(Outcome(sized, decision))
        return out


def _with_size(sig: Signal, size: float) -> Signal:
    return replace(sig, size_eur=round(size, 2))
