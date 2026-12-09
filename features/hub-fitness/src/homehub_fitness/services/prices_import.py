"""Saving what a price import observed. Database work only: the pages
are fetched by ``outbound/barbora.py`` (the bot's weekly job, the ``prices import`` command).

Rows are the module's own, not a member's: ``user_id NULL`` and ``source='import:<name>'``
(a member's export and wipe select ``fitness_prices`` by their id, so they never see these
rows). A save replaces that source's rows for (ingredient, shop, day), so a second
run on one day leaves one row each. ``owner`` rows are never read or touched here:
the owner's own price always wins (``engine/prices.resolve``).
"""

import re
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from homehub_fitness.importers.base import PriceObservation
from homehub_fitness.models import PriceRow

NAME_RE = re.compile(r"[a-z0-9_-]{1,30}")
BARBORA = "barbora"  # the one source so far (``importers/barbora.NAME``)


def source_tag(name: str) -> str:
    if not NAME_RE.fullmatch(name):
        raise ValueError("a source name is a short lower-case word")
    return f"import:{name}"


def save(db: Session, name: str, observations: Sequence[PriceObservation], now: datetime) -> int:
    """Replace the source's rows of each (ingredient, shop, day) given; flushes, the caller
    commits. Returns the rows written."""
    tag = source_tag(name)
    latest: dict[tuple[str, str, date], PriceObservation] = {}
    for o in observations:
        latest[(o.ingredient_id, o.shop_id, o.observed_on)] = o  # the last one of a key wins
    for ingredient_id, shop_id, day in latest:
        db.execute(
            delete(PriceRow).where(
                PriceRow.user_id.is_(None),
                PriceRow.source == tag,
                PriceRow.ingredient_id == ingredient_id,
                PriceRow.shop_id == shop_id,
                PriceRow.observed_on == day,
            )
        )
    for o in latest.values():
        db.add(
            PriceRow(
                user_id=None,
                ingredient_id=o.ingredient_id,
                shop_id=o.shop_id,
                source=tag,
                price_eur=Decimal(f"{o.price_eur:.2f}"),
                amount=Decimal(f"{o.amount:.2f}"),
                unit=o.unit,
                unit_price_eur=Decimal(f"{o.unit_price_eur:.4f}"),
                is_promo=o.is_promo,
                valid_to=o.valid_to,
                url=o.url,
                observed_on=o.observed_on,
                created_at=now,
            )
        )
    db.flush()
    return len(latest)


def last(db: Session, name: str) -> dict[str, Any]:
    """The newest import day of the source and how many prices it saved (counts only)."""
    tag = source_tag(name)
    day = db.scalar(
        select(func.max(PriceRow.observed_on)).where(
            PriceRow.user_id.is_(None), PriceRow.source == tag
        )
    )
    if day is None:
        return {"saved_on": None, "prices": 0}
    count = db.scalar(
        select(func.count())
        .select_from(PriceRow)
        .where(PriceRow.user_id.is_(None), PriceRow.source == tag, PriceRow.observed_on == day)
    )
    return {"saved_on": day.isoformat(), "prices": int(count or 0)}
