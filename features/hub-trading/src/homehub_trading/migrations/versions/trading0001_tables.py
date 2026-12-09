"""Create the trading spider tables.

Revision ID: trading0001
Revises:
Create Date: 2026-11-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "trading0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = ("trading",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "trading_news_items",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("sources", sa.JSON, nullable=False),
        sa.Column("external_id", sa.String(300), nullable=False),
        sa.Column("url", sa.String(1000), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("summary", sa.Text, nullable=False),
        sa.Column("published_at", sa.DateTime, nullable=False),
        sa.Column("fetched_at", sa.DateTime, nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("tags", sa.JSON, nullable=False),
        sa.Column("tickers", sa.JSON, nullable=False),
        sa.Column("importance", sa.Integer, nullable=False),
        sa.Column("dedupe_hash", sa.String(64), nullable=False),
        sa.Column("title_key", sa.String(64), nullable=False),
        sa.Column("url_key", sa.String(64), nullable=False),
        sa.UniqueConstraint("dedupe_hash"),
    )
    op.create_index("ix_trading_news_items_published_at", "trading_news_items", ["published_at"])
    op.create_index("ix_trading_news_items_category", "trading_news_items", ["category"])
    op.create_index("ix_trading_news_items_importance", "trading_news_items", ["importance"])
    op.create_index("ix_trading_news_items_title_key", "trading_news_items", ["title_key"])
    op.create_index("ix_trading_news_items_url_key", "trading_news_items", ["url_key"])

    op.create_table(
        "trading_calendar_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("external_id", sa.String(200), nullable=False),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("country", sa.String(2), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("scheduled_at", sa.DateTime, nullable=False),
        sa.Column("importance", sa.Integer, nullable=False),
        sa.Column("previous", sa.String(40), nullable=True),
        sa.Column("forecast", sa.String(40), nullable=True),
        sa.Column("actual", sa.String(40), nullable=True),
        sa.Column("url", sa.String(1000), nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("source", "external_id"),
    )
    op.create_index(
        "ix_trading_calendar_events_scheduled_at", "trading_calendar_events", ["scheduled_at"]
    )
    op.create_index(
        "ix_trading_calendar_events_importance", "trading_calendar_events", ["importance"]
    )

    op.create_table(
        "trading_fetch_runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("started_at", sa.DateTime, nullable=False),
        sa.Column("finished_at", sa.DateTime, nullable=True),
        sa.Column("ok", sa.Boolean, nullable=False),
        sa.Column("items_new", sa.Integer, nullable=False),
        sa.Column("items_updated", sa.Integer, nullable=False),
        sa.Column("error", sa.String(1000), nullable=True),
    )
    op.create_index(
        "ix_trading_fetch_runs_source_started", "trading_fetch_runs", ["source", "started_at"]
    )

    op.create_table(
        "trading_http_cache",
        sa.Column("url", sa.String(1000), primary_key=True),
        sa.Column("etag", sa.String(300), nullable=True),
        sa.Column("last_modified", sa.String(100), nullable=True),
        sa.Column("body", sa.Text, nullable=True),
        sa.Column("status", sa.Integer, nullable=False),
        sa.Column("fetched_at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("trading_http_cache")
    op.drop_index("ix_trading_fetch_runs_source_started", "trading_fetch_runs")
    op.drop_table("trading_fetch_runs")
    op.drop_index("ix_trading_calendar_events_importance", "trading_calendar_events")
    op.drop_index("ix_trading_calendar_events_scheduled_at", "trading_calendar_events")
    op.drop_table("trading_calendar_events")
    for name in ("url_key", "title_key", "importance", "category", "published_at"):
        op.drop_index(f"ix_trading_news_items_{name}", "trading_news_items")
    op.drop_table("trading_news_items")
