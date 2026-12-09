"""The gate every update passes, in this order.

1. Not one of the five update kinds: drop.
2. ``my_chat_member``: an allowed chat is fine; added by the owner, stay and wait for ``/here``;
   added by anyone else, leave (audit ``chat_refused``).
3. Neither a private chat nor an allowed group: drop, no reply (only the owner's ``/here`` there).
4. No sender, a bot, an anonymous admin or a channel (``sender_chat``): drop.
5. No member row: the join path only (a stranger costs no query: the directory is in memory).
6. The member's status decides what is allowed (handlers.COMMANDS).
7. The flood guard per member (in memory, before the member row is read). Over it: drop.
8. Forwarded, ``via_bot`` or older than 24 h: never a log or a command. (A button's age limit
   is its own: 24 h, 72 h for the swap buttons; ``handlers.Button.max_age``.)
9. A command goes to its handler (owner commands check the role). In a private chat the word
   of one of the four keys at the bottom ("How-to", "Today", "Program", "Progress") is that
   key's command (``handlers/keys.py``).
10. Private chat with an open dialog: the dialog step (the setup's typed answers).
11. ``how squat`` in a private chat (``handlers/howto.py``), then the grammar and the log
    handlers.
12. Private chat, LLM on, member opted in: a proposal.
13. Otherwise silent in a group; in a private chat one hint, at most every 10 minutes.

Messages that match nothing are dropped: not stored, not logged, not sent anywhere.
"""

import logging
from collections.abc import Callable
from datetime import timedelta

from homehub_fitness.bot import dialogs, texts
from homehub_fitness.bot.context import TOO_OLD, Turn, utc_of
from homehub_fitness.bot.handlers import (
    BUTTONS,
    COMMANDS,
    admin,
    devices,
    email,
    howto,
    join,
    keys,
    logs,
    photos,
    programs,
)
from homehub_fitness.bot.telegram import CallbackQuery, MemberUpdate, Message
from homehub_fitness.models import Member
from homehub_fitness.services import group, members

log = logging.getLogger("homehub_fitness.bot")

# Steps 10 to 12: each returns True when it took the message.
DialogFn = Callable[[Turn, Message, Member], bool]
DIALOGS: dict[str, DialogFn] = {dialogs.KIND: programs.dialog_text, email.DIALOG: email.dialog_text}
TEXT_HANDLERS: list[Callable[[Turn, Message, Member], bool]] = [
    email.on_code,  # a 6-digit message while an email code waits
    devices.on_message,  # a .fit or .zip document, before "send it as a photo"
    photos.on_message,
    programs.on_mention,
    howto.on_text,  # "how squat" in private; "@bot how …" in a group gets the link
    logs.on_text,
]
EDIT_HANDLERS: list[Callable[[Turn, Message, Member], bool]] = [logs.on_edit]


def command_of(msg: Message, bot_username: str | None) -> tuple[str, str] | None:
    """``/name@bot args`` → (name, args); None for plain text or a command for another bot."""
    text = msg.text
    if not text or not text.startswith("/"):
        return None
    head, _, args = text[1:].partition(" ")
    name, _, to = head.partition("@")
    if to and (bot_username is None or to.lower() != bot_username.lower()):
        return None
    name = name.lower()
    if not name or not name.isascii() or not all(c.isalnum() or c == "_" for c in name):
        return None
    return name[:32], args.strip()


def _too_old(turn: Turn, msg: Message, max_age: timedelta = TOO_OLD) -> bool:
    return msg.date <= 0 or turn.now - utc_of(msg.date) > max_age


def route(turn: Turn) -> None:
    u = turn.update
    if u.kind in ("my_chat_member", "chat_member") and u.member_update is not None:
        _member_update(turn, u.member_update, mine=u.kind == "my_chat_member")
    elif u.kind == "callback_query" and u.callback is not None:
        _callback(turn, u.callback)
    elif u.kind == "message" and u.message is not None:
        _message(turn, u.message)
    elif u.kind == "edited_message" and u.message is not None:
        _edited(turn, u.message)
    # step 1: anything else is dropped


# --- step 2: the bot's own membership, and hints about others' ---------------------------------


def _member_update(turn: Turn, mu: MemberUpdate, mine: bool) -> None:
    directory = turn.bot.directory
    if not mine:  # someone else joined or left a group the bot administers: a hint only
        if directory.allows(mu.chat.id) and mu.new_status in ("left", "kicked"):
            join.left(turn, mu.user)
        return
    chat = mu.chat
    if chat.private:  # blocked or unblocked in private
        if directory.member_id(mu.from_user.id) is not None:
            row = members.by_telegram(turn.db, mu.from_user.id)
            if row is not None:
                row.can_dm = mu.new_status == "member"
                turn.db.flush()
        return
    if mu.new_status in ("left", "kicked"):  # the bot was taken out: quiet there from now on
        group.chat_left(turn.db, chat.id, turn.now)
        directory.groups.discard(chat.id)
        return
    if mu.new_status not in ("member", "administrator") or directory.allows(chat.id):
        return
    if directory.owner_tg is not None and mu.from_user.id == directory.owner_tg:
        owner = members.by_telegram(turn.db, mu.from_user.id)
        if owner is not None and owner.role == "owner":
            kind = chat.type if chat.is_group else "group"
            group.seen_chat(
                turn.db, chat.id, title=chat.title, kind=kind, added_by=owner.id, now=turn.now
            )
            turn.say(chat.id, texts.ADDED_BY_OWNER)
            return
    turn.leave(chat.id)
    if turn.bot.limits.stranger(mu.from_user.id):  # a flood of groups costs no flood of rows
        actor = directory.member_id(mu.from_user.id)
        members.audit(turn.db, "chat_refused", turn.now, actor_id=actor, chat_id=chat.id)
    log.info("left a chat I was not allowed in")


# --- messages -------------------------------------------------------------------------------------


def _migrate(turn: Turn, msg: Message) -> bool:
    """A basic group that became a supergroup gets a new id (6, traps)."""
    directory = turn.bot.directory
    if msg.migrate_to_chat_id is not None:
        old, new = msg.chat.id, msg.migrate_to_chat_id
    elif msg.migrate_from_chat_id is not None:
        old, new = msg.migrate_from_chat_id, msg.chat.id
    else:
        return False
    if directory.allows(old):
        group.migrate_chat(turn.db, old, new)
        directory.groups.discard(old)
        directory.groups.add(new)
    return True


def _message(turn: Turn, msg: Message) -> None:
    bot = turn.bot
    chat, user = msg.chat, msg.from_user
    if chat.is_group and _migrate(turn, msg):
        return
    command = command_of(msg, bot.username)
    if command is None and chat.private:
        command = keys.command_for(msg.text)  # one of the four keys at the bottom
    if not chat.private and not bot.directory.allows(chat.id):  # step 3
        is_owner = user is not None and user.id == bot.directory.owner_tg
        here = command is not None and command[0] == "here"
        if chat.is_group and here and is_owner and not _ignored(turn, msg):
            admin.here(turn, msg, None, "")
        return
    if user is None or user.is_bot or msg.sender_chat_id is not None:  # step 4
        return
    if chat.is_group and (msg.new_members or msg.left_member is not None):
        join.notices(turn, msg)
        return
    member_id = bot.directory.member_id(user.id)
    if member_id is None:  # step 5
        if bot.limits.stranger(user.id) and not _ignored(turn, msg):
            join.stranger(turn, msg, command)
        return
    verdict = bot.limits.member(user.id)  # step 7, before the database
    if verdict != "ok":
        if verdict == "slow":
            _slow_down(turn, msg, member_id)
        return
    if _ignored(turn, msg):  # step 8
        return
    member = turn.member_for(user, chat.private)
    if member is None:  # the directory was stale
        bot.directory.drop(user.id)
        join.stranger(turn, msg, command)
        return
    if command is not None:  # steps 6 and 9
        _command(turn, msg, member, command)
        if chat.private and command[0] in keys.COMMANDS:
            keys.offer(turn, member, chat.id)  # the first time: the keys at the bottom
        return
    if member.status != "active":  # step 6
        if chat.private and bot.limits.hint_due(("hint", user.id)):
            turn.reply(msg, texts.WAITING if member.status == "pending" else texts.LIMITED)
        return
    if chat.private:  # step 10
        dialog = turn.dialog(member)
        handler = DIALOGS.get(dialog.kind) if dialog is not None else None
        if handler is not None and handler(turn, msg, member):
            return
    for text_handler in TEXT_HANDLERS:  # steps 11 and 12
        if text_handler(turn, msg, member):
            return
    if chat.private and bot.limits.hint_due(("hint", user.id)):  # step 13
        turn.reply(msg, texts.HINT_MEMBER)


def _ignored(turn: Turn, msg: Message) -> bool:
    return msg.forwarded or msg.via_bot or _too_old(turn, msg)


def _slow_down(turn: Turn, msg: Message, member_id: int) -> None:
    members.audit(turn.db, "flood_block", turn.now, actor_id=member_id, chat_id=msg.chat.id)
    if msg.chat.private:
        turn.reply(msg, texts.SLOW_DOWN)
    log.info("flood guard: member %s paused", member_id)


def _command(turn: Turn, msg: Message, member: Member, command: tuple[str, str]) -> None:
    name, args = command
    spec = COMMANDS.get(name)
    private = msg.chat.private
    if spec is None:
        if private and turn.bot.limits.hint_due(("hint", msg.chat.id)):
            turn.reply(msg, texts.HINT_MEMBER)
        return
    if member.status in ("left", "removed") and not private:
        return  # what they may still do, they do in private
    if member.status not in spec.who:
        if private:
            text = texts.WAITING if member.status == "pending" else texts.LIMITED
            turn.reply(msg, text)
            keys.retire(turn, member)  # the keys of a member who left go with this answer
        return
    if spec.where == "private" and not private:
        turn.reply(msg, texts.PRIVATE_ONLY, turn.start_button())
        return
    spec.run(turn, msg, member, args)


def _edited(turn: Turn, msg: Message) -> None:
    """An edited message is never a new command; ``logs.py`` corrects edited logs."""
    if not EDIT_HANDLERS or msg.from_user is None or msg.sender_chat_id is not None:
        return
    if not msg.chat.private and not turn.bot.directory.allows(msg.chat.id):
        return
    # Step 8 holds for edits too: a message sent through an inline bot can be edited by that
    # bot later, so neither the message nor its edits are ever the member's log.
    if turn.bot.directory.member_id(msg.from_user.id) is None or msg.forwarded or msg.via_bot:
        return
    if turn.bot.limits.member(msg.from_user.id) != "ok":
        return
    member = turn.member_for(msg.from_user, msg.chat.private)
    if member is None or member.status != "active":
        return
    for handler in EDIT_HANDLERS:
        if handler(turn, msg, member):
            return


# --- buttons ----------------------------------------------------------------------------------


def _callback(turn: Turn, cq: CallbackQuery) -> None:
    """Old buttons stay pressable: every press checks the chat, the age (24 h; the verb's own
    ``max_age`` where it says so), the member, where the verb may be pressed (``Button.where``)
    and the state again, and is always answered."""
    bot = turn.bot
    msg, user = cq.message, cq.from_user
    verb, _, arg = (cq.data or "").partition(":")
    chat = msg.chat if msg is not None else None
    if chat is None or (not chat.private and not bot.directory.allows(chat.id)) or user.is_bot:
        turn.answer()
        return
    spec = BUTTONS.get(verb)
    if msg is None or _too_old(turn, msg, spec.max_age if spec is not None else TOO_OLD):
        turn.answer(texts.EXPIRED_BUTTON)
        return
    if bot.directory.member_id(user.id) is None:
        if not bot.limits.stranger(user.id):
            turn.answer()
        elif verb == "join":
            join.button(turn, cq, None, arg)
        else:
            turn.answer(texts.NOT_YOURS)
        return
    verdict = bot.limits.press(user.id)  # its own minute: a setup is a run of quick taps
    if verdict != "ok":
        if verdict == "slow":
            actor = bot.directory.member_id(user.id)
            members.audit(turn.db, "flood_block", turn.now, actor_id=actor, chat_id=chat.id)
            turn.answer(texts.SLOW_DOWN)
        else:
            turn.answer()
        return
    member = turn.member_for(user, chat.private)
    if member is None:
        bot.directory.drop(user.id)
        if verb == "join":
            join.button(turn, cq, None, arg)
        else:
            turn.answer(texts.NOT_YOURS)
        return
    if spec is None:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    if member.status not in spec.who:
        turn.answer(texts.WAITING if member.status == "pending" else texts.LIMITED)
        return
    if spec.where == "private" and not chat.private:  # never on a group message
        turn.answer(texts.EXPIRED_BUTTON)
        return
    spec.run(turn, cq, member, arg)
    turn.answer()
    if chat.private and verb in keys.BUTTONS:
        keys.offer(turn, member, chat.id)  # the first time: the keys at the bottom
