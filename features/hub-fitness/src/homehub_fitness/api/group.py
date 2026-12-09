"""``/api/fitness/group``: the owner's controls for the Telegram group.

The web side never calls Telegram. Approving, declining and removing write outbox rows; the bot
process sends them. The owner's panel shows names, status and dates, never a member's health
values; an email request shows the masked address only (the owner approves or
declines the member). ``GET /agent/bot``, ``GET /agent/media`` (the weekly video link check:
dead and unsure links, so a catalog task can be opened) and ``GET /agent/outbound`` (what the
bot sends by itself: its switches and today's counts, the mail too) are for a monitoring agent:
a bearer ``HUB_AGENT_TOKEN``, no login.
"""

import hmac
import os
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from homehub.core.deps import DbSession
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from homehub_fitness.api.deps import C
from homehub_fitness.models import BotChat, Member, utcnow
from homehub_fitness.runtime import Runtime
from homehub_fitness.schemas import EmailDecisionIn, Id
from homehub_fitness.services import emails, group, media_status, members
from homehub_fitness.services import preview as preview_svc
from homehub_fitness.services.common import fail, iso

router = APIRouter(prefix="/group")
agent_router = APIRouter(prefix="/api/fitness", tags=["fitness"])


class ChatPrefsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed: bool | None = None
    announce_prs: bool | None = None
    weekly_summary: bool | None = None


def _me(ctx: C) -> Member:
    row = members.get(ctx.db, ctx.user_id)
    if row is None:  # pragma: no cover - get_ctx just made or found it
        fail(404, "not_found", "Member not found")
    return row


def _owner(ctx: C) -> Member:
    return group.require_owner(_me(ctx))


def _bot(ctx: C) -> dict[str, Any]:
    now = ctx.now()
    return {
        "configured": group.get_state(ctx.db, "me") is not None,
        "running": group.is_running(ctx.db, now),
        "last_seen_at": iso(group.heartbeat_at(ctx.db)),
        "username": group.bot_username(ctx.db),
    }


@router.get("")
def overview(ctx: C) -> dict[str, Any]:
    me = _owner(ctx)
    mode = ctx.config.llm
    return {
        "bot": _bot(ctx),
        "me": {"member_id": me.id, "linked": me.tg_user_id is not None, "role": me.role},
        "chats": [group.chat_out(c) for c in group.chats(ctx.db)],
        "members": [group.member_out(ctx.db, m) for m in group.listed_members(ctx.db)],
        "llm": {"mode": mode, "month_cost_eur": 0.0, "cap_eur": group.LLM_CAPS_EUR[mode]},
        "email_requests": emails.requests(ctx.db),
    }


@router.get("/me")
def me(ctx: C) -> dict[str, Any]:
    row = _me(ctx)
    return {
        "member_id": row.id,
        "linked": row.tg_user_id is not None,
        "role": row.role,
        "bot_username": group.bot_username(ctx.db),
    }


@router.post("/link-code", status_code=201)
def link_code(ctx: C) -> dict[str, Any]:
    row = _me(ctx)
    if row.core_user_id is None:  # pragma: no cover - a Hub request always has a login
        fail(409, "conflict", "No Hub login")
    if row.tg_user_id is not None:
        fail(409, "conflict", "Your Telegram is already linked")
    code, expires = group.new_link_code(ctx.db, row.core_user_id, ctx.now())
    ctx.db.commit()
    return {
        "code": group.show_code(code),
        "expires_at": iso(expires),
        "bot_username": group.bot_username(ctx.db),
    }


def _member_action(ctx: C, member_id: int, action: str) -> dict[str, Any]:
    actor = _owner(ctx)
    target = group.get_member(ctx.db, member_id)
    now = ctx.now()
    if action == "approve":
        group.approve(ctx.db, target, actor, now)
    elif action == "decline":
        out = group.member_out(ctx.db, target) | {"status": "forgotten"}
        group.decline(ctx, target, actor)
        ctx.db.commit()
        return out
    else:
        group.remove(ctx.db, target, actor, now, ctx.today)
    ctx.db.commit()
    return group.member_out(ctx.db, target)


@router.post("/members/{member_id}/approve")
def approve(ctx: C, member_id: int) -> dict[str, Any]:
    return _member_action(ctx, member_id, "approve")


@router.post("/members/{member_id}/decline")
def decline(ctx: C, member_id: int) -> dict[str, Any]:
    return _member_action(ctx, member_id, "decline")


@router.post("/members/{member_id}/remove")
def remove(ctx: C, member_id: int) -> dict[str, Any]:
    return _member_action(ctx, member_id, "remove")


@router.post("/members/{member_id}/email/approve")
def approve_email(ctx: C, member_id: Id, body: EmailDecisionIn) -> dict[str, Any]:
    """The owner approves a member's email request, the one on the card (``stamp`` from
    ``email_requests``; the masked address was shown): the bot mails the code. 409 when
    nothing waits, ``changed`` when the member asked again since."""
    emails.approve(ctx, member_id, _owner(ctx), body.stamp)
    return {"member_id": member_id, "email": emails.screen(emails.row(ctx.db, member_id))}


@router.post("/members/{member_id}/email/decline")
def decline_email(ctx: C, member_id: Id, body: EmailDecisionIn) -> dict[str, Any]:
    """The owner declines that request: the member's address is deleted and they are told."""
    emails.decline(ctx, member_id, _owner(ctx), body.stamp)
    return {"member_id": member_id, "email": emails.screen(None)}


@router.put("/chats/{chat_id}")
def put_chat(ctx: C, chat_id: int, body: ChatPrefsIn) -> dict[str, Any]:
    actor = _owner(ctx)
    changes = body.model_dump(exclude_none=True)
    row = group.update_chat(ctx.db, chat_id, changes, actor, ctx.now())
    ctx.db.commit()
    return group.chat_out(row)


def require_agent_token(authorization: Annotated[str, Header()] = "") -> None:
    """Bearer ``HUB_AGENT_TOKEN``; 401 without it or when wrong."""
    expected = os.environ.get("HUB_AGENT_TOKEN", "").strip()
    scheme, _, given = authorization.partition(" ")
    if (
        not expected
        or scheme.lower() != "bearer"
        or not hmac.compare_digest(given.strip().encode(), expected.encode())
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")


@agent_router.get("/agent/bot", dependencies=[Depends(require_agent_token)])
def agent_bot(request: Request, db: DbSession) -> dict[str, Any]:
    now = getattr(request.app.state, "fitness_now", utcnow)()
    counts = group.status_counts(db)
    return {
        "running": group.is_running(db, now),
        "last_seen_at": iso(group.heartbeat_at(db)),
        "members_active": counts.get("active", 0),
        "pending": counts.get("pending", 0),
        "outbox_waiting": group.outbox_waiting(db),
        "chats_allowed": len(db.scalars(select(BotChat).where(BotChat.allowed)).all()),
    }


@agent_router.get("/agent/media", dependencies=[Depends(require_agent_token)])
def agent_media(request: Request, db: DbSession) -> dict[str, Any]:
    runtime: Runtime = request.app.state.fitness_runtime
    return media_status.summary(db, runtime.catalog)


@agent_router.get("/agent/outbound", dependencies=[Depends(require_agent_token)])
def agent_outbound(request: Request, db: DbSession) -> dict[str, Any]:
    """Counts and states only: previews sent and failed today, the link
    check, the mail (mode, state, mails today, stopped addresses). The web process
    cannot see the bot's switches, so the bot writes them to ``fitness_bot_state["outbound"]``."""
    runtime: Runtime = request.app.state.fitness_runtime
    now = getattr(request.app.state, "fitness_now", utcnow)()
    return preview_svc.outbound(db, runtime.catalog, runtime.config.tz, now)
