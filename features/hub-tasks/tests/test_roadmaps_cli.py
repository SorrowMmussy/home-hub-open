"""The ``python -m homehub_tasks roadmap`` CLI."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from homehub_tasks.cli import Transport, load_roadmap, main
from tests.conftest import TOKEN
from tests.roadmap_samples import BASE, PNG, detail, item, milestone, part

EXAMPLE = Path(__file__).parent.parent / "docs" / "roadmap-example.yaml"
ENV = {"HUB_AGENT_TOKEN": TOKEN, "HUB_URL": "http://hub.test/"}

ROADMAP = """\
project: demo
name: Demo project
next: Start with the API
milestones:
  - code: M0
    name: Platform
    exit: Deploys on push
    parts:
      - key: api
        name: API
        items:
          - {key: AC-01, title: Health check, done: 2026-11-20, by: lane t1}
          - {key: AC-02, title: Login}
      - name: Web app
        items:
          - key: AC-03
            title: Home page
"""


def through(client: TestClient) -> Transport:
    """Send the CLI's requests into the test app instead of the network.

    A second client on the same app, so the CLI never rides on the test's login cookie.
    """
    agent = TestClient(client.app)

    def transport(
        method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> tuple[int, bytes]:
        assert url.startswith("http://hub.test/api/")
        response = agent.request(
            method, url.removeprefix("http://hub.test"), headers=headers, content=body
        )
        return response.status_code, response.content

    return transport


class Cli:
    def __init__(self, client: TestClient) -> None:
        self.transport = through(client)
        self.lines: list[str] = []

    def run(self, *argv: str, env: dict[str, str] | None = None) -> int:
        self.lines.clear()
        return main(
            ["roadmap", *argv],
            env=ENV if env is None else env,
            transport=self.transport,
            out=self.lines.append,
        )


@pytest.fixture
def cli(client: TestClient) -> Cli:
    return Cli(client)


@pytest.fixture
def roadmap_file(tmp_path: Path) -> Path:
    path = tmp_path / "roadmap.yaml"
    path.write_text(ROADMAP)
    return path


def test_ac27_sync_pushes_the_file_and_is_idempotent(
    cli: Cli, roadmap_file: Path, logged_in: TestClient
) -> None:
    assert cli.run("sync", str(roadmap_file)) == 0
    assert cli.lines == ["demo: created (1 milestones, 2 parts, 3 items)"]
    roadmap = detail(logged_in)
    assert roadmap["next"] == "Start with the API"
    done = item(roadmap, "AC-01")
    assert (done["status"], done["done_by"]) == ("done", "lane t1")
    assert done["done_at"].startswith("2026-11-20")
    assert [p["key"] for p in milestone(roadmap, "M0")["parts"]] == ["api", "web-app"]

    assert cli.run("sync", str(roadmap_file)) == 0
    assert cli.lines == ["demo: no changes"]

    roadmap_file.write_text(ROADMAP.replace("title: Home page", "title: Landing page"))
    assert cli.run("sync", str(roadmap_file)) == 0
    assert cli.lines == ["demo: updated (items ~1; + added, ~ changed, - removed, ^ restored)"]


def test_ac27_dry_run_sends_nothing(cli: Cli, roadmap_file: Path, logged_in: TestClient) -> None:
    assert cli.run("sync", str(roadmap_file), "--dry-run", env={}) == 0
    assert cli.lines == ["demo: file is valid (1 milestones, 2 parts, 3 items)"]
    assert logged_in.get(BASE).json() == []


def test_ac28_tick_and_reopen(cli: Cli, roadmap_file: Path, logged_in: TestClient) -> None:
    cli.run("sync", str(roadmap_file))
    code = cli.run(
        "tick", "demo", "AC-02", "AC-01", "--by", "lane t2", "--link", "https://x.test/1"
    )
    assert code == 0
    assert cli.lines == ["demo: done AC-02 (already so: AC-01)"]
    ticked = item(detail(logged_in), "AC-02")
    assert (ticked["done_by"], ticked["link"]) == ("lane t2", "https://x.test/1")
    assert cli.run("reopen", "demo", "AC-02") == 0
    assert item(detail(logged_in), "AC-02")["status"] == "open"


def test_ac28_clear_errors_and_exit_codes(
    cli: Cli, roadmap_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.run("sync", str(roadmap_file), env={}) == 2
    assert "HUB_AGENT_TOKEN is not set" in capsys.readouterr().err

    assert cli.run("sync", str(tmp_path / "missing.yaml")) == 2
    assert "cannot read" in capsys.readouterr().err

    bad = tmp_path / "bad.yaml"
    bad.write_text("project: demo\nname: Demo\nmilestones:\n  - code: M0\n")
    assert cli.run("sync", str(bad)) == 2
    assert "milestones.0.name" in capsys.readouterr().err

    bad.write_text("name: Demo\n")
    assert cli.run("sync", str(bad)) == 2
    assert "'project' must be a slug" in capsys.readouterr().err

    bad.write_text("project: [unclosed\n")
    assert cli.run("sync", str(bad)) == 2
    assert "not valid YAML" in capsys.readouterr().err

    cli.run("sync", str(roadmap_file))
    assert cli.run("tick", "demo", "AC-99") == 1
    assert "404" in capsys.readouterr().err

    assert cli.run("tick", "demo", "AC-02", env=ENV | {"HUB_AGENT_TOKEN": "wrong-token"}) == 1
    err = capsys.readouterr().err
    assert "403" in err and "wrong-token" not in err and TOKEN not in err
    assert cli.run("tick") == 2  # argparse usage error
    capsys.readouterr()


def test_ac29_the_example_file_is_valid_and_syncs(cli: Cli, logged_in: TestClient) -> None:
    slug, body = load_roadmap(EXAMPLE)
    assert slug == "garden-robot" and len(body.milestones) == 4
    assert cli.run("sync", str(EXAMPLE)) == 0
    assert cli.lines == ["garden-robot: created (4 milestones, 11 parts, 22 items)"]
    assert cli.run("sync", str(EXAMPLE)) == 0
    assert cli.lines == ["garden-robot: no changes"]

    roadmap = detail(logged_in, "garden-robot")
    assert [(m["code"], m["status"]) for m in roadmap["milestones"]] == [
        ("D", "exit_met"),
        ("M0", "exit_met"),
        ("M1", "in_progress"),
        ("M2", "not_started"),
    ]
    assert milestone(roadmap, "D")["progress"] == {
        "done": 3,
        "total": 3,
        "unit": "parts",
        "percent": 100,
    }
    assert part(roadmap, "chassis")["status"] == "done"
    assert part(roadmap, "schedule")["waiting_on"].startswith("The owner's watering plan")
    assert part(roadmap, "flow-sensor")["lane_state"] == "running"
    assert roadmap["progress"]["done"] == 12 and roadmap["progress"]["total"] == 25


def test_part_exit_next_and_shot_commands(
    cli: Cli, roadmap_file: Path, tmp_path: Path, logged_in: TestClient
) -> None:
    cli.run("sync", str(roadmap_file))
    assert cli.run("next", "demo", "Lane t1: login") == 0
    assert cli.run("part", "demo", "api", "--status", "stuck", "--waiting-on", "a key") == 0
    assert cli.run("part", "demo", "api", "--status", "auto", "--lane", "t1") == 0
    assert cli.run("part", "demo", "api") == 2
    shot = tmp_path / "dark.png"
    shot.write_bytes(PNG)
    assert cli.run("shot", "demo", "milestone", "M0", str(shot), "--label", "dark") == 0
    assert "kept 30 days" in cli.lines[0]
    assert cli.run("exit", "demo", "M0", "--proof", "41 tests pass", "--date", "2026-11-21") == 0

    roadmap = detail(logged_in)
    assert roadmap["next"] == "Lane t1: login"
    api = part(roadmap, "api")
    assert (api["status"], api["lane"], api["waiting_on"]) == ("in_progress", "t1", None)
    m0 = milestone(roadmap, "M0")
    assert m0["status"] == "exit_met" and m0["exit_met_at"].startswith("2026-11-21")
    assert [i["label"] for i in m0["proof"]["images"]] == ["dark"]
    assert cli.run("exit", "demo", "M0", "--undo") == 0
    assert milestone(detail(logged_in), "M0")["status"] == "in_progress"


def test_ask_and_answers_commands(cli: Cli, roadmap_file: Path, logged_in: TestClient) -> None:
    cli.run("sync", str(roadmap_file))
    ask = ("ask", "demo", "go-live", "--question", "Go live?", "--option", "Yes", "--option", "No")
    assert cli.run(*ask, "--default", "1", "--meanwhile", "The test version stays up") == 0
    assert cli.lines == ["asked demo/go-live: Go live?"]
    assert cli.run(*ask, "--default", "1") == 0
    assert cli.lines == ["unchanged demo/go-live: Go live?"]

    assert cli.run("answers") == 0 and cli.lines == []
    logged_in.post(f"{BASE}/demo/decisions/go-live/answer", json={"option": 0})
    assert cli.run("answers", "--project", "demo") == 0
    answer = json.loads(cli.lines[0])
    assert (answer["project"], answer["key"], answer["answer"]) == ("demo", "go-live", "Yes")
    assert cli.run("answers", "--mark-seen") == 0 and len(cli.lines) == 1
    assert cli.run("answers") == 0 and cli.lines == []


def test_ask_with_chat_link_and_media(
    cli: Cli, roadmap_file: Path, logged_in: TestClient, tmp_path: Path
) -> None:
    cli.run("sync", str(roadmap_file))
    shot = tmp_path / "options.png"
    shot.write_bytes(PNG)
    url = "https://claude.ai/code/session_x"
    ask = ("ask", "demo", "bank", "--question", "Which bank?", "--option", "A", "--option", "B")
    assert cli.run(*ask, "--chat", url, "--media", str(shot)) == 0
    assert cli.lines == ["asked demo/bank: Which bank?"]
    row = logged_in.get(f"{BASE}/decisions", params={"answered": "no"}).json()[0]
    assert row["chat_url"] == url and row["media"]["kind"] == "image"
    assert logged_in.get(row["media"]["url"]).content == PNG
    assert cli.run(*ask, "--media", str(tmp_path / "missing.mp4")) == 2
