"""Import rules: only the bot talks to the network, only one file does it."""

import ast
import subprocess
import sys
from pathlib import Path

import homehub_fitness

PACKAGE = Path(homehub_fitness.__file__).parent


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(), str(path))):
        if isinstance(node, ast.Import):
            found.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)  # and each name: ``from pkg import module`` is that module
            found.update(f"{node.module}.{a.name}" for a in node.names)
    return found


def _users(banned: str) -> list[str]:
    return sorted(
        str(p.relative_to(PACKAGE))
        for p in PACKAGE.rglob("*.py")
        if any(m == banned or m.startswith(banned + ".") for m in _imports(p))
    )


def _offenders(folder: str, banned: tuple[str, ...]) -> list[str]:
    return [
        f"{p.relative_to(PACKAGE)}: {m}"
        for p in sorted((PACKAGE / folder).rglob("*.py"))
        for m in sorted(_imports(p))
        if any(m == b or m.startswith(b + ".") for b in banned)
    ]


def test_import_rules() -> None:
    bot, out = "homehub_fitness.bot", "homehub_fitness.outbound"
    assert _offenders("engine", ("homehub_fitness.services", "homehub_fitness.api", bot, out)) == []
    assert _offenders("services", (bot, out)) == []
    assert _offenders("api", (bot, out)) == []
    assert _offenders("catalog", (bot, out, "homehub_fitness.services")) == []
    # the network: the Telegram client and the outbound package
    assert all(u == "bot/telegram.py" or u.startswith("outbound/") for u in _users("httpx"))
    assert "bot/telegram.py" in _users("httpx")
    assert _users("smtplib") == ["outbound/mail.py"]  # the one mail sender
    assert _users("anthropic") in ([], ["bot/llm/claude.py"])
    # one module reads watch files (the FIT parser, zips), and only when one is sent
    assert _users("fitdecode") == ["services/devices.py"]
    assert _users("zipfile") == ["services/devices.py"]
    network = ("socket", "urllib.request", "http.client", "requests", "aiohttp")
    assert [u for n in network for u in _users(n)] == []


def test_the_price_importer_stays_out_of_the_web_process() -> None:
    """The page parser is pure, its fetcher is in
    ``outbound/``, and no request path (``api/``, ``services/``, ``engine/``) imports either."""
    bot, out = "homehub_fitness.bot", "homehub_fitness.outbound"
    pages = "homehub_fitness.importers.barbora"
    for folder in ("api", "services", "engine", "catalog"):
        assert _offenders(folder, (pages, out)) == [], folder
    assert _offenders("importers", (bot, out, "homehub_fitness.services", "homehub_fitness.api",
                                    "httpx")) == []  # fmt: skip
    assert _users(pages) == ["__main__.py", "bot/handlers/prices.py", "outbound/barbora.py"]
    assert "outbound/barbora.py" in _users("httpx")
    # The command imports the fetcher only inside its own function, so ``import
    # homehub_fitness.__main__`` (the core's CLI discovery) loads nothing of it either.
    cli = ast.parse((PACKAGE / "__main__.py").read_text())
    top = {n.module for n in cli.body if isinstance(n, ast.ImportFrom)}
    assert not {m for m in top if m and m.startswith((pages, out))}


def test_web_process_never_imports_the_telegram_client(tmp_path: Path) -> None:
    """The core app with the module, built in a fresh interpreter: no bot module, no outbound
    module (``test_web_process_never_imports_outbound``) and not the price importer's page
    reader is loaded."""
    script = f"""
import sys
from importlib.metadata import EntryPoint
from homehub.app import create_app
from homehub.core.config import Settings
from pydantic import SecretStr
settings = Settings(_env_file=None, database_url=SecretStr("sqlite:///{tmp_path / "w.db"}"))
fitness = EntryPoint("fitness", "homehub_fitness:register", "homehub.modules")
app = create_app(settings, eps=[fitness])
assert "fitness" in [m.name for m in app.state.modules]
prefixes = ("homehub_fitness.bot", "homehub_fitness.outbound", "homehub_fitness.importers.barbora")
loaded = sorted(m for m in sys.modules if m.startswith(prefixes))
print(",".join(loaded) or "none")
"""
    done = subprocess.run(  # noqa: S603 - our own interpreter and a fixed script
        [sys.executable, "-I", "-c", script], capture_output=True, text=True, timeout=120,
        check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip() == "none"


test_web_process_never_imports_outbound = test_web_process_never_imports_the_telegram_client
