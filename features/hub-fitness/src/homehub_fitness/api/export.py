"""Export every fitness row of the member as one JSON attachment."""

import json

from fastapi import APIRouter, Response

from homehub_fitness.api.deps import C
from homehub_fitness.services import account

router = APIRouter()


@router.get("/export")
def export(ctx: C) -> Response:
    body = json.dumps(account.export(ctx), ensure_ascii=False, indent=1)
    name = f"fitness-export-{ctx.today.isoformat()}.json"
    return Response(
        body,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
