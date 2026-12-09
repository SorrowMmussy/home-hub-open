"""Progress photos: sealed files, private to the member.

A photo is sealed (kind ``photo``, the member's id in the AAD) and written to
``<data_dir>/photos/<member id>/<random name>``: first to a temporary name with mode 0600, then
renamed, and only then is its row added (the caller commits). The plain bytes never touch the
disk. ``sha256`` is of the sealed file. A row whose file is gone or changed (a restored
database, a lost disk) reads as "not available", never as an error. The caption is sealed too.
Functions flush and leave the commit to the caller.
"""

import hashlib
import os
import secrets
import shutil
from datetime import date
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from homehub_fitness.crypto import DecryptError, Keyring
from homehub_fitness.models import Photo
from homehub_fitness.services.common import Ctx, fail, keyring

KIND, CAPTION = "photo", "caption"
MAX_PHOTOS = 300  # a member's photos at most
MAX_BYTES = 5 * 1024 * 1024  # one photo at most


def folder(data_dir: Path, member_id: int) -> Path:
    return data_dir / "photos" / str(member_id)


def path_of(ctx: Ctx, row: Photo) -> Path:
    return folder(ctx.config.data_dir, row.user_id) / row.file


def count(ctx: Ctx) -> int:
    return int(ctx.db.scalar(select(func.count()).where(Photo.user_id == ctx.user_id)) or 0)


def by_file(ctx: Ctx, tg_file_unique_id: str) -> Photo | None:
    return ctx.db.scalar(
        select(Photo).where(
            Photo.user_id == ctx.user_id, Photo.tg_file_unique_id == tg_file_unique_id
        )
    )


def _write(where: Path, sealed: bytes) -> str:
    """Write a sealed file under a new random name (temp name, mode 0600, then rename)."""
    where.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = secrets.token_hex(16) + ".hfb"
    tmp = where / f".{name}.part"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, sealed)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, where / name)
    return name


def store(
    ctx: Ctx, day: date, data: bytes, tg_file_unique_id: str | None, caption: str | None = None
) -> tuple[Photo, Path | None]:
    """Seal, write, then add the row. Returns the row and the new file (None when the photo was
    saved already), so a caller whose transaction fails can remove that file."""
    keys = keyring(ctx)
    if tg_file_unique_id:
        found = by_file(ctx, tg_file_unique_id)
        if found is not None:
            return found, None
    if count(ctx) >= MAX_PHOTOS:
        fail(409, "too_many", f"{MAX_PHOTOS} photos at most")
    if len(data) > MAX_BYTES:
        fail(413, "too_big", "A photo is 5 MB at most")
    sealed = keys.seal(ctx.user_id, KIND, data)
    where = folder(ctx.config.data_dir, ctx.user_id)
    name = _write(where, sealed)
    row = Photo(
        user_id=ctx.user_id,
        date=day,
        file=name,
        size=len(data),
        sha256=hashlib.sha256(sealed).hexdigest(),
        tg_file_unique_id=tg_file_unique_id or None,
        caption=keys.seal(ctx.user_id, CAPTION, caption.encode()) if caption else None,
        key_id=keys.current_id,
        created_at=ctx.now(),
    )
    try:
        ctx.db.add(row)
        ctx.db.flush()
    except Exception:
        (where / name).unlink(missing_ok=True)
        raise
    return row, where / name


def newest(ctx: Ctx, limit: int) -> list[Photo]:
    return list(
        ctx.db.scalars(
            select(Photo)
            .where(Photo.user_id == ctx.user_id)
            .order_by(Photo.date.desc(), Photo.id.desc())
            .limit(limit)
        )
    )


def first(ctx: Ctx) -> Photo | None:
    return ctx.db.scalar(
        select(Photo).where(Photo.user_id == ctx.user_id).order_by(Photo.date, Photo.id).limit(1)
    )


def read(ctx: Ctx, row: Photo) -> bytes | None:
    """The photo's bytes; None when the file is missing, changed or does not open."""
    if row.user_id != ctx.user_id:
        return None
    try:
        sealed = path_of(ctx, row).read_bytes()
    except OSError:
        return None
    if hashlib.sha256(sealed).hexdigest() != row.sha256:
        return None
    try:
        return keyring(ctx).open(ctx.user_id, KIND, sealed)
    except DecryptError:
        return None


def caption_of(ctx: Ctx, row: Photo) -> str | None:
    if row.caption is None:
        return None
    try:
        return keyring(ctx).open(ctx.user_id, CAPTION, row.caption).decode()
    except (DecryptError, UnicodeDecodeError):
        return None


def delete(ctx: Ctx, photo_id: int) -> bool:
    """Delete the row, then the file."""
    row = ctx.db.get(Photo, photo_id)
    if row is None or row.user_id != ctx.user_id:
        return False
    path = path_of(ctx, row)
    ctx.db.delete(row)
    ctx.db.flush()
    path.unlink(missing_ok=True)
    return True


def delete_files(ctx: Ctx) -> int:
    """Remove the member's photo folder (``account.delete_all``); the number of files."""
    where = folder(ctx.config.data_dir, ctx.user_id)
    if not where.is_dir():
        return 0
    n = sum(1 for p in where.iterdir() if p.is_file())
    shutil.rmtree(where, ignore_errors=True)
    return n


def reseal(db: Session, keys: Keyring, data_dir: Path) -> tuple[int, list[Path]]:
    """Seal every photo not sealed with the current key again: a new file per photo, the row
    pointed at it. Returns the count and the old files, to delete after the commit. A photo
    whose file is missing keeps its row (it reads as not available) and is left out."""
    n, old_files = 0, []
    for row in db.scalars(select(Photo).where(Photo.key_id != keys.current_id)):
        where = folder(data_dir, row.user_id)
        try:
            sealed = (where / row.file).read_bytes()
        except OSError:
            continue
        blob = keys.reseal(row.user_id, KIND, sealed)
        if blob is not None:
            old_files.append(where / row.file)
            row.file = _write(where, blob)
            row.sha256 = hashlib.sha256(blob).hexdigest()
        if row.caption is not None:
            caption = keys.reseal(row.user_id, CAPTION, row.caption)
            if caption is not None:
                row.caption = caption
        row.key_id = keys.current_id
        n += 1
    db.flush()
    return n, old_files
