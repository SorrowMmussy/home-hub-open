"""How to do an exercise, without spelling its name.

The pure halves are ``bot/render_howto.py`` (the picker, the buttons, the card's way on) and
``bot/search.py`` (typed words, forgiving). This module reads the member's program, checks who
pressed, and sends.

- ``/how`` and the How-to key: the picker, a new message. ``/how sqaut``, or just
  ``how squat`` in the private chat: the card when one exercise is meant, buttons
  (``how:<exercise id>``) when several may be, the picker when nothing is near. A muscle's word
  (``how chest``) opens that muscle's list.
- ``hw:*`` (see ``render_howto``): the picker's pages and the cards. The how-to message is
  **edited in place** where Telegram can do it: a text to a text (``editMessageText``),
  anything to a picture card (``editMessageMedia``, which also puts a picture in a text
  message's place). A picture cannot become a text, so there (Back from a card, a card that
  has no picture) the new message is sent and, once it is there, the old one deleted. And
  when Telegram refuses a change in place, the same: one how-to message stays, whatever the
  taps. ``hw:x:<slot id>`` (under a plan) always sends a new card: the plan stays.
- In a group nothing of this is shown: ``/how`` there gets one line with [Open in private
  chat], a link that opens the picker (or the named exercise's card) in the private chat.

**Who may press.** Private chat only (the router: ``Button.where``). A slot or a day must be of
the presser's own program ("This button is not for you"), and that program must still be the
active one ("Your program is different now"); the catalog's lists are nobody's. ``hw`` stays
pressable for 72 hours, as the preview's buttons do: a plan sent the evening before is older
than a day at the gym. Nothing is kept in memory, so a button survives a restart; data that
does not parse reads as an expired button.

**Limits** (``bot/limits.py``; many messages to one chat hold up the whole
bot): a card as a new message 6 a minute a member, a change in place 20 a minute. Over it, the
press is answered and nothing is sent. [How to do them] (all cards of a day) keeps its own
once in 5 minutes.
"""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homehub_fitness.bot import render_howto as rh
from homehub_fitness.bot import render_plans as rp
from homehub_fitness.bot import search, texts
from homehub_fitness.bot.context import Out, Turn, parse_id
from homehub_fitness.bot.handlers import keys
from homehub_fitness.bot.handlers.logs import alias_table
from homehub_fitness.bot.telegram import CallbackQuery, Message, message_payload
from homehub_fitness.models import Member, Program, ProgramDay, ProgramSlot
from homehub_fitness.services import media_status, workouts

BUTTON_AGE = timedelta(hours=72)  # how long ``hw`` stays pressable (the router's age)
GROUP_EVERY = 60.0  # the group's one line: once a minute a member
SLOW_EVERY = 60.0  # "that was a lot of cards": said once a minute
HOW_WORDS = frozenset({"how", "howto", "how-to", "kaip"})  # a private text that starts so
START = "how"  # /start how, /start how_<exercise id>: the group's link


@dataclass(frozen=True)
class Mine:
    """The member's active program as the picker needs it."""

    program: Program
    days: tuple[rh.Day, ...]

    def day(self, day_id: int) -> rh.Day | None:
        return next((d for d in self.days if d.id == day_id), None)

    def slot_of(self, exercise_id: str) -> int | None:
        """The member's first slot of an exercise ([Swap] changes every slot of it)."""
        for d in self.days:
            for slot_id, xid in d.slots:
                if xid == exercise_id:
                    return slot_id
        return None


def _catalog(turn: Turn) -> Any:
    return turn.bot.runtime.catalog


def _index(turn: Turn) -> search.Index:
    c = _catalog(turn)
    return search.index_for(c, alias_table(c))


def _mine(turn: Turn, member: Member) -> Mine | None:
    """The member's active program, its days that hold exercises; None: no program."""
    ctx = turn.ctx(member)
    program = workouts.active_program(ctx)
    if program is None:
        return None
    exercises = _catalog(turn).exercises
    days = []
    for d in workouts.program_days(ctx, program):
        slots = tuple(
            (s.id, s.exercise_id) for s in workouts.day_slots(ctx, d) if s.exercise_id in exercises
        )
        if slots:
            days.append(rh.Day(d.id, d.name, d.weekday, slots))
    return Mine(program, tuple(days)) if days else None


def _dead(turn: Turn, exercise_id: str) -> bool:
    return media_status.is_dead(turn.db, _catalog(turn), exercise_id)


# --- the picker's views ---------------------------------------------------------------------


def _session(turn: Turn, member: Member, mine: Mine) -> tuple[rh.Day, str]:
    """Today's session, else the next one, with the line that says which (escaped HTML)."""
    ctx = turn.ctx(member)
    today = workouts.scheduled_day(ctx, mine.program, turn.today)
    day = mine.day(today.id) if today is not None else None
    if day is not None:
        return day, f"Today · {rp.day_label(turn.today)} · {texts.esc(day.name)}"
    nxt = workouts.next_session(ctx, mine.program, turn.today)
    day = mine.day(nxt[1].id) if nxt is not None else None
    if nxt is not None and day is not None:
        return day, f"{texts.REST_TODAY} Next: {rp.day_label(nxt[0])} · {texts.esc(day.name)}"
    day = mine.days[0]
    return day, _day_heading(day)


def _day_heading(day: rh.Day) -> str:
    return f"{rh.weekday(day.weekday)} · {texts.esc(day.name)}"


def root(turn: Turn, member: Member, note: str | None = None) -> rh.View:
    """Where the picker opens: the member's session of today (or the next one); with no
    program, the muscles."""
    mine = _mine(turn, member)
    if mine is None:
        return rh.muscles_view(has_program=False, note=note)
    day, heading = _session(turn, member, mine)
    return rh.day_view(_catalog(turn), mine.days, day, tab="t", heading=heading, note=note)


def _week(turn: Turn, member: Member, day_id: int | None) -> tuple[rh.View | None, str | None]:
    """[This week], on ``day_id`` (None: today's session, or the next). (view, what to answer);
    a day of an earlier program of the member's own answers "different now" and shows the
    picker as it is; anyone else's day does nothing."""
    mine = _mine(turn, member)
    if mine is None:
        return root(turn, member), None if day_id is None else texts.PROGRAM_GONE
    if day_id is None:
        day = _session(turn, member, mine)[0]
    else:
        found = mine.day(day_id)
        if found is None:
            row = turn.db.get(ProgramDay, day_id)
            program = turn.db.get(Program, row.program_id) if row is not None else None
            if program is not None and program.user_id != member.id:
                return None, texts.NOT_YOURS
            return root(turn, member), texts.PROGRAM_GONE
        day = found
    view = rh.day_view(_catalog(turn), mine.days, day, tab="w", heading=_day_heading(day))
    return view, None


def _group(turn: Turn, member: Member, rest: str) -> tuple[rh.View | None, str | None]:
    if not rest:
        return rh.muscles_view(has_program=_mine(turn, member) is not None), None
    group, _, page_text = rest.partition(":")
    page = parse_id(page_text)
    if group not in rh.GROUP_LABELS or page is None:
        return None, texts.EXPIRED_BUTTON
    return rh.group_view(_catalog(turn), group, page), None


# --- the cards ------------------------------------------------------------------------------


def _slot_card(turn: Turn, member: Member, arg: str) -> tuple[rh.View | None, str | None]:
    """The card of a slot of the presser's own active program, in its day: Prev and Next walk
    the day, Back shows the day in the picker. The slot's exercise as it is now (a swap shows)."""
    slot_id = parse_id(arg)
    slot = turn.db.get(ProgramSlot, slot_id) if slot_id is not None else None
    row = turn.db.get(ProgramDay, slot.program_day_id) if slot is not None else None
    program = turn.db.get(Program, row.program_id) if row is not None else None
    if slot is None or row is None or program is None:
        return None, texts.EXPIRED_BUTTON
    if program.user_id != member.id:
        return None, texts.NOT_YOURS
    mine = _mine(turn, member)
    day = mine.day(row.id) if mine is not None and mine.program.id == program.id else None
    ids = [s for s, _ in day.slots] if day is not None else []
    if day is None or slot.id not in ids:
        return None, texts.PROGRAM_GONE
    at = ids.index(slot.id)
    exercise_id = day.slots[at][1]
    view = rh.card_view(
        _catalog(turn),
        exercise_id,
        video_dead=_dead(turn, exercise_id),
        swap_slot=slot.id,
        where=texts.how_position(day.name, at + 1, len(ids)),
        prev=f"{rh.VERB}:o:{ids[at - 1]}" if at > 0 else None,
        nxt=f"{rh.VERB}:o:{ids[at + 1]}" if at + 1 < len(ids) else None,
        back=(texts.HOW_BACK, f"{rh.VERB}:d:{day.id}"),
    )
    return view, None


def _list_card(turn: Turn, member: Member, rest: str) -> tuple[rh.View | None, str | None]:
    """The card of an exercise in a muscle's list: Prev and Next walk the list, Back shows its
    page. [Swap] only when the exercise is in the presser's own program."""
    group, _, exercise_id = rest.partition(":")
    c = _catalog(turn)
    ids = rh.group_lists(c).get(group, ())
    if exercise_id not in ids:
        return None, texts.EXPIRED_BUTTON
    at = ids.index(exercise_id)
    mine = _mine(turn, member)
    view = rh.card_view(
        c,
        exercise_id,
        video_dead=_dead(turn, exercise_id),
        swap_slot=mine.slot_of(exercise_id) if mine is not None else None,
        where=texts.how_position(rh.GROUP_LABELS[group], at + 1, len(ids)),
        prev=f"{rh.VERB}:c:{group}:{ids[at - 1]}" if at > 0 else None,
        nxt=f"{rh.VERB}:c:{group}:{ids[at + 1]}" if at + 1 < len(ids) else None,
        back=(texts.HOW_BACK, f"{rh.VERB}:m:{group}:{rh.page_of(at)}"),
    )
    return view, None


def found_card(turn: Turn, member: Member, exercise_id: str) -> rh.View:
    """The card of an exercise found by typed words: no list to walk; [All exercises] opens
    the picker."""
    mine = _mine(turn, member)
    return rh.card_view(
        _catalog(turn),
        exercise_id,
        video_dead=_dead(turn, exercise_id),
        swap_slot=mine.slot_of(exercise_id) if mine is not None else None,
        back=(texts.HOW_ALL, f"{rh.VERB}:r"),
    )


def _exercise(turn: Turn, arg: str) -> str | None:
    x = _catalog(turn).exercises.get(arg)
    return x.id if x is not None and not x.retired else None


# --- sending --------------------------------------------------------------------------------


def _out(chat_id: int, view: rh.View, *, quiet: bool) -> Out:
    """A view as a new message: a text, or a catalog picture by its name with the caption."""
    if view.picture is None:
        return Out("sendMessage", message_payload(chat_id, view.text, view.buttons, None, quiet))
    payload: dict[str, Any] = {"chat_id": chat_id, "caption": view.text}
    if view.buttons is not None:
        payload["reply_markup"] = view.buttons
    if quiet:
        payload["disable_notification"] = True
    return Out("sendPicture", payload, picture=view.picture)


def send(turn: Turn, chat_id: int, view: rh.View) -> None:
    """A view as a new message, the answer to something typed."""
    turn.outs.append(_out(chat_id, view, quiet=turn.quiet))


def show(turn: Turn, msg: Message, view: rh.View) -> None:
    """A view in place of the pressed message. Edited where Telegram can: a text to a text,
    anything to a picture. Where it cannot (a picture to a text), or refuses, the view is sent
    without a sound and the pressed message deleted once the new one is there (Telegram
    deletes only what is younger than 48 hours: an older one stays above). An edit is never
    kept for later, and neither is the message sent in its place: from the outbox it would come
    minutes later and without the delete, a second how-to message."""
    chat_id, message_id = msg.chat.id, msg.message_id
    new = _out(chat_id, view, quiet=True)
    new.keep = False
    new.then = (Out("deleteMessage", {"chat_id": chat_id, "message_id": message_id}, keep=False),)
    if view.picture is not None:
        turn.edit_card(chat_id, message_id, view.picture, view.text, view.buttons, otherwise=(new,))
    elif not msg.photo:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": view.text,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        }
        if view.buttons is not None:
            payload["reply_markup"] = view.buttons
        turn.outs.append(Out("editMessageText", payload, keep=False, otherwise=(new,)))
    else:
        turn.outs.append(new)


def _slow(turn: Turn, msg: Message, member: Member) -> None:
    if turn.bot.limits.hint_due(("how_slow", member.id), SLOW_EVERY):
        turn.reply(msg, texts.HOW_SLOW_TEXT)


# --- typed ----------------------------------------------------------------------------------


def find(turn: Turn, msg: Message, member: Member, words: str) -> None:
    """Typed words in the private chat: the card, the choices, a muscle's list or the picker."""
    c = _catalog(turn)
    chat_id = msg.chat.id
    result = search.search(_index(turn), words)
    group = rh.group_word(words)
    if result.pick is not None:
        if not turn.bot.limits.card(member.id):
            _slow(turn, msg, member)
            return
        send(turn, chat_id, found_card(turn, member, result.pick))
    elif result.options and result.exact:
        send(turn, chat_id, rh.options_view(c, result.options, exact=True))
    elif group is not None:  # after the names, before the near misses: "how back"
        send(turn, chat_id, rh.group_view(c, group, 0))
    elif result.options:
        send(turn, chat_id, rh.options_view(c, result.options, exact=False))
    else:
        send(turn, chat_id, root(turn, member, note=texts.HOW_UNKNOWN))


def _in_group(turn: Turn, msg: Message, member: Member, words: str) -> None:
    """The group stays quiet: one line with a link to the private chat, never a card."""
    if not turn.bot.limits.hint_due(("how_group", member.id), GROUP_EVERY):
        return
    payload = START
    if words:
        result = search.search(_index(turn), words)
        if result.pick is not None:
            payload = f"{START}_{result.pick}"
    url = "url:" + texts.start_url(turn.bot.username, payload)
    turn.reply(msg, texts.HOW_IN_GROUP, texts.keyboard([(texts.HOW_OPEN_PRIVATE, url)]))


def how_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/how``: the picker; ``/how <words>``: that exercise. In a group: the link only."""
    if member is None:
        return
    words = args.strip()
    if not msg.chat.private:
        _in_group(turn, msg, member, words)
    elif not words:
        send(turn, msg.chat.id, root(turn, member))
    else:
        find(turn, msg, member, words)


def start(turn: Turn, msg: Message, member: Member, args: str) -> None:
    """``/start how`` and ``/start how_<exercise id>`` in the private chat (the group's link):
    the picker, or that card."""
    exercise_id = _exercise(turn, args.removeprefix(START).removeprefix("_"))
    if exercise_id is None:
        send(turn, msg.chat.id, root(turn, member))
    elif turn.bot.limits.card(member.id):
        send(turn, msg.chat.id, found_card(turn, member, exercise_id))
    else:
        _slow(turn, msg, member)


def on_text(turn: Turn, msg: Message, member: Member) -> bool:
    """``how squat`` (no slash) in the private chat; in a group only ``@bot how …``, which
    gets the link. Anything else is not ours."""
    text = (msg.text or "").strip()
    if not text:
        return False
    if not msg.chat.private:
        username = turn.bot.username
        prefix = f"@{username}" if username else ""
        if not prefix or text[: len(prefix)].casefold() != prefix.casefold():
            return False
        text = text[len(prefix) :].strip(" ,:;")
    words = text.split(None, 1)  # "how squat", and "how" then a new line
    if not words or words[0].casefold().rstrip(":?!.,") not in HOW_WORDS:
        return False  # "@bot" alone in a group has no words
    rest = words[1] if len(words) > 1 else ""
    how_cmd(turn, msg, member, rest)
    if msg.chat.private:
        keys.offer(turn, member, msg.chat.id)
    return True


# --- buttons --------------------------------------------------------------------------------


def _view(turn: Turn, member: Member, head: str, rest: str) -> tuple[rh.View | None, str | None]:
    if head in ("r", "t"):
        return root(turn, member), None
    if head == "w":
        return _week(turn, member, None)
    if head == "d":
        day_id = parse_id(rest)
        return _week(turn, member, day_id) if day_id is not None else (None, texts.EXPIRED_BUTTON)
    if head == "m":
        return _group(turn, member, rest)
    if head == "s":
        return rh.search_view(), None
    if head == "o":
        return _slot_card(turn, member, rest)
    if head == "c":
        return _list_card(turn, member, rest)
    return None, texts.EXPIRED_BUTTON


def button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """Every ``hw:*`` press, in the private chat only (see the module text)."""
    msg = cq.message
    if msg is None or not msg.chat.private:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    head, _, rest = arg.partition(":")
    if head == "n":  # the page number between ◀ and ▶
        return
    limits = turn.bot.limits
    if head == "x":  # under a plan: the card as a new message, the plan stays
        view, said = _slot_card(turn, member, rest)
        if view is None:
            turn.answer(said)
        elif not limits.card(member.id):
            turn.answer(texts.HOW_SLOW)
        else:
            turn.outs.append(_out(msg.chat.id, view, quiet=True))
        return
    view, said = _view(turn, member, head, rest)
    if view is not None and not limits.nav(member.id):
        turn.answer(texts.HOW_SLOW)
        return
    if view is not None:
        show(turn, msg, view)
    if said:
        turn.answer(said)


def pick_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """``how:<exercise id>``, one of "Which one?" or "Did you mean…": its card, in place of
    the question."""
    msg = cq.message
    exercise_id = _exercise(turn, arg)
    if exercise_id is None or msg is None or not msg.chat.private:
        turn.answer(texts.EXPIRED_BUTTON)
        return
    if not turn.bot.limits.nav(member.id):
        turn.answer(texts.HOW_SLOW)
        return
    show(turn, msg, found_card(turn, member, exercise_id))
