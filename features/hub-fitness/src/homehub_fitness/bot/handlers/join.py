"""Joining and leaving: the greeting, ``/start``, consent, two questions.

Nothing is stored before the last answer: the consent message is edited in place and the
answers so far ride in the button data (``join:r1w0`` = records yes, summary no). Only then is
the member row made (``pending``), with the consent time and text version, and the owner asked.
Group membership is checked with ``getChatMember`` (10 minutes in memory) before any write.
"""

import re

from homehub_fitness.bot import texts
from homehub_fitness.bot.context import Turn
from homehub_fitness.bot.handlers import email, howto, keys, media, preview, swaps
from homehub_fitness.bot.telegram import CallbackQuery, Message, NetworkError, TelegramError, User
from homehub_fitness.models import Member
from homehub_fitness.services import group, members

_ANSWERS = re.compile(r"r([01])w([01])")


def in_a_group(turn: Turn, user_id: int, fresh: bool = False) -> bool:
    """Is this person in one of the allowed groups? ``getChatMember`` is the truth."""
    bot = turn.bot
    for chat_id in sorted(bot.directory.groups):
        known = None if fresh else bot.limits.in_chat(chat_id, user_id)
        if known is None:
            try:
                known = bot.telegram.get_chat_member(chat_id, user_id).in_chat
            except TelegramError:
                known = False  # "user not found" and friends: not in that group
            except NetworkError:
                raise
            bot.limits.remember_in_chat(chat_id, user_id, known)
        if known:
            return True
    return False


def stranger(turn: Turn, msg: Message, command: tuple[str, str] | None) -> None:
    """A message from someone with no member row (3.3 step 5): only the join path."""
    from homehub_fitness.bot.handlers import account

    user = msg.from_user
    if user is None:
        return
    if msg.chat.is_group:
        if turn.bot.limits.greet_due(user.id):
            turn.say(msg.chat.id, texts.greet(user.first_name), turn.start_button())
        if command is not None and command[0] == "link":
            account.link(turn, msg, None, command[1])
        return
    name = command[0] if command else None
    if name == "start":
        start(turn, msg, None, command[1] if command else "")
    elif name == "link":
        account.link(turn, msg, None, command[1] if command else "")
    elif name == "help":
        turn.reply(msg, texts.help_text(None, False))
    elif turn.bot.limits.hint_due(("hint", user.id)):
        # someone who forgot their data may still have the keys: this answer takes them away
        stale = keys.command_for(msg.text) is not None
        turn.reply(msg, texts.HINT_STRANGER, dict(texts.REMOVE_KEYBOARD) if stale else None)


def start(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/start`` (``/start join`` from the group's button; ``/start sw_<slot id>`` from a
    mail's [Swap] link: the swap options, for an active member, about their own program;
    ``/start tomorrow`` from a link to the preview's settings: the member's own; ``/start mail``
    from a mail's footer: the email settings; ``/start credits``: the pictures' credits;
    ``/start how`` and ``/start how_<exercise id>`` from the group's [Open in private chat]:
    the how-to picker, or that exercise's card)."""
    if msg.chat.is_group:
        turn.reply(msg, texts.OPEN_PRIVATE, turn.start_button())
        return
    if member is not None and member.status == "active" and args.startswith("sw_"):
        swaps.open(turn, msg, member, args)
        return
    if member is not None and member.status == "active" and args == "tomorrow":
        preview.settings(turn, msg.chat.id, member)
        return
    if member is not None and member.status == "active" and args == "mail":
        email.show(turn, msg.chat.id, member)
        return
    if member is not None and member.status == "active" and args == "credits":
        media.credits_cmd(turn, msg, member, "")
        return
    if member is not None and member.status == "active" and args.split("_")[0] == howto.START:
        howto.start(turn, msg, member, args)
        return
    if member is not None:
        turn.reply(msg, texts.WAITING if member.status == "pending" else texts.ALREADY_MEMBER)
        return
    user = msg.from_user
    if user is None:
        return
    if not in_a_group(turn, user.id):
        turn.reply(msg, texts.NOT_IN_GROUP)
        return
    turn.reply(msg, texts.CONSENT, texts.consent_buttons())


def button(turn: Turn, cq: CallbackQuery, member: Member | None, arg: str) -> None:
    """``join:*`` presses. A member pressing an old consent message gets told they are in."""
    msg = cq.message
    if member is not None:
        turn.answer(texts.ALREADY_MEMBER)
        return
    if msg is None or not msg.chat.private or msg.chat.id != cq.from_user.id:
        turn.answer(texts.NOT_YOURS)
        return
    if arg == "no":
        turn.edit(msg, texts.NO_THANKS)
    elif arg == "ok":
        turn.edit(msg, texts.ASK_PRS, texts.ask_buttons("join", "r"))
    elif arg in ("r0", "r1"):
        turn.edit(msg, texts.ASK_SUMMARY, texts.ask_buttons("join", arg + "w"))
    elif (m := _ANSWERS.fullmatch(arg)) is not None:
        _create(turn, cq.from_user, msg, announce=m[1] == "1", summary=m[2] == "1")
    else:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    turn.answer()


def _create(turn: Turn, user: User, msg: Message, *, announce: bool, summary: bool) -> None:
    if not in_a_group(turn, user.id):  # before any write: this may ask Telegram
        turn.edit(msg, texts.NOT_IN_GROUP)
        return
    db = turn.db
    if members.by_telegram(db, user.id) is not None:  # a second press, or a stale directory
        turn.edit(msg, texts.ALREADY_MEMBER)
        return
    row = members.create_telegram(
        db,
        tg_user_id=user.id,
        display_name=user.first_name,
        tg_username=user.username,
        now=turn.now,
        status="pending",
        consent_version=texts.CONSENT_VERSION,
        settings={"announce_prs": announce, "weekly_summary": summary},
    )
    row.can_dm = True
    row.last_seen_at = turn.now
    detail = f"v:{texts.CONSENT_VERSION}"
    members.audit(db, "consent", turn.now, actor_id=row.id, subject_id=row.id, detail=detail)
    members.audit(db, "pending", turn.now, actor_id=row.id, subject_id=row.id)
    group.ask_owner(db, row, "pending", turn.now)
    turn.bot.directory.add(user.id, row)
    turn.edit(msg, texts.joined(announce, summary))


def notices(turn: Turn, msg: Message) -> None:
    """Join and leave notices in a group are hints; ``getChatMember`` decides (6, traps)."""
    bot = turn.bot
    gone = msg.left_member
    if gone is not None and not gone.is_bot:
        left(turn, gone)  # first: it may ask Telegram, and nothing is written yet
    for user in msg.new_members:
        if user.is_bot:
            continue
        bot.limits.forget_in_chat(msg.chat.id, user.id)
        if bot.directory.member_id(user.id) is None:
            if bot.limits.greet_due(user.id):
                turn.say(msg.chat.id, texts.greet(user.first_name), turn.start_button())
            continue
        row = members.by_telegram(turn.db, user.id)
        if row is not None and row.status in ("left", "removed"):
            group.ask_owner(turn.db, row, "back", turn.now)


def left(turn: Turn, user: User) -> None:
    """Someone may have left: if Telegram says they are in no allowed group, they have."""
    bot = turn.bot
    if bot.directory.member_id(user.id) is None:
        return
    if in_a_group(turn, user.id, fresh=True):  # network first, then the write
        return
    row = members.by_telegram(turn.db, user.id)
    if row is not None:
        group.mark_left(turn.db, row, turn.now, turn.today)
