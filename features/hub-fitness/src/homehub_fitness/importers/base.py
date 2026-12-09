"""The price importer plug-in point.

An import writes ``fitness_prices`` rows with ``user_id NULL``, ``source='import:<name>'``;
price resolution (engine/prices.py step 3) already reads them, so no schema change is needed.
Nothing here opens a connection: a source that fetches lives in ``outbound/`` (the bot process
and the ``prices import`` command only) and the parsing it relies on stays pure.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol

# One page's verdict. "ok" and "promo" carry an observation; the rest are listed, never saved.
OK, PROMO = "ok", "promo"
NO_PRICE = "no_price"  # the page answered but holds no price we can read
UNIT = "unit"  # the page prices another unit (a piece where the catalog has kg)
RANGE = "range"  # more than 60 % away from the catalog range
FAILED = "failed"  # no usable answer (network, a status other than 200, a moved page)
SAVED = (OK, PROMO)


@dataclass(frozen=True)
class IngredientLinks:
    ingredient_id: str
    urls: tuple[str, ...]


@dataclass(frozen=True)
class PriceObservation:
    ingredient_id: str
    shop_id: str
    price_eur: float  # the pack, whole cents
    amount: float  # the pack, in ``unit``
    unit: str  # g | ml | pcs
    unit_price_eur: float  # EUR per kg / l / pc, as the page says it
    observed_on: date
    is_promo: bool = False
    valid_to: date | None = None
    url: str | None = None


@dataclass(frozen=True)
class Outcome:
    """What one pinned page gave. ``unit_price`` is the page's, also when it was skipped."""

    ingredient_id: str
    url: str
    verdict: str
    observation: PriceObservation | None = None
    unit_price: float | None = None
    detail: str = ""  # a status number or a short reason; never page text


@dataclass(frozen=True)
class ImportRun:
    """A run (or one batch of it). ``stopped`` names the block that ended it early: ``403``,
    ``429``, ``challenge`` or ``failures`` (3 in a row); ``failures`` is the count of failed
    pages in a row at its end, so a run in batches can go on counting."""

    source: str
    outcomes: tuple[Outcome, ...]
    stopped: str | None = None
    failures: int = 0

    @property
    def observations(self) -> list[PriceObservation]:
        return [o.observation for o in self.outcomes if o.observation is not None]


class PriceSource(Protocol):
    name: str
    shop_id: str

    def fetch(self, items: Sequence[IngredientLinks], today: date, failures: int = 0) -> ImportRun:
        """One outcome per item, in order, until a block stops the run. Implementations own
        their HTTP politeness."""
        ...


DONE, STOPPED, FEW = 0, 10, 20  # the command's exit codes


def result_code(run: ImportRun, planned: int) -> int:
    """0 done; 10 stopped early by a block; 20 fewer than half the pages gave a price."""
    if run.stopped is not None:
        return STOPPED
    return FEW if 2 * len(run.observations) < planned else DONE
