"""Shared test helpers: fixture files, a fake clock and a fake web. All data is synthetic."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import httpx

from homehub_trading.http import MemoryCache, PoliteClient
from homehub_trading.models import utcnow

FIX = Path(__file__).parent / "fixtures"


def fixture(name: str) -> bytes:
    return (FIX / name).read_bytes()


class FakeClock:
    """Monotonic time that only moves when someone sleeps (or a test advances it)."""

    def __init__(self) -> None:
        self.t = 1000.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(round(seconds, 3))
        self.t += seconds


Handler = Callable[[httpx.Request], httpx.Response]


@dataclass
class Web:
    """A fake internet: URL -> handler or fixed response. Unknown URLs answer 404.

    ``robots.txt`` answers 404 (= no rules) unless a test registers one.
    """

    routes: dict[str, Handler | httpx.Response] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)

    def add(self, url: str, body: bytes | str = b"", status: int = 200, **headers: str) -> None:
        content = body.encode() if isinstance(body, str) else body
        self.routes[url] = httpx.Response(status, content=content, headers=headers)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        route = self.routes.get(str(request.url))
        if route is None:
            return httpx.Response(404)
        if isinstance(route, httpx.Response):
            return httpx.Response(route.status_code, content=route.content, headers=route.headers)
        return route(request)

    def urls(self) -> list[str]:
        return [str(r.url) for r in self.requests]

    def client(
        self, clock: FakeClock | None = None, now: datetime | None = None, **kwargs: object
    ) -> PoliteClient:
        return PoliteClient(
            MemoryCache(),
            transport=httpx.MockTransport(self.handle),
            clock=clock or FakeClock(),
            now=(lambda: now) if now else utcnow,
            **kwargs,  # type: ignore[arg-type]
        )
