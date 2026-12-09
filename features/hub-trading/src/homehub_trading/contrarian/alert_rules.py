"""Sleeve D's alert lines: the templates, the dedupe keys, priorities, quiet hours
and the daily cap. The templates are the contract: every line the module sends is built here.

- **One cause, one alert:** a key is ``kind:company:cause``; the outbox has it unique.
- **Quiet hours:** a line made between 22:00 and 07:00 local time waits for the morning,
  essential ones too (the owner trades by hand at the next open, so nothing is lost).
- **The cap:** at most six non-essential lines a day, and the module's total stays inside its
  own cap; what does not fit becomes one "... N more" line. Essential lines always go out.

Pure: no IO, no clock. The caller turns UTC into local time and back.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal

from homehub_trading.contrarian.sizing import Number, dec, shown

MINUS = "\u2212"
TIMES = "\u00d7"
DOT = " · "
SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£"}

# kind -> (priority, essential). A thesis check on a held company is (1, True): see `thesis_check`.
KINDS: dict[str, tuple[int, bool]] = {
    "stop": (0, True),
    "thesis_break": (0, True),
    "risk": (0, True),
    "sell_point": (1, True),
    "scanner": (1, True),
    "take_profit": (2, False),
    "near_target": (2, False),
    "position_large": (2, False),
    "target_changed": (3, False),
    "new_gem": (3, False),
    "buy_zone": (3, False),
    "tranche": (4, False),
    "thesis_check": (4, False),
    "digest": (5, False),
    "more": (9, False),
}
REMINDED = ("sell_point", "stop", "thesis_break")
UNUSUAL = "unusual move: check the price"
OFFLINE = "(while offline)"
_ACCESSION = re.compile(r" \(\d{10}-\d{2}-\d{6}\)")
_YEAR = re.compile(r"(?<=[A-Z][a-z]{2}) (?:19|20)\d{2}\b")


@dataclass(frozen=True)
class Draft:
    """An alert before it is stored."""

    key: str
    kind: str
    text: str
    priority: int
    essential: bool
    company_id: int | None = None


def key(kind: str, company_id: int | None, cause: object) -> str:
    """The dedupe key: the same cause never alerts twice."""
    return f"{kind}:{company_id or 0}:{cause}"


def draft(
    kind: str, text: str, cause: object, company_id: int | None = None, *, held: bool = False
) -> Draft:
    priority, essential = KINDS[kind]
    if kind == "thesis_check" and held:
        priority, essential = 1, True
    return Draft(key(kind, company_id, cause), kind, text, priority, essential, company_id)


# ------------------------------------------------------------------------------ words


def money(value: Number, currency: str = "USD") -> str:
    """A price or level: two decimals (four under 1), half up, with the currency's sign."""
    amount = dec(value)
    places = Decimal("0.0001") if abs(amount) < 1 else Decimal("0.01")
    text = f"{shown(amount) if places == Decimal('0.01') else amount.quantize(places):,}"
    return f"{SYMBOLS.get(currency, currency + ' ')}{text}"


def eur(value: Number, signed: bool = False) -> str:
    """Whole euros: ``€98``, ``+€212`` and, with a real minus sign, ``-€81``."""
    amount = dec(value)
    whole = abs(amount).quantize(Decimal(1), rounding="ROUND_HALF_UP")
    sign = (MINUS if amount < 0 else "+") if signed else (MINUS if amount < 0 else "")
    return f"{sign}€{whole:,}"


def pct(value: Number, signed: bool = False) -> str:
    """A whole percentage: ``25%``, ``+98%`` and, with a real minus sign, ``-41%``."""
    amount = (dec(value) * 100).quantize(Decimal(1), rounding="ROUND_HALF_UP")
    sign = (MINUS if amount < 0 else "+") if signed else (MINUS if amount < 0 else "")
    return f"{sign}{abs(amount)}%"


def pnl(pnl_pct: Number | None, pnl_eur: Number | None = None) -> str:
    if pnl_pct is None:
        return "P/L unknown"
    amount = f" ({eur(pnl_eur, signed=True)})" if pnl_eur is not None else ""
    return f"P/L {pct(pnl_pct, signed=True)}{amount}"


def short_reason(reason: str) -> str:
    """A valuation version's reason for an alert line: without the accession number and the
    year ("10-Q to 30 Sep: EPS base 4.67 → 4.91")."""
    return _YEAR.sub("", _ACCESSION.sub("", reason))


def with_notes(text: str, *, unusual: bool = False, offline: bool = False) -> str:
    """The marks an alert carries: an unusual move (check the price), found while offline."""
    if unusual:
        text += DOT + UNUSUAL
    if offline:
        text += " " + OFFLINE
    return text


# -------------------------------------------------------------------------- templates


def stop(
    symbol: str,
    price: Number,
    level: Number,
    pnl_pct: Number | None,
    pnl_eur: Number | None,
    currency: str = "USD",
) -> str:
    return (
        f"\U0001f534 STOP {symbol} {money(price, currency)} ≤ {money(level, currency)}"
        f"{DOT}{pnl(pnl_pct, pnl_eur)}{DOT}exit due"
    )


def thesis_break(symbol: str, why: str) -> str:
    return f"\U0001f534 THESIS BREAK {symbol}{DOT}{why}{DOT}sell"


def risk_paused(drawdown: Number) -> str:
    return f"⚠️ RISK sleeve D paused: down {pct(drawdown)} from its peak"


def risk_outside_plan(symbol: str, rule: str, reason: str) -> str:
    return f"⚠️ RISK {symbol} buy outside plan: {rule} ({reason})"


def sell_point(
    symbol: str,
    price: Number,
    level: Number,
    pnl_pct: Number | None,
    pnl_eur: Number | None,
    currency: str = "USD",
) -> str:
    return (
        f"\U0001f534 SELL POINT {symbol} {money(price, currency)} ≥ {money(level, currency)}"
        f"{DOT}{pnl(pnl_pct, pnl_eur)}{DOT}fair value reached"
    )


def thesis_check(
    symbol: str,
    label: str,
    proposal: tuple[Number, Number, Number] | None = None,
    currency: str = "USD",
) -> str:
    """``proposal``: (the discount, the sell point now, the proposed one), for a held company."""
    text = f"\U0001f50e THESIS CHECK {symbol}{DOT}{label}"
    if proposal is not None:
        discount, now, proposed = proposal
        text += (
            f"{DOT}proposal: sell point {MINUS}{pct(discount)} "
            f"({money(now, currency)} → {money(proposed, currency)})"
        )
    return text


def take_profit(symbol: str, words: str, level: Number, currency: str = "USD") -> str:
    return f"\U0001f7e1 TAKE-PROFIT CHECK {symbol} {words} {money(level, currency)}"


def near_target(
    symbol: str, price: Number, sell: Number, pnl_pct: Number | None, currency: str = "USD"
) -> str:
    to_go = dec(sell) / dec(price) - 1
    return (
        f"\U0001f7e1 NEAR TARGET {symbol} {money(price, currency)}{DOT}sell point "
        f"{money(sell, currency)} ({pct(to_go)} to go){DOT}{pnl(pnl_pct)}"
    )


def position_large(symbol: str, weight: Number, limit: Number) -> str:
    return (
        f"\U0001f7e1 LARGE POSITION {symbol} {pct(weight)} of the sleeve "
        f"(limit {pct(limit)}){DOT}trim?"
    )


def target_changed(
    symbol: str, old: Number, new: Number, reason: str, currency: str = "USD"
) -> str:
    return (
        f"\U0001f3af TARGET {symbol} {money(old, currency)} → {money(new, currency)}"
        f"{DOT}{short_reason(reason)}"
    )


def the_fall(
    drawdown: float | None,
    old_price_year: int | None,
    since_start: bool,
    revenue_multiple: float | None,
) -> str:
    """ "down 62%, back to its 2019 price, revenue 2.4x" from what is known."""
    parts = []
    if drawdown is not None:
        parts.append(f"down {pct(drawdown)}")
    if old_price_year is not None:
        parts.append(
            f"under every price since {old_price_year}"
            if since_start
            else f"back to its {old_price_year} price"
        )
        if revenue_multiple:
            parts.append(f"revenue {revenue_multiple:.1f}{TIMES}")
    return ", ".join(parts)


def plan_words(
    tranches: int, tranche_eur: Number, stop_level: Number, currency: str = "USD"
) -> str:
    return f"plan {tranches} {TIMES} {eur(tranche_eur)}, stop {money(stop_level, currency)}"


def buy_ending(plan: str = "", denied_rule: str = "", screen_fails: Sequence[str] = ()) -> str:
    """How a gem or buy-zone line ends: the plan, or "no buy: RULE" when the risk layer
    denies it; a watched company whose screen fails says so first."""
    parts = []
    if screen_fails:
        parts.append("Screen fails: " + ", ".join(screen_fails))
    if denied_rule:
        parts.append(f"no buy: {denied_rule}")
    elif plan:
        parts.append(plan)
    return "".join(DOT + part for part in parts)


def new_gem(
    symbol: str,
    price: Number,
    buy: Number,
    sell: Number | None,
    fall: str = "",
    ending: str = "",
    currency: str = "USD",
) -> str:
    text = f"\U0001f7e2 GEM {symbol} {money(price, currency)}{DOT}buy ≤ {money(buy, currency)}"
    if sell is not None:
        upside = dec(sell) / dec(price) - 1
        text += f"{DOT}sell point {money(sell, currency)} ({pct(upside, signed=True)})"
    if fall:
        text += DOT + fall
    return text + ending


def buy_zone(
    symbol: str,
    price: Number,
    buy: Number,
    sell: Number | None,
    again: bool = False,
    ending: str = "",
    currency: str = "USD",
) -> str:
    text = (
        f"\U0001f7e2 BUY ZONE {'again ' if again else ''}{symbol} "
        f"{money(price, currency)} ≤ {money(buy, currency)}"
    )
    if sell is not None:
        text += f"{DOT}sell point {money(sell, currency)}"
    return text + ending


def tranche(
    symbol: str, number: int, price: Number, level: Number, size_eur: Number, currency: str = "USD"
) -> str:
    return (
        f"\u2795 TRANCHE {number} open {symbol} {money(price, currency)} ≤ "
        f"{money(level, currency)}{DOT}thesis gate passed{DOT}{eur(size_eur)}"
    )


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def digest_line(
    week: int,
    new_gems: int,
    dropped: int,
    held: int,
    near_target_count: int,
    cash_weight: Number | None,
    gauge_value: float | None,
    cash_is_fine: bool,
) -> str:
    text = (
        f"\U0001f5d3 Contrarian week {week}: {_count(new_gems, 'new gem')}, {dropped} dropped, "
        f"{held} held"
    )
    if near_target_count:
        text += f" ({near_target_count} near target)"
    if cash_weight is not None:
        text += f", cash {pct(cash_weight)}"
    if gauge_value is not None:
        text += f"{DOT}Shiller P/E {gauge_value:.1f}" + (": cash is fine" if cash_is_fine else "")
    return text


def scanner(what: str, why: str = "") -> str:
    return f"⚙️ Contrarian scanner: {what}" + (f" ({why})" if why else "")


def more(n: int) -> str:
    return f"… {n} more: see Contrarian"


def reminder(text: str, number: int, of: int) -> str:
    return f"{text}{DOT}reminder {number} of {of}"


# ------------------------------------------------------------------------ quiet hours


def in_quiet_hours(local: datetime, start: tuple[int, int], end: tuple[int, int]) -> bool:
    """Is the local time inside the quiet window (which may run over midnight)?"""
    now, first, last = local.time(), time(*start), time(*end)
    if first == last:
        return False
    if first < last:
        return first <= now < last
    return now >= first or now < last


def send_time(local: datetime, start: tuple[int, int], end: tuple[int, int]) -> datetime:
    """The first local time a line made at ``local`` may go out: at once outside the quiet
    window, else when it ends (07:00 the next morning for a line made at 23:30)."""
    if not in_quiet_hours(local, start, end):
        return local
    morning = datetime.combine(local.date(), time(*end))
    return morning if morning > local else morning + timedelta(days=1)


# ---------------------------------------------------------------------------- the cap


@dataclass(frozen=True)
class Line:
    """A due line as the cap sees it."""

    id: int
    priority: int
    essential: bool
    created_at: datetime


@dataclass(frozen=True)
class Batch:
    send: tuple[int, ...]  # ids, in the order they go out
    hold: tuple[int, ...]  # ids that do not fit today: folded into the "more" line
    more: int  # how many the "… N more" line stands for (0 = no such line)


def cap_batch(
    due: Sequence[Line],
    *,
    sent_plain: int,
    sent_module: int,
    cap: int,
    module_cap: int,
    more_sent: bool,
) -> Batch:
    """What goes out now. ``sent_plain``: non-essential contrarian lines sent today (today's
    "… N more" line among them); ``sent_module``: every line the module sent today, both
    outboxes; ``more_sent``: today's "… N more" line went out already.

    Essential lines always go. The others go in priority order while there is room under both
    caps; when they do not all fit, the last free place is for the one line that says how many
    were left out (once a day). The "more" line takes a place of the cap like any other: with
    no place left it is not sent, and what does not fit stays in the app.
    """
    ordered = sorted(due, key=lambda a: (a.priority, a.created_at, a.id))
    must = [a for a in ordered if a.essential]
    rest = [a for a in ordered if not a.essential]
    room = max(0, min(cap - sent_plain, module_cap - sent_module - len(must)))
    if len(rest) <= room:
        return Batch(tuple(a.id for a in ordered), (), 0)
    if room == 0:
        more_sent = True  # no place for the "more" line either
    keep = rest[:room] if more_sent else rest[: room - 1]
    held = rest[len(keep) :]
    order = sorted([*must, *keep], key=lambda a: (a.priority, a.created_at, a.id))
    return Batch(
        tuple(a.id for a in order), tuple(a.id for a in held), 0 if more_sent else len(held)
    )
