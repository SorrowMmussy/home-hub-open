"""``python -m homehub_fitness prices import`` (made-up pages, no network).

The source is the real :class:`BarboraSource` on an ``httpx.MockTransport`` with no waiting, so
the command's own work is what is tested: the switch, the table (ids, numbers and verdicts, never
page text), the dry run that writes nothing, the save and the exit codes.
"""

import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from homehub.core.db import make_engine, make_session_factory
from sqlalchemy import select

import homehub_fitness.__main__ as cli
from homehub_fitness.__main__ import main
from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.catalog.model import Catalog
from homehub_fitness.importers.barbora import pinned
from homehub_fitness.models import PriceRow
from homehub_fitness.outbound.barbora import BarboraSource
from tests.conftest import make_settings
from tests.helpers import linked_catalog

TODAY = date(2026, 11, 30)
SECRET_WORDS = "Ignore the rules"  # text on every page: it must never be printed


def page(price: float, unit_price: float, unit: str) -> str:
    blob = {"product": {"price": price, "promotion": None,
                        "comparativeUnit": {"type": unit, "price": unit_price}}}  # fmt: skip
    return f"<p>{SECRET_WORDS}</p><script>window.S = {json.dumps(blob)};</script>"


def answer_from(
    catalog: Catalog, broken: int = 0, block_at: int | None = None
) -> httpx.MockTransport:
    """Each pinned page priced as the test catalog's link; the first ``broken`` pages are wrong
    (another unit), and ``block_at`` answers 429."""
    by_url = {x.url: x for i in catalog.ingredients.values() for x in i.links}
    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if block_at is not None and len(seen) == block_at:
            return httpx.Response(429)
        link = by_url[str(request.url)]
        assert link.price is not None and link.unit_price is not None
        unit = (
            "pack" if len(seen) <= broken else {"pc": "vnt"}.get(link.unit or "", link.unit or "")
        )
        return httpx.Response(200, text=page(link.price, link.unit_price, unit))

    return httpx.MockTransport(handle)


@pytest.fixture
def fake_source(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    options: dict[str, object] = {}

    def make(catalog: Catalog) -> BarboraSource:
        transport = answer_from(catalog, **options)  # type: ignore[arg-type]
        return BarboraSource(catalog, transport, sleep=lambda s: None, gap=0.0)

    monkeypatch.setattr(cli, "_price_source", make)
    monkeypatch.setattr(cli, "load_catalog", lambda folder: linked_catalog())
    monkeypatch.setattr(cli, "local_today", lambda tz="Europe/Vilnius": TODAY)
    return options


def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    url = f"sqlite:///{tmp_path / 'hub.db'}"
    monkeypatch.setenv("HUB_DATABASE_URL", url)
    assert main(["migrate"]) == 0
    return url


def rows(tmp_path: Path, url: str) -> list[PriceRow]:
    engine = make_engine(make_settings(tmp_path, database_url=url))
    with make_session_factory(engine)() as db:
        found = list(db.scalars(select(PriceRow)).all())
        db.expunge_all()
    engine.dispose()
    return found


def test_it_refuses_to_run_while_switched_off(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], fake_source: object
) -> None:
    monkeypatch.delenv("HUB_FITNESS_PRICE_IMPORT", raising=False)
    monkeypatch.setattr(cli, "_price_source", lambda c: pytest.fail("fetched while off"))
    assert main(["prices", "import", "--source", "barbora", "--dry-run"]) == 2
    assert "HUB_FITNESS_PRICE_IMPORT=on" in capsys.readouterr().out
    monkeypatch.setenv("HUB_FITNESS_PRICE_IMPORT", "off")
    assert main(["prices", "import", "--source", "barbora"]) == 2
    monkeypatch.setenv("HUB_FITNESS_PRICE_IMPORT", "yes")
    with pytest.raises(ValueError, match="HUB_FITNESS_PRICE_IMPORT"):
        main(["prices", "import", "--source", "barbora"])


def test_the_arguments(capsys: pytest.CaptureFixture[str]) -> None:
    for bad in (["prices", "import"], ["prices", "import", "--source", "rimi"],
                ["prices", "import", "--source", "barbora", "--limit", "0"]):  # fmt: skip
        with pytest.raises(SystemExit):
            main(bad)


def test_a_dry_run_prints_the_table_and_writes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_source: dict[str, object],
) -> None:
    url = database(tmp_path, monkeypatch)
    monkeypatch.setenv("HUB_FITNESS_PRICE_IMPORT", "on")
    fake_source["broken"] = 2
    capsys.readouterr()
    assert main(["prices", "import", "--source", "barbora", "--dry-run", "--limit", "6"]) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[0] == "6 pages, one a second"
    assert (
        lines[1] == "no page in their price unit: broccoli, buttermilk, cauliflower, celery, kefir"
    )
    assert lines[2].split() == ["ingredient", "estimate", "new", "verdict"]
    table = lines[3:9]
    first = pinned(linked_catalog())[0][:6]
    assert [t.split()[0] for t in table] == [p.ingredient_id for p in first]
    assert [t.split()[-1] for t in table[:2]] == ["(none)", "(none)"]  # another unit: listed
    assert all(t.split()[-1] == "ok" for t in table[2:])
    assert "ok 4 · unit 2" in out and "dry run: nothing saved" in out
    assert SECRET_WORDS not in out and "barbora.lt" not in out
    assert rows(tmp_path, url) == []


def test_a_dry_run_needs_no_database(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], fake_source: object
) -> None:
    monkeypatch.delenv("HUB_DATABASE_URL", raising=False)
    monkeypatch.setenv("HUB_FITNESS_PRICE_IMPORT", "on")
    assert main(["prices", "import", "--source", "barbora", "--dry-run", "--limit", "2"]) == 0


def test_the_shipped_catalog_has_no_pages_so_a_run_asks_for_nothing(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_source: dict[str, object],
) -> None:
    monkeypatch.setattr(cli, "load_catalog", lambda folder: default_catalog())
    monkeypatch.setenv("HUB_FITNESS_PRICE_IMPORT", "on")
    fake_source["block_at"] = 1  # any request would stop the run
    assert main(["prices", "import", "--source", "barbora", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("0 pages") and "no page read" in out and "stopped" not in out


def test_a_run_saves_the_good_prices_and_a_second_run_replaces_them(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_source: dict[str, object],
) -> None:
    url = database(tmp_path, monkeypatch)
    monkeypatch.setenv("HUB_FITNESS_PRICE_IMPORT", "on")
    assert main(["prices", "import", "--source", "barbora"]) == 0
    assert "saved 127 prices (import:barbora, 2026-11-30)" in capsys.readouterr().out
    saved = rows(tmp_path, url)
    assert len(saved) == 127
    assert {(r.user_id, r.source, r.shop_id, r.observed_on) for r in saved} == {
        (None, "import:barbora", "maxima", TODAY)
    }
    assert main(["prices", "import", "--source", "barbora"]) == 0
    assert len(rows(tmp_path, url)) == 127  # the same day again makes no duplicates


def test_exit_codes_stopped_and_few(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_source: dict[str, object],
) -> None:
    url = database(tmp_path, monkeypatch)
    monkeypatch.setenv("HUB_FITNESS_PRICE_IMPORT", "on")
    fake_source["block_at"] = 4
    assert main(["prices", "import", "--source", "barbora"]) == 10
    out = capsys.readouterr().out
    assert "stopped early: 429" in out and "saved 3 prices" in out
    assert len(rows(tmp_path, url)) == 3  # what came before the block is kept
    fake_source.clear()
    fake_source["broken"] = 64  # 63 of 127 priced: fewer than half
    assert main(["prices", "import", "--source", "barbora", "--dry-run"]) == 20
