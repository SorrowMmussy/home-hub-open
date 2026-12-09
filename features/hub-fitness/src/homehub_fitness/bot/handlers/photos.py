"""Progress photos: saved sealed, shown back only to their owner.

Only Telegram ``photo`` messages count (Telegram re-encodes them: no EXIF, small sizes). An image
sent as a file is refused and never opened; the server never decodes an image at all. The size
taken is the largest at most 1280 px; above 5 MB it is refused.

- Caption ``progress`` (``progress: week 3`` keeps "week 3" as a sealed note), in private or in
  the group: saved. In the group the bot only reacts 👍.
- No caption, in private: [Save as progress photo] [Ignore]. In the group: ignored.
- Any other caption: the grammar reads the caption (``bench 100x5``); the photo is ignored.

Saving: commit what the turn wrote so far, download (no write is open), seal, write the file,
add the row; the turn commits it with the offset. A failed turn removes the file again.
``/photos`` (private): the last 4 as an album, ``/photos first``: the first and the latest; both
with ``protect_content``. At most 300 photos a member, 10 a day.
"""

from homehub_fitness.bot import texts
from homehub_fitness.bot.context import Turn
from homehub_fitness.bot.handlers import logs
from homehub_fitness.bot.telegram import CallbackQuery, Message, PhotoSize, TelegramError
from homehub_fitness.models import ACTION_PHOTO_OFFER, BotAction, Member, Photo
from homehub_fitness.services import photos
from homehub_fitness.services.common import FitnessError

MAX_SIDE = 1280
PROGRESS_WORDS = ("progress", "#progress", "progresas", "#progresas")
PHOTO_ASK = ACTION_PHOTO_OFFER  # purged after 24 h with its file id (services/group.purge)


def progress_note(caption: str | None) -> str | None:
    """``""`` for the caption ``progress``, the rest for ``progress: week 3``; None when the
    caption is something else."""
    text = (caption or "").strip()
    head, _, rest = text.replace(":", " ", 1).partition(" ")
    if head.casefold() not in PROGRESS_WORDS:
        return None
    return rest.strip()


def best_size(sizes: tuple[PhotoSize, ...]) -> PhotoSize | None:
    """The largest size at most 1280 px on its long side (the smallest if all are larger)."""
    if not sizes:
        return None
    fits = [p for p in sizes if max(p.width, p.height) <= MAX_SIDE]
    if fits:
        return max(fits, key=lambda p: (p.width * p.height, p.file_size or 0))
    return min(sizes, key=lambda p: p.width * p.height)


def on_message(turn: Turn, msg: Message, member: Member) -> bool:
    """Photos and files, before the text handlers; False: not a photo message."""
    if msg.has_document and not msg.photo:
        if msg.chat.private or progress_note(msg.caption) is not None:
            turn.reply(msg, texts.PHOTO_FILE)
            return True
        return False
    if not msg.photo:
        return False
    note = progress_note(msg.caption)
    if note is not None:
        save(turn, msg.chat.id, msg.message_id, msg.chat.private, msg.date, member, msg.photo, note)
        return True
    if msg.caption and msg.caption.strip():
        return logs.log_text(turn, msg, member, msg.caption)
    if msg.chat.private:
        _offer(turn, msg, member)
    return True  # a group photo without the caption: not ours, not stored


def _offer(turn: Turn, msg: Message, member: Member) -> None:
    if logs.action_of(turn, msg.chat.id, msg.message_id) is not None:
        return
    size = best_size(msg.photo)
    if size is None:
        return
    src = logs.source_of(msg)
    row = BotAction(
        user_id=member.id,
        kind=PHOTO_ASK,
        chat_id=src.chat_id,
        message_id=src.message_id,
        payload={"file_id": size.file_id, "unique": size.file_unique_id, "size": size.file_size,
                 "w": size.width, "h": size.height, "date": msg.date},
        created_at=turn.now,
    )  # fmt: skip
    turn.db.add(row)
    turn.db.flush()
    turn.say(msg.chat.id, texts.PHOTO_ASK, texts.photo_buttons(row.id))
    turn.outs[-1].action_id = row.id


def save(
    turn: Turn,
    chat_id: int,
    message_id: int,
    private: bool,
    ts: int,
    member: Member,
    sizes: tuple[PhotoSize, ...],
    note: str,
    row: BotAction | None = None,
    reply_to_edit: int | None = None,
) -> bool:
    """Save a progress photo; True when it was saved (or had been already)."""

    def say(text: str) -> None:
        if reply_to_edit is not None:
            turn.edit_at(chat_id, reply_to_edit, text)
        else:
            turn.say(chat_id, text, reply_to=None if private else message_id)

    if row is None and logs.action_of(turn, chat_id, message_id) is not None:
        return True  # handled already
    size = best_size(sizes)
    if size is None:
        return False
    ctx = turn.ctx(member)
    if size.file_unique_id and photos.by_file(ctx, size.file_unique_id) is not None:
        if row is not None:  # the same photo again: it is saved once, under its first message
            row.payload, row.undone_at = {}, turn.now
        if private:
            say(texts.PHOTO_SAVED)
        else:
            turn.react(chat_id, message_id)
        return True
    if photos.count(ctx) >= photos.MAX_PHOTOS:
        say(texts.PHOTO_FULL)
        return False
    if size.file_size is not None and size.file_size > photos.MAX_BYTES:
        say(texts.PHOTO_TOO_BIG)
        return False
    if not turn.bot.limits.take(member.id, "photo"):
        say(texts.PHOTO_LIMIT)
        return False
    turn.checkpoint()  # nothing is open while Telegram sends the file
    try:
        info = turn.bot.telegram.get_file(size.file_id)
        if info.file_path is None or (info.file_size or 0) > photos.MAX_BYTES:
            say(texts.PHOTO_TOO_BIG if info.file_path else texts.FAILED)
            return False
        data = turn.bot.telegram.download(info.file_path, max_bytes=photos.MAX_BYTES)
    except TelegramError as exc:  # NetworkError goes up: the turn fails and says so
        say(texts.PHOTO_TOO_BIG if exc.status == 413 else texts.FAILED)
        return False
    day = logs.day_of(turn, ts)
    try:
        stored, path = photos.store(ctx, day, data, size.file_unique_id or None, note or None)
    except FitnessError as exc:
        say(texts.PHOTO_FULL if exc.code == "too_many" else texts.PHOTO_TOO_BIG)
        return False
    if path is not None:
        turn.on_rollback(lambda: path.unlink(missing_ok=True))
    if row is None:
        row = BotAction(
            user_id=member.id, kind="log", chat_id=chat_id, message_id=message_id, payload={},
            created_at=turn.now,
        )  # fmt: skip
        turn.db.add(row)
    row.kind = "log"
    row.payload = {"date": day.isoformat(), "photo": stored.id, "react": not private}
    turn.db.flush()
    if private:
        text, buttons = texts.PHOTO_SAVED, texts.undo_buttons(row.id)
        if reply_to_edit is not None:
            turn.edit_at(chat_id, reply_to_edit, text, buttons)
        else:
            turn.say(chat_id, text, buttons)
            turn.outs[-1].action_id = row.id
    else:
        turn.react(chat_id, message_id)
    return True


def _offered(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> BotAction | None:
    row = logs.own_action(turn, cq, member, arg)
    if row is None:
        return None
    if row.kind != PHOTO_ASK or row.undone_at is not None or cq.message is None:
        turn.answer(texts.EXPIRED_BUTTON)
        return None
    return row


def save_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    """[Save as progress photo] under a photo sent in private with no caption."""
    row = _offered(turn, cq, member, arg)
    if row is None or cq.message is None:
        return
    p = row.payload
    size = PhotoSize(
        str(p.get("file_id") or ""), str(p.get("unique") or ""), int(p.get("w") or 0),
        int(p.get("h") or 0), p.get("size") if isinstance(p.get("size"), int) else None,
    )  # fmt: skip
    turn.answer()
    save(
        turn, row.chat_id, row.message_id, True, int(p.get("date") or 0), member, (size,), "",
        row=row, reply_to_edit=cq.message.message_id,
    )  # fmt: skip


def skip_button(turn: Turn, cq: CallbackQuery, member: Member, arg: str) -> None:
    row = _offered(turn, cq, member, arg)
    if row is None:
        return
    row.payload, row.undone_at = {}, turn.now  # the file reference goes too
    turn.db.flush()
    turn.edit(cq.message, texts.PHOTO_SKIPPED)
    turn.answer()


def photos_cmd(turn: Turn, msg: Message, member: Member | None, args: str) -> None:
    """``/photos`` (the last 4) or ``/photos first`` (the first and the latest)."""
    if member is None:
        return
    ctx = turn.ctx(member)
    rows: list[Photo]
    if args.strip().casefold() == "first":
        first, latest = photos.first(ctx), photos.newest(ctx, 1)
        rows = [first] if first is not None else []
        if latest and first is not None and latest[0].id != first.id:
            rows.append(latest[0])
    else:
        rows = list(reversed(photos.newest(ctx, 4)))
    if not rows:
        turn.reply(msg, texts.NO_PHOTOS)
        return
    images, captions, missing = [], [], 0
    for r in rows:
        data = photos.read(ctx, r)
        if data is None:
            missing += 1
            continue
        note = photos.caption_of(ctx, r)
        images.append(data)
        captions.append(texts.short_date(r.date) + (f": {note}" if note else ""))
    if images:
        turn.photos(msg.chat.id, images, captions)
    if missing:
        turn.reply(msg, texts.PHOTO_GONE if not images else texts.photos_missing(missing))
