"""The four keys at the bottom of the private chat.

A Telegram reply keyboard: [How-to] [Today] / [Program] [Progress]. A tap sends the key's word
as a message, and the router reads that word as the key's command (:func:`command_for`), so a
key does exactly what ``/how``, ``/today``, ``/program`` and ``/progress`` do. Private chat
only: the keyboard is never sent to a group, and ``/keys`` is a private command.

A reply keyboard can only arrive on a message, and not on one that has buttons under it. So
the first time an active member uses one of the commands the keys stand for (or a how-to
button), one short message brings it and says how to hide it (:func:`offer`); never twice, and
not in the middle of a setup. ``fitness_members.settings["keys"]`` remembers it: ``on`` (shown),
``off`` (the member hid it with ``/keys off``), absent (not offered yet). The member can also
fold it away with Telegram's own keyboard button; it is not ``is_persistent``.

A member who left keeps a keyboard whose keys no longer do anything: the first "you left"
answer takes it away (:func:`retire`).
"""

from homehub_fitness.bot import texts
from homehub_fitness.bot.context import Turn
from homehub_fitness.bot.telegram import Message
from homehub_fitness.models import Member

KEY = "keys"  # in fitness_members.settings: "on", "off", or absent
ON, OFF = "on", "off"
# What brings the keys the first time: the commands they stand for and their neighbours, and
# the how-to buttons. Not the joining, the setup or a log: the keys would interrupt those.
COMMANDS = frozenset({"how", "today", "program", "progress", "tomorrow", "help", "start"})
BUTTONS = frozenset({"hw", "how", "phow"})
_BY_TEXT = {label.casefold(): command for label, command in texts.KEYS}


def command_for(text: str | None) -> tuple[str, str] | None:
    """A key's word as its command (``"How-to"`` → ``("how", "")``); None: not a key."""
    command = _BY_TEXT.get((text or "").strip().casefold())
    return (command, "") if command is not None else None


def state(member: Member) -> str | None:
    value = (member.settings or {}).get(KEY)
    return value if value in (ON, OFF) else None


def _put(turn: Turn, member: Member, value: str | None) -> None:
    settings = dict(member.settings or {})
    if value is None:
        settings.pop(KEY, None)
    else:
        settings[KEY] = value
    member.settings = settings
    member.updated_at = turn.now
    turn.db.flush()


def offer(turn: Turn, member: Member, chat_id: int) -> None:
    """Bring the keys, once: an active member, in their private chat, not offered before, no
    dialog open. The caller has checked that the chat is private."""
    if member.status != "active" or state(member) is not None or chat_id <= 0:
        return
    if turn.dialog(member) is not None:
        return
    _put(turn, member, ON)
    turn.say(chat_id, texts.KEYS_INTRO, texts.reply_keyboard())


def retire(turn: Turn, member: Member) -> None:
    """A member who left and still has the keys: the answer just queued takes them away."""
    if member.status not in ("left", "removed") or state(member) != ON or not turn.outs:
        return
    last = turn.outs[-1]
    if last.method != "sendMessage" or "reply_markup" in last.payload:
        return
    last.payload["reply_markup"] = dict(texts.REMOVE_KEYBOARD)
    _put(turn, member, None)


def keys_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/keys``: show them; ``/keys off``: hide them (remembered)."""
    if member is None:
        return
    word = args.strip().casefold()
    if word in ("off", "hide", "stop"):
        _put(turn, member, OFF)
        turn.reply(msg, texts.KEYS_OFF, dict(texts.REMOVE_KEYBOARD))
    elif word in ("", "on", "show"):
        _put(turn, member, ON)
        turn.reply(msg, texts.KEYS_ON, texts.reply_keyboard())
    else:
        turn.reply(msg, texts.KEYS_USAGE)
