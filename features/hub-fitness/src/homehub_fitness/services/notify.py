"""A member's notification choices: ``fitness_notify``.

Off until the member opts in. The row is made on the first change; until then the defaults
answer. The rules :func:`put` keeps:

- **Channel.** ``telegram`` needs a linked Telegram account. ``email`` and ``both`` need an
  address the member proved with a code (``services/emails``: state ``active``).
- **Time.** The member's local time, 15-minute steps, 06:00 to 22:00.
- **Zone.** An IANA name ``ZoneInfo`` knows, within 3 hours of the module's zone (offsets
  compared at that moment). Logs and "today" are still dated in the module's zone, so a far
  zone would date a preview's session a day off; the member's zone only moves the clock.
  A stored zone that drifts out of the band (a clock change on one side only) falls back to
  the module's zone when read (:func:`local_now`).

Switching the preview on or off writes an audit row (``preview_on``, ``preview_off``: the
consent for this feature, recorded). Nothing here sends anything.
"""

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from homehub_fitness.models import CARD_MODES, PREVIEW_MODES, Notify
from homehub_fitness.schemas import NotifyIn
from homehub_fitness.services import emails, members
from homehub_fitness.services.common import Ctx, fail, iso

DEFAULTS: dict[str, Any] = {
    "tz": None,
    "preview": "off",
    "preview_time": "18:00",
    "cards": "new",
    "recap": False,
    "ask_effort": False,
}
FIELDS = tuple(DEFAULTS)
TIME_FIRST, TIME_LAST, TIME_STEP = 6 * 60, 22 * 60, 15  # minutes of the day
LAST_SEND = "23:30"  # nothing is sent at or after this local time
ZONE_BAND = timedelta(hours=3)
TELEGRAM_MODES = frozenset({"telegram", "both"})
EMAIL_MODES = emails.MAIL_CHANNELS  # email, both
_ZONE = re.compile(r"[A-Za-z][A-Za-z0-9_+\-]*(?:/[A-Za-z0-9_+\-]+){0,2}")
_TIME = re.compile(r"(\d{1,2})(?:[:.](\d{2}))?")
_HHMM = re.compile(r"\d{2}:\d{2}")
FAR_ZONE = "Only zones near {tz} for now"


def row(db: Session, member_id: int) -> Notify | None:
    return db.get(Notify, member_id)


def zone(name: str | None) -> ZoneInfo | None:
    """The zone of an IANA name, or None when it is not one (never a path, never a guess)."""
    if not name or len(name) > 40 or _ZONE.fullmatch(name) is None:
        return None
    try:
        return ZoneInfo(name)
    except (LookupError, ValueError, OSError):
        return None


def zone_name(text: str) -> str | None:
    """A typed zone as its IANA name: as typed, else with each part capitalised
    (``europe/riga`` → ``Europe/Riga``)."""
    typed = text.strip()
    for candidate in (typed, "/".join(part.title() for part in typed.split("/"))):
        if zone(candidate) is not None:
            return candidate
    return None


def _aware(now: datetime) -> datetime:
    return now.replace(tzinfo=UTC)


def near(name: str, module_tz: str, now: datetime) -> bool:
    """Is that zone within 3 hours of the module's, at ``now`` (naive UTC)?"""
    there, here = zone(name), ZoneInfo(module_tz)
    if there is None:
        return False
    at = _aware(now)
    a, b = at.astimezone(there).utcoffset(), at.astimezone(here).utcoffset()
    return a is not None and b is not None and abs(a - b) <= ZONE_BAND


def parse_time(text: str) -> str | None:
    """A typed time as ``HH:MM``: "19:30", "19.30", "7" (= 07:00). None when it is not a time
    in 15-minute steps from 06:00 to 22:00."""
    m = _TIME.fullmatch(text.strip())
    if m is None:
        return None
    minutes = int(m.group(1)) * 60 + int(m.group(2) or 0)
    if int(m.group(2) or 0) > 59 or not TIME_FIRST <= minutes <= TIME_LAST or minutes % TIME_STEP:
        return None
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def local_now(n: Notify | None, now: datetime, module_tz: str) -> datetime:
    """``now`` (naive UTC) on the member's own clock: their zone when it is still valid and
    inside the band, else the module's."""
    name = n.tz if n is not None else None
    use = name if name and near(name, module_tz, now) else module_tz
    return _aware(now).astimezone(ZoneInfo(use))


def values(n: Notify | None) -> dict[str, Any]:
    return dict(DEFAULTS) if n is None else {k: getattr(n, k) for k in FIELDS}


def get(ctx: Ctx) -> dict[str, Any]:
    """The member's choices (the defaults before the first change), the module's zone and what
    each channel can do: ``telegram: {linked, can_dm}``, ``email: {state, label, masked}``
    (``services/emails.screen``; never the address)."""
    n = row(ctx.db, ctx.user_id)
    member = members.get(ctx.db, ctx.user_id)
    linked = member is not None and member.tg_user_id is not None
    return values(n) | {
        "updated_at": iso(n.updated_at) if n is not None else None,
        "tz_default": ctx.config.tz,
        "telegram": {"linked": linked, "can_dm": bool(linked and member and member.can_dm)},
        "email": emails.screen(emails.row(ctx.db, ctx.user_id)),
    }


def put(ctx: Ctx, body: NotifyIn) -> dict[str, Any]:
    """Change the fields sent; the others stay. Commits. Errors: 422 ``bad_zone``, ``far_zone``,
    ``bad_time``; 409 ``no_telegram`` (also for switching ``recap`` or ``ask_effort`` on:
    both come in Telegram), ``no_email``."""
    n = row(ctx.db, ctx.user_id)
    new = values(n)
    now = ctx.now()
    if "tz" in body.model_fields_set:
        new["tz"] = _checked_zone(body.tz, ctx.config.tz, now)
    if body.preview_time is not None:
        ok = _HHMM.fullmatch(body.preview_time) is not None
        if not ok or parse_time(body.preview_time) != body.preview_time:
            fail(422, "bad_time", "A time from 06:00 to 22:00, in 15-minute steps")
        new["preview_time"] = body.preview_time
    if body.cards is not None:
        new["cards"] = body.cards
    for switch in ("recap", "ask_effort"):  # both are sent in Telegram only
        value = getattr(body, switch)
        if value is not None:
            if value and not _linked(ctx):
                fail(409, "no_telegram", "Link Telegram first")
            new[switch] = value
    if body.preview is not None:
        new["preview"] = _checked_channel(ctx, body.preview)
    if new == values(n):
        return get(ctx)  # nothing changes: no row is made for it
    if new["preview"] not in PREVIEW_MODES or new["cards"] not in CARD_MODES:
        fail(422, "bad_value", "Unknown value")  # pragma: no cover - the schema's literals
    was = n.preview if n is not None else "off"
    if n is None:
        n = Notify(user_id=ctx.user_id)
        ctx.db.add(n)
    for name in FIELDS:
        setattr(n, name, new[name])
    n.updated_at = now
    ctx.db.flush()
    if (was == "off") != (n.preview == "off"):
        code = "preview_off" if n.preview == "off" else "preview_on"
        members.audit(ctx.db, code, now, actor_id=ctx.user_id, subject_id=ctx.user_id)
    ctx.db.commit()
    return get(ctx)


def _checked_zone(name: str | None, module_tz: str, now: datetime) -> str | None:
    if name is None or not name.strip():
        return None  # the module's zone
    found = zone_name(name)
    if found is None:
        fail(422, "bad_zone", "Not a time zone name (for example Europe/Vilnius)")
    if not near(found, module_tz, now):
        fail(422, "far_zone", FAR_ZONE.format(tz=module_tz.rsplit("/", 1)[-1].replace("_", " ")))
    return None if found == module_tz else found


def _checked_channel(ctx: Ctx, preview: str) -> str:
    if preview in EMAIL_MODES:
        found = emails.row(ctx.db, ctx.user_id)
        if found is None or found.state != "active":
            fail(409, "no_email", "Prove an email address first (/email in the bot)")
    if preview in TELEGRAM_MODES:
        member = members.get(ctx.db, ctx.user_id)
        if member is None or member.tg_user_id is None:
            fail(409, "no_telegram", "Link Telegram first")
    return preview


def _linked(ctx: Ctx) -> bool:
    member = members.get(ctx.db, ctx.user_id)
    return member is not None and member.tg_user_id is not None


def with_telegram(preview: str) -> str:
    """The channel once Telegram is switched on: ``off`` → ``telegram``, ``email`` → ``both``."""
    return "both" if preview in EMAIL_MODES else "telegram"


def without_telegram(preview: str) -> str:
    """The channel once Telegram is switched off: ``both`` → ``email``, else ``off``."""
    return "email" if preview in EMAIL_MODES else "off"
