"""Journal notes: free text, sealed at rest, one note per source message.

The note's text is sealed with the member's id and the kind ``journal`` as AAD (``crypto.py``),
so the database and its backups hold no readable note, and a blob moved to another member does
not open. A note from Telegram is keyed by its source message (``source_chat_id``,
``source_message_id``): handling the same message twice adds nothing. Functions flush and leave
the commit to the caller.
"""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from homehub_fitness.crypto import DecryptError, Keyring
from homehub_fitness.models import JournalNote
from homehub_fitness.services.common import Ctx, keyring

KIND = "journal"


def by_source(ctx: Ctx, chat_id: int, message_id: int) -> JournalNote | None:
    return ctx.db.scalar(
        select(JournalNote).where(
            JournalNote.user_id == ctx.user_id,
            JournalNote.source_chat_id == chat_id,
            JournalNote.source_message_id == message_id,
        )
    )


def add(ctx: Ctx, day: date, text: str, source: tuple[int, int] | None = None) -> JournalNote:
    """Seal and save a note; the note of an already-saved source message is returned as is."""
    keys = keyring(ctx)
    if source is not None:
        found = by_source(ctx, *source)
        if found is not None:
            return found
    row = JournalNote(
        user_id=ctx.user_id,
        date=day,
        body=keys.seal(ctx.user_id, KIND, text.encode()),
        key_id=keys.current_id,
        source_chat_id=source[0] if source else None,
        source_message_id=source[1] if source else None,
        created_at=ctx.now(),
    )
    ctx.db.add(row)
    ctx.db.flush()
    return row


def text_of(ctx: Ctx, row: JournalNote) -> str | None:
    """The note's text; None when it does not open (a lost or wrong key)."""
    try:
        return keyring(ctx).open(ctx.user_id, KIND, row.body).decode()
    except (DecryptError, UnicodeDecodeError):
        return None


def recent(ctx: Ctx, limit: int = 10) -> list[tuple[JournalNote, str | None]]:
    """The newest notes first, opened."""
    rows = ctx.db.scalars(
        select(JournalNote)
        .where(JournalNote.user_id == ctx.user_id)
        .order_by(JournalNote.date.desc(), JournalNote.id.desc())
        .limit(limit)
    ).all()
    return [(row, text_of(ctx, row)) for row in rows]


def delete(ctx: Ctx, note_id: int) -> bool:
    row = ctx.db.get(JournalNote, note_id)
    if row is None or row.user_id != ctx.user_id:
        return False
    ctx.db.delete(row)
    ctx.db.flush()
    return True


def reseal(db: Session, keys: Keyring) -> int:
    """Seal every note not sealed with the current key again (a key rotation). Flushes."""
    n = 0
    for row in db.scalars(select(JournalNote).where(JournalNote.key_id != keys.current_id)):
        blob = keys.reseal(row.user_id, KIND, row.body)
        if blob is not None:
            row.body = blob
        row.key_id = keys.current_id
        n += 1
    db.flush()
    return n
