"""Bearer-token check for agent writes. The token is read from ``HUB_AGENT_TOKEN``."""

import hmac
import os
from typing import Annotated

from fastapi import Header, HTTPException, status

ENV_VAR = "HUB_AGENT_TOKEN"


def require_agent_token(authorization: Annotated[str, Header()] = "") -> None:
    """403 when the token is unset/empty, the header is missing, or the token is wrong.

    The token is never logged and never echoed back.
    """
    expected = os.environ.get(ENV_VAR, "").strip()
    scheme, _, given = authorization.partition(" ")
    if (
        not expected
        or scheme.lower() != "bearer"
        or not hmac.compare_digest(given.strip().encode(), expected.encode())
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
