"""Bearer-token check for the collector's reports. The token is read from ``HUB_AGENT_TOKEN``
(the same agent token hub-tasks uses) on every request, so a rotated token applies at once."""

import hmac
import os
from typing import Annotated

from fastapi import Header, HTTPException, status

ENV_VAR = "HUB_AGENT_TOKEN"


def require_agent_token(authorization: Annotated[str, Header()] = "") -> None:
    """503 when the token is unset/empty; 401 when the header is missing or the token is wrong.

    The token is never logged and never echoed back.
    """
    expected = os.environ.get(ENV_VAR, "").strip()
    if not expected:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "reporting is not configured")
    scheme, _, given = authorization.partition(" ")
    # compare_digest runs for every request with a token, even with a wrong scheme.
    ok = hmac.compare_digest(given.strip().encode(), expected.encode())
    if scheme.lower() != "bearer" or not ok:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "unauthorized",
            headers={"WWW-Authenticate": "Bearer"},
        )
