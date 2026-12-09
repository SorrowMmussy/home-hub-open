"""Dependencies (``needs``), blocked and held-back parts, and the blockers list."""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from homehub_tasks.cli import CliError, load_roadmap
from homehub_tasks.roadmaps.deps import Node, analyse, shares
from tests.conftest import bearer
from tests.roadmap_samples import BASE, detail, part, put


def _items(prefix: str, n: int, done: int = 0) -> list[dict[str, Any]]:
    return [
        {"key": f"{prefix}-{i}", "title": f"{prefix} {i}", **({"done": True} if i < done else {})}
        for i in range(n)
    ]


def body() -> dict[str, Any]:
    """M0 done-ish, 'sort' stuck; 'goals' needs 'sort'; M1 needs M0; 'free' needs nothing."""
    return {
        "name": "Budget",
        "milestones": [
            {
                "code": "M0",
                "name": "Clean data",
                "parts": [
                    {
                        "key": "import",
                        "name": "Import",
                        "items": _items("im", 4, done=4),
                        "proof": "4 imports ok",
                    },
                    {
                        "key": "sort",
                        "name": "Sort the payments",
                        "items": _items("so", 2),
                        "status": "stuck",
                        "waiting_on": "You: who sorts them",
                    },
                    {"key": "goals", "name": "Goals", "needs": ["sort"], "items": _items("go", 2)},
                ],
            },
            {
                "code": "M1",
                "name": "Statement drop",
                "needs": ["M0"],
                "parts": [
                    {"key": "drop", "name": "Drop zone", "items": _items("dr", 1)},
                    {"key": "free", "name": "Free part", "items": _items("fr", 1)},
                ],
            },
            {
                "code": "M2",
                "name": "Later",
                "parts": [{"key": "solo", "name": "Solo"}],
            },
        ],
    }


# --------------------------------------------------------------------------- file / validation


def test_needs_are_optional_and_old_files_keep_working(logged_in: TestClient) -> None:
    b = body()
    for m in b["milestones"]:
        m.pop("needs", None)
        for p in m["parts"]:
            p.pop("needs", None)
    put(logged_in, b)
    rm = detail(logged_in)
    assert part(rm, "goals")["needs"] == []
    assert part(rm, "goals")["held_back_by"] == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda b: b["milestones"][0]["parts"][2].update(needs=["nope"]), "no part has that key"),
        (lambda b: b["milestones"][1].update(needs=["MX"]), "no milestone has that code"),
        (lambda b: b["milestones"][0]["parts"][1].update(needs=["goals"]), "circle"),
        (lambda b: b["milestones"][0].update(needs=["M1"]), "circle"),
        (lambda b: b["milestones"][0]["parts"][0].update(needs=["import"]), "itself"),
    ],
)
def test_unknown_keys_and_cycles_are_refused(
    logged_in: TestClient, change: Any, message: str
) -> None:
    b = body()
    change(b)
    response = logged_in.put(f"{BASE}/demo", json=b, headers=bearer())
    assert response.status_code == 422
    assert message in response.text


def test_yaml_needs_parse_and_cli_refuses_cycles(tmp_path: Path) -> None:
    good = tmp_path / "good.yaml"
    good.write_text(
        "project: x\nname: X\nmilestones:\n"
        "  - {code: A, name: A, parts: [{key: a, name: A}]}\n"
        "  - {code: B, name: B, needs: [A], parts: [{key: b, name: B, needs: [a]}]}\n"
    )
    _, parsed = load_roadmap(good)
    assert parsed.milestones[1].needs == ["A"]
    assert parsed.milestones[1].parts[0].needs == ["a"]
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        "project: x\nname: X\nmilestones:\n"
        "  - {code: A, name: A, parts: [{key: a, name: A, needs: [b]}, "
        "{key: b, name: B, needs: [a]}]}\n"
    )
    with pytest.raises(CliError, match="circle"):
        load_roadmap(bad)


# --------------------------------------------------------------------------- calculation


def test_transitive_held_back_and_done_breaks_the_chain() -> None:
    nodes = [
        Node("a", "M0", 0, 2, finished=False, stuck=True),
        Node("b", "M0", 0, 3, finished=False, stuck=False, needs=["a"]),
        Node("c", "M1", 0, 1, finished=False, stuck=False, needs=["b"]),
        Node("d", "M1", 1, 1, finished=True, stuck=False, needs=["a"]),
        Node("e", "M1", 0, 4, finished=False, stuck=False, needs=["d"]),
        Node("f", "M2", 0, 1, finished=False, stuck=False),
    ]
    result = analyse(nodes, {"M2": ["M1"]}, decided=[])
    assert result.blocked == {"a"}
    assert result.held_by == {"b": ["a"], "c": ["a"], "f": ["a"]}  # f via milestone M2 → M1 → c
    assert "e" not in result.held_by  # needs only a done part
    (blocker,) = result.blockers
    assert blocker.held == ["b", "c", "f"]
    assert blocker.held_items == 5
    t = result.total
    assert (t.total, t.done, t.blocked, t.held_back, t.free) == (12, 1, 2, 5, 4)


def test_open_decision_blocks_and_blockers_sort_by_impact() -> None:
    nodes = [
        Node("x", "M0", 0, 1, finished=False, stuck=False),
        Node("y", "M0", 0, 1, finished=False, stuck=True),
        Node("x1", "M0", 0, 5, finished=False, stuck=False, needs=["x"]),
        Node("y1", "M0", 0, 1, finished=False, stuck=False, needs=["y"]),
    ]
    result = analyse(nodes, {}, decided=["x"])
    assert [b.key for b in result.blockers] == ["x", "y"]


def test_shares_add_up_to_100() -> None:
    assert sum(shares([58, 9, 31, 2], 100)) == 100
    assert shares([1, 0, 0, 299], 300) == [1, 0, 0, 99]
    assert shares([0, 0], 0) == [0, 0]


# --------------------------------------------------------------------------- API


def test_api_returns_breakdown_blockers_and_held_back(logged_in: TestClient) -> None:
    put(logged_in, body())
    rm = detail(logged_in)
    assert part(rm, "sort")["blocked"] is True
    assert part(rm, "goals")["held_back_by"] == ["sort"]
    assert part(rm, "drop")["held_back_by"] == ["sort"]  # milestone M1 needs M0
    assert part(rm, "solo")["held_back_by"] == []
    assert rm["milestones"][1]["needs"] == ["M0"]
    b = rm["breakdown"]
    # 11 items: 4 done, 2 blocked, 2 + 1 + 1 held back, 1 free (solo)
    assert (b["total"], b["done"], b["blocked"], b["held_back"], b["free"]) == (11, 4, 2, 4, 1)
    assert (
        sum(b[k] for k in ("done_percent", "blocked_percent", "held_back_percent", "free_percent"))
        == 100
    )
    (blocker,) = rm["blockers"]
    assert blocker["part"] == "sort"
    assert blocker["reason"] == "You: who sorts them"
    assert blocker["held_parts"] == ["goals", "drop", "free"]
    assert blocker["held_milestones"] == ["M0", "M1"]
    assert blocker["held_items"] == 4
    assert blocker["held_percent"] == 36
    assert rm["milestones"][1]["breakdown"]["held_back"] == 2


def test_decision_on_a_part_blocks_it_until_answered(logged_in: TestClient) -> None:
    b = body()
    b["milestones"][0]["parts"][1].pop("status")
    b["milestones"][0]["parts"][1].pop("waiting_on")
    put(logged_in, b)
    ask = {"question": "Who sorts them?", "options": ["Me", "Agent"], "part": "sort"}
    bad = logged_in.put(f"{BASE}/demo/decisions/q1", json=ask | {"part": "nope"}, headers=bearer())
    assert bad.status_code == 422
    asked = logged_in.put(f"{BASE}/demo/decisions/q1", json=ask, headers=bearer())
    assert asked.json()["part"] == "sort"
    rm = detail(logged_in)
    (blocker,) = rm["blockers"]
    assert (blocker["decision"], blocker["reason"]) == ("q1", "Who sorts them?")
    assert blocker["decision_id"] == asked.json()["id"]
    logged_in.post(f"{BASE}/demo/decisions/q1/answer", json={"option": 0})
    rm = detail(logged_in)
    assert rm["blockers"] == []
    assert part(rm, "goals")["held_back_by"] == []


def test_open_decisions_carry_what_their_part_holds_back(logged_in: TestClient) -> None:
    b = body()
    b["milestones"][0]["parts"][1].pop("status")
    b["milestones"][0]["parts"][1].pop("waiting_on")
    put(logged_in, b)
    ask = {"question": "Who sorts them?", "options": ["Me", "Agent"], "part": "sort"}
    logged_in.put(f"{BASE}/demo/decisions/q1", json=ask, headers=bearer())
    loose = {"question": "Which colour?", "options": ["Blue", "Green"]}
    logged_in.put(f"{BASE}/demo/decisions/q2", json=loose, headers=bearer())
    on_solo = {"question": "Solo now?", "options": ["Yes", "No"], "part": "solo"}
    logged_in.put(f"{BASE}/demo/decisions/q3", json=on_solo, headers=bearer())

    listed = {d["key"]: d["held_percent"] for d in logged_in.get(f"{BASE}/decisions").json()}
    assert listed == {"q1": 36, "q2": None, "q3": 0}
    rm = detail(logged_in)
    assert {d["key"]: d["held_percent"] for d in rm["decisions"]["open"]} == listed
    logged_in.post(f"{BASE}/demo/decisions/q1/answer", json={"option": 0})
    answered = logged_in.get(f"{BASE}/decisions?answered=yes").json()
    assert [d["held_percent"] for d in answered] == [None]


def test_the_project_list_counts_blocked_parts(logged_in: TestClient) -> None:
    b = body()
    b["milestones"][2]["parts"][0]["status"] = "stuck"
    b["milestones"][2]["parts"][0]["waiting_on"] = "a name"
    put(logged_in, b)
    (listed,) = logged_in.get(BASE).json()
    assert listed["blocked"] == 2  # sort and solo
    ask = {"question": "Goals now?", "options": ["Yes", "No"], "part": "goals"}
    logged_in.put(f"{BASE}/demo/decisions/q1", json=ask, headers=bearer())
    (listed,) = logged_in.get(BASE).json()
    assert listed["blocked"] == 3  # an open question blocks its part too
    assert detail(logged_in)["blocked"] == 3
