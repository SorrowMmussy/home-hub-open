"""Training volume: hard sets per tracked muscle group, fractional."""

from collections.abc import Iterable

from homehub_fitness.catalog.model import TRACKED_GROUPS, Exercise


def add_sets(totals: dict[str, float], ex: Exercise, sets: int | float) -> None:
    """Primary groups count 1 per set, secondary 0.5 (a group counts once per set)."""
    for g in ex.primary_groups:
        totals[g] = totals.get(g, 0.0) + sets
    for g in ex.secondary_groups - ex.primary_groups:
        totals[g] = totals.get(g, 0.0) + 0.5 * sets


def weekly_volume(done: Iterable[tuple[Exercise, int]]) -> dict[str, float]:
    totals = {g: 0.0 for g in TRACKED_GROUPS}
    for ex, n in done:
        add_sets(totals, ex, n)
    return totals
