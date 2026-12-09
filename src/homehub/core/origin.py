"""Refuse writes sent from another site's page (a second lock behind the SameSite cookie).

For every method except GET, HEAD and OPTIONS, on every path (core and modules):

1. take the ``Origin`` header; if there is none, the ``Referer`` header;
2. neither present: allow (curl, agents with a bearer token, Playwright's request API);
3. ``Origin: null`` (sandboxed frames, some redirects): refuse;
4. allow when the header's ``host[:port]`` equals the request's ``Host`` header, or when its
   ``scheme://host[:port]`` is in ``HUB_ALLOWED_ORIGINS``; else refuse.

Ports are compared as written: browsers leave the default port out of both ``Origin`` and
``Host``. ``X-Forwarded-Host`` is not trusted; ``HUB_ALLOWED_ORIGINS`` is the one escape hatch
for a proxy that rewrites ``Host``.
"""

import logging
from collections.abc import Collection, Iterable
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from homehub.core.invites import redact_link_tokens

log = logging.getLogger(__name__)

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
REFUSED = {"detail": "Cross-site request refused"}
_LOG_MAX = 200  # characters of a header or path in the log line


def _label(scheme: str, netloc: str) -> str:
    """``scheme://host[:port]`` for the log: no user info, path or query (a Referer has them)."""
    site = netloc.rpartition("@")[2]
    return (f"{scheme}://{site}" if scheme else site or "?")[:_LOG_MAX]


def foreign_origin(
    method: str,
    origin: str | None,
    referer: str | None,
    host: str | None,
    allowed: Collection[str] = (),
) -> str | None:
    """None when the request may pass; else the site it came from (for the log line).

    ``allowed`` holds lower-case ``scheme://host[:port]`` origins (``Settings.allowed_origins``).
    A blank header counts as absent.
    """
    if method.upper() in SAFE_METHODS:
        return None
    source = (origin or "").strip() or (referer or "").strip()
    if not source:
        return None
    if source.lower() == "null":
        return "null"
    try:
        parts = urlsplit(source)
    except ValueError:  # e.g. an unclosed IPv6 bracket
        return "?"
    scheme, netloc = parts.scheme.lower(), parts.netloc.lower()
    if not netloc:
        return _label(scheme, netloc)
    if netloc == (host or "").strip().lower():
        return None
    if scheme and f"{scheme}://{netloc}" in allowed:
        return None
    return _label(scheme, netloc)


class OriginCheck:
    """Pure ASGI middleware (modules stream request bodies); outermost of the core's own."""

    def __init__(self, app: ASGIApp, allowed: Iterable[str] = ()) -> None:
        self.app = app
        self.allowed = frozenset(allowed)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = Headers(scope=scope)
            method: str = scope["method"]
            host = headers.get("host")
            site = foreign_origin(
                method, headers.get("origin"), headers.get("referer"), host, self.allowed
            )
            if site is not None:
                # Never the cookies, the query or the body; link tokens in the path are masked.
                log.warning(
                    "cross-site request refused: origin %r, host %r, %s %r",
                    site,
                    (host or "")[:_LOG_MAX],
                    method[:16],
                    redact_link_tokens(scope["path"])[:_LOG_MAX],
                )
                await JSONResponse(REFUSED, status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)
