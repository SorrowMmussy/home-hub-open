"""``GET /api/fitness/media/exercises/{file}``: a catalog picture for the Hub.

Login like every fitness route. The name is looked up in the catalog's own table of picture
files (``Media.paths``): the path served is the one the catalog built, never one made from what
was asked, so ``..`` or an absolute path finds nothing (404). The name holds 8 hex of the
file's hash, so the answer may be cached for a year.
"""

from fastapi import APIRouter, Response

from homehub_fitness.api.deps import C
from homehub_fitness.services.common import not_found

router = APIRouter()
CACHE = "private, max-age=31536000, immutable"


@router.get("/media/exercises/{file}")
def picture(ctx: C, file: str) -> Response:
    path = ctx.catalog.media.paths.get(file)
    if path is None or not path.is_file():
        not_found("picture")
    return Response(
        content=path.read_bytes(),
        media_type="image/png",
        headers={"Cache-Control": CACHE, "X-Content-Type-Options": "nosniff"},
    )
