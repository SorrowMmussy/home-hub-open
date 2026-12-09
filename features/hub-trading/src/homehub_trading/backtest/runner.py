"""Backtest suites: run sleeves, combine them, write JSON results and markdown tables.

Results go to ``<data dir>/backtests/`` (never committed). Same inputs give the same output
(nothing random, no clock in the numbers; ``created_at`` is metadata only).
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from homehub_trading.backtest.engine import BacktestData, SleeveRun, run_sleeve, with_slippage
from homehub_trading.backtest.metrics import CurveStats, curve_stats, split_index
from homehub_trading.backtest.sources import PROXY_A, FactorCurve, factor_curve
from homehub_trading.data.proxies import PROXIES, ProxyData
from homehub_trading.desk import Params
from homehub_trading.settings import SignalsSettings
from homehub_trading.signals.hunter import HunterParams
from homehub_trading.signals.types import SLEEVE_NAMES, Sleeve

# Assumed yearly costs of holding the academic factor portfolios as real portfolios.
FACTOR_COSTS = {"QUAL_HI": 0.003, "MOM_HI": 0.012, "MAGIC_HI": 0.004}


@dataclass
class CurveRow:
    name: str
    days: list[date]
    equity: list[float]
    note: str = ""
    full: CurveStats | None = None
    is_: CurveStats | None = None
    oos: CurveStats | None = None

    def __post_init__(self) -> None:
        k = split_index(self.days)
        self.full = curve_stats(self.days, self.equity)
        self.is_ = curve_stats(self.days[: k + 1], self.equity[: k + 1])
        self.oos = curve_stats(self.days[k:], self.equity[k:])


@dataclass
class Suite:
    title: str
    label: str
    start: date
    end: date
    runs: list[SleeveRun] = field(default_factory=list)
    curves: list[CurveRow] = field(default_factory=list)
    sensitivity: list[tuple[str, float, CurveStats | None]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)


def _month_ends(days: Sequence[date], equity: Sequence[float]) -> dict[tuple[int, int], float]:
    out: dict[tuple[int, int], float] = {}
    for d, e in zip(days, equity, strict=True):
        out[(d.year, d.month)] = e
    return out


def combine(
    name: str, parts: Sequence[tuple[Sequence[date], Sequence[float]]], note: str = ""
) -> CurveRow:
    """Sum of sleeve curves on their common month ends (sleeves are never rebalanced)."""
    monthly = [_month_ends(d, e) for d, e in parts]
    keys = sorted(set.intersection(*(set(m) for m in monthly)))
    days = [date(y, m, 28) for y, m in keys]
    equity = [sum(m[k] for m in monthly) for k in keys]
    return CurveRow(name, days, equity, note)


def _scaled(
    days: Sequence[date], equity: Sequence[float], total: float
) -> tuple[list[date], list[float]]:
    base = equity[0]
    return list(days), [total * e / base for e in equity]


def proxy_suite(proxies: ProxyData, settings: SignalsSettings, start: date, end: date) -> Suite:
    """Sleeve A and the RSI(2) setup rule by rule on index proxies; B, C, C-alt as factors."""
    from homehub_trading.backtest.sources import proxy_hunter, proxy_sleeve_a

    suite = Suite("Backtest v1 on index proxies", "PROXY", start, end)
    a_data = proxy_sleeve_a(proxies)
    a_runs = {}
    for tf in (False, True):
        params = Params(a=replace(PROXY_A, trend_filter=tf, leverage=settings.a_leverage))
        run = run_sleeve(a_data, "A", settings, params, start, end, strict=True)
        run.notes.append("trend filter on" if tf else "trend filter off")
        suite.runs.append(run)
        a_runs[tf] = run
    for slip in (0.0, 0.0005, 0.001):
        s2 = with_slippage(settings, slip)
        r = run_sleeve(a_data, "A", s2, Params(a=PROXY_A), start, end)
        suite.sensitivity.append((f"A, slippage {slip * 100:.2f}%", slip, r.full.stats))
    oh_data = proxy_hunter(proxies)
    oh_params = Params(oh=HunterParams(setups=("rsi2",)))
    oh = run_sleeve(oh_data, "OH", settings, oh_params, start, end, strict=True)
    oh.notes.append("setup 2 (RSI(2)) only, on the US market index")
    suite.runs.append(oh)
    for slip in (0.0, 0.0005, 0.001):
        r = run_sleeve(oh_data, "OH", with_slippage(settings, slip), oh_params, start, end)
        suite.sensitivity.append((f"OH RSI(2), slippage {slip * 100:.2f}%", slip, r.full.stats))
    curves: dict[str, FactorCurve] = {}
    factors: tuple[tuple[str, Sleeve, bool], ...] = (
        ("QUAL_HI", "B", False),
        ("MOM_HI", "C", False),
        ("MOM_HI", "C", True),
        ("MAGIC_HI", "C_ALT", False),
    )
    for sym, sleeve, tf in factors:
        fc = factor_curve(
            proxies,
            sym,
            settings.budget(sleeve),
            start,
            end,
            FACTOR_COSTS[sym],
            trend_filter=tf,
        )
        key = sym + ("+filter" if tf else "")
        curves[key] = fc
        suite.curves.append(
            CurveRow(f"{SLEEVE_NAMES[sleeve]} proxy: {PROXIES[sym]}", fc.days, fc.equity, fc.note)
        )
    mkt = proxies.series("US_MKT_M")
    mdays = [d for d in mkt.days if start <= d <= end]
    mkt_eq = [mkt.close[mkt.index_upto(d)] for d in mdays]
    a = a_runs[False]
    total = settings.capital_eur
    for label, ckey in (
        ("C = breakout proxy", "MOM_HI+filter"),
        ("C = magic formula proxy", "MAGIC_HI"),
    ):
        parts = [
            (a.days, a.equity),
            (curves["QUAL_HI"].days, curves["QUAL_HI"].equity),
            (curves[ckey].days, curves[ckey].equity),
            (oh.days, oh.equity),
        ]
        suite.curves.append(
            combine(
                f"Combined A, B, C and OH, {label}", parts, "sum of the sleeve curves, month ends"
            )
        )
    suite.curves.append(
        CurveRow("US market buy and hold (SPY proxy)", *_scaled(mdays, mkt_eq, total))
    )
    suite.meta = _meta(
        settings, {s: proxies.series(s) for s in ("US_MKT", "EXUS_MKT", "TBILL", "BOND7")}
    )
    return suite


def rule_suite(
    data: BacktestData,
    settings: SignalsSettings,
    sleeves: Sequence[Sleeve],
    start: date,
    end: date,
    title: str,
) -> Suite:
    """Every sleeve rule by rule on stock data (bar cache or synthetic), plus the combination."""
    suite = Suite(title, data.label, start, end)
    runs: dict[Sleeve, SleeveRun] = {}
    for sl in sleeves:
        run = run_sleeve(data, sl, settings, Params(), start, end, strict=True)
        suite.runs.append(run)
        runs[sl] = run
    for c in ("C", "C_ALT"):
        parts = [(runs[s].days, runs[s].equity) for s in ("A", "B", c, "OH") if s in runs]
        if len(parts) >= 2:
            suite.curves.append(combine(f"Combined, sleeve C = {SLEEVE_NAMES[c]}", parts))
    bench = data.series[data.benchmark]
    days = [d for d in bench.days if start <= d <= end]
    eq = [bench.close[bench.index_upto(d)] for d in days]
    if days:
        suite.curves.append(
            CurveRow(f"{data.benchmark} buy and hold", *_scaled(days, eq, settings.capital_eur))
        )
    suite.meta = _meta(settings, data.series)
    return suite


def _meta(settings: SignalsSettings, series: dict[str, Any]) -> dict[str, Any]:
    from homehub_trading import __version__

    h = hashlib.sha256()
    for sym in sorted(series):
        s = series[sym]
        h.update(
            f"{sym}:{len(s)}:{s.days[0] if len(s) else ''}:{s.close[-1] if len(s) else ''}".encode()
        )
    return {
        "code_version": __version__,
        "data_hash": h.hexdigest()[:16],
        "capital_eur": settings.capital_eur,
        "split": dict(settings.split),
        "oh_pct": settings.oh_pct,
        "costs": vars(settings.costs),
        "risk": {
            "risk_per_trade": settings.risk_per_trade,
            "daily_loss": settings.daily_loss,
            "weekly_loss": settings.weekly_loss,
            "kill_drawdown": settings.kill_drawdown,
        },
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


# --------------------------------------------------------------------------- output


def _pct(x: float | None, digits: int = 1) -> str:
    return "-" if x is None else f"{x * 100:.{digits}f}%"


def _stats_cells(st: CurveStats | None) -> list[str]:
    if st is None:
        return ["-"] * 5
    worst = f"{st.worst_year[0]} {_pct(st.worst_year[1], 0)}" if st.worst_year else "-"
    return [
        f"{st.start.year}-{st.end.year}",
        _pct(st.cagr),
        _pct(st.max_dd, 0),
        f"{st.sharpe:.2f}",
        worst,
    ]


def run_table(run: SleeveRun) -> str:
    ts = run.trade_stats
    head = (
        "| period | years | CAGR | max DD | Sharpe | worst year | benchmark CAGR | bench max DD |"
    )
    rows = [head, "|---|---|---|---|---|---|---|---|"]
    for name, p in (
        ("all", run.full),
        ("in-sample (first 70%)", run.is_),
        ("out-of-sample (last 30%)", run.oos),
    ):
        b = p.bench
        rows.append(
            "| "
            + " | ".join(
                [
                    name,
                    *_stats_cells(p.stats),
                    _pct(b.cagr if b else None),
                    _pct(b.max_dd if b else None, 0),
                ]
            )
            + " |"
        )
    pf = "inf" if ts.profit_factor == float("inf") else f"{ts.profit_factor:.2f}"
    extra = (
        f"Trades {ts.trades}, win rate {_pct(ts.win_rate, 0)}, profit factor {pf}, "
        f"avg R {ts.avg_r:.2f}"
        if ts.avg_r is not None
        else f"Trades {ts.trades}, win rate {_pct(ts.win_rate, 0)}, profit factor {pf}"
    )
    extra += f", fees EUR {ts.fees_eur:.0f}, time invested {_pct(run.exposure, 0)}"
    if ts.worst_r is not None:
        extra += f", worst trade {ts.worst_r:.2f}R (EUR {ts.worst_eur:.0f})"
    if run.strict_cagr is not None:
        extra += ". Without kill-switch resets (flat after the first halt): CAGR " + _pct(
            run.strict_cagr
        )
    return "\n".join(rows) + "\n\n" + extra + "."


def curve_table(rows: Sequence[CurveRow]) -> str:
    out = [
        "| series | years | CAGR | max DD | Sharpe | worst year | OOS CAGR | OOS max DD |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        name = r.name + (f" ({r.note})" if r.note else "")
        out.append(
            "| "
            + " | ".join(
                [
                    name,
                    *_stats_cells(r.full),
                    _pct(r.oos.cagr if r.oos else None),
                    _pct(r.oos.max_dd if r.oos else None, 0),
                ]
            )
            + " |"
        )
    return "\n".join(out)


def suite_markdown(suite: Suite) -> str:
    parts = [f"## {suite.title} ({suite.label}, {suite.start} to {suite.end})"]
    for run in suite.runs:
        note = f" ({'; '.join(run.notes)})" if run.notes else ""
        parts.append(f"### {run.name}{note}\n\n{run_table(run)}")
        if run.warnings:
            parts.append("Warnings:\n" + "\n".join(f"- {w}" for w in run.warnings))
    if suite.curves:
        parts.append("### Factor proxies and combined portfolio\n\n" + curve_table(suite.curves))
    if suite.sensitivity:
        rows = ["| run | CAGR | max DD | Sharpe |", "|---|---|---|---|"]
        for name, _, st in suite.sensitivity:
            rows.append(
                f"| {name} | {_pct(st.cagr if st else None)} | "
                f"{_pct(st.max_dd if st else None, 0)} | {st.sharpe if st else 0:.2f} |"
            )
        parts.append("### Cost sensitivity\n\n" + "\n".join(rows))
    return "\n\n".join(parts) + "\n"


def suite_json(suite: Suite) -> dict[str, Any]:
    def stats(st: CurveStats | None) -> dict[str, Any] | None:
        return (
            None
            if st is None
            else {k: (v.isoformat() if isinstance(v, date) else v) for k, v in vars(st).items()}
        )

    def run_json(r: SleeveRun) -> dict[str, Any]:
        me = _month_ends(r.days, r.equity)
        return {
            "sleeve": r.sleeve,
            "label": r.label,
            "notes": r.notes,
            "params": r.params,
            "full": stats(r.full.stats),
            "in_sample": stats(r.is_.stats),
            "out_of_sample": stats(r.oos.stats),
            "benchmark": stats(r.full.bench),
            "trades": vars(r.trade_stats),
            "blocked": dict(r.blocked),
            "halts": [d.isoformat() for d in r.halts],
            "strict_cagr": r.strict_cagr,
            "warnings": r.warnings,
            "exposure": r.exposure,
            "equity_monthly": [[f"{y}-{m:02d}", round(v, 2)] for (y, m), v in sorted(me.items())],
            "trade_list": [{**vars(t), "day": t.day.isoformat()} for t in r.trades[-500:]],
        }

    return {
        "title": suite.title,
        "label": suite.label,
        "start": suite.start.isoformat(),
        "end": suite.end.isoformat(),
        "meta": suite.meta,
        "runs": [run_json(r) for r in suite.runs],
        "curves": [
            {"name": c.name, "note": c.note, "full": stats(c.full), "out_of_sample": stats(c.oos)}
            for c in suite.curves
        ],
        "sensitivity": [
            {"name": n, "slippage": s, "stats": stats(st)} for n, s, st in suite.sensitivity
        ],
    }


def save_suite(suite: Suite, folder: Path) -> tuple[Path, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{suite.label.lower()}-{suite.start.isoformat()}-{suite.end.isoformat()}"
    jpath, mpath = folder / f"{stem}.json", folder / f"{stem}.md"
    jpath.write_text(json.dumps(suite_json(suite), indent=1, default=str), encoding="utf-8")
    mpath.write_text(suite_markdown(suite), encoding="utf-8")
    return jpath, mpath
