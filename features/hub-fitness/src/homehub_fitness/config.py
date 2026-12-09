"""Module configuration from ``HUB_FITNESS_*`` environment variables.

- ``HUB_FITNESS_TZ``: time zone for "today" and week boundaries (default Europe/Vilnius).
- ``HUB_FITNESS_CATALOG_DIR``: catalog folder (default: the packaged ``catalog/data``).
- ``HUB_FITNESS_PLAN_ITERATIONS``: local-search iterations (default 600; a fixed count, never
  time-based, so plans stay deterministic).
- ``HUB_FITNESS_PLAN_VERSIONS_KEPT``: plan versions kept per week for undo (default 5).

The Telegram bot (only the bot process reads the token):

- ``HUB_FITNESS_BOT_TOKEN_FILE``: the bot token (default ``/run/secrets/fitness-bot-token``).
- ``HUB_FITNESS_DATA_KEY_FILE``: the key that seals journal text and photos
  (default ``/run/secrets/fitness-data-key``); ``HUB_FITNESS_DATA_KEY_OLD_FILES``: earlier keys,
  separated by ``:`` (rotation).
- ``HUB_FITNESS_DATA_DIR``: where member files live (default ``/data/fitness``).
- ``HUB_FITNESS_LLM``: ``off`` (default), ``read`` or ``coach``.

Outbound switches (read by the bot process only, each off by default):

- ``HUB_FITNESS_LINKCHECK``: ``on`` runs the weekly YouTube link check (Monday from 04:00);
  ``off`` (default) never asks YouTube anything.
- ``HUB_FITNESS_PREVIEW``: ``on`` (default) lets the bot send tomorrow's workout to members who
  opted in; ``off`` stops every such send (the members' choices stay). Each member is off until
  they opt in.

Mail (made for a Gmail account of the bot's own:
SMTP with an app password, no public address). Read by the bot process only; the web
process reads the provider's name for the consent text and nothing else:

- ``HUB_FITNESS_MAIL``: ``off`` (default: nothing is mailed, no connection is opened) or
  ``smtp`` (STARTTLS to ``HUB_FITNESS_MAIL_HOST``, port ``HUB_FITNESS_MAIL_PORT``, 587).
- ``HUB_FITNESS_MAIL_USER``, ``HUB_FITNESS_MAIL_FROM`` (``Name <address>`` or an address; for
  Gmail the account itself), ``HUB_FITNESS_MAIL_PASSWORD_FILE`` (the app password; default
  ``/run/secrets/fitness-mail-password``).
- ``HUB_FITNESS_MAIL_PROVIDER``: the provider's name in the email consent text
  (default ``Google (Gmail)``).
- ``HUB_FITNESS_MAIL_IMAGES``: ``off`` (default), ``cid`` (the pictures attached to the mail)
  or ``url`` (``<img>`` from ``HUB_FITNESS_MEDIA_URL``, an ``https://`` folder of the catalog
  pictures).
- ``HUB_FITNESS_MAIL_DAILY_CAP``: mails a day for the whole process (default 40).

The owner's Garmin key. Read by the bot
process only; Garmin's terms let a personal key serve only its own owner:

- ``HUB_FITNESS_GARMIN``: ``off`` (default: no key is read, no connection is opened) or
  ``personal`` (Garmin's Personal API with the key in ``HUB_FITNESS_GARMIN_KEY_FILE``, default
  ``/run/secrets/fitness-garmin-key``).
- ``HUB_FITNESS_GARMIN_MEMBER``: the member id whose data the key is (default: the fitness
  owner's row). Nobody else's data is ever pulled.

Maxima prices from Barbora (our own
weekly job). Read by the bot process and the ``prices import`` command only:

- ``HUB_FITNESS_PRICE_IMPORT``: ``off`` (default: no page is fetched, the command refuses to
  run) or ``on`` (the bot's weekly job, Monday from 08:00 module time, and the command).
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from homehub_fitness.catalog.loader import DATA_DIR

LLM_MODES = ("off", "read", "coach")
SWITCH = ("off", "on")
MAIL_MODES = ("off", "smtp")
MAIL_IMAGES = ("off", "cid", "url")
GARMIN_MODES = ("off", "personal")


@dataclass(frozen=True)
class FitnessConfig:
    tz: str = "Europe/Vilnius"
    catalog_dir: Path = DATA_DIR
    plan_iterations: int = 600
    plan_versions_kept: int = 5
    bot_token_file: Path = Path("/run/secrets/fitness-bot-token")
    data_key_file: Path = Path("/run/secrets/fitness-data-key")
    data_key_old_files: tuple[Path, ...] = ()
    data_dir: Path = Path("/data/fitness")
    llm: str = "off"
    linkcheck: str = "off"
    preview: str = "on"
    mail: str = "off"
    mail_host: str = ""
    mail_port: int = 587
    mail_user: str = ""
    mail_password_file: Path = Path("/run/secrets/fitness-mail-password")
    mail_from: str = ""
    mail_provider: str = "Google (Gmail)"
    mail_images: str = "off"
    mail_daily_cap: int = 40
    media_url: str = ""
    garmin: str = "off"
    garmin_key_file: Path = Path("/run/secrets/fitness-garmin-key")
    garmin_member: int | None = None
    price_import: str = "off"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "FitnessConfig":
        e = os.environ if env is None else env
        iterations = int(e.get("HUB_FITNESS_PLAN_ITERATIONS", "600"))
        kept = int(e.get("HUB_FITNESS_PLAN_VERSIONS_KEPT", "5"))
        if iterations < 0 or kept < 1:
            raise ValueError("HUB_FITNESS_PLAN_ITERATIONS >= 0 and _VERSIONS_KEPT >= 1")
        tz = e.get("HUB_FITNESS_TZ", "Europe/Vilnius")
        ZoneInfo(tz)  # raises on an unknown zone
        folder = e.get("HUB_FITNESS_CATALOG_DIR")
        llm = e.get("HUB_FITNESS_LLM", "off").strip().lower() or "off"
        if llm not in LLM_MODES:
            raise ValueError(f"HUB_FITNESS_LLM is one of {', '.join(LLM_MODES)}")
        linkcheck = e.get("HUB_FITNESS_LINKCHECK", "off").strip().lower() or "off"
        if linkcheck not in SWITCH:
            raise ValueError("HUB_FITNESS_LINKCHECK is on or off")
        preview = e.get("HUB_FITNESS_PREVIEW", "on").strip().lower() or "on"
        if preview not in SWITCH:
            raise ValueError("HUB_FITNESS_PREVIEW is on or off")
        price_import = _word(e, "HUB_FITNESS_PRICE_IMPORT", "off", SWITCH)
        old = e.get("HUB_FITNESS_DATA_KEY_OLD_FILES", "")
        mail = _mail(e)
        garmin = _garmin(e)
        return cls(
            tz=tz,
            catalog_dir=Path(folder) if folder else DATA_DIR,
            plan_iterations=iterations,
            plan_versions_kept=kept,
            bot_token_file=Path(e.get("HUB_FITNESS_BOT_TOKEN_FILE", str(cls.bot_token_file))),
            data_key_file=Path(e.get("HUB_FITNESS_DATA_KEY_FILE", str(cls.data_key_file))),
            data_key_old_files=tuple(Path(p) for p in old.split(":") if p.strip()),
            data_dir=Path(e.get("HUB_FITNESS_DATA_DIR", str(cls.data_dir))),
            llm=llm,
            linkcheck=linkcheck,
            preview=preview,
            price_import=price_import,
            **mail,
            **garmin,
        )


def _word(e: Mapping[str, str], name: str, default: str, allowed: tuple[str, ...]) -> str:
    value = e.get(name, default).strip().lower() or default
    if value not in allowed:
        raise ValueError(f"{name} is one of {', '.join(allowed)}")
    return value


def _mail(e: Mapping[str, str]) -> dict[str, Any]:
    """The mail settings; ``smtp`` without a host, a user or a sender fails at start."""
    mode = _word(e, "HUB_FITNESS_MAIL", "off", MAIL_MODES)
    images = _word(e, "HUB_FITNESS_MAIL_IMAGES", "off", MAIL_IMAGES)
    port = int(e.get("HUB_FITNESS_MAIL_PORT", "587"))
    cap = int(e.get("HUB_FITNESS_MAIL_DAILY_CAP", "40"))
    if not 0 < port < 65536 or cap < 0:
        raise ValueError("HUB_FITNESS_MAIL_PORT is a port and _DAILY_CAP >= 0")
    host = e.get("HUB_FITNESS_MAIL_HOST", "").strip()
    user = e.get("HUB_FITNESS_MAIL_USER", "").strip()
    sender = e.get("HUB_FITNESS_MAIL_FROM", "").strip()
    if mode == "smtp" and not (host and user and sender):
        raise ValueError("HUB_FITNESS_MAIL=smtp needs _HOST, _USER and _FROM")
    media = e.get("HUB_FITNESS_MEDIA_URL", "").strip().rstrip("/")
    if media and not media.startswith("https://"):
        raise ValueError("HUB_FITNESS_MEDIA_URL starts with https://")
    if images == "url" and not media:
        raise ValueError("HUB_FITNESS_MAIL_IMAGES=url needs HUB_FITNESS_MEDIA_URL")
    password = e.get("HUB_FITNESS_MAIL_PASSWORD_FILE", "").strip()
    return {
        "mail": mode,
        "mail_host": host,
        "mail_port": port,
        "mail_user": user,
        "mail_password_file": Path(password or str(FitnessConfig.mail_password_file)),
        "mail_from": sender,
        "mail_provider": e.get("HUB_FITNESS_MAIL_PROVIDER", "").strip() or "Google (Gmail)",
        "mail_images": images,
        "mail_daily_cap": cap,
        "media_url": media,
    }


def _garmin(e: Mapping[str, str]) -> dict[str, Any]:
    """The Garmin settings; a member id that is not a positive number fails at start."""
    mode = _word(e, "HUB_FITNESS_GARMIN", "off", GARMIN_MODES)
    key = e.get("HUB_FITNESS_GARMIN_KEY_FILE", "").strip()
    member = e.get("HUB_FITNESS_GARMIN_MEMBER", "").strip()
    if member and (not member.isdecimal() or int(member) <= 0):
        raise ValueError("HUB_FITNESS_GARMIN_MEMBER is a member id")
    return {
        "garmin": mode,
        "garmin_key_file": Path(key or str(FitnessConfig.garmin_key_file)),
        "garmin_member": int(member) if member else None,
    }


def local_today(tz: str = "Europe/Vilnius") -> date:
    return datetime.now(ZoneInfo(tz)).date()


def vilnius_today() -> date:
    return local_today("Europe/Vilnius")
