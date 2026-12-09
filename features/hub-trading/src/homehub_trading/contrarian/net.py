"""HTTP for sleeve D's jobs: the module's polite client inside a request budget per host.

A job stops asking a host once its day's budget is spent (:class:`BudgetSpent`); what it could
not fetch stays queued and the run is reported as ``partial``. Every attempt counts, robots.txt
and retries included, so a budget of 5 means at most 5 requests.

A dry run writes no run row, so its requests are counted in a small file of the data dir
(:func:`dry_run_requests`): several dry runs cannot spend a day's budget twice.
"""

import json
from collections.abc import Iterable, Mapping
from datetime import date
from pathlib import Path

from homehub_trading.data.edgar import write_atomic
from homehub_trading.http import (
    FetchError,
    MemoryCache,
    PoliteClient,
    RequestRecord,
    Response,
    host_of,
)

PROVIDER = "provider"  # the budget key of the price provider's hosts
HOST_INTERVALS = {"api.massive.com": 12.5}  # Massive's free plan: 5 calls a minute
MAX_BODY = 60_000_000  # companyfacts of a large filer is 5-20 MB
DRY_RUN_REQUESTS = "dry-run-requests.json"  # in the cache dir: {"YYYY-MM-DD": {host: n}}


class BudgetSpent(FetchError):
    """The day's request budget for a host is used up."""


class Budget:
    """Requests left today per host. ``limits``: host (or ``provider``) -> requests a day; a
    host without a limit is not counted. ``used``: what earlier runs of the day spent."""

    def __init__(
        self,
        limits: Mapping[str, int],
        used: Mapping[str, int] | None = None,
        provider_hosts: Iterable[str] = (),
    ) -> None:
        self.limits = dict(limits)
        self.used = dict(used or {})
        self.provider_hosts = {h.lower() for h in provider_hosts}
        self.spent: dict[str, int] = {}  # by this run
        self.exhausted: set[str] = set()

    def key(self, host: str) -> str:
        return PROVIDER if host.lower() in self.provider_hosts else host.lower()

    def left(self, host: str) -> int | None:
        """Requests left for ``host`` today; ``None`` = no limit."""
        key = self.key(host)
        if key not in self.limits:
            return None
        return max(0, self.limits[key] - self.used.get(key, 0) - self.spent.get(key, 0))

    def spend(self, host: str, n: int = 1) -> None:
        key = self.key(host)
        self.spent[key] = self.spent.get(key, 0) + n


def dry_run_requests(path: Path, day: date) -> dict[str, int]:
    """Requests per host (or ``provider``) the dry runs of ``day`` made. A missing or
    unreadable file counts as none."""
    try:
        counts = json.loads(path.read_text(encoding="utf-8"))[day.isoformat()]
        return {str(host): int(n) for host, n in counts.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def add_dry_run_requests(path: Path, day: date, spent: Mapping[str, int]) -> None:
    """Add what a dry run spent to the count of ``day``. Only that day is kept."""
    if not spent:
        return
    counts = dry_run_requests(path, day)
    for host, n in spent.items():
        counts[host] = counts.get(host, 0) + n
    write_atomic(path, json.dumps({day.isoformat(): counts}, sort_keys=True).encode())


def make_client() -> PoliteClient:
    return PoliteClient(
        MemoryCache(), host_interval=1.0, host_intervals=HOST_INTERVALS, max_body=MAX_BODY
    )


class Fetcher:
    """GET through the polite client (robots.txt, host intervals, redaction), inside a budget."""

    def __init__(self, client: PoliteClient, budget: Budget) -> None:
        self.client = client
        self.budget = budget
        client.listeners.append(self._count)

    def _count(self, record: RequestRecord) -> None:
        self.budget.spend(record.host)

    def _need(self, host: str, cost: int) -> int | None:
        left = self.budget.left(host)
        if left is not None and left < cost:
            self.budget.exhausted.add(self.budget.key(host))
            raise BudgetSpent(f"today's request budget for {self.budget.key(host)} is spent")
        return left

    def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        secret_params: Mapping[str, str] | None = None,
        cost: int = 1,
    ) -> Response:
        """One GET. ``cost`` = what it uses of the budget in the host's own call units (an EODHD
        bulk request is 100 calls). Raises :class:`BudgetSpent` before asking when it would not
        fit."""
        host = host_of(url)
        self._need(host, 1)
        self.client.allowed(url)  # reads robots.txt once per host: a counted request
        left = self._need(host, cost)
        retries = self.client.retries
        if left is not None:
            self.client.retries = max(0, min(retries, left - cost))
        try:
            return self.client.get(
                url, headers=headers, conditional=False, secret_params=secret_params
            )
        finally:
            self.client.retries = retries
            if cost > 1:
                self.budget.spend(host, cost - 1)
