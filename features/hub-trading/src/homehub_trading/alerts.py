"""Alerts: one-line messages in an outbox (JSONL), sent later by ``alerts send``.

The module holds no Telegram token. ``alerts send`` pipes each unsent line, on stdin, to the
command in ``HUB_TRADING_ALERT_CMD`` (a script of yours that sends one message; it has the
token). Dedupe: one line per key (day, sleeve, symbol, action). At most
``HUB_TRADING_MAX_ALERTS_DAY`` (10) lines a day: risk first, then sells and trims, then the
summary, then buys; what does not fit is folded into one "N more" line. Risk lines, sells,
trims and stops are never held back by the cap.
"""

import json
import shlex
import subprocess
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from homehub_trading.desk import Outcome
from homehub_trading.ledger import Event, Ledger, Trade
from homehub_trading.signals.types import SLEEVE_NAMES, Action, Sleeve

PRIORITY = {
    "risk": 0,
    "sell": 1,
    "trim": 2,
    "stop": 1,
    "target": 2,
    "summary": 3,
    "scorecard": 3,
    "buy": 4,
    "review": 5,
    "info": 6,
}
KEEP_DAYS = 3  # unsent lines older than this are dropped as stale
ESSENTIAL = frozenset({"risk", "sell", "trim", "stop", "target"})  # never held back by the cap
SYM = {"USD": "$", "EUR": "€", "GBP": "£"}
MINUS = "\u2212"  # the alert lines use a real minus sign


@dataclass(frozen=True)
class Alert:
    key: str
    day: str
    kind: str
    text: str
    priority: int
    created_at: str


def _money(v: float, cur: str = "USD") -> str:
    s = SYM.get(cur, cur + " ")
    return f"{s}{v:,.0f}" if abs(v) >= 1000 else f"{s}{v:,.2f}"


def _eur(v: float, signed: bool = False) -> str:
    sign = ("+" if v >= 0 else MINUS) if signed else ("" if v >= 0 else MINUS)
    return f"{sign}€{abs(v):,.0f}"


def format_outcome(o: Outcome) -> tuple[str, str] | None:
    """(kind, text) for an allowed signal worth telling the owner; ``None`` for the rest."""
    s, d = o.signal, o.decision
    if not d.allowed or s.action == Action.HOLD:
        return None
    cur = s.currency
    sym = (
        s.symbol if s.signal_symbol in ("", s.symbol) else f"{s.symbol} (signal {s.signal_symbol})"
    )
    why = "; ".join(s.reason[:2])
    if s.action == Action.BUY:
        parts = [f"🟢 BUY {sym} ~{_money(s.price, cur)}"]
        if s.stop:
            drop = (1 - s.stop / s.price) * 100
            parts.append(f"stop {_money(s.stop, cur)} ({MINUS}{drop:.0f}%)")
        if s.target:
            parts.append(f"target {_money(s.target, cur)}")
        parts.append(f"size {_eur(s.size_eur)}")
        parts.append(why)
        return "buy", " | ".join(parts)
    if s.action == Action.REVIEW:
        return "review", f"🔎 REVIEW {sym} ~{_money(s.price, cur)} | {why}"
    icon, word = ("🔴", "SELL") if s.action == Action.SELL else ("🟡", "TRIM")
    share = "" if s.action == Action.SELL else f" {s.fraction * 100:.0f}%"
    return word.lower(), f"{icon} {word}{share} {sym} ~{_money(s.price, cur)} | {why}"


def format_event(e: Event, trade: Trade | None = None) -> tuple[str, str] | None:
    if e.kind == "risk":
        return "risk", f"⚠️ RISK: sleeve {e.sleeve} paused ({e.text})"
    if e.kind in ("stop", "target"):
        pnl = e.data.get("pnl", 0.0)
        r = e.data.get("r")
        rtxt = f" ({r:+.1f}R)" if r is not None and r == r else ""
        icon, word = ("🔴", "SELL") if e.kind == "stop" else ("🟡", "TRIM 50%")
        return e.kind, (
            f"{icon} {word} {e.symbol} ~{_money(e.data.get('price', 0.0))} | "
            f"{e.text} | P&L {_eur(pnl, True)}{rtxt}"
        )
    if e.kind == "fill" and e.text in ("SELL", "TRIM"):
        pnl = e.data.get("pnl", 0.0)
        return "info", (
            f"✅ paper {e.text} {e.symbol} filled ~{_money(e.data.get('price', 0.0))}"
            f" | P&L {_eur(pnl, True)}"
        )
    return None


class Outbox:
    def __init__(self, folder: Path, max_per_day: int = 10) -> None:
        self.folder = folder
        self.path = folder / "outbox.jsonl"
        self.sent_path = folder / "sent.jsonl"
        self.max_per_day = max_per_day

    def _read(self, path: Path) -> list[dict[str, object]]:
        if not path.is_file():
            return []
        out = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out

    def alerts(self) -> list[Alert]:
        return [Alert(**a) for a in self._read(self.path)]  # type: ignore[arg-type]

    def sent(self) -> dict[str, dict[str, object]]:
        return {str(r["key"]): r for r in self._read(self.sent_path)}

    def add(
        self, day: date, kind: str, text: str, key: str | None = None, now: datetime | None = None
    ) -> bool:
        """Append unless the key is already there. Returns True when it was added."""
        key = key or f"{day.isoformat()}|{kind}|{text}"
        if any(a.key == key for a in self.alerts()):
            return False
        alert = Alert(
            key,
            day.isoformat(),
            kind,
            text[:900],
            PRIORITY.get(kind, 6),
            (now or datetime.now(UTC)).isoformat(timespec="seconds"),
        )
        self.folder.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(alert), ensure_ascii=False) + "\n")
        return True

    def _mark(self, rows: Iterable[tuple[str, str, str]]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        with self.sent_path.open("a", encoding="utf-8") as f:
            for key, status, when in rows:
                f.write(json.dumps({"key": key, "status": status, "at": when}) + "\n")

    def pending(self, today: date) -> list[Alert]:
        sent = self.sent()
        fresh = today - timedelta(days=KEEP_DAYS)
        return sorted(
            (a for a in self.alerts() if a.key not in sent and date.fromisoformat(a.day) > fresh),
            key=lambda a: (a.priority, a.created_at, a.key),
        )

    def sent_today(self, today: date) -> int:
        return sum(
            1
            for r in self.sent().values()
            if r.get("status") == "sent" and str(r.get("at", ""))[:10] == today.isoformat()
        )

    def sent_between(self, start: datetime, end: datetime) -> int:
        """Lines sent from ``start`` up to ``end`` (naive UTC). Sleeve D's sender counts this
        outbox over its own day, the local day of ``HUB_TRADING_TZ``."""
        n = 0
        for r in self.sent().values():
            try:
                at = datetime.fromisoformat(str(r.get("at", "")))
            except ValueError:
                continue
            at = at.astimezone(UTC).replace(tzinfo=None) if at.tzinfo else at
            n += r.get("status") == "sent" and start <= at < end
        return n

    def send(
        self,
        command: str,
        today: date,
        dry_run: bool = False,
        runner: object = None,
        other_sent: int = 0,
    ) -> list[tuple[Alert, str]]:
        """Send what is pending within today's quota. Returns (alert, status) pairs.

        Risk lines, sells, trims and stops always go out, even over the daily cap (they protect
        money). Over the cap, buys and the rest are dropped and one "N more" line per day says
        so. Failed sends stay pending and are retried by the next run. ``other_sent``: the
        lines sleeve D's own outbox sent today; the module's daily cap is shared.
        """
        todo = self.pending(today)
        quota = max(0, self.max_per_day - self.sent_today(today) - max(0, other_sent))
        must = [a for a in todo if a.kind in ESSENTIAL]
        rest_all = [a for a in todo if a.kind not in ESSENTIAL]
        room = max(0, quota - len(must))
        if len(rest_all) > room:
            keep, rest = rest_all[: max(0, room - 1)], rest_all[max(0, room - 1) :]
        else:
            keep, rest = rest_all, []
        out: list[tuple[Alert, str]] = []
        now = datetime.now(UTC).isoformat(timespec="seconds")
        run = runner if callable(runner) else run_command
        marks: list[tuple[str, str, str]] = []
        batch = [*must, *keep]
        more_key = f"{today.isoformat()}|more"
        if rest and room and more_key not in self.sent():  # the "more" line takes a place
            batch.append(
                Alert(
                    more_key,
                    today.isoformat(),
                    "info",
                    f"… {len(rest)} more alerts today: see `paper status`",
                    9,
                    now,
                )
            )
        for a in batch:
            if dry_run or not command:
                out.append((a, "printed"))
                continue
            ok = run(command, a.text)
            out.append((a, "sent" if ok else "failed"))
            if ok:
                marks.append((a.key, "sent", now))
        if not dry_run and command:
            marks += [(a.key, "suppressed", now) for a in rest]
            self._mark(marks)
        return out


def run_command(command: str, text: str) -> bool:
    """Pipe one alert line, on stdin, to the owner's alert command. True when it took it."""
    argv = [str(Path(p).expanduser()) if p.startswith("~") else p for p in shlex.split(command)]
    try:
        # the owner's own command from settings, no shell; the alert text goes on stdin
        r = subprocess.run(  # noqa: S603
            argv, input=text.encode(), timeout=60, check=False, capture_output=True
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


# ------------------------------------------------------------------ summaries


def daily_summary(ledger: Ledger, day: date, capital: float, blocked_today: int) -> str:
    total = ledger.total_equity()
    prev = ledger.day_start_eur or total
    lines = [
        f"📊 Paper desk {day}: {_eur(total)} ({(total / prev - 1) * 100:+.1f}% day, "
        f"{(total / capital - 1) * 100:+.1f}% since start)"
    ]
    parts = []
    for s, b in ledger.books.items():
        pos = ", ".join(sorted(b.positions)) if len(b.positions) <= 3 else f"{len(b.positions)} pos"
        flag = " PAUSED" if b.paused else ""
        parts.append(f"{s} {_eur(b.equity_eur)}{flag} [{pos or 'cash'}]")
    lines.append(" | ".join(parts))
    trades = [t for t in ledger.trades if t.day == day]
    lines.append(
        f"trades today {len(trades)}, blocked by risk {blocked_today}, "
        f"orders waiting {len(ledger.pending)}"
    )
    return "\n".join(lines)


def weekly_scorecard(ledger: Ledger, day: date, bench_return: Mapping[str, float]) -> str:
    """Per sleeve: closed trades, win rate, P&L since start, vs the benchmark since start."""
    lines = [f"🗓 Week to {day}: scorecard"]
    for s, b in ledger.books.items():
        closed = [t for t in ledger.trades if t.sleeve == s and t.pnl_eur is not None]
        wins = sum(1 for t in closed if (t.pnl_eur or 0) > 0)
        week = [t for t in closed if (day - t.day).days < 7]
        pnl = b.equity_eur - b.budget_eur
        ret = pnl / b.budget_eur if b.budget_eur else 0.0
        bench = bench_return.get("since_start")
        vs = f", SPY {bench * 100:+.1f}%" if bench is not None else ""
        wr = f"{wins / len(closed) * 100:.0f}%" if closed else "-"
        lines.append(
            f"{SLEEVE_NAMES[s]}: {len(closed)} trades ({len(week)} this week), "
            f"win {wr}, P&L {_eur(pnl, True)} ({ret * 100:+.1f}%{vs})"
        )
    return "\n".join(lines)


def alert_outcomes(outbox: Outbox, day: date, outcomes: Sequence[Outcome]) -> int:
    n = 0
    for o in outcomes:
        f = format_outcome(o)
        if f is None:
            continue
        kind, text = f
        s = o.signal
        n += outbox.add(day, kind, text, key=f"{day}|{s.sleeve}|{s.symbol}|{s.action.value}")
    return n


def alert_events(outbox: Outbox, events: Sequence[Event], since: date | None) -> int:
    n = 0
    for e in events:
        if since is not None and e.day <= since:
            continue
        f = format_event(e)
        if f is None:
            continue
        kind, text = f
        n += outbox.add(e.day, kind, text, key=f"{e.day}|{e.kind}|{e.sleeve}|{e.symbol}|{e.text}")
    return n


def sleeve_paused_text(sleeve: Sleeve) -> str:
    return f"reset after review: python -m homehub_trading risk reset {sleeve}"
