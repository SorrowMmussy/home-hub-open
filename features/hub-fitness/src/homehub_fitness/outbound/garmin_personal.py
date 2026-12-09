"""The owner's own Garmin data (switch ``HUB_FITNESS_GARMIN``).

Garmin's **Personal API**: pull only, one's own data, no approval. Its key is personal: Garmin's
terms let it serve only the person who made it, so the bot holds one key, the owner's, and pulls
one member's data with it (``HUB_FITNESS_GARMIN_MEMBER``). Paths and shapes are Garmin's own
OpenAPI file (read 2026-11-30 from the Personal API's Swagger page; the field names the code
reads are kept in ``tests/outbound/garmin_shapes.json``) and its Apache-2.0 sample client.

- **The key** is read from its file by the caller and lives in this object only (``repr``
  hides it). It is swapped for a token: ``POST`` the token path with ``Authorization: ApiKey
  <key>``; the answer's body is the token (a JWT) and its ``exp`` says when it ends (24 hours
  at most). The token is kept in memory until 5 minutes before its end, and nowhere else. No
  refresh token exists: a new exchange is the refresh.
- **Data calls** send ``Authorization: Bearer <token>``. One fixed host,
  ``personal.connectapi.garmin.com``; redirects are not followed (a 3xx is an error, so no
  answer can send the token anywhere else); ``trust_env`` off (no proxy from the environment).
  An answer is read with a cap (JSON 2 MB, the activity file 8 MB) whatever its headers say.
- **Answers to errors**: 401 on a data call drops the token and tries one new exchange; 401 or
  403 on the exchange is :class:`KeyExpired` (an ended or deleted key: the owner makes a new
  one). 429 is :class:`RateLimited` with Garmin's ``Retry-After`` (15 minutes when it gives
  none). Anything else is :class:`GarminError` with a short code of our own. **No error, log
  line or ``repr`` holds the key, the token or Garmin's text**: an answer may repeat what was
  sent, so only the status number leaves this module.
- **A budget**: every request counts (:attr:`GarminPersonal.calls`); with ``budget`` spent the
  next request is refused before it is sent (``limit``). Garmin publishes no limits; the job
  keeps under 30 a day.

Only the bot process imports this module (``services/``, ``api/`` and ``engine/`` import
nothing from ``outbound/``: a test checks).
"""

import base64
import binascii
import json
import logging
import math
import time
from collections.abc import Callable
from datetime import date
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

HOST = "personal.connectapi.garmin.com"
BASE = f"https://{HOST}"
TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"  # noqa: S105
ACTIVITIES_PATH = "/activitylist-service/activities/search/activities"
FILE_PATH = "/download-service/files/activity/{id}"
SLEEP_PATH = "/sleep-service/sleep/dailySleep"
HRV_PATH = "/hrv-service/hrv/{day}"
SUMMARY_PATH = "/usersummary-service/usersummary/daily"

TIMEOUT = 10.0  # each connect and read (30 s each let a slow Garmin hold the bot)
RUN_MAX_S = 60.0  # one job run's requests, all told (:attr:`GarminPersonal.deadline`)
TOKEN_MARGIN_S = 300.0  # a token is not used in its last 5 minutes
TOKEN_MAX_S = 24 * 3600.0  # Garmin's tokens last 24 hours at most
MAX_TOKEN_BYTES = 8 * 1024
MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_FILE_BYTES = 8 * 1024 * 1024  # services/devices.MAX_BYTES: the zip itself, before unzip
MAX_ACTIVITIES = 50  # activities asked for in one list
RETRY_AFTER_S = 15 * 60.0  # a 429 without its own Retry-After
RETRY_AFTER_MAX_S = 24 * 3600.0
log = logging.getLogger("homehub_fitness.garmin")


class GarminError(Exception):
    """A call that did not give data. ``code``: ``network``, ``server`` (5xx), ``refused``
    (403 on a data call), ``status`` (any other unexpected status), ``redirect``, ``too_big``,
    ``bad_answer``, ``limit`` (the budget is spent), ``key_expired``, ``rate_limited``. The
    message is the code: never the key, the token or Garmin's own text."""

    def __init__(self, code: str, status: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


class KeyExpired(GarminError):
    """The key was refused when swapped for a token (401 or 403): ended, deleted or wrong."""

    def __init__(self, status: int | None = None) -> None:
        super().__init__("key_expired", status)


class RateLimited(GarminError):
    """429: wait ``retry_after`` seconds."""

    def __init__(self, retry_after: float) -> None:
        super().__init__("rate_limited", 429)
        self.retry_after = retry_after


def _retry_after(value: str | None, now: float) -> float:
    """Seconds from Garmin's ``Retry-After`` (seconds or an HTTP date), else 15 minutes."""
    if value:
        text = value.strip()
        if text.isdecimal():
            return min(float(text), RETRY_AFTER_MAX_S)
        try:
            at = parsedate_to_datetime(text).timestamp()
        except (TypeError, ValueError, IndexError, OverflowError):
            return RETRY_AFTER_S
        return min(max(0.0, at - now), RETRY_AFTER_MAX_S)
    return RETRY_AFTER_S


def token_ends(token: str, now: float) -> float:
    """When a token ends: the JWT's ``exp`` (read, not verified: Garmin checks it, we only plan
    with it), at most 24 hours from ``now``; a token without one is given 24 hours."""
    try:
        part = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        exp = float(claims["exp"])
    except (
        IndexError, KeyError, TypeError, ValueError, binascii.Error, UnicodeDecodeError,
        OverflowError, RecursionError,
    ):  # fmt: skip
        return now + TOKEN_MAX_S
    if not math.isfinite(exp) or exp <= now + TOKEN_MARGIN_S:
        # an end already past (or about to be) is no plan: the token would be swapped again
        # before every call; a 401 drops it if it really ended
        return now + TOKEN_MAX_S
    return min(exp, now + TOKEN_MAX_S)


def _clean_token(body: bytes) -> str:
    """The token the exchange answered: printable ASCII without spaces, else ``bad_answer``."""
    try:
        text = body.decode("ascii").strip()
    except UnicodeDecodeError:
        raise GarminError("bad_answer") from None
    if not text or len(text) > MAX_TOKEN_BYTES or not all(33 <= ord(ch) < 127 for ch in text):
        raise GarminError("bad_answer")
    if text.startswith(("{", "[")):  # a JSON body: the token may sit in a field of it
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            raise GarminError("bad_answer") from None
        value = data.get("access_token") if isinstance(data, dict) else None
        if not isinstance(value, str):
            raise GarminError("bad_answer")
        return _clean_token(value.encode("ascii", "replace"))
    return text


class GarminPersonal:
    """A client of the Personal API for one key. ``transport``: the tests' fake (none: the
    network). ``budget``: requests it may still send (``None``: no limit of its own)."""

    def __init__(
        self,
        key: str,
        transport: httpx.BaseTransport | None = None,
        *,
        clock: Callable[[], float] = time.time,
        timeout: float = TIMEOUT,
        budget: int | None = None,
    ) -> None:
        self._key = key.strip()
        self._transport = transport
        self._clock = clock
        self._timeout = timeout
        self._token: str | None = None
        self._until = 0.0
        self.calls = 0
        self.budget = budget
        # a time (of ``clock``) after which no request starts and no body is read further:
        # the job's run has its total; None: no limit of its own
        self.deadline: float | None = None

    def __repr__(self) -> str:
        return "GarminPersonal(key=[hidden])"

    # --- plumbing -----------------------------------------------------------------------------

    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url=BASE,
            transport=self._transport,
            timeout=self._timeout,
            follow_redirects=False,
            trust_env=False,
        )

    def _send(
        self, method: str, path: str, *, headers: dict[str, str], params: dict[str, Any] | None,
        cap: int, name: str,
    ) -> tuple[int, bytes, httpx.Headers]:  # fmt: skip
        """One request to the fixed host; its status, its body (read up to ``cap``) and its
        headers. Network trouble, a redirect and an oversized body are :class:`GarminError`."""
        if self.budget is not None and self.calls >= self.budget:
            raise GarminError("limit")
        if self._late():
            raise GarminError("slow")
        self.calls += 1
        try:
            with self._client() as client:
                request = client.build_request(method, path, headers=headers, params=params)
                if request.url.host != HOST or request.url.scheme != "https":
                    raise GarminError("redirect")  # never: the paths are ours. Checked anyway
                response = client.send(request, stream=True)
                try:
                    status = response.status_code
                    if 300 <= status < 400:
                        log.info("garmin %s: %d", name, status)
                        raise GarminError("redirect", status)
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body += chunk
                        if len(body) > cap:
                            raise GarminError("too_big", status)
                        if self._late():
                            raise GarminError("slow", status)
                    return status, bytes(body), response.headers
                finally:
                    response.close()
        except GarminError:
            raise
        except httpx.HTTPError:  # its text names the address, never a header; not kept anyway
            log.info("garmin %s: no answer", name)
            raise GarminError("network") from None
        except (OSError, ValueError):  # a body that cannot be decoded, a socket error
            log.info("garmin %s: no answer", name)
            raise GarminError("network") from None

    def now(self) -> float:
        """This client's clock (the deadline is a time of it)."""
        return self._clock()

    def _late(self) -> bool:
        return self.deadline is not None and self._clock() > self.deadline

    def token(self) -> str:
        """A token for the data calls: the one held, until 5 minutes before its end; else a new
        exchange of the key (one request)."""
        now = self._clock()
        if self._token is not None and now < self._until - TOKEN_MARGIN_S:
            return self._token
        self._token = None
        if not self._key:
            raise KeyExpired()
        headers = {"Authorization": f"ApiKey {self._key}", "Accept": "*/*"}
        status, body, answer = self._send(
            "POST", TOKEN_PATH, headers=headers, params=None, cap=MAX_TOKEN_BYTES, name="token"
        )
        log.info("garmin token: %d", status)
        if status in (401, 403):
            raise KeyExpired(status)
        self._raise_for(status, answer, "token")
        token = _clean_token(body)
        self._token, self._until = token, token_ends(token, now)
        return token

    def _raise_for(self, status: int, headers: httpx.Headers, name: str) -> None:
        if 200 <= status < 300:
            return
        if status == 429:
            raise RateLimited(_retry_after(headers.get("retry-after"), self._clock()))
        if status >= 500:
            raise GarminError("server", status)
        if status == 403:
            raise GarminError("refused", status)
        raise GarminError("status", status)

    def _get(
        self, path: str, name: str, *, params: dict[str, Any] | None = None,
        cap: int = MAX_JSON_BYTES, accept: str = "application/json",
    ) -> tuple[int, bytes]:  # fmt: skip
        """A data call with the token; one new exchange after a 401."""
        for attempt in (1, 2):
            headers = {"Authorization": f"Bearer {self.token()}", "Accept": accept}
            status, body, answer = self._send(
                "GET", path, headers=headers, params=params, cap=cap, name=name
            )
            log.info("garmin %s: %d", name, status)
            if status == 401 and attempt == 1:
                self._token = None  # revoked before its time: one new exchange
                continue
            if status == 401:
                raise KeyExpired(status)
            self._raise_for(status, answer, name)
            return status, body
        raise GarminError("status", 401)  # pragma: no cover - the loop returns or raises

    def _json(self, path: str, name: str, params: dict[str, Any] | None = None) -> Any:
        status, body = self._get(path, name, params=params)
        if status == 204 or not body.strip():
            return None
        try:
            return json.loads(body)
        except (ValueError, RecursionError):  # 50 KB of "[" is valid JSON's nesting, too deep
            raise GarminError("bad_answer", status) from None

    # --- the calls ----------------------------------------------------------------------------

    def activities(self, start: date, end: date) -> list[dict[str, Any]]:
        """The activities that started from ``start`` to ``end`` (local dates, both included),
        newest first, at most 50. Each is Garmin's summary as it came: the caller takes the few
        fields it keeps and drops the rest (names, places, coordinates are in it)."""
        params = {
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "start": 0,
            "limit": MAX_ACTIVITIES,
        }
        data = self._json(ACTIVITIES_PATH, "activities", params)
        if isinstance(data, dict):  # the app's shape: the list inside an object
            if "activities" not in data and "activityList" not in data:
                raise GarminError("bad_answer")  # an error object is no "nothing"
            data = data.get("activities", data.get("activityList"))
        if data is None:
            return []
        if not isinstance(data, list):
            raise GarminError("bad_answer")
        return [a for a in data[:MAX_ACTIVITIES] if isinstance(a, dict)]

    def activity_file(self, activity_id: int) -> bytes:
        """The original file of one activity, as Garmin gives it: a zip with the ``.fit`` in it
        (``services/devices.read_upload`` opens it with its limits). At most 8 MB."""
        if isinstance(activity_id, bool) or not isinstance(activity_id, int) or activity_id <= 0:
            raise GarminError("bad_answer")
        path = FILE_PATH.format(id=activity_id)
        accept = "application/zip, application/x-zip-compressed, application/octet-stream"
        status, body = self._get(path, "file", cap=MAX_FILE_BYTES, accept=accept)
        if status == 204 or not body:
            raise GarminError("bad_answer", status)
        return body

    def sleep(self, day: date) -> dict[str, Any] | None:
        """The night that ended on ``day`` (Garmin's ``DailySleepDTO``), or ``None``."""
        data = self._json(SLEEP_PATH, "sleep", {"date": day.isoformat()})
        if isinstance(data, dict) and isinstance(data.get("dailySleepDTO"), dict):
            data = data["dailySleepDTO"]  # the app's shape wraps it
        return data if isinstance(data, dict) else None

    def hrv(self, day: date) -> dict[str, Any] | None:
        """The night's HRV summary (``HrvChartDTO.hrvSummary``), or ``None`` (204: no data)."""
        data = self._json(HRV_PATH.format(day=day.isoformat()), "hrv")
        summary = data.get("hrvSummary") if isinstance(data, dict) else None
        return summary if isinstance(summary, dict) else None

    def summary(self, day: date) -> dict[str, Any] | None:
        """The day's summary (``UserDailySummaryDto``): resting heart rate, Body Battery, stress."""
        data = self._json(SUMMARY_PATH, "summary", {"calendarDate": day.isoformat()})
        return data if isinstance(data, dict) else None

    def day(self, day: date) -> dict[str, Any] | None:
        """Sleep, HRV, resting heart rate, Body Battery and stress of ``day`` as Garmin gave
        them (three requests), or ``None`` with one request when the night is not there yet (the
        watch has not synced). The caller range-checks every value it keeps."""
        sleep = self.sleep(day)
        if sleep is None or not isinstance(sleep.get("sleepTimeSeconds"), int | float):
            return None
        return {"sleep": sleep, "hrv": self.hrv(day), "summary": self.summary(day)}
