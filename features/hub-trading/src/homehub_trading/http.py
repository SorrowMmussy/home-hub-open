"""A polite HTTP client for the spider.

- One honest User-Agent (``HomeHub-Spider/0.1``), no personal data in it.
- robots.txt honoured per host (RFC 9309: 2xx parse, 4xx = no rules, 5xx/network = stay away),
  cached for a day. ``Crawl-delay`` raises the per-host interval.
- Per-host rate limit (default 2 s between any two requests to the same host), with an
  injectable clock so tests run instantly.
- Timeouts, retries with exponential backoff on network errors, 429 and 5xx (``Retry-After``
  honoured, capped).
- Conditional GET with ETag / If-Modified-Since; validators live in a :class:`CacheStore`.
- Response bodies are capped. Bodies are untrusted bytes: callers only parse them as data.
- Secrets (API keys) go in ``secret_params``: they are added to the request only, never to the
  cache key, the returned URL or an error text. httpx's own request log is redacted too.
"""

import logging
import re
import time
import urllib.robotparser
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol
from urllib.parse import urlsplit

import httpx

from homehub_trading.models import utcnow

USER_AGENT = "HomeHub-Spider/0.1"
ROBOTS_AGENT = "HomeHub-Spider"
DEFAULT_HOST_INTERVAL = 2.0  # seconds between two requests to the same host
DEFAULT_TIMEOUT = 20.0
DEFAULT_RETRIES = 2  # extra attempts after the first one
BACKOFF_BASE = 2.0
MAX_BACKOFF = 60.0
MAX_CRAWL_DELAY = 30.0
MAX_BODY = 5_000_000
ROBOTS_TTL = timedelta(hours=24)
RETRY_STATUSES = {429, 500, 502, 503, 504}
PATH_MAX = 500

log = logging.getLogger(__name__)


_SECRET_QUERY = re.compile(r"(?i)\b(api_?key|api_token|token|access_token)=[^&\s\"'<>]+")


def redact(text: str) -> str:
    """Hide API keys in a URL or message: ``api_key=abc`` -> ``api_key=REDACTED`` (also
    ``apiKey``, ``api_token``, ``token`` and ``access_token``)."""
    return _SECRET_QUERY.sub(r"\1=REDACTED", text)


class _RedactFilter(logging.Filter):
    """httpx logs every request URL at INFO; strip keys before anything is written."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if _SECRET_QUERY.search(message):
            record.msg, record.args = redact(message), None
        return True


for _name in ("httpx", "httpcore"):
    _logger = logging.getLogger(_name)
    if not any(isinstance(f, _RedactFilter) for f in _logger.filters):
        _logger.addFilter(_RedactFilter())


class FetchError(Exception):
    """A request failed. The message is short and safe to store (no headers, no secrets)."""


class RobotsDenied(FetchError):
    """robots.txt does not allow this URL for our bot."""


class Clock(Protocol):
    def monotonic(self) -> float: ...
    def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


@dataclass
class CacheEntry:
    url: str
    etag: str | None = None
    last_modified: str | None = None
    body: str | None = None
    status: int = 200
    fetched_at: datetime = field(default_factory=utcnow)


class CacheStore(Protocol):
    def get(self, url: str) -> CacheEntry | None: ...
    def put(self, entry: CacheEntry) -> None: ...


class MemoryCache:
    """A cache that lives as long as the process (tests, dry runs)."""

    def __init__(self) -> None:
        self.entries: dict[str, CacheEntry] = {}

    def get(self, url: str) -> CacheEntry | None:
        return self.entries.get(url)

    def put(self, entry: CacheEntry) -> None:
        self.entries[entry.url] = entry


@dataclass(frozen=True)
class Response:
    url: str
    status: int
    body: bytes
    not_modified: bool = False

    def text(self) -> str:
        return self.body.decode("utf-8-sig", errors="replace")


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


@dataclass(frozen=True)
class RequestRecord:
    """One request attempt, for the crawl log. Host and path only: never the query string
    (API keys live there) and never headers."""

    host: str
    path: str
    status: int | None  # HTTP status, None when no response came back
    outcome: str  # ok, not-modified, http-error, timeout, network-error, robots
    duration_ms: int


def _record(url: str, status: int | None, outcome: str, duration_ms: int) -> RequestRecord:
    return RequestRecord(
        host_of(url), (urlsplit(url).path or "/")[:PATH_MAX], status, outcome, duration_ms
    )


class PoliteClient:
    def __init__(
        self,
        cache: CacheStore,
        *,
        transport: httpx.BaseTransport | None = None,
        clock: Clock | None = None,
        now: Callable[[], datetime] = utcnow,
        host_interval: float = DEFAULT_HOST_INTERVAL,
        host_intervals: Mapping[str, float] | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        retries: int = DEFAULT_RETRIES,
        robots_ignore_hosts: Iterable[str] = (),
        max_body: int | None = None,
        host_headers: Mapping[str, Mapping[str, str]] | None = None,
    ) -> None:
        self.cache = cache
        self.max_body = max_body  # None = the module default MAX_BODY
        # Headers every request to a host carries, its robots.txt too (the SEC wants its
        # contact User-Agent on all of them). Empty for the spider.
        self.host_headers = {k.lower(): dict(v) for k, v in (host_headers or {}).items()}
        # Called with the URL before a GET goes out; one that raises FetchError stops it
        # (sleeve D's request budget). Empty for the spider.
        self.gates: list[Callable[[str], None]] = []
        self.clock: Clock = clock or SystemClock()
        self.now = now
        self.host_interval = max(0.0, host_interval)
        self.host_intervals = {k.lower(): v for k, v in (host_intervals or {}).items()}
        self.retries = max(0, retries)
        self.robots_ignore_hosts = {h.lower() for h in robots_ignore_hosts}
        self._last: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._http = httpx.Client(
            transport=transport,
            timeout=timeout,
            follow_redirects=True,
            max_redirects=5,
            headers={"User-Agent": USER_AGENT},
        )
        self.requests = 0  # how many requests went out (for tests and the run summary)
        self.listeners: list[Callable[[RequestRecord], None]] = []  # e.g. the crawl recorder

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "PoliteClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ rate limit

    def interval_for(self, host: str) -> float:
        interval = max(self.host_interval, self.host_intervals.get(host, 0.0))
        parser = self._robots.get(host)
        if parser is not None:
            delay = parser.crawl_delay(ROBOTS_AGENT)
            if delay is not None:
                interval = max(interval, min(float(delay), MAX_CRAWL_DELAY))
        return interval

    def _wait_turn(self, host: str) -> None:
        last = self._last.get(host)
        if last is not None:
            wait = last + self.interval_for(host) - self.clock.monotonic()
            if wait > 0:
                self.clock.sleep(wait)
        self._last[host] = self.clock.monotonic()

    # ---------------------------------------------------------------------- robots

    def robots_loaded(self, host: str) -> bool:
        """Whether this host's robots.txt has been read already (or is not asked for)."""
        return host.lower() in self._robots or host.lower() in self.robots_ignore_hosts

    def allowed(self, url: str) -> bool:
        """Whether robots.txt lets our bot fetch ``url`` (fetches robots.txt when needed)."""
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if host in self.robots_ignore_hosts:
            return True
        if host not in self._robots:
            self._robots[host] = self._load_robots(f"{parts.scheme}://{parts.netloc}/robots.txt")
        parser = self._robots[host]
        if parser is None:  # robots.txt unreachable or 5xx: stay away this run
            return False
        return parser.can_fetch(ROBOTS_AGENT, url)

    def _load_robots(self, robots_url: str) -> urllib.robotparser.RobotFileParser | None:
        entry = self.cache.get(robots_url)
        if entry is None or self.now() - entry.fetched_at > ROBOTS_TTL:
            try:
                r = self._send(
                    robots_url, self.host_headers.get(host_of(robots_url), {}), retries=0
                )
            except FetchError:
                return None
            if r.status >= 500:
                return None
            body = r.text() if 200 <= r.status < 300 else ""
            entry = CacheEntry(robots_url, body=body, status=r.status, fetched_at=self.now())
            self.cache.put(entry)
        parser = urllib.robotparser.RobotFileParser(robots_url)
        # 4xx: "unavailable", RFC 9309 says the crawler may access anything.
        parser.parse((entry.body or "").splitlines() if 200 <= entry.status < 300 else [])
        return parser

    # ------------------------------------------------------------------------- get

    def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        conditional: bool = True,
        secret_params: Mapping[str, str] | None = None,
    ) -> Response:
        """GET ``url`` politely. Raises :class:`RobotsDenied` or :class:`FetchError`.

        ``secret_params`` (e.g. ``{"api_key": ...}``) are appended to the query of the request
        that goes out, but ``url`` alone is used for the cache, the response and errors.
        """
        for gate in self.gates:
            gate(url)
        if not self.allowed(url):
            self._notify(_record(url, None, "robots", 0))
            raise RobotsDenied(f"robots.txt disallows {host_of(url)}{urlsplit(url).path}")
        send = {**self.host_headers.get(host_of(url), {}), **(headers or {})}
        entry = self.cache.get(url) if conditional else None
        if entry is not None:
            if entry.etag:
                send["If-None-Match"] = entry.etag
            if entry.last_modified:
                send["If-Modified-Since"] = entry.last_modified
        r = self._send(url, send, retries=self.retries, secret_params=secret_params)
        if r.status == 304:
            return Response(url, 304, b"", not_modified=True)
        if not 200 <= r.status < 300:
            raise FetchError(f"HTTP {r.status} from {host_of(url)}")
        return r

    def _notify(self, record: RequestRecord) -> None:
        for listener in self.listeners:
            try:
                listener(record)
            except Exception:  # a listener never breaks a crawl
                log.warning("request listener failed", exc_info=True)

    def remember(self, url: str, etag: str | None, last_modified: str | None) -> None:
        if etag or last_modified:
            self.cache.put(CacheEntry(url, etag, last_modified, fetched_at=self.now()))

    def _send(
        self,
        url: str,
        headers: Mapping[str, str],
        retries: int,
        secret_params: Mapping[str, str] | None = None,
    ) -> Response:
        host = host_of(url)
        attempt = 0
        while True:
            self._wait_turn(host)
            self.requests += 1
            retry_after: float | None = None
            began = time.monotonic()
            try:
                request_url = httpx.URL(url)
                if secret_params:
                    request_url = request_url.copy_merge_params(dict(secret_params))
                with self._http.stream("GET", request_url, headers=dict(headers)) as resp:
                    status = resp.status_code
                    if status in RETRY_STATUSES and attempt < retries:
                        retry_after = _retry_after(resp.headers.get("Retry-After"))
                        error = f"HTTP {status} from {host}"
                        self._notify(_record(url, status, "http-error", _ms_since(began)))
                    else:
                        body = _read_capped(resp, self.max_body or MAX_BODY)
                        if 200 <= status < 300:
                            self.remember(
                                url, resp.headers.get("ETag"), resp.headers.get("Last-Modified")
                            )
                        # With a secret in the query, never hand the real request URL back.
                        final = url if secret_params else str(resp.url)
                        self._notify(_record(url, status, _outcome(status), _ms_since(began)))
                        return Response(final, status, body)
            except httpx.TimeoutException:
                error = f"timeout talking to {host}"
                self._notify(_record(url, None, "timeout", _ms_since(began)))
            except httpx.HTTPError as e:
                error = f"network error talking to {host}: {type(e).__name__}"
                self._notify(_record(url, None, "network-error", _ms_since(began)))
            if attempt >= retries:
                raise FetchError(error)
            backoff = min(MAX_BACKOFF, BACKOFF_BASE * 2**attempt)
            self.clock.sleep(min(MAX_BACKOFF, max(backoff, retry_after or 0.0)))
            attempt += 1


def _ms_since(began: float) -> int:
    return max(0, round((time.monotonic() - began) * 1000))


def _outcome(status: int) -> str:
    if status == 304:
        return "not-modified"
    return "ok" if 200 <= status < 300 else "http-error"


def _retry_after(value: str | None) -> float | None:
    if value and value.strip().isdigit():
        return float(value.strip())
    return None


def _read_capped(resp: httpx.Response, limit: int) -> bytes:
    chunks: list[bytes] = []
    size = 0
    for chunk in resp.iter_bytes():
        size += len(chunk)
        if size > limit:
            raise FetchError(f"response from {host_of(str(resp.url))} is larger than {limit}")
        chunks.append(chunk)
    return b"".join(chunks)
