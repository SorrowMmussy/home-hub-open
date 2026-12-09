"""Programs without swaps, pinned.

The generator learned to read a member's remembered swaps (``generate_program(..., swaps=)``).
With no swaps its output must stay what it was before that change, so stored programs keep
``program-1``. The file was written on ``main`` before the engine was touched: 5 equipment
profiles x 3 levels x 2 to 6 days x two session lengths. When a change is meant to move
programs, bump ``PROGRAM_VERSION`` and rewrite the file:

    UPDATE_GOLDEN=1 uv run pytest tests/engine/test_program_golden.py
"""

import json
import os
from pathlib import Path
from typing import Any

from homehub_fitness.catalog.loader import default_catalog
from homehub_fitness.engine.program import ProgramPlan, generate_program

GOLDEN = Path(__file__).parent / "golden" / "programs.json"
EQUIPMENT: dict[str, list[str]] = {
    "gym": ["gym"],
    "home": ["dumbbells", "bench"],
    "bodyweight": ["bodyweight"],
    "garage": ["dumbbells", "bench", "pullup-bar", "bands"],
    "bands": ["bands", "pullup-bar"],
}
LEVELS = ("new", "some", "experienced")
DAYS = (2, 3, 4, 5, 6)
SESSIONS = (45, 60)
WEEKDAYS = {2: [1, 4], 3: [1, 3, 5], 4: [1, 3, 5, 6], 5: [1, 2, 3, 5, 6], 6: [1, 2, 3, 4, 5, 6]}


def plan_dump(p: ProgramPlan) -> dict[str, Any]:
    return {
        "template": p.template,
        "days_per_week": p.days_per_week,
        "lifting": list(p.lifting_weekdays),
        "cardio": list(p.optional_cardio_weekdays),
        "days": [
            [
                d.day_index,
                d.name,
                d.weekday,
                [
                    f"{s.order} {s.pattern}>{s.used_pattern} {s.exercise_id} p{s.priority} "
                    f"{s.sets}x{s.rep_lo}-{s.rep_hi} r{s.rest_s}"
                    for s in d.slots
                ],
            ]
            for d in p.days
        ],
        "warnings": [f"{w.code} {w.day_index}.{w.order} {w.text}" for w in p.warnings],
    }


def snapshot() -> dict[str, Any]:
    c = default_catalog()
    out: dict[str, Any] = {}
    for name, equipment in EQUIPMENT.items():
        for level in LEVELS:
            for days in DAYS:
                for session in SESSIONS:
                    p = generate_program(c, days, WEEKDAYS[days], equipment, level, session)
                    out[f"{name}/{level}/{days}d/{session}min"] = plan_dump(p)
    return out


def test_program_without_swaps_is_unchanged() -> None:
    now = json.loads(json.dumps(snapshot()))
    if os.environ.get("UPDATE_GOLDEN") == "1":
        lines = [f" {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in now.items()]
        GOLDEN.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")
    stored = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert len(stored) == len(EQUIPMENT) * len(LEVELS) * len(DAYS) * len(SESSIONS)
    for key, plan in now.items():
        assert plan == stored[key], f"the program for {key} changed"
