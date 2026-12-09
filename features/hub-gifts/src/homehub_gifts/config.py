"""Module settings, read from the environment (``GIFTS_*``). The core's settings stay the core's."""

import os
from pathlib import Path

from homehub.core.config import Settings
from sqlalchemy.engine import make_url

DATA_DIR_VAR = "GIFTS_DATA_DIR"
MAX_PHOTOS_VAR = "GIFTS_MAX_PHOTOS_PER_CALENDAR"
MAX_CALENDARS_VAR = "GIFTS_MAX_CALENDARS_PER_USER"

API = "/api/gifts"
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_IDEAS_PER_CALENDAR = 300
MAX_PERSONS_PER_USER = 500


def _int_env(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, "").strip() or default))
    except ValueError:
        return default


def data_dir(settings: Settings) -> Path:
    """Where photos live. ``GIFTS_DATA_DIR``, else ``gifts/`` next to the SQLite file (so the
    Hub's one data volume holds them), else ``./data/gifts``."""
    explicit = os.environ.get(DATA_DIR_VAR, "").strip()
    if explicit:
        return Path(explicit)
    url = make_url(settings.database_url.get_secret_value())
    if url.get_backend_name() == "sqlite" and url.database and url.database != ":memory:":
        return Path(url.database).resolve().parent / "gifts"
    return Path("data") / "gifts"


def max_photos_per_calendar() -> int:
    return _int_env(MAX_PHOTOS_VAR, 60)


def max_calendars_per_user() -> int:
    return _int_env(MAX_CALENDARS_VAR, 20)
