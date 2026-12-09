"""The owner's commands: ``/here``, ``/approve``, ``/decline``, ``/remove``,
``/members``, ``/botstatus`` and the Approve and Decline buttons.

The owner is the member with ``role='owner'``, bound to a numeric Telegram id through a Hub link
code. Every command and every press checks the role on the member row; a look-alike name is a
stranger. Whom an action is for: a reply to that person's message, or their member id. Never a
name.
"""

from homehub_fitness.bot import texts
from homehub_fitness.bot.context import ButtonFn, CommandFn, Turn, parse_id
from homehub_fitness.bot.telegram import CallbackQuery, Message
from homehub_fitness.models import Member
from homehub_fitness.services import group, members
from homehub_fitness.services.common import FitnessError


def _owner(member: Member | None) -> Member | None:
    """The member if they are the owner (active), else None."""
    if member is None or member.role != "owner" or member.status != "active":
        return None
    return member


def here(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/here`` in a group: the owner switches the bot on there (the allowlist)."""
    if not msg.chat.is_group:
        turn.reply(msg, "Send /here in the group I should answer in.")
        return
    if member is None:
        user = msg.from_user
        member = members.by_telegram(turn.db, user.id) if user is not None else None
    member = _owner(member)
    if member is None:
        return  # silent in a group
    already = turn.bot.directory.allows(msg.chat.id)
    group.allow_chat(
        turn.db, msg.chat.id, title=msg.chat.title, kind=msg.chat.type, actor=member, now=turn.now
    )
    turn.bot.directory.groups.add(msg.chat.id)
    turn.reply(msg, texts.HERE_ALREADY if already else texts.HERE_DONE)


def _target(turn: Turn, msg: Message, args: str, command: str) -> Member | None:
    if msg.reply_to_user is not None and not msg.reply_to_user.is_bot:
        row = members.by_telegram(turn.db, msg.reply_to_user.id)
        if row is None:
            turn.reply(msg, "That person has not asked to join.")
        return row
    word = args.split()[0] if args.split() else ""
    member_id = parse_id(word)
    if member_id is not None:
        row = members.get(turn.db, member_id)
        if row is None or row.status == "forgotten":
            turn.reply(msg, f"No member {member_id}.")
            return None
        return row
    turn.reply(msg, texts.APPROVE_USAGE.format(cmd=command))
    return None


def _act(turn: Turn, action: str, target: Member, actor: Member) -> str:
    """Do it; the line the owner reads. Raises FitnessError for a wrong state."""
    name, member_id = target.display_name, target.id
    if action == "approve":
        group.approve(turn.db, target, actor, turn.now)
        turn.bot.directory.stale = True
        return texts.owner_did("Approved", name, member_id)
    if action == "decline":
        tg = target.tg_user_id
        group.decline(turn.ctx(target), target, actor)
        if tg is not None:
            turn.bot.directory.drop(tg)
        return texts.owner_did("Declined", name, member_id)
    group.remove(turn.db, target, actor, turn.now, turn.today)
    return texts.owner_did("Removed", name, member_id)


def _command(action: str) -> CommandFn:
    def run(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
        owner = _owner(member)
        if owner is None:
            if msg.chat.private:
                turn.reply(msg, texts.OWNER_ONLY)
            return
        target = _target(turn, msg, args, action)
        if target is None:
            return
        try:
            line = _act(turn, action, target, owner)
        except FitnessError as exc:
            turn.reply(msg, texts.esc(exc.message))
            return
        turn.reply(msg, line)

    return run


approve = _command("approve")
decline = _command("decline")
remove = _command("remove")


def button(action: str) -> ButtonFn:
    """``approve:<id>`` and ``decline:<id>`` under the owner's private notice."""

    def run(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
        owner = _owner(member)
        if owner is None:
            turn.answer(texts.NOT_YOURS)
            return
        member_id = parse_id(arg)
        target = members.get(turn.db, member_id) if member_id is not None else None
        if target is None or target.status == "forgotten":
            turn.answer(texts.EXPIRED_BUTTON)
            turn.edit(cq.message, "This request is gone.")
            return
        try:
            line = _act(turn, action, target, owner)
        except FitnessError as exc:
            turn.answer(exc.message)
            return
        turn.answer(texts.DONE)
        turn.edit(cq.message, line)

    return run


approve_button = button("approve")
decline_button = button("decline")


def members_list(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    owner = _owner(member)
    if owner is None:
        if msg.chat.private:
            turn.reply(msg, texts.OWNER_ONLY)
        return
    rows = [group.member_out(turn.db, m) for m in group.listed_members(turn.db)]
    lines = [texts.member_line(m) for m in rows] or ["No members yet."]
    _private(turn, msg, owner, "\n".join(lines))


def botstatus(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    owner = _owner(member)
    if owner is None:
        if msg.chat.private:
            turn.reply(msg, texts.OWNER_ONLY)
        return
    me = turn.bot.me
    text = texts.botstatus(
        username=turn.bot.username,
        reads_all=me.can_read_all_group_messages if me is not None else False,
        chats=len(turn.bot.directory.groups),
        counts=group.status_counts(turn.db),
        outbox=group.outbox_waiting(turn.db),
        llm=turn.bot.runtime.config.llm,
    )
    _private(turn, msg, owner, text)


def _private(turn: Turn, msg: Message, member: Member, text: str) -> None:
    """Owner lists go to the private chat; in a group the bot says where it sent them."""
    if msg.chat.private or member.tg_user_id is None:
        turn.reply(msg, text)
        return
    turn.say(member.tg_user_id, text, fallback_chat=msg.chat.id)
    turn.reply(msg, texts.SENT_PRIVATE)
