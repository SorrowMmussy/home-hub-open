"""StatusService: keeps the latest collector report in memory and builds the status view.

The collector (a probe on the host) pushes a report; the Hub only stores and shows it. A
component whose last check is too old reads as ``unknown`` (dead man's switch). The Hub's own
``hub`` component is computed in-process on every read; it is cheap, so nothing is cached.
"""

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from importlib.metadata import PackageNotFoundError, version

from homehub_status.models import (
    Component,
    Metric,
    Report,
    ReportedComponent,
    State,
    StatusResponse,
)

STALE_AFTER = timedelta(minutes=15)
HUB_ID = "hub"
HUB_GROUP = "Services"
WAITING = "No report has arrived yet. Reports usually come every few minutes."

# Worst first. "unknown" (no fresh data) ranks below a reported problem.
_RANK: dict[State, int] = {"outage": 3, "degraded": 2, "unknown": 1, "operational": 0}


def core_version() -> str:
    try:
        return version("homehub")
    except PackageNotFoundError:
        return "unknown"


def format_uptime(seconds: float) -> str:
    """ "4 d 2 h 17 min", the way the Hub writes durations; zero parts are left out."""
    secs = max(0, int(seconds))
    d, rem = divmod(secs, 86400)
    h, m = divmod(rem // 60, 60)
    parts = [f"{n} {unit}" for n, unit in ((d, "d"), (h, "h"), (m, "min")) if n]
    return " ".join(parts) or "0 min"


def worst(states: list[State]) -> State:
    return max(states, key=lambda s: _RANK[s], default="unknown")


class StatusService:
    def __init__(
        self,
        started: float | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        uptime_clock: Callable[[], float] = time.time,
        get_version: Callable[[], str] = core_version,
        stale_after: timedelta = STALE_AFTER,
    ) -> None:
        self.started = uptime_clock() if started is None else started
        self.now = now
        self.uptime_clock = uptime_clock
        self.get_version = get_version
        self.stale_after = stale_after
        self._lock = threading.Lock()
        self._report: tuple[Report, datetime] | None = None

    def store(self, report: Report) -> None:
        """Replace the previous report. A reported ``hub`` is dropped: the Hub reports itself."""
        kept = [c for c in report.components if c.id != HUB_ID]
        report = report.model_copy(update={"components": kept})
        received = self.now()
        with self._lock:
            self._report = (report, received)

    def hub(self, now: datetime) -> Component:
        up = format_uptime(self.uptime_clock() - self.started)
        ver = self.get_version()[:40]
        return Component(
            id=HUB_ID,
            group=HUB_GROUP,
            name="Home Hub",
            state="operational",
            summary=f"Version {ver}, up {up}",
            metrics=[Metric(label="Version", value=ver), Metric(label="Uptime", value=up)],
            checked_at=now,
        )

    def _view(self, c: ReportedComponent, now: datetime) -> Component:
        age = now - c.checked_at
        if age <= self.stale_after:
            return Component(**c.model_dump())
        minutes = int(age.total_seconds() // 60)
        return Component(
            **c.model_dump(exclude={"state", "summary"}),
            state="unknown",
            summary=f"No report for {minutes} min",
        )

    def get(self) -> StatusResponse:
        with self._lock:
            stored = self._report
        now = self.now()
        hub = self.hub(now)
        if stored is None:
            return StatusResponse(
                overall="unknown",
                message=WAITING,
                reported_at=None,
                source=None,
                components=[hub],
            )
        report, received = stored
        components = [self._view(c, now) for c in report.components]
        # The Hub joins the reported "Services" group at its end, or opens that group last.
        at = max(
            (i + 1 for i, c in enumerate(components) if c.group == HUB_GROUP),
            default=len(components),
        )
        components.insert(at, hub)
        return StatusResponse(
            overall=worst([c.state for c in components]),
            message=None,
            reported_at=received,
            source=report.source,
            components=components,
        )
