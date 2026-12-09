"""The weekly digest: what the Scanner dialog shows on Saturday and its one line.

:func:`build` turns plain facts (this week's lists and last week's digest) into the stored
body: new gems, names that dropped out and why, every holding, open thesis checks and
proposals, rank changes in the top 20, the research pick and the gauge. (The scanner's week,
runs and requests, is read from the run log when the digest is shown.)

Pure: no IO, no clock. The job collects the facts and stores the result.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from homehub_trading.contrarian.alert_rules import digest_line

TOP = 20


@dataclass(frozen=True)
class Listed:
    """A company on the scanner's list this week."""

    symbol: str
    name: str = ""
    tier: str | None = None
    rank: int | None = None
    price: float | None = None
    buy_price: float | None = None
    sell_point: float | None = None
    failed_hard: tuple[str, ...] = ()  # the hard criteria it fails now
    opened: bool = False  # the owner has opened its page
    tracked: bool = False


@dataclass(frozen=True)
class Facts:
    iso_week: str  # "2026-W48"
    listed: Sequence[Listed] = ()
    holdings: Sequence[Mapping[str, Any]] = ()  # symbol, weight, pnl_pct, to_sell_pct, stage
    checks: Sequence[Mapping[str, Any]] = ()  # open thesis checks: symbol, tag, severity, label
    proposals: Sequence[Mapping[str, Any]] = ()  # open proposals: symbol, kind, values
    cash_weight: float | None = None
    gauge: Mapping[str, Any] | None = None  # value, regime, cash_is_fine, line
    previous: Mapping[str, Any] | None = None  # last week's body


def _why_dropped(now: Listed | None) -> str:
    if now is None:
        return "no longer scanned"
    if now.failed_hard:
        return "screen fails: " + ", ".join(now.failed_hard)
    if now.tier in ("near", "on_sale"):
        return "price above the buy price"
    return "left the screen"


def rank_changes(
    now: Sequence[str], before: Sequence[str]
) -> tuple[list[dict[str, Any]], list[str]]:
    """(entries of this week's top list whose place changed or that are new, names that left)."""
    was = {symbol: n for n, symbol in enumerate(before, start=1)}
    moved = [
        {"symbol": symbol, "rank": n, "was": was.get(symbol)}
        for n, symbol in enumerate(now, start=1)
        if was.get(symbol) != n
    ]
    return moved, [symbol for symbol in before if symbol not in set(now)]


def research_pick(listed: Sequence[Listed]) -> Listed | None:
    """The best-ranked candidate the owner has not opened yet (one company a week)."""
    order = {"gem": 0, "near": 1, "on_sale": 2}
    unopened = [x for x in listed if x.tier in order and not x.opened]
    return min(
        unopened, key=lambda x: (order[x.tier or ""], x.rank or 10**9, x.symbol), default=None
    )


def build(f: Facts) -> tuple[dict[str, Any], str]:
    """(the digest's body, its one alert line)."""
    by_symbol = {x.symbol: x for x in f.listed}
    gems = sorted((x for x in f.listed if x.tier == "gem"), key=lambda x: x.rank or 10**9)
    ranked = sorted(
        (x for x in f.listed if x.tier in ("gem", "near", "on_sale")),
        key=lambda x: ({"gem": 0, "near": 1, "on_sale": 2}[x.tier or ""], x.rank or 10**9),
    )
    top = [x.symbol for x in ranked[:TOP]]
    previous = f.previous or {}
    gems_before = list(previous.get("gems", []))
    new_gems = [x for x in gems if x.symbol not in gems_before]
    now_gems = {x.symbol for x in gems}
    dropped = [
        {"symbol": symbol, "why": _why_dropped(by_symbol.get(symbol))}
        for symbol in gems_before
        if symbol not in now_gems
    ]
    moved, left = rank_changes(top, list(previous.get("top", [])))
    pick = research_pick(f.listed)
    near_target = sum(1 for h in f.holdings if h.get("stage") == "near_target")
    week = int(f.iso_week.rsplit("W", 1)[-1])
    gauge = dict(f.gauge) if f.gauge else None
    body: dict[str, Any] = {
        "iso_week": f.iso_week,
        "gems": [x.symbol for x in gems],
        "top": top,
        "new_gems": [
            {
                "symbol": x.symbol,
                "name": x.name,
                "price": x.price,
                "buy_price": x.buy_price,
                "sell_point": x.sell_point,
            }
            for x in new_gems
        ],
        "dropped": dropped,
        "holdings": [dict(h) for h in f.holdings],
        "checks": [dict(c) for c in f.checks],
        "proposals": [dict(p) for p in f.proposals],
        "rank_changes": {"moved": moved, "left": left},
        "research_pick": None if pick is None else {"symbol": pick.symbol, "name": pick.name},
        "cash_weight": f.cash_weight,
        "gauge": gauge,
    }
    line = digest_line(
        week,
        len(new_gems),
        len(dropped),
        len(f.holdings),
        near_target,
        f.cash_weight,
        gauge.get("value") if gauge else None,
        bool(gauge and gauge.get("cash_is_fine")),
    )
    return body, line
