"""The weekly video link check (switch ``HUB_FITNESS_LINKCHECK``, off).

It asks YouTube's public oEmbed address whether each catalog video still exists: one request a
second, 10 s each, no key, no cookies, redirects not followed. The address is fixed and the
video id goes in as a query value after the validator's 11-character check, so the checker
cannot be pointed at another host. It returns :class:`~homehub_fitness.services.media_status.
Verdict` rows (the HTTP status, or None for no answer); ``services/media_status.apply`` turns
them into alive, dead or unsure. Log lines hold counts only, never a title or an id.
"""

import logging
import time
from collections.abc import Callable, Sequence

import httpx

from homehub_fitness.catalog.validate import VIDEO_ID_RE
from homehub_fitness.services.media_status import Verdict

OEMBED = "https://www.youtube.com/oembed"
WATCH = "https://www.youtube.com/watch?v="
GAP = 1.0  # seconds between two requests
TIMEOUT = 10.0
log = logging.getLogger("homehub_fitness.linkcheck")


def check(
    items: Sequence[tuple[str, str]],
    transport: httpx.BaseTransport | None = None,
    *,
    sleep: Callable[[float], None] = time.sleep,
    gap: float = GAP,
) -> list[Verdict]:
    """One verdict per (exercise id, video id), in order."""
    out: list[Verdict] = []
    with httpx.Client(
        transport=transport, timeout=TIMEOUT, follow_redirects=False, trust_env=False
    ) as client:
        for n, (exercise_id, video_id) in enumerate(items):
            if not VIDEO_ID_RE.match(video_id):
                out.append(Verdict(exercise_id, video_id, None))
                continue
            if n:
                sleep(gap)
            params = {"url": WATCH + video_id, "format": "json"}
            try:
                code: int | None = client.get(OEMBED, params=params).status_code
            except httpx.HTTPError:
                code = None
            out.append(Verdict(exercise_id, video_id, code))
    answered = sum(v.code is not None for v in out)
    log.info("link check: %d videos, %d answered", len(out), answered)
    return out
