"""``python -m homehub_fitness media check | credits`` (synthetic, no network).

The checker itself is replaced by a fake that answers from a table, so the command's own work
(printing ids and codes, never a title; storing the verdicts) is what is tested.
"""

from pathlib import Path
from typing import Any

import pytest
from homehub.core.db import make_engine, make_session_factory
from sqlalchemy import select

from homehub_fitness.__main__ import main
from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.models import MediaStatus
from homehub_fitness.outbound import linkcheck
from homehub_fitness.services import media_status
from homehub_fitness.services.media_status import Verdict
from tests.conftest import make_settings


def _fake(codes: dict[str, int | None]) -> Any:
    def check(items: list[tuple[str, str]], *a: object, **k: object) -> list[Verdict]:
        return [Verdict(e, v, codes.get(e, 200)) for e, v in items]

    return check


def test_media_credits(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["media", "credits"]) == 0
    out = capsys.readouterr().out.splitlines()
    m = default_catalog().media
    assert len(out) == len(m.credits) + 1
    assert out[0].startswith(m.credits[0].file + "\t")
    assert "CC-BY-SA-4.0" in out[0]
    assert out[-1] == f"{len(m.credits)} pictures · licence {m.licence_url}"


def test_media_check_dry_run_prints_ids_and_stores_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    items = media_status.videos(default_catalog())
    dead, unsure = items[0][0], items[1][0]
    monkeypatch.setattr(linkcheck, "check", _fake({dead: 404, unsure: 401, items[2][0]: None}))
    monkeypatch.delenv("HUB_DATABASE_URL", raising=False)
    assert main(["media", "check", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert f"404: {dead}" in out and f"401: {unsure}" in out
    assert f"no answer: {items[2][0]}" in out
    assert f"200: {len(items) - 3} alive" in out
    titles = [i.video.title for i in default_catalog().media.items.values() if i.video]
    assert not any(t in out for t in titles)


def test_media_check_stores_the_verdicts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    url = f"sqlite:///{tmp_path / 'hub.db'}"
    monkeypatch.setenv("HUB_DATABASE_URL", url)
    assert main(["migrate"]) == 0
    items = media_status.videos(default_catalog())
    monkeypatch.setattr(linkcheck, "check", _fake({items[0][0]: 404}))
    assert main(["media", "check"]) == 0
    assert main(["media", "check"]) == 0  # the second 404 in a row hides it
    out = capsys.readouterr().out
    assert f"hidden now (two 404s in a row): {items[0][0]}" in out
    engine = make_engine(make_settings(tmp_path, database_url=url))
    with make_session_factory(engine)() as db:
        rows = db.scalars(select(MediaStatus)).all()
        assert len(rows) == len(items)
        assert {r.exercise_id for r in rows if r.ok is False} == {items[0][0]}
    engine.dispose()
