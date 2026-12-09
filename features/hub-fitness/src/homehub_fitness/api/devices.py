"""Watch data in the Hub: the switch, a file, the activities.

``POST /devices/activities`` takes the raw file as the request body
(``application/octet-stream``; a ``.fit`` file, or the zip Garmin's "Export Original" gives):
no multipart, so no new dependency. The body is read with a hard cap of 8 MB whatever the
headers say, then read and stored off the event loop. Any other content type is refused: a
page on another site cannot send this type without asking first, so nobody's browser can be
made to upload for them. Nothing of the file is kept but the numbers of
``services/devices.py``; the web process opens no connection.

Errors: 413 ``too_big``, 400 ``not_a_fit_file`` (the message says what was wrong: not a FIT
file, damaged, too long, no activity in it, a bad zip), 409 ``watch_off`` (the member has not
switched watch data on), 415 ``bad_type``, 429 ``too_many`` (10 files a day, as in the bot:
a crafted file costs up to 5 s of the web process's CPU).
"""

import threading
from collections import deque
from datetime import datetime, timedelta
from typing import Annotated, Any, NoReturn

from fastapi import APIRouter, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool

from homehub_fitness.api.deps import C
from homehub_fitness.schemas import ActivityMatchIn, Day, Id, WatchIn
from homehub_fitness.services import devices
from homehub_fitness.services.common import fail

router = APIRouter()
BODY_TYPE = "application/octet-stream"
UPLOADS_A_DAY = 10  # the bot's own cap (bot/limits.DAILY["watch"]); counted per web process


class _Uploads:
    """Each member's uploads of the last 24 hours, in this process (a restart forgets them,
    which errs on the member's side). Every try counts, a refused file too."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._times: dict[int, deque[datetime]] = {}

    def take(self, member_id: int, now: datetime) -> bool:
        with self._lock:
            times = self._times.setdefault(member_id, deque())
            while times and now - times[0] >= timedelta(days=1):
                times.popleft()
            if len(times) >= UPLOADS_A_DAY:
                return False
            times.append(now)
            return True


def _uploads(request: Request) -> _Uploads:
    state = request.app.state
    if not isinstance(getattr(state, "fitness_uploads", None), _Uploads):
        state.fitness_uploads = _Uploads()
    return state.fitness_uploads  # type: ignore[no-any-return]


@router.get("/devices/watch")
def get_watch(ctx: C) -> dict[str, Any]:
    """The member's switch, how many activities are kept, and the text to agree to."""
    return devices.state(ctx)


@router.put("/devices/watch")
def put_watch(ctx: C, body: WatchIn) -> dict[str, Any]:
    """``on: true`` says yes to the text of ``GET /devices/watch``. Off keeps what is there."""
    return devices.set_watch(ctx, body.on)


def _refused(exc: devices.FitRefused) -> NoReturn:
    if exc.reason == "too_big":
        fail(413, "too_big", exc.message)
    fail(400, "not_a_fit_file", exc.message)


@router.post("/devices/activities", status_code=status.HTTP_201_CREATED)
async def upload(request: Request, ctx: C, response: Response) -> dict[str, Any]:
    """A watch file becomes an activity next to its session. 201 the activity, its match and
    the sessions to choose from when the matcher could not decide; 200 when it was there
    already (``duplicate``)."""
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if kind != BODY_TYPE:
        fail(415, "bad_type", f"Send the file itself as {BODY_TYPE}")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > devices.MAX_BYTES:
        fail(413, "too_big", devices.REFUSALS["too_big"])
    if not _uploads(request).take(ctx.user_id, ctx.now()):
        fail(429, "too_many", f"{UPLOADS_A_DAY} watch files a day at most. Try again tomorrow")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > devices.MAX_BYTES:
            fail(413, "too_big", devices.REFUSALS["too_big"])
        chunks.append(chunk)

    def work() -> dict[str, Any]:
        try:
            return devices.ingest_fit(ctx, b"".join(chunks))
        except devices.FitRefused as exc:
            _refused(exc)

    out = await run_in_threadpool(work)
    if out["duplicate"]:
        response.status_code = status.HTTP_200_OK
    return out


@router.get("/devices/activities")
def list_activities(
    ctx: C,
    start: Annotated[Day | None, Query(alias="from")] = None,
    end: Annotated[Day | None, Query(alias="to")] = None,
) -> dict[str, Any]:
    return devices.listed(ctx, start, end)


@router.delete("/devices/activities")
def delete_all(ctx: C) -> dict[str, Any]:
    """Delete all of the member's watch data in one go. The switch stays as it is."""
    return {"deleted": devices.delete_all_for(ctx)}


@router.get("/devices/activities/{activity_id}")
def get_activity(ctx: C, activity_id: Id) -> dict[str, Any]:
    return devices.get(ctx, activity_id)


@router.post("/devices/activities/{activity_id}/match")
def match(ctx: C, activity_id: Id, body: ActivityMatchIn) -> dict[str, Any]:
    """Put the activity on a session of the member's, or on none (``workout_id: null``)."""
    return devices.rematch(ctx, activity_id, body.workout_id)


@router.delete("/devices/activities/{activity_id}", status_code=204)
def delete_activity(ctx: C, activity_id: Id) -> Response:
    devices.delete(ctx, activity_id)
    return Response(status_code=204)
