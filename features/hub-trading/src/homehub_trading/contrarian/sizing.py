"""The position plan of sleeve D: three equal tranches, one hard stop, sized from the
worst case on day one.

The whole position is planned before the first buy. If every tranche fills at its level and the
stop is hit, the loss is ``1 - stop x mean(1 / factor)`` of the planned position (33.9 % with
the default factors 1.0, 0.85, 0.70 and the stop at 0.55). So ``planned position = risk budget /
that share``, capped by ``sleeve budget / max positions``. Averaging down therefore never costs
more than the risk budget, and there is no step after the last tranche: no martingale.

Exact numbers: levels and the stop are exact decimals (``factor x first entry``) and every
comparison uses them. Only the display rounds (half up, to the cent). EUR sizes are rounded
down to the cent. Pure: no IO, no clock.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any

from homehub_trading.contrarian.params import PlanParams

CENT = Decimal("0.01")
SIZES = ("full", "half")
TRIGGERS = ("first_buy", "split", "correction")
Number = Decimal | float | int | str


def dec(value: Number) -> Decimal:
    """A number as the exact decimal a person would type: ``dec(30.1)`` is 30.1, not
    30.10000000000000142."""
    return value if isinstance(value, Decimal) else Decimal(str(value))


def cents_down(eur: Decimal) -> Decimal:
    """EUR sizes are rounded down to the cent: a plan never asks for more than the rule allows."""
    return eur.quantize(CENT, rounding=ROUND_DOWN)


def shown(level: Number) -> Decimal:
    """A price level as displayed: half up, to the cent (25.585 shows as 25.59)."""
    return dec(level).quantize(CENT, rounding=ROUND_HALF_UP)


def worst_case_share(tranches: Sequence[Number], stop: Number) -> Decimal:
    """The share of the planned position lost when every tranche fills at its level and the
    stop is hit: ``1 - stop x mean(1 / factor)`` (0.339076 with the defaults)."""
    factors = [dec(f) for f in tranches]
    mean_inverse = sum((Decimal(1) / f for f in factors), Decimal(0)) / len(factors)
    return Decimal(1) - dec(stop) * mean_inverse


@dataclass(frozen=True)
class Plan:
    """One version of a position's plan. Prices are in the instrument's currency, sizes in EUR."""

    size: str  # "full" or "half"
    first_entry: Decimal
    levels: tuple[Decimal, ...]  # tranche n may be bought at or under levels[n - 1]
    stop: Decimal
    planned_eur: Decimal  # the whole position
    tranche_eur: Decimal
    risk_budget_eur: Decimal
    worst_loss_eur: Decimal  # at the stop, with every tranche filled at its level
    worst_loss_share: Decimal
    capped_by: str  # "risk" (the risk budget set the size) or "budget" (sleeve budget / positions)
    settings: Mapping[str, Any] = field(default_factory=dict)  # what it was made with

    @property
    def tranches(self) -> int:
        return len(self.levels)

    def level(self, tranche_no: int) -> Decimal | None:
        """The price at or under which tranche ``tranche_no`` (1-based) may be bought."""
        return self.levels[tranche_no - 1] if 1 <= tranche_no <= len(self.levels) else None

    def after_split(self, ratio: Number) -> "Plan":
        """The same plan after a split of ``ratio`` new shares per old one: every price is
        divided by the ratio, no EUR amount moves."""
        r = dec(ratio)
        if r <= 0:
            raise ValueError("a split ratio must be above zero")
        return Plan(
            size=self.size,
            first_entry=self.first_entry / r,
            levels=tuple(level / r for level in self.levels),
            stop=self.stop / r,
            planned_eur=self.planned_eur,
            tranche_eur=self.tranche_eur,
            risk_budget_eur=self.risk_budget_eur,
            worst_loss_eur=self.worst_loss_eur,
            worst_loss_share=self.worst_loss_share,
            capped_by=self.capped_by,
            settings=self.settings,
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "size": self.size,
            "first_entry": str(self.first_entry),
            "levels": [str(level) for level in self.levels],
            "stop": str(self.stop),
            "planned_eur": str(self.planned_eur),
            "tranche_eur": str(self.tranche_eur),
            "risk_budget_eur": str(self.risk_budget_eur),
            "worst_loss_eur": str(self.worst_loss_eur),
            "worst_loss_share": str(self.worst_loss_share),
            "capped_by": self.capped_by,
            "settings": dict(self.settings),
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "Plan":
        return cls(
            size=str(data["size"]),
            first_entry=Decimal(data["first_entry"]),
            levels=tuple(Decimal(level) for level in data["levels"]),
            stop=Decimal(data["stop"]),
            planned_eur=Decimal(data["planned_eur"]),
            tranche_eur=Decimal(data["tranche_eur"]),
            risk_budget_eur=Decimal(data["risk_budget_eur"]),
            worst_loss_eur=Decimal(data["worst_loss_eur"]),
            worst_loss_share=Decimal(data["worst_loss_share"]),
            capped_by=str(data["capped_by"]),
            settings=dict(data.get("settings", {})),
        )


def risk_budget(capital_eur: Number, risk_per_trade: Number, size: str, p: PlanParams) -> Decimal:
    """What a position may lose at its stop: the module's risk per trade for a full-size
    position, the half-size share of it for a half-size one."""
    if size not in SIZES:
        raise ValueError(f"a position's size is full or half, not {size!r}")
    share = dec(p.half_size) if size == "half" else Decimal(1)
    return dec(capital_eur) * dec(risk_per_trade) * share


def make_plan(
    first_entry: Number,
    *,
    capital_eur: Number,
    risk_per_trade: Number,
    sleeve_budget_eur: Number,
    p: PlanParams,
    size: str = "full",
) -> Plan:
    """The plan of a position whose first tranche is bought at ``first_entry``."""
    entry = dec(first_entry)
    if entry <= 0:
        raise ValueError("the first entry price must be above zero")
    budget = risk_budget(capital_eur, risk_per_trade, size, p)
    share = worst_case_share(p.tranches, p.stop)
    by_risk = budget / share
    by_budget = dec(sleeve_budget_eur) / p.max_positions
    planned = cents_down(max(Decimal(0), min(by_risk, by_budget)))
    return Plan(
        size=size,
        first_entry=entry,
        levels=tuple(dec(f) * entry for f in p.tranches),
        stop=dec(p.stop) * entry,
        planned_eur=planned,
        tranche_eur=cents_down(planned / len(p.tranches)),
        risk_budget_eur=budget,
        worst_loss_eur=planned * share,
        worst_loss_share=share,
        capped_by="risk" if by_risk <= by_budget else "budget",
        settings={
            "capital_eur": float(dec(capital_eur)),
            "risk_per_trade": float(dec(risk_per_trade)),
            "sleeve_budget_eur": float(dec(sleeve_budget_eur)),
            "max_positions": p.max_positions,
            "tranches": [float(f) for f in p.tranches],
            "stop": p.stop,
            "half_size": p.half_size,
            "size_tolerance": p.size_tolerance,
        },
    )


def loss_at_stop(fills: Iterable[tuple[Number, Number]], stop: Number) -> Decimal:
    """What a position loses in EUR when it is sold at the stop. ``fills``: (EUR paid, price
    paid) per buy; the exchange rate is taken as unchanged."""
    level = dec(stop)
    return sum((dec(eur) * (Decimal(1) - level / dec(price)) for eur, price in fills), Decimal(0))


def level_on(level_today: Number, later_split_ratios: Iterable[Number]) -> Decimal:
    """A level of today's plan on the price basis of an earlier day: multiplied by the ratio of
    every split that came after that day (the plan divides by them as they happen)."""
    out = dec(level_today)
    for ratio in later_split_ratios:
        out *= dec(ratio)
    return out


def within(price: Number, level: Number) -> bool:
    """Is ``price`` at or under ``level``? Compared as exact decimals."""
    return dec(price) <= dec(level)
