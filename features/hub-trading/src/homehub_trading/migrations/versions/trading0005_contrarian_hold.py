"""Sleeve D (contrarian), part 2: theses, positions and their plans, the owner's records, the
sleeve's daily equity and risk events, stage events, stories about tracked companies, thesis
checks, proposals, the alert outbox, research notes, digests and the company sources' HTTP
cache. Also ``companies.opened_at``.

Revision ID: trading0005
Revises: trading0004
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "trading0005"
down_revision: str | None = "trading0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

P = "trading_contrarian_"
TABLES = (
    "http_cache",
    "digests",
    "research_notes",
    "alerts",
    "proposals",
    "flag_evidence",
    "flags",
    "company_news",
    "stage_events",
    "equity_days",
    "transactions",
    "risk_events",
    "position_plans",
    "positions",
    "theses",
)  # the order in which they can be dropped


def upgrade() -> None:
    op.add_column(P + "companies", sa.Column("opened_at", sa.DateTime, nullable=True))

    op.create_table(
        P + "theses",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("company_id", sa.Integer, sa.ForeignKey(P + "companies.id"), nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("thesis", sa.Text, nullable=False),
        sa.Column("fear_narrative", sa.Text, nullable=False),
        sa.Column("management_note", sa.Text, nullable=False),
        sa.Column("created_by", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("company_id", "version_no"),
    )
    op.create_index(f"ix_{P}theses_company_id", P + "theses", ["company_id"])

    op.create_table(
        P + "positions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("company_id", sa.Integer, sa.ForeignKey(P + "companies.id"), nullable=False),
        sa.Column("opened_at", sa.Date, nullable=False),
        sa.Column("closed_at", sa.Date, nullable=True),
        sa.Column("exit_reason", sa.String(16), nullable=True),
        sa.Column("result_eur", sa.Float, nullable=True),
        sa.Column("result_pct", sa.Float, nullable=True),
        sa.Column("lesson", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index(f"ix_{P}positions_company_id", P + "positions", ["company_id"])

    op.create_table(
        P + "position_plans",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("position_id", sa.Integer, sa.ForeignKey(P + "positions.id"), nullable=False),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("trigger", sa.String(12), nullable=False),
        sa.Column("source", sa.String(80), nullable=False),
        sa.Column("size", sa.String(4), nullable=False),
        sa.Column("first_entry", sa.String(40), nullable=False),
        sa.Column("levels", sa.JSON, nullable=False),
        sa.Column("stop", sa.String(40), nullable=False),
        sa.Column("planned_eur", sa.String(40), nullable=False),
        sa.Column("tranche_eur", sa.String(40), nullable=False),
        sa.Column("risk_budget_eur", sa.String(40), nullable=False),
        sa.Column("worst_loss_eur", sa.String(40), nullable=False),
        sa.Column("worst_loss_share", sa.String(40), nullable=False),
        sa.Column("capped_by", sa.String(8), nullable=False),
        sa.Column("settings", sa.JSON, nullable=False),
        sa.Column("created_by", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("position_id", "version_no"),
    )
    op.create_index(f"ix_{P}position_plans_position_id", P + "position_plans", ["position_id"])

    op.create_table(
        P + "risk_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("at", sa.DateTime, nullable=False),
        sa.Column("by", sa.String(40), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("peak_eur", sa.Float, nullable=False),
        sa.Column("deposits_eur", sa.Float, nullable=False),
    )

    op.create_table(
        P + "transactions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("company_id", sa.Integer, sa.ForeignKey(P + "companies.id"), nullable=True),
        sa.Column("position_id", sa.Integer, sa.ForeignKey(P + "positions.id"), nullable=True),
        sa.Column("trade_date", sa.Date, nullable=False),
        sa.Column("quantity", sa.String(40), nullable=True),
        sa.Column("price", sa.Float, nullable=True),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("fx", sa.Float, nullable=True),
        sa.Column("fees_eur", sa.Float, nullable=False),
        sa.Column("amount_eur", sa.Float, nullable=True),
        sa.Column("tranche_no", sa.Integer, nullable=True),
        sa.Column("reasoning", sa.Text, nullable=False),
        sa.Column("checklist", sa.JSON, nullable=True),
        sa.Column("rule_breaks", sa.JSON, nullable=False),
        sa.Column("sale_reason", sa.String(16), nullable=True),
        sa.Column("lesson", sa.Text, nullable=True),
        sa.Column(
            "valuation_version_id",
            sa.Integer,
            sa.ForeignKey(P + "valuation_versions.id"),
            nullable=True,
        ),
        sa.Column("thesis_version_id", sa.Integer, sa.ForeignKey(P + "theses.id"), nullable=True),
        sa.Column("stage_at_trade", sa.String(32), nullable=False),
        sa.Column("risk_check", sa.JSON, nullable=True),
        sa.Column("corrects_id", sa.Integer, sa.ForeignKey(P + "transactions.id"), nullable=True),
        sa.Column("created_by", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("voided_at", sa.DateTime, nullable=True),
        sa.Column("voided_by", sa.String(40), nullable=True),
        sa.Column("voided_reason", sa.Text, nullable=True),
    )
    op.create_index(f"ix_{P}transactions_company_id", P + "transactions", ["company_id"])
    op.create_index(f"ix_{P}transactions_kind", P + "transactions", ["kind"])
    op.create_index(f"ix_{P}transactions_position_id", P + "transactions", ["position_id"])
    op.create_index(f"ix_{P}transactions_trade_date", P + "transactions", ["trade_date"])

    op.create_table(
        P + "equity_days",
        sa.Column("day", sa.Date, primary_key=True),
        sa.Column("equity_eur", sa.Float, nullable=False),
        sa.Column("cash_eur", sa.Float, nullable=False),
        sa.Column("peak_eur", sa.Float, nullable=False),
        sa.Column("deposits_eur", sa.Float, nullable=False),
        sa.Column("fx", sa.Float, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )

    op.create_table(
        P + "stage_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("company_id", sa.Integer, sa.ForeignKey(P + "companies.id"), nullable=False),
        sa.Column("position_id", sa.Integer, sa.ForeignKey(P + "positions.id"), nullable=True),
        sa.Column("from_stage", sa.String(16), nullable=False),
        sa.Column("from_reason", sa.String(16), nullable=False),
        sa.Column("to_stage", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(16), nullable=False),
        sa.Column("cause", sa.String(20), nullable=False),
        sa.Column("ref", sa.String(120), nullable=False),
        sa.Column("price", sa.Float, nullable=True),
        sa.Column("session", sa.Date, nullable=True),
        sa.Column("offline", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index(f"ix_{P}stage_events_company_id", P + "stage_events", ["company_id"])

    op.create_table(
        P + "company_news",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("company_id", sa.Integer, sa.ForeignKey(P + "companies.id"), nullable=False),
        sa.Column("origin", sa.String(10), nullable=False),
        sa.Column("story_key", sa.String(80), nullable=False),
        sa.Column("news_item_id", sa.Integer, nullable=True),
        sa.Column("url", sa.String(1000), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("summary", sa.Text, nullable=False),
        sa.Column("published_at", sa.DateTime, nullable=False),
        sa.Column("title_key", sa.String(64), nullable=False),
        sa.Column("accession", sa.String(25), nullable=False),
        sa.Column("form", sa.String(20), nullable=False),
        sa.Column("items", sa.JSON, nullable=False),
        sa.Column("relevance", sa.Integer, nullable=False),
        sa.Column("matched_by", sa.JSON, nullable=False),
        sa.Column("tags", sa.JSON, nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("dismissed_at", sa.DateTime, nullable=True),
        sa.Column("dismissed_by", sa.String(40), nullable=True),
        sa.UniqueConstraint("company_id", "story_key"),
    )
    op.create_index(f"ix_{P}company_news_company_id", P + "company_news", ["company_id"])
    op.create_index(f"ix_{P}company_news_news_item_id", P + "company_news", ["news_item_id"])
    op.create_index(f"ix_{P}company_news_published_at", P + "company_news", ["published_at"])
    op.create_index(f"ix_{P}company_news_title_key", P + "company_news", ["title_key"])

    op.create_table(
        P + "flags",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("company_id", sa.Integer, sa.ForeignKey(P + "companies.id"), nullable=False),
        sa.Column("tag", sa.String(16), nullable=False),
        sa.Column("severity", sa.String(6), nullable=False),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("source", sa.String(120), nullable=False),
        sa.Column("opened_at", sa.DateTime, nullable=False),
        sa.Column("resolved_at", sa.DateTime, nullable=True),
        sa.Column("resolved_by", sa.String(40), nullable=True),
        sa.Column("resolved_outcome", sa.String(8), nullable=True),
        sa.Column("resolved_note", sa.Text, nullable=True),
    )
    op.create_index(f"ix_{P}flags_company_id", P + "flags", ["company_id"])

    op.create_table(
        P + "flag_evidence",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("flag_id", sa.Integer, sa.ForeignKey(P + "flags.id"), nullable=False),
        sa.Column(
            "company_news_id", sa.Integer, sa.ForeignKey(P + "company_news.id"), nullable=True
        ),
        sa.Column("seen_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("flag_id", "company_news_id"),
    )
    op.create_index(f"ix_{P}flag_evidence_flag_id", P + "flag_evidence", ["flag_id"])

    op.create_table(
        P + "proposals",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("company_id", sa.Integer, sa.ForeignKey(P + "companies.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("flag_id", sa.Integer, sa.ForeignKey(P + "flags.id"), nullable=True),
        sa.Column("valuation_version_no", sa.Integer, nullable=True),
        sa.Column("current_value", sa.Float, nullable=True),
        sa.Column("proposed_value", sa.Float, nullable=True),
        sa.Column("basis", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("expires_at", sa.DateTime, nullable=False),
        sa.Column("decided_at", sa.DateTime, nullable=True),
        sa.Column("decided_by", sa.String(40), nullable=True),
        sa.Column("decided_decision", sa.String(8), nullable=True),
        sa.Column("decided_value", sa.Float, nullable=True),
        sa.Column("decided_note", sa.Text, nullable=True),
        sa.Column("expired_at", sa.DateTime, nullable=True),
    )
    op.create_index(f"ix_{P}proposals_company_id", P + "proposals", ["company_id"])

    op.create_table(
        P + "alerts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("key", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("priority", sa.Integer, nullable=False),
        sa.Column("essential", sa.Boolean, nullable=False),
        sa.Column("company_id", sa.Integer, sa.ForeignKey(P + "companies.id"), nullable=True),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("not_before", sa.DateTime, nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("sent_at", sa.DateTime, nullable=True),
        sa.Column("error", sa.String(1000), nullable=True),
        sa.UniqueConstraint("key"),
    )
    op.create_index(f"ix_{P}alerts_kind", P + "alerts", ["kind"])
    op.create_index(f"ix_{P}alerts_status", P + "alerts", ["status"])

    op.create_table(
        P + "research_notes",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("company_id", sa.Integer, sa.ForeignKey(P + "companies.id"), nullable=False),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("requested_by", sa.String(40), nullable=False),
        sa.Column("bundle_hash", sa.String(64), nullable=False),
        sa.Column("prompt_version", sa.String(20), nullable=False),
        sa.Column("model", sa.String(60), nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("started_at", sa.DateTime, nullable=True),
        sa.Column("finished_at", sa.DateTime, nullable=True),
    )
    op.create_index(f"ix_{P}research_notes_company_id", P + "research_notes", ["company_id"])
    op.create_index(f"ix_{P}research_notes_status", P + "research_notes", ["status"])

    op.create_table(
        P + "digests",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("iso_week", sa.String(10), nullable=False),
        sa.Column("body", sa.JSON, nullable=False),
        sa.Column("line", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("iso_week"),
        sa.UniqueConstraint("iso_week"),
    )

    op.create_table(
        P + "http_cache",
        sa.Column("url", sa.String(1000), primary_key=True),
        sa.Column("etag", sa.String(300), nullable=True),
        sa.Column("last_modified", sa.String(100), nullable=True),
        sa.Column("body", sa.Text, nullable=True),
        sa.Column("status", sa.Integer, nullable=False),
        sa.Column("fetched_at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    for name in TABLES:
        op.drop_table(P + name)
    op.drop_column(P + "companies", "opened_at")
