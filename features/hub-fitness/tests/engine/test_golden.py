"""The example user's week, pinned.

Other tests prove the planner's rules and that one process gives the same plan twice. This one
proves seed N still gives plan N: the example user (member 1, week 2026-W49,
version 1, the production 600 iterations) against a stored JSON file. Any change to the
generator, its seed, the catalog's recipes or prices shows here. When a change is meant to
move plans, bump ``GENERATOR_VERSION`` and rewrite the file:

    UPDATE_GOLDEN=1 uv run pytest tests/engine/test_golden.py
"""

import json
import os
from pathlib import Path
from typing import Any

from homehub_fitness.engine import mealplan as mp
from homehub_fitness.engine.rng import default_seed
from tests.helpers import plan_input

GOLDEN = Path(__file__).parent / "golden" / "example_week.json"
SEED = default_seed(1, "2026-W49", 1)


def _num(x: float) -> float:
    return round(x, 6)


def snapshot() -> dict[str, Any]:
    res = mp.generate(plan_input(seed=SEED, iterations=600))
    return {
        "generator_version": res.generator_version,
        "seed": res.seed,
        "key": [_num(k) for k in res.key],
        "cost": _num(res.cost),
        "waste": _num(res.waste),
        "used_baseline": res.used_baseline,
        "warnings": res.warnings,
        "entries": [
            {
                "day": e.day.isoformat(),
                "slot": e.slot,
                "kind": e.kind,
                "recipe_id": e.recipe_id,
                "portion": _num(e.portion),
                "leftover_of": [e.leftover_of[0].isoformat(), e.leftover_of[1]]
                if e.leftover_of
                else None,
                "locked": e.locked,
                "fixed": e.fixed,
            }
            for e in res.entries
        ],
    }


def test_the_example_week_is_pinned() -> None:
    now = json.loads(json.dumps(snapshot()))
    if os.environ.get("UPDATE_GOLDEN") == "1":
        GOLDEN.write_text(json.dumps(now, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    pinned = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert now["generator_version"] == pinned["generator_version"], "bump on purpose only"
    assert now == pinned
