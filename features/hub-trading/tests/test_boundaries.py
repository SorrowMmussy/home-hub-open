"""Red lines, checked on the source: no order APIs, read-only IBKR, no LLM in decisions, and
sleeve D's pure engines import nothing that does IO."""

import ast
import re
from pathlib import Path

SRC = Path(__file__).parent.parent / "src" / "homehub_trading"

# ib_async / IB API calls that place, change or cancel orders or touch the account.
ORDER_APIS = (
    "placeOrder",
    "cancelOrder",
    "reqGlobalCancel",
    "whatIfOrder",
    "bracketOrder",
    "oneCancelsAll",
    "exerciseOptions",
    "MarketOrder",
    "LimitOrder",
    "StopOrder",
    "StopLimitOrder",
    "placeOrderAsync",
    "whatIfOrderAsync",
    "reqAccountUpdates",
    "replaceFA",
    "requestFA",
)
LLM_MODULES = (
    "anthropic",
    "openai",
    "langchain",
    "google.generativeai",
    "ollama",
    "litellm",
    "mistralai",
    "cohere",
    "transformers",
    "claude_agent_sdk",
)
# A model started as a process: the module never runs one (the optional research note pipes a
# bundle to a script outside the package).
LLM_PROCESS = re.compile(
    r"""(subprocess|Popen|os\.system|shutil\.which|run)\b[^\n]*["'](claude|ollama|llm|codex)\b"""
    r"""|\[\s*["'](claude|ollama|llm|codex)["']"""
)

CONTRARIAN = SRC / "contrarian"
# The pure files.
PURE_FILES = (
    "params",
    "facts",
    "band",
    "valuation",
    "screen",
    "technicals",
    "gauge",
    "sizing",
    "lifecycle",
    "matcher",
    "tags",
    "words",
    "alert_rules",
    "digest",
    "portfolio",
)
IO_FILES = (
    "models",
    "store",
    "universe",
    "filings",
    "prices",
    "fx",
    "sources",
    "jobs",
    "cli",
    "research",
    "api",
    "schemas",
    "net",
    "shiller",
    "book",
    "planner",
    "stages",
    "newsroom",
    "outbox",
    "actions",
    "health",
    "follow",
    "events",
    "views",
)
# What a pure file may import: the standard library's pure parts, other pure files and the
# module's data classes. Everything else (databases, HTTP, processes, files, clocks) is IO.
PURE_STDLIB = {
    "bisect",
    "collections",
    "collections.abc",
    "dataclasses",
    "datetime",
    "decimal",
    "hashlib",
    "itertools",
    "json",
    "math",
    "re",
    "statistics",
    "typing",
}
PURE_INTERNAL = {
    *(f"homehub_trading.contrarian.{name}" for name in PURE_FILES),
    "homehub_trading.data.bars",
    "homehub_trading.data.fundamentals",
    "homehub_trading.signals.indicators",
}
CLOCKS = re.compile(r"\b(datetime\.now|utcnow|date\.today|time\.time|monotonic)\b")


def sources() -> list[tuple[Path, str]]:
    return [(p, p.read_text(encoding="utf-8")) for p in sorted(SRC.rglob("*.py"))]


def test_no_order_api_is_referenced_anywhere_in_src() -> None:
    hits = [
        f"{p.relative_to(SRC)}: {name}"
        for p, text in sources()
        for name in ORDER_APIS
        if re.search(rf"\b{name}\b", text)
    ]
    assert hits == [], "order/account APIs must never appear in src/: " + ", ".join(hits)


def test_ibkr_connects_read_only() -> None:
    text = (SRC / "data" / "ibkr.py").read_text(encoding="utf-8")
    calls = re.findall(r"\.connect\(([^)]*)\)", text, flags=re.S)
    assert calls, "the provider must connect somewhere"
    assert all("readonly=True" in c for c in calls)
    assert "readonly=False" not in text


def test_no_llm_in_any_decision_path() -> None:
    pattern = re.compile(rf"^\s*(import|from)\s+({'|'.join(map(re.escape, LLM_MODULES))})\b", re.M)
    hits = [str(p.relative_to(SRC)) for p, text in sources() if pattern.search(text)]
    assert hits == []


def test_signal_engines_do_no_io() -> None:
    """Engines are pure: no network, files, clocks or randomness."""
    banned = re.compile(
        r"\b(httpx|requests|socket|open\(|datetime\.now|time\.time|random\b|"
        r"subprocess|sqlite3)"
    )
    for p in sorted((SRC / "signals").glob("*.py")):
        assert not banned.search(p.read_text(encoding="utf-8")), p.name


def test_the_order_and_llm_checks_cover_the_contrarian_package() -> None:
    covered = {p for p, _ in sources()}
    assert CONTRARIAN.is_dir() and {p for p in CONTRARIAN.glob("*.py")} <= covered
    assert len(list(CONTRARIAN.glob("*.py"))) >= 15


def test_no_model_is_started_as_a_process_anywhere_in_src() -> None:
    hits = [str(p.relative_to(SRC)) for p, text in sources() if LLM_PROCESS.search(text)]
    assert hits == []
    assert LLM_PROCESS.search('subprocess.run(["claude", "-p", prompt])')  # the check bites
    assert LLM_PROCESS.search("os.system('ollama run x')")
    assert not LLM_PROCESS.search("subprocess.run(shlex.split(alert_cmd), input=text)")


def imports_of(path: Path) -> set[str]:
    """Every module a file imports, at any depth (``from a.b import c`` counts as ``a.b``)."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path.name}: relative import"
            found.add(node.module or "")
    return found


def test_the_pure_contrarian_files_import_no_io_and_read_no_clock() -> None:
    present = [name for name in PURE_FILES if (CONTRARIAN / f"{name}.py").is_file()]
    assert {"params", "facts", "band", "valuation", "screen", "technicals", "gauge"} <= set(present)
    for name in present:
        path = CONTRARIAN / f"{name}.py"
        extra = imports_of(path) - PURE_STDLIB - PURE_INTERNAL
        assert extra == set(), f"contrarian/{name}.py imports {sorted(extra)}"
        assert not CLOCKS.search(path.read_text(encoding="utf-8")), f"{name}.py reads a clock"
    # the modules the pure files lean on are pure too
    for module in ("data/bars.py", "data/fundamentals.py", "signals/indicators.py"):
        extra = imports_of(SRC / module) - PURE_STDLIB - PURE_INTERNAL
        assert extra == set(), f"{module} imports {sorted(extra)}"


def test_the_import_walk_catches_an_io_import(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text("import json\ndef f():\n    from sqlalchemy import select\n    import os\n")
    assert imports_of(bad) - PURE_STDLIB - PURE_INTERNAL == {"sqlalchemy", "os"}
    for banned in ("sqlalchemy", "httpx", "subprocess", "os", "homehub_trading.contrarian.store"):
        assert banned not in PURE_STDLIB | PURE_INTERNAL


def test_every_contrarian_file_is_listed_as_pure_or_io() -> None:
    files = {p.stem for p in CONTRARIAN.glob("*.py")} - {"__init__"}
    assert files <= set(PURE_FILES) | set(IO_FILES), sorted(files - set(PURE_FILES) - set(IO_FILES))
    assert not set(PURE_FILES) & set(IO_FILES)


def test_sleeve_d_has_no_order_or_broker_code() -> None:
    """Paper only: sleeve D reads prices and filings; trades are records the owner types."""
    for path in sorted(CONTRARIAN.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert "ib_async" not in text and "ibkr.IBKRProvider" not in text, path.name
        assert not re.search(r"\b(place|submit|send)_?order\b", text, re.I), path.name
