"""Home Hub status module.

- ``POST /api/status/report``: the collector on the host pushes its latest checks (agent token).
- ``GET /api/status``: the status page reads them (normal Hub login).

The page shows the owner's machines, so the module is ``grant`` + ``none``: one report for the whole
Hub, closed to other people unless the owner grants it. The collector sends no cookie, so the
core gate lets it through to the agent-token check.
"""

from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from homehub.core.deps import CurrentUser
from homehub.modules import ModuleContext, ModuleSpec
from pydantic import ValidationError

from homehub_status.auth import require_agent_token
from homehub_status.models import Report, StatusResponse
from homehub_status.service import StatusService

__all__ = ["MAX_BODY_BYTES", "register"]

MAX_BODY_BYTES = 64 * 1024


async def _read_capped(request: Request) -> bytes:
    """The request body, or 413 as soon as it is larger than ``MAX_BODY_BYTES``."""
    too_large = HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "report is larger than 64 KB")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise too_large
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise too_large
    return bytes(body)


def register(
    app: FastAPI,
    ctx: ModuleContext,
    *,
    service: StatusService | None = None,
) -> Path | None:
    """Mount the status routes. ``service`` is injectable for tests; there are no migrations."""
    ctx.declare(ModuleSpec(access="grant", spaces="none"))
    svc = service or StatusService()
    router = APIRouter(prefix="/api/status", tags=["status"])

    @router.get("", response_model=StatusResponse)
    def get_status(user: CurrentUser) -> StatusResponse:
        return svc.get()

    @router.post(
        "/report",
        status_code=status.HTTP_204_NO_CONTENT,
        dependencies=[Depends(require_agent_token)],
    )
    async def post_report(request: Request) -> Response:
        body = await _read_capped(request)
        try:
            report = Report.model_validate_json(body)
        except ValidationError as e:
            raise RequestValidationError(
                e.errors(include_url=False, include_context=False, include_input=False)
            ) from None
        svc.store(report)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    app.include_router(router)
    return None
