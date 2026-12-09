"""Photo handling: decode, turn upright, shrink, drop every bit of metadata, store as WebP.

EXIF can carry the GPS position of the owner's home, so nothing from the upload is kept except
the pixels: the image is redrawn on a clean canvas before it is saved. Photos are sent only by
the owner's own route, never from a static folder.
"""

import hashlib
import os
import warnings
from io import BytesIO
from pathlib import Path

from fastapi import HTTPException, status
from fastapi.responses import FileResponse
from PIL import Image, ImageOps

MAX_SIDE = 1600
MAX_PIXELS = 50_000_000
# Phone "MPO" pictures (a JPEG with a second frame) come in through the JPEG reader; only the
# first frame is used.
ALLOWED_FORMATS = ("JPEG", "PNG", "WEBP")
MIME = "image/webp"
QUALITY = 82


class BadImage(ValueError):
    """The upload is not a JPEG, PNG or WebP picture we can read."""


def to_webp(data: bytes) -> tuple[bytes, int, int]:
    """Returns ``(webp_bytes, width, height)``; raises :class:`BadImage` for anything else."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data), formats=ALLOWED_FORMATS) as source:
                if source.width * source.height > MAX_PIXELS:
                    raise BadImage("the picture is too large")
                upright = ImageOps.exif_transpose(source)
                upright.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
                has_alpha = upright.mode in ("RGBA", "LA", "PA") or "transparency" in upright.info
                pixels = upright.convert("RGBA" if has_alpha else "RGB")
        # A new image has no info dictionary: no EXIF, no ICC profile, no XMP, no comments.
        clean = Image.new(pixels.mode, pixels.size)
        clean.paste(pixels)
        out = BytesIO()
        clean.save(out, "WEBP", quality=QUALITY, method=4, exif=b"", xmp=b"", icc_profile=None)
    except BadImage:
        raise
    except Image.DecompressionBombError as error:
        raise BadImage("the picture is too large") from error
    except Exception as error:
        # Pillow raises many different errors on damaged files; none of them may become a 500.
        raise BadImage("not a JPEG, PNG or WebP picture") from error
    return out.getvalue(), clean.width, clean.height


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def photo_path(data_dir: Path, owner_user_id: int, photo_id: int) -> Path:
    return data_dir / "photos" / str(int(owner_user_id)) / f"{int(photo_id)}.webp"


def write_photo(path: Path, data: bytes) -> None:
    """Atomic write; folders and the file are private to the Hub's user."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    tmp.replace(path)


def remove_photo(path: Path) -> None:
    path.unlink(missing_ok=True)


def photo_response(path: Path, mime: str) -> FileResponse:
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    return FileResponse(
        path,
        media_type=mime,
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )
