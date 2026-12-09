"""Configuration read from the environment (prefix ``HUB_``)."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings. Every value can be set with a ``HUB_*`` variable or ``.env``."""

    model_config = SettingsConfigDict(
        env_prefix="HUB_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # May contain a password (PostgreSQL), so it is a SecretStr and never logged.
    database_url: SecretStr = SecretStr("sqlite:///data/hub.db")
    # SQLite only: how long a writer waits for another writer's lock before
    # "database is locked" (HUB_SQLITE_BUSY_TIMEOUT_MS). Timer jobs share the file with the app.
    sqlite_busy_timeout_ms: int = Field(default=30_000, ge=0)
    host: str = "127.0.0.1"
    port: int = Field(default=8100, ge=1, le=65535)

    cookie_name: str = "hh_session"
    cookie_secure: bool = True
    session_ttl_minutes: int = Field(default=1440, ge=1)

    login_rate_limit: int = Field(default=10, ge=1)
    login_rate_window_seconds: int = Field(default=60, ge=1)

    # One-time links made by the owner: join (HUB_INVITE_TTL_HOURS) and password reset
    # (HUB_RESET_TTL_HOURS).
    invite_ttl_hours: int = Field(default=168, ge=1)
    reset_ttl_hours: int = Field(default=24, ge=1)

    # Comma separated IPs/CIDRs of reverse proxies whose X-Forwarded-For header is trusted.
    # Empty (default): the header is ignored and the direct peer address is used.
    trusted_proxies: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # Comma separated full origins (``https://hub.example.com``) whose pages may write even
    # though their host is not the request's Host header (a proxy that rewrites Host).
    # Empty (default): writes are allowed only from this Hub's own address.
    allowed_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # FastAPI's /docs, /redoc and /openapi.json (HUB_API_DOCS). They need no login and list every
    # route of every module, so they are off unless asked for.
    api_docs: bool = False

    # Folder holding the built web app (index.html). Empty: use <repo>/web/dist when present.
    web_dist: Path | None = None

    # Comma separated entry point names, e.g. ``budget,tasks``.
    modules_disabled: Annotated[list[str], NoDecode] = Field(default_factory=list)

    @field_validator("modules_disabled", "trusted_proxies", "allowed_origins", mode="before")
    @classmethod
    def _split_modules(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @field_validator("allowed_origins")
    @classmethod
    def _origins(cls, value: list[str]) -> list[str]:
        """``scheme://host[:port]`` in lower case. Anything else stops the start: a typo would
        otherwise match nothing and quietly leave the writes it was meant for refused."""
        out = []
        for entry in value:
            parts = urlsplit(entry.strip().rstrip("/"))
            if (
                parts.scheme not in ("http", "https")
                or not parts.netloc
                or "@" in parts.netloc
                or parts.path
                or parts.query
                or parts.fragment
            ):
                raise ValueError(f"not an origin like https://hub.example.com: {entry!r}")
            out.append(f"{parts.scheme}://{parts.netloc.lower()}")
        return out

    def safe_summary(self) -> dict[str, object]:
        """Settings that are safe to log. Secrets are left out on purpose."""
        return self.model_dump(exclude={"database_url"}) | {
            "database_backend": self.database_url.get_secret_value().split(":", 1)[0]
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
