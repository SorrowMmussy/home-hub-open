"""One picture or short video per chat or decision (table ``tasks_media``).

Stored like proof images: bytes in the database, gone after 30 days, served only to the Hub login
with safe headers. The type comes from the first bytes, never from the upload's Content-Type.
"""

from datetime import datetime, timedelta
from typing import Literal

from fastapi import HTTPException, Request, Response
from fastapi import status as http
from homehub.core.security import utcnow
from pydantic import BaseModel
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    delete,
    select,
    update,
)
from sqlalchemy.orm import Mapped, Session, mapped_column

from homehub_tasks.models import Base

MAX_MEDIA_BYTES = 8 * 1024 * 1024
MEDIA_TTL = timedelta(days=30)
MEDIA_KINDS = ("chat", "decision")
MediaKind = Literal["chat", "decision"]

SAFE_HEADERS = {
    "Cache-Control": "private, max-age=86400",
    "X-Content-Type-Options": "nosniff",
    "Content-Disposition": "inline",
    "Content-Security-Policy": "default-src 'none'",
}


class Media(Base):
    __tablename__ = "tasks_media"
    __table_args__ = (
        CheckConstraint("owner_kind IN ('chat','decision')"),
        UniqueConstraint("owner_kind", "owner_ref"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_kind: Mapped[str] = mapped_column(String(16))
    # The chat id, or the decision's numeric id as text.
    owner_ref: Mapped[str] = mapped_column(String(100))
    content_type: Mapped[str] = mapped_column(String(32))
    size: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes | None] = mapped_column(LargeBinary, default=None, deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class MediaOut(BaseModel):
    url: str
    kind: Literal["image", "video"]
    content_type: str
    created_at: datetime
    expires_at: datetime


def sniff(data: bytes) -> str | None:
    """PNG, JPEG, WebP, GIF, MP4 or WebM from the first bytes; None for anything else."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[4:8] == b"ftyp":
        return "video/mp4"
    if data.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in data[:64]:
        return "video/webm"
    return None


async def read_body(request: Request) -> tuple[bytes, str]:
    """The raw request body, at most 8 MB, of an allowed type (413 / 415 otherwise)."""
    too_big = HTTPException(http.HTTP_413_CONTENT_TOO_LARGE, "media is larger than 8 MB")
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_MEDIA_BYTES:
        raise too_big
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_MEDIA_BYTES:
            raise too_big
        chunks.append(chunk)
    data = b"".join(chunks)
    content_type = sniff(data)
    if content_type is None:
        raise HTTPException(
            http.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "send a PNG, JPEG, WebP or GIF image, or an MP4 or WebM video, as the body",
        )
    return data, content_type


def purge_expired(db: Session, now: datetime) -> None:
    db.execute(
        update(Media)
        .where(Media.expires_at <= now, Media.data.is_not(None))
        .values(data=None)
        .execution_options(synchronize_session=False)
    )


def store(db: Session, kind: MediaKind, ref: str, payload: tuple[bytes, str]) -> Media:
    """Replace the media of this owner. The caller commits."""
    now = utcnow()
    purge_expired(db, now)
    remove(db, kind, ref)
    data, content_type = payload
    row = Media(
        owner_kind=kind,
        owner_ref=ref,
        content_type=content_type,
        size=len(data),
        data=data,
        created_at=now,
        expires_at=now + MEDIA_TTL,
    )
    db.add(row)
    db.flush()
    return row


def remove(db: Session, kind: MediaKind, ref: str) -> None:
    db.execute(delete(Media).where(Media.owner_kind == kind, Media.owner_ref == ref))


def live(db: Session, kind: MediaKind, refs: list[str]) -> dict[str, Media]:
    """The unexpired media of these owners, by owner ref (without the bytes)."""
    if not refs:
        return {}
    rows = db.scalars(
        select(Media).where(
            Media.owner_kind == kind, Media.owner_ref.in_(refs), Media.expires_at > utcnow()
        )
    )
    return {row.owner_ref: row for row in rows}


def out(row: Media | None, url: str) -> MediaOut | None:
    return None if row is None else out_of(row, url)


def out_of(row: Media, url: str) -> MediaOut:
    return MediaOut(
        # Changes on every upload, so a replaced picture is never served from a cache.
        url=f"{url}?v={row.created_at:%Y%m%d%H%M%S%f}",
        kind="video" if row.content_type.startswith("video/") else "image",
        content_type=row.content_type,
        created_at=row.created_at,
        expires_at=row.expires_at,
    )


def serve(db: Session, kind: MediaKind, ref: str) -> Response:
    row = db.scalar(select(Media).where(Media.owner_kind == kind, Media.owner_ref == ref))
    if row is None:
        raise HTTPException(http.HTTP_404_NOT_FOUND, "no media")
    if row.expires_at <= utcnow() or row.data is None:
        raise HTTPException(http.HTTP_410_GONE, "media expired")
    return Response(content=row.data, media_type=row.content_type, headers=SAFE_HEADERS)
