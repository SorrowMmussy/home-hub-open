"""Crawl events for the live spider view (``trading_crawl_events``).

Revision ID: trading0003
Revises: trading0002
Create Date: 2026-11-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "trading0003"
down_revision: str | None = "trading0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "trading_crawl_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("run_id", sa.String(32), nullable=False),
        sa.Column("ts", sa.DateTime, nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("host", sa.String(255), nullable=True),
        sa.Column("path", sa.String(500), nullable=True),
        sa.Column("status", sa.Integer, nullable=True),
        sa.Column("outcome", sa.String(20), nullable=True),
        sa.Column("reason", sa.String(300), nullable=True),
        sa.Column("items_new", sa.Integer, nullable=False),
        sa.Column("items_updated", sa.Integer, nullable=False),
        sa.Column("items_seen", sa.Integer, nullable=False),
        sa.Column("duration_ms", sa.Integer, nullable=True),
        sa.Column("planned", sa.JSON, nullable=True),
    )
    op.create_index("ix_trading_crawl_events_run_id", "trading_crawl_events", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_trading_crawl_events_run_id", "trading_crawl_events")
    op.drop_table("trading_crawl_events")
