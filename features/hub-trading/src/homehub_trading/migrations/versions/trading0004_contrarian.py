"""Sleeve D (contrarian), part 1: companies, snapshots, valuation versions, overrides, typed
prices, splits, the market gauge, the run log, the work queue and the cursors.

Revision ID: trading0004
Revises: trading0003
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "trading0004"
down_revision: str | None = "trading0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

P = "trading_contrarian_"
TABLES = (
    "cursors",
    "tasks",
    "runs",
    "market_gauge",
    "splits",
    "manual_prices",
    "overrides",
    "snapshots",
    "valuation_versions",
    "companies",
)  # the order in which they can be dropped


def _company() -> sa.Column[int]:
    return sa.Column("company_id", sa.Integer, sa.ForeignKey(P + "companies.id"), nullable=False)


def upgrade() -> None:
    op.create_table(
        P + "companies",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("cik", sa.Integer, nullable=True),
        sa.Column("symbol", sa.String(20), nullable=False),
        sa.Column("exchange", sa.String(20), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("core_name", sa.String(200), nullable=False),
        sa.Column("former_names", sa.JSON, nullable=False),
        sa.Column("aliases", sa.JSON, nullable=False),
        sa.Column("negative_keywords", sa.JSON, nullable=False),
        sa.Column("sic", sa.Integer, nullable=True),
        sa.Column("country", sa.String(60), nullable=False),
        sa.Column("in_universe", sa.Boolean, nullable=False),
        sa.Column("below_floor_since", sa.Date, nullable=True),
        sa.Column("tracking", sa.String(8), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("cik"),
        sa.UniqueConstraint("symbol", "exchange"),
    )
    op.create_index(f"ix_{P}companies_in_universe", P + "companies", ["in_universe"])
    op.create_index(f"ix_{P}companies_tracking", P + "companies", ["tracking"])

    op.create_table(
        P + "valuation_versions",
        sa.Column("id", sa.Integer, primary_key=True),
        _company(),
        sa.Column("version_no", sa.Integer, nullable=False),
        sa.Column("trigger", sa.String(12), nullable=False),
        sa.Column("source", sa.String(80), nullable=False),
        sa.Column("actor", sa.String(40), nullable=False),
        sa.Column("accession", sa.String(25), nullable=False),
        sa.Column("filing_date", sa.Date, nullable=True),
        sa.Column("inputs", sa.JSON, nullable=False),
        sa.Column("inputs_hash", sa.String(64), nullable=False),
        sa.Column("params", sa.JSON, nullable=False),
        sa.Column("params_version", sa.String(16), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("eps_cons", sa.Float, nullable=True),
        sa.Column("eps_base", sa.Float, nullable=True),
        sa.Column("growth_cons", sa.Float, nullable=True),
        sa.Column("growth_base", sa.Float, nullable=True),
        sa.Column("band", sa.JSON, nullable=True),
        sa.Column("pe_cons", sa.Float, nullable=True),
        sa.Column("pe_base", sa.Float, nullable=True),
        sa.Column("fair_cons", sa.Float, nullable=True),
        sa.Column("fair_base", sa.Float, nullable=True),
        sa.Column("buy_price", sa.Float, nullable=True),
        sa.Column("sell_point", sa.Float, nullable=True),
        sa.Column("flags", sa.JSON, nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("fx_rate", sa.Float, nullable=False),
        sa.Column("outputs", sa.JSON, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("company_id", "version_no"),
    )
    op.create_index(
        f"ix_{P}valuation_versions_company_id", P + "valuation_versions", ["company_id"]
    )

    op.create_table(
        P + "snapshots",
        sa.Column(
            "company_id",
            sa.Integer,
            sa.ForeignKey(P + "companies.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("price", sa.Float, nullable=True),
        sa.Column("price_source", sa.String(20), nullable=False),
        sa.Column("market_value", sa.Float, nullable=True),
        sa.Column("drawdown", sa.Float, nullable=True),
        sa.Column("high_5y", sa.Float, nullable=True),
        sa.Column("sma200", sa.Float, nullable=True),
        sa.Column("flags", sa.JSON, nullable=False),
        sa.Column("years_back", sa.Float, nullable=True),
        sa.Column("revenue_multiple", sa.Float, nullable=True),
        sa.Column("criteria", sa.JSON, nullable=False),
        sa.Column("tier", sa.String(12), nullable=True),
        sa.Column("score", sa.Float, nullable=False),
        sa.Column("rank", sa.Integer, nullable=True),
        sa.Column("valuation_status", sa.String(20), nullable=False),
        sa.Column("fair_cons", sa.Float, nullable=True),
        sa.Column("fair_base", sa.Float, nullable=True),
        sa.Column("buy_price", sa.Float, nullable=True),
        sa.Column("sell_point", sa.Float, nullable=True),
        sa.Column("stage", sa.String(16), nullable=True),
        sa.Column("implied_growth", sa.Float, nullable=True),
        sa.Column("financials", sa.JSON, nullable=False),
        sa.Column("price_history", sa.JSON, nullable=True),
        sa.Column("extras", sa.JSON, nullable=False),
        sa.Column(
            "valuation_version_id",
            sa.Integer,
            sa.ForeignKey(P + "valuation_versions.id"),
            nullable=True,
        ),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_index(f"ix_{P}snapshots_tier_rank", P + "snapshots", ["tier", "rank"])

    op.create_table(
        P + "overrides",
        sa.Column("id", sa.Integer, primary_key=True),
        _company(),
        sa.Column("field", sa.String(24), nullable=False),
        sa.Column("value", sa.JSON, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("source_url", sa.String(1000), nullable=False),
        sa.Column("applies_until", sa.String(12), nullable=False),
        sa.Column("created_by", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("cleared_at", sa.DateTime, nullable=True),
        sa.Column("cleared_by", sa.String(40), nullable=True),
    )
    op.create_index(f"ix_{P}overrides_company_id", P + "overrides", ["company_id"])

    op.create_table(
        P + "manual_prices",
        sa.Column("id", sa.Integer, primary_key=True),
        _company(),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("price", sa.Float, nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("entered_by", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index(f"ix_{P}manual_prices_company_day", P + "manual_prices", ["company_id", "day"])

    op.create_table(
        P + "splits",
        sa.Column("id", sa.Integer, primary_key=True),
        _company(),
        sa.Column("ex_date", sa.Date, nullable=False),
        sa.Column("ratio", sa.Float, nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("company_id", "ex_date"),
    )
    op.create_index(f"ix_{P}splits_company_id", P + "splits", ["company_id"])

    op.create_table(
        P + "market_gauge",
        sa.Column("month", sa.Date, primary_key=True),
        sa.Column("value", sa.Float, nullable=False),
        sa.Column("source", sa.String(12), nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )

    op.create_table(
        P + "runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("job", sa.String(20), nullable=False),
        sa.Column("run_key", sa.String(40), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("counts", sa.JSON, nullable=False),
        sa.Column("error", sa.String(1000), nullable=True),
        sa.Column("started_at", sa.DateTime, nullable=False),
        sa.Column("finished_at", sa.DateTime, nullable=True),
        sa.UniqueConstraint("job", "run_key"),
    )
    op.create_index(f"ix_{P}runs_job", P + "runs", ["job"])

    op.create_table(
        P + "tasks",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column(
            "company_id",
            sa.Integer,
            sa.ForeignKey(P + "companies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("dedupe_key", sa.String(80), nullable=False),
        sa.Column("state", sa.String(10), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("run_after", sa.DateTime, nullable=True),
        sa.Column("error", sa.String(1000), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("dedupe_key"),
    )
    op.create_index(f"ix_{P}tasks_state", P + "tasks", ["state"])

    op.create_table(
        P + "cursors",
        sa.Column("name", sa.String(40), primary_key=True),
        sa.Column("value", sa.String(200), nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    for name in TABLES:
        op.drop_table(P + name)
