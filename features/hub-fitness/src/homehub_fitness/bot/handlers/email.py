"""Email for tomorrow's workout in the bot: the member's side and the owner's.
The sending is the mail job's (``bot/handlers/mailing.py``).

``/email`` (private only; ``/start mail``, the footer link of every mail, opens the same view)
shows where the member stands and the next step:

- **none**: the email text (``services/emails.EMAIL_CONSENT``, the provider named from config)
  and [I agree] [Not now]. [I agree] opens the dialog's ``address`` step (the agreed version
  rides in the dialog); the typed address is checked and sealed at once (``emails.ask``). Text
  without an ``@`` is not taken as the address: it goes on to the log handlers.
- **asked**: waiting for the owner, [Change the address] [Stop email].
- **approved**: "type the code"; a 6-digit message is taken as the code while one waits
  (:func:`on_code`, before the log grammar), as is ``/email 482913``. [Send a new code].
- **active**: where tomorrow's workout comes, and [Telegram only] [Email only]
  [Telegram and email] (``em:ch:<mode>``, through ``services/notify.put``).
- **stopped** (bounced): [Set a new address].

``/email off`` (or [Stop email]) deletes the row and the address. With ``HUB_FITNESS_MAIL=off``
the bot collects no address: ``/email`` says email is not switched on (``/email off`` still
deletes what is there).

The owner's private notice (``email_ask``: the member's name and the masked address, never the
whole one) has ``em:ok:<member id>:<stamp>`` and ``em:no:<member id>:<stamp>``; both check the
owner's role again, and that the notice is of the member's latest request. No log line holds
an address or a code: the member id and a code word at most.
"""

from typing import Any

from homehub_fitness.bot import texts
from homehub_fitness.bot.context import Turn, parse_id
from homehub_fitness.bot.handlers import admin
from homehub_fitness.bot.telegram import CallbackQuery, Message
from homehub_fitness.models import Member
from homehub_fitness.schemas import NotifyIn
from homehub_fitness.services import emails, members, notify
from homehub_fitness.services.common import FitnessError

VERB = "em"
DIALOG = "email"  # fitness_bot_dialogs kind; one step: "address"
CHANNELS = ("telegram", "email", "both")


def _mail_on(turn: Turn) -> bool:
    return turn.bot.runtime.config.mail == "smtp"


def _err(exc: FitnessError) -> str:
    return texts.esc(exc.message) + "."


# --- the view -------------------------------------------------------------------------------


def _consent(turn: Turn) -> tuple[str, dict[str, Any]]:
    """The email text and [I agree], which carries the text's version: a press records the
    words that were on that message, never newer ones."""
    provider = turn.bot.runtime.config.mail_provider
    text = f"{texts.EMAIL_HEAD}\n{texts.esc(emails.consent_text(provider))}"
    agree = (texts.EMAIL_AGREE, f"em:a:{emails.EMAIL_CONSENT_VERSION}")
    return text, texts.keyboard([agree, (texts.EMAIL_NOT_NOW, "em:x")])


def _channel_buttons(preview: str) -> dict[str, Any]:
    rows = [
        [(("✓ " if mode == preview else "") + texts.EMAIL_CHANNELS[mode], f"em:ch:{mode}")]
        for mode in CHANNELS
    ]
    return texts.keyboard(*rows, [(texts.EMAIL_STOP, "em:off")])


def view(turn: Turn, member: Member) -> tuple[str, dict[str, Any] | None]:
    """What ``/email`` shows for the member's state, and its buttons."""
    row = emails.row(turn.db, member.id)
    state = emails.screen_state(row)
    if row is None or state == "none":
        return _consent(turn)
    change, stop = (texts.EMAIL_CHANGE, "em:chg"), (texts.EMAIL_STOP, "em:off")
    if state == "asked":
        return texts.email_waiting(row.masked), texts.keyboard([change], [stop])
    if state == "approved":
        resend = (texts.EMAIL_RESEND, "em:new")
        return texts.email_code(row.masked), texts.keyboard([resend], [change], [stop])
    if state == "active":
        preview = notify.values(notify.row(turn.db, member.id))["preview"]
        return texts.email_active(row.masked, preview), _channel_buttons(preview)
    again = (texts.EMAIL_NEW_ADDRESS, "em:chg")
    return texts.email_stopped(row.masked), texts.keyboard([again], [stop])


def show(turn: Turn, chat_id: int, member: Member) -> None:
    """The view as a new message (``/email``, ``/start mail``)."""
    if not _mail_on(turn):
        turn.say(chat_id, texts.EMAIL_OFF_HERE)
        return
    turn.say(chat_id, *view(turn, member))


def email_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/email``, ``/email off``, ``/email 482913``."""
    if member is None:
        return
    word = args.strip()
    if word.lower() in ("off", "stop"):
        _off(turn, msg.chat.id, member)
        return
    if member.status != "active":  # left or removed: /email off only
        turn.reply(msg, texts.LIMITED)
        return
    if not _mail_on(turn):
        turn.reply(msg, texts.EMAIL_OFF_HERE)
        return
    code = emails.normal_code(word) if word else None
    if code is not None:
        _confirm(turn, msg.chat.id, member, code)
    elif word:
        turn.reply(msg, texts.EMAIL_USAGE)
    else:
        show(turn, msg.chat.id, member)


def _off(turn: Turn, chat_id: int, member: Member) -> None:
    had = emails.row(turn.db, member.id) is not None
    emails.off(turn.ctx(member))
    if turn.dialog(member, DIALOG) is not None:
        turn.close_dialog(member)
    turn.say(chat_id, texts.EMAIL_DELETED if had else texts.EMAIL_NOTHING)


# --- typed answers --------------------------------------------------------------------------


def _ask(turn: Turn, msg: Message, member: Member, address: str, version: str) -> None:
    owner = member.role == "owner"
    before = emails.screen(emails.row(turn.db, member.id))
    try:
        after = emails.ask(turn.ctx(member), address, version)
    except FitnessError as exc:
        turn.reply(msg, _err(exc))
        if exc.code != "bad_address":  # a typo may be typed again; anything else ends it
            turn.close_dialog(member)
        return
    turn.close_dialog(member)
    if after == before and after["state"] != "none":
        turn.reply(msg, texts.EMAIL_SAME)
    else:
        turn.reply(msg, texts.EMAIL_ASKED_OWNER if owner else texts.EMAIL_ASKED)


def dialog_text(turn: Turn, msg: Message, member: Member) -> bool:
    """Gate step 10: the typed address, while the dialog waits for it. Text with no ``@`` is
    not the dialog's (a log goes on to the grammar)."""
    dialog = turn.dialog(member, DIALOG)
    text = (msg.text or "").strip()
    if dialog is None or dialog.step != "address" or "@" not in text:
        return False
    if not _mail_on(turn):
        turn.close_dialog(member)
        turn.reply(msg, texts.EMAIL_OFF_HERE)
        return True
    _ask(turn, msg, member, text, str(dialog.data.get("v", "")))
    return True


def on_code(turn: Turn, msg: Message, member: Member) -> bool:
    """A private message that is exactly a 6-digit code while one waits: the code."""
    if not msg.chat.private or not msg.text:
        return False
    code = emails.normal_code(msg.text)
    if code is None:
        return False
    row = emails.row(turn.db, member.id)
    if row is None or row.state != "approved" or row.code_hash is None:
        return False
    _confirm(turn, msg.chat.id, member, code)
    return True


def _confirm(turn: Turn, chat_id: int, member: Member, code: str) -> None:
    try:
        emails.confirm(turn.ctx(member), code)
    except FitnessError as exc:
        again = exc.code in ("code_expired", "code_tries")
        buttons = texts.keyboard([(texts.EMAIL_RESEND, "em:new")]) if again else None
        turn.say(chat_id, _err(exc), buttons)
        return
    preview = notify.values(notify.row(turn.db, member.id))["preview"]
    turn.say(chat_id, texts.EMAIL_CONFIRMED, _channel_buttons(preview))


# --- buttons --------------------------------------------------------------------------------


def button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """Every ``em:*`` press, in the private chat only."""
    msg = cq.message
    if msg is None or not msg.chat.private:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    head, _, rest = arg.partition(":")
    if head in ("ok", "no"):
        _owner_press(turn, cq, member, head == "ok", rest)
        return
    if head == "off":
        emails.off(turn.ctx(member))
        if turn.dialog(member, DIALOG) is not None:
            turn.close_dialog(member)
        turn.edit(msg, texts.EMAIL_DELETED)
        return
    if not _mail_on(turn):
        turn.edit(msg, texts.EMAIL_OFF_HERE)
        return
    if head == "a":  # agreed to the email text shown on this message (its version rides along)
        if rest != emails.EMAIL_CONSENT_VERSION:
            turn.edit(msg, *_consent(turn))  # an older text: the new one, to agree to first
            return
        turn.open_dialog(member, DIALOG, "address", {"v": rest})
        turn.edit(msg, texts.EMAIL_TYPE)
    elif head == "x":
        turn.edit(msg, texts.EMAIL_NOT_NOW_DONE)
    elif head == "chg":
        row = emails.row(turn.db, member.id)
        if row is None or row.consent_version != emails.EMAIL_CONSENT_VERSION:
            turn.edit(msg, *_consent(turn))  # the text changed since: agree to it first
            return
        turn.open_dialog(member, DIALOG, "address", {"v": row.consent_version})
        turn.edit(msg, texts.EMAIL_TYPE)
    elif head == "new":
        try:
            emails.new_code(turn.ctx(member))
        except FitnessError as exc:
            turn.answer(exc.message)
            return
        turn.edit(msg, texts.EMAIL_NEW_CODE)
    elif head == "ch" and rest in CHANNELS:
        try:
            notify.put(turn.ctx(member), NotifyIn(preview=rest))
        except FitnessError as exc:
            turn.answer(exc.message)
            return
        turn.edit(msg, *view(turn, member))
        turn.answer(texts.SAVED)
    else:
        turn.answer(texts.EXPIRED_BUTTON)


def _owner_press(turn: Turn, cq: CallbackQuery, member: Member, ok: bool, arg: str) -> None:
    """``em:ok:<id>:<stamp>`` and ``em:no:<id>:<stamp>`` under the owner's ``email_ask``
    notice. ``stamp`` is when the member asked: a notice older than the member's latest request
    (a changed address) is refused, so the owner approves the address the notice showed."""
    owner = admin._owner(member)
    if owner is None:
        turn.answer(texts.NOT_YOURS)
        return
    head, _, when = arg.partition(":")
    member_id, stamp = parse_id(head), parse_id(when)
    target = members.get(turn.db, member_id) if member_id is not None else None
    if target is None or target.status == "forgotten" or stamp is None:
        turn.answer(texts.EXPIRED_BUTTON)
        turn.edit(cq.message, "This request is gone.")
        return
    try:  # the service refuses a request other than the one this notice showed
        if ok:
            emails.approve(turn.ctx(owner), target.id, owner, stamp)
        else:
            emails.decline(turn.ctx(owner), target.id, owner, stamp)
    except FitnessError as exc:
        if exc.code == "changed":
            turn.answer(texts.EMAIL_REQUEST_CHANGED)
            turn.edit(cq.message, texts.EMAIL_REQUEST_CHANGED)
            return
        turn.answer(exc.message)
        turn.edit(cq.message, texts.esc(exc.message) + ".")
        return
    action = "Approved email for" if ok else "Declined email for"
    turn.answer(texts.DONE)
    turn.edit(cq.message, texts.owner_did(action, target.display_name, target.id))
