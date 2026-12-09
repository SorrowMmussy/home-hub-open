"""The command line: migrate, seed-demo, export, plan, members (synthetic data, temp SQLite)."""

import json
from pathlib import Path

import pytest
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User
from homehub.core.security import hash_password
from sqlalchemy import select

from homehub_fitness.__main__ import main
from homehub_fitness.models import Audit
from tests.conftest import make_settings


def test_migrate_seed_demo_and_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HUB_DATABASE_URL", f"sqlite:///{tmp_path / 'hub.db'}")
    monkeypatch.setenv("HUB_FITNESS_PLAN_ITERATIONS", "60")
    assert main(["migrate"]) == 0
    engine = make_engine(make_settings(tmp_path, database_url=f"sqlite:///{tmp_path / 'hub.db'}"))
    with make_session_factory(engine)() as db:
        db.add(User(username="demo", password_hash=hash_password("x" * 12)))
        db.commit()
    engine.dispose()
    capsys.readouterr()
    assert main(["seed-demo", "--username", "demo", "--today", "2026-11-30"]) == 0
    out = capsys.readouterr().out
    assert "sessions" in out and "weights 35" in out
    assert main(["seed-demo", "--username", "demo"]) == 2  # never twice
    capsys.readouterr()
    assert main(["export", "--username", "demo"]) == 0
    tables = json.loads(capsys.readouterr().out)["tables"]
    assert len(tables["fitness_weights"]) == 35
    assert len(tables["fitness_workouts"]) >= 12
    assert tables["fitness_meal_logs"]
    with pytest.raises(SystemExit):
        main(["export", "--username", "nobody"])


def test_plan_prints_a_week(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["plan", "--seed", "3", "--diet", "vegetarian"]) == 0
    out = capsys.readouterr().out
    assert out.count("day ") == 7 and "key (" in out


def test_members_list_and_set_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HUB_DATABASE_URL", f"sqlite:///{tmp_path / 'hub.db'}")
    assert main(["migrate"]) == 0
    engine = make_engine(make_settings(tmp_path, database_url=f"sqlite:///{tmp_path / 'hub.db'}"))
    with make_session_factory(engine)() as db:
        db.add_all(User(username=n, password_hash=hash_password("x" * 12)) for n in ("ann", "ben"))
        db.commit()
    capsys.readouterr()
    assert main(["members", "set-owner", "--username", "ann"]) == 0
    assert "ann (member 1) is the owner" in capsys.readouterr().out
    assert main(["members", "set-owner", "--username", "ann"]) == 0
    assert "is still the owner" in capsys.readouterr().out
    assert main(["members", "set-owner", "--username", "ben"]) == 0
    capsys.readouterr()
    assert main(["members", "list"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == "2 member(s)"
    rows = [line.split() for line in lines[1:-1]]
    assert [r[:5] for r in rows] == [["1", "member", "active", "ann", "-"],
                                     ["2", "owner", "active", "ben", "-"]]  # fmt: skip
    with make_session_factory(engine)() as db:
        actions = db.scalars(select(Audit.action).order_by(Audit.id)).all()
        assert actions == ["owner_set", "owner_set"]
    engine.dispose()
    with pytest.raises(SystemExit):
        main(["members", "set-owner", "--username", "nobody"])


def test_bot_commands_without_a_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """No token file: the bot refuses to start (exit 2) and says where it looked; health is 1
    until a heartbeat exists, 0 after one."""
    from homehub_fitness.models import utcnow
    from homehub_fitness.services import group

    monkeypatch.setenv("HUB_DATABASE_URL", f"sqlite:///{tmp_path / 'hub.db'}")
    monkeypatch.setenv("HUB_FITNESS_BOT_TOKEN_FILE", str(tmp_path / "missing-token"))
    assert main(["migrate"]) == 0
    capsys.readouterr()
    assert main(["bot", "run"]) == 2
    assert main(["bot", "me"]) == 2
    assert "missing-token" in capsys.readouterr().out
    assert main(["bot", "health"]) == 1
    engine = make_engine(make_settings(tmp_path, database_url=f"sqlite:///{tmp_path / 'hub.db'}"))
    with make_session_factory(engine)() as db:
        group.put_state(db, "heartbeat", {"instance": "x"}, utcnow())
        db.commit()
    engine.dispose()
    assert main(["bot", "health"]) == 0
