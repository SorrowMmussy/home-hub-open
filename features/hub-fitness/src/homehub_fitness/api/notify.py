"""Notification choices: ``/notify`` and its email.

The member's own row: the preview channel, the time, the time zone, the picture cards; and the
member's mail address (``/notify/email``): the email text to agree to, the address (sealed at
once; the owner approves the member before anything is mailed), the code from the mail, stop.
No profile is needed. The web process never sends anything: the bot reads the rows when the
member's time comes, and mails the code after the owner's approval. An address is never
answered back, only its masked form.
"""

from typing import Any

from fastapi import APIRouter

from homehub_fitness.api.deps import C
from homehub_fitness.schemas import CodeIn, EmailIn, NotifyIn
from homehub_fitness.services import emails, notify
from homehub_fitness.services.common import fail

router = APIRouter()


@router.get("/notify")
def get_notify(ctx: C) -> dict[str, Any]:
    return notify.get(ctx)


@router.put("/notify")
def put_notify(ctx: C, body: NotifyIn) -> dict[str, Any]:
    return notify.put(ctx, body)


def _email(ctx: C) -> dict[str, Any]:
    return emails.screen(emails.row(ctx.db, ctx.user_id))


@router.get("/notify/email")
def get_email(ctx: C) -> dict[str, Any]:
    """Where the member stands, whether the bot has mail switched on, and the email text."""
    return _email(ctx) | {
        "available": emails.available(ctx.db),
        "consent": {
            "version": emails.EMAIL_CONSENT_VERSION,
            "text": emails.consent_text(emails.provider(ctx.db, ctx.config.mail_provider)),
        },
    }


@router.put("/notify/email")
def put_email(ctx: C, body: EmailIn) -> dict[str, Any]:
    """The member agrees to the current email text and gives the address. 409 ``mail_off``
    while the bot has no mail switched on (no address is collected for nothing)."""
    if not emails.available(ctx.db):
        fail(409, "mail_off", "Email is not switched on for this bot")
    return emails.ask(ctx, body.address, body.consent_version)


@router.post("/notify/email/confirm")
def confirm_email(ctx: C, body: CodeIn) -> dict[str, Any]:
    return emails.confirm(ctx, body.code)


@router.post("/notify/email/code")
def new_code(ctx: C) -> dict[str, Any]:
    """A new code (the old one expired, or five were wrong): the bot mails it."""
    return emails.new_code(ctx)


@router.delete("/notify/email")
def delete_email(ctx: C) -> dict[str, Any]:
    """Stop email: the address is deleted; a preview channel that needed it falls back."""
    return emails.off(ctx)
