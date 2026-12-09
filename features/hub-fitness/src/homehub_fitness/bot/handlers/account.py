"""A member's own account: ``/help``, ``/link CODE``, ``/privacy``,
``/export`` and ``/forget``, and their buttons.

``/link`` binds this Telegram id to a Hub login with a one-time code (9 digits, hashed, 10
minutes, single use, 5 wrong tries an hour per Telegram id). A code posted in a group is void at
once. ``/export`` and ``/forget`` work in the private chat only; ``/forget`` needs two presses.
"""

import json
from typing import Any

from homehub_fitness.bot import texts
from homehub_fitness.bot.context import Turn
from homehub_fitness.bot.handlers import devices as watch
from homehub_fitness.bot.telegram import CallbackQuery, Message
from homehub_fitness.models import Member
from homehub_fitness.services import account, devices, group, members, photos
from homehub_fitness.services.common import FitnessError

SHARE_KEYS = ("announce_prs", "weekly_summary")


def help_(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    status = member.status if member is not None else None
    owner = member is not None and member.role == "owner"
    turn.reply(msg, texts.help_text(status, owner))


def link(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    user = msg.from_user
    if user is None:
        return
    code = group.normal_code(args)
    if not msg.chat.private:
        if code is not None:
            group.burn_link_code(turn.db, code, turn.now)
            turn.reply(msg, texts.CODE_IN_GROUP)
        return
    limits = turn.bot.limits
    if not limits.link_allowed(user.id):
        turn.reply(msg, texts.CODE_TRIES)
        return
    if code is None:
        turn.reply(msg, texts.CODE_USAGE)
        return
    try:
        row = group.link_with_code(
            turn.db,
            code,
            tg_user_id=user.id,
            display_name=user.first_name,
            tg_username=user.username,
            now=turn.now,
            consent_version=lambda m: texts.consent_version(hub=True, owner=m.role == "owner"),
        )
    except FitnessError as exc:  # link_refused: both sides hold data; the code is used up
        turn.reply(msg, texts.esc(exc.message))
        return
    if row is None:
        limits.link_failed(user.id)
        turn.reply(msg, texts.CODE_WRONG)
        return
    row.last_seen_at = turn.now
    turn.bot.directory.add(user.id, row)
    turn.reply(msg, texts.linked(row.role == "owner"))
    turn.say(msg.chat.id, texts.ASK_PRS, texts.ask_buttons("share", "r"))


def share_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """The two sharing questions after ``/link`` (``share:r1``, then ``share:r1w0``)."""
    msg = cq.message
    if arg in ("r0", "r1"):
        turn.edit(msg, texts.ASK_SUMMARY, texts.ask_buttons("share", arg + "w"))
        turn.answer()
        return
    if len(arg) != 4 or arg[0] != "r" or arg[2] != "w" or not set(arg[1] + arg[3]) <= {"0", "1"}:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    announce, summary = arg[1] == "1", arg[3] == "1"
    _set(turn, member, {"announce_prs": announce, "weekly_summary": summary})
    turn.edit(msg, texts.joined(announce, summary).split("\n")[0])
    turn.answer(texts.DONE)


def _set(turn: Turn, member: Member, changes: dict[str, bool]) -> None:
    before = dict(member.settings or {})
    after = before | changes
    if after == before:
        return
    member.settings = after
    member.updated_at = turn.now
    turn.db.flush()
    detail = ",".join(f"{k}:{'on' if after[k] else 'off'}" for k in sorted(changes))
    members.audit(
        turn.db, "privacy_change", turn.now, actor_id=member.id, subject_id=member.id, detail=detail
    )


def _privacy_view(turn: Turn, member: Member) -> tuple[str, dict[str, Any]]:
    settings = dict(member.settings or {})
    ctx = turn.ctx(member)
    kept, days = devices.count(ctx), devices.count_days(ctx)  # the nights too
    llm = turn.bot.runtime.config.llm
    return texts.privacy(settings, llm, kept, days), texts.privacy_buttons(settings, kept + days)


def privacy(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    if member is None:
        return
    turn.reply(msg, *_privacy_view(turn, member))


def privacy_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    settings = dict(member.settings or {})
    if arg == "watch":  # on needs a yes to the watch text; off keeps what is there
        if not settings.get("watch"):
            watch.ask(turn, cq.message)
            turn.answer()
            return
        devices.set_watch(turn.ctx(member), False)
    elif arg in SHARE_KEYS:
        _set(turn, member, {arg: not settings.get(arg, False)})
    else:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    turn.edit(cq.message, *_privacy_view(turn, member))
    turn.answer(texts.DONE)


def export(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    if member is None:
        return
    if not turn.bot.limits.take(member.id, "export"):
        turn.reply(msg, texts.EXPORT_LIMIT)
        return
    ctx = turn.ctx(member)
    data = account.export(ctx)
    body = json.dumps(data, ensure_ascii=False, indent=1).encode()
    members.audit(turn.db, "export", turn.now, actor_id=member.id, subject_id=member.id)
    name = f"fitness-export-{turn.today.isoformat()}.json"
    turn.document(msg.chat.id, name, body, texts.export_caption(photos.count(ctx)))


def forget(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    if member is None:
        return
    if member.role == "owner":
        turn.reply(msg, texts.OWNER_FORGETS_IN_HUB)
        return
    turn.open_dialog(member, "forget", "1")
    turn.reply(msg, texts.forget_first(member.core_user_id is not None), texts.forget_buttons(1))


def forget_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``forget:1`` then ``forget:2``; each press must match the open dialog's step."""
    msg = cq.message
    if msg is None or not msg.chat.private:
        turn.answer(texts.PRIVATE_ONLY)
        return
    dialog = turn.dialog(member, "forget")
    if arg == "x":
        if dialog is not None:
            turn.close_dialog(member)
        turn.edit(msg, texts.FORGET_CANCELLED)
        turn.answer()
        return
    if dialog is None or dialog.step != arg or arg not in ("1", "2"):
        turn.answer(texts.EXPIRED_BUTTON)
        return
    if arg == "1":
        turn.open_dialog(member, "forget", "2")
        turn.edit(msg, texts.FORGET_SECOND, texts.forget_buttons(2))
        turn.answer()
        return
    tg = member.tg_user_id
    group.forget(turn.ctx(member), member, actor_id=member.id)
    if tg is not None:
        turn.bot.directory.drop(tg)
    turn.edit(msg, texts.FORGOTTEN)
    turn.answer()
