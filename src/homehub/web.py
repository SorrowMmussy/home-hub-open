"""Serve the built web app (``web/dist``) with a fallback for client-side routes."""

import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, status
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette._utils import get_route_path
from starlette.types import Receive, Scope, Send

log = logging.getLogger(__name__)

# Source checkout layout: <repo>/src/homehub/web.py -> <repo>/web/dist
DEFAULT_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"

# FastAPI's own pages. With HUB_API_DOCS=true their routes answer first; otherwise they are a 404,
# not the app.
_API_DOCS = {"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}

_NO_CACHE = {"Cache-Control": "no-cache"}
_IMMUTABLE = {"Cache-Control": "public, max-age=31536000, immutable"}


class _ImmutableStatic(StaticFiles):
    """Vite fingerprints everything in /assets, so it can be cached forever."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers.update(_IMMUTABLE)
        return response


def mount_web(app: FastAPI, dist: Path | None) -> bool:
    """Serve the SPA at ``/``. Returns False (and logs why) when there is nothing to serve.

    The app is the router's ``default``: it answers only what no route (normal or
    low-priority) matched, so the order of this call does not matter.
    """
    dist = (dist or DEFAULT_DIST).resolve()
    index = dist / "index.html"
    if not index.is_file():
        log.warning(
            "web UI not served: %s not found. Build it with `pnpm build` in web/ "
            "or set HUB_WEB_DIST. The API at /api is unaffected.",
            index,
        )
        return False

    if (dist / "assets").is_dir():
        app.mount("/assets", _ImmutableStatic(directory=dist / "assets"), name="web-assets")

    # The SPA is the router's fallback, not a route: it runs only after every normal route,
    # redirect_slashes and FastAPI's low-priority routes (``router.frontend``) found nothing. A
    # catch-all route would shadow module frontends and hide module routes from the gate.
    async def fallback(scope: Scope, receive: Receive, send: Send) -> None:
        path = get_route_path(scope)
        if scope["type"] != "http" or path == "/api" or path.startswith("/api/"):
            # Anything under /api that no router handled is a JSON 404, never the HTML app. A
            # known path with the wrong method already got its 405 from the router.
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
        if path in _API_DOCS:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
        if scope["method"] not in ("GET", "HEAD"):
            raise HTTPException(
                status.HTTP_405_METHOD_NOT_ALLOWED, "Method Not Allowed", {"Allow": "GET, HEAD"}
            )
        response: Response = FileResponse(index, media_type="text/html", headers=_NO_CACHE)
        # Real files at the root (favicon, theme-init.js) are served as themselves.
        rel = path.lstrip("/")
        if rel:
            candidate = (dist / rel).resolve()
            if candidate.is_relative_to(dist) and candidate.is_file():
                response = FileResponse(candidate)
        await response(scope, receive, send)

    app.router.default = fallback
    log.info("serving web UI from %s", dist)
    return True
