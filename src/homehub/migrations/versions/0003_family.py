"""People with roles, private and shared spaces, invites, module grants and the audit log.

The owner is decided before any change, so a refusal leaves the database as it was:
``HUB_OWNER`` (a username) when set, else the only user; with several users and no
``HUB_OWNER`` the migration stops. Every existing user gets a private space.

Revision ID: core0003
Revises: core0002
Create Date: 2026-11-29
"""

import os
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "core0003"
down_revision: str | None = "core0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OWNER_ENV = "HUB_OWNER"

_users = sa.table(
    "core_users", sa.column("id", sa.Integer), sa.column("username"), sa.column("role")
)
_spaces = sa.table(
    "core_spaces",
    sa.column("id", sa.Integer),
    sa.column("kind"),
    sa.column("name"),
    sa.column("owner_user_id", sa.Integer),
    sa.column("created_at", sa.DateTime),
)
_members = sa.table(
    "core_space_members",
    sa.column("space_id", sa.Integer),
    sa.column("user_id", sa.Integer),
    sa.column("role"),
    sa.column("status"),
    sa.column("created_at", sa.DateTime),
)


def _choose_owner(users: Sequence[tuple[int, str]]) -> int | None:
    wanted = os.environ.get(OWNER_ENV, "").strip()
    if wanted:
        for user_id, username in users:
            if username == wanted:
                return user_id
        raise RuntimeError("HUB_OWNER names no user")
    if not users:
        return None
    if len(users) == 1:
        return users[0][0]
    raise RuntimeError("Several users exist. Set HUB_OWNER=<username> and migrate again.")


def upgrade() -> None:
    bind = op.get_bind()
    users = [
        (int(row[0]), str(row[1]))
        for row in bind.execute(sa.select(_users.c.id, _users.c.username).order_by(_users.c.id))
    ]
    owner_id = _choose_owner(users)  # before any DDL: a refusal changes nothing

    op.add_column("core_users", sa.Column("display_name", sa.String(64), nullable=True))
    op.add_column(
        "core_users", sa.Column("role", sa.String(16), nullable=False, server_default="adult")
    )
    op.create_index(
        "uq_core_users_owner",
        "core_users",
        ["role"],
        unique=True,
        sqlite_where=sa.text("role = 'owner'"),
        postgresql_where=sa.text("role = 'owner'"),
    )

    op.create_table(
        "core_spaces",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column(
            "owner_user_id",
            sa.Integer,
            sa.ForeignKey("core_users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("archived_at", sa.DateTime, nullable=True),
    )
    op.create_index(
        "uq_core_spaces_personal",
        "core_spaces",
        ["owner_user_id"],
        unique=True,
        sqlite_where=sa.text("kind = 'personal'"),
        postgresql_where=sa.text("kind = 'personal'"),
    )
    op.create_table(
        "core_space_members",
        sa.Column(
            "space_id",
            sa.Integer,
            sa.ForeignKey("core_spaces.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("core_users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("role", sa.String(8), nullable=False),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("invited_by", sa.Integer, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_core_space_members_user_id", "core_space_members", ["user_id"])
    op.create_table(
        "core_invites",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("role", sa.String(16), nullable=True),
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("core_users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("created_by", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("expires_at", sa.DateTime, nullable=False),
        sa.Column("used_at", sa.DateTime, nullable=True),
        sa.Column("revoked_at", sa.DateTime, nullable=True),
    )
    op.create_index("ix_core_invites_token_hash", "core_invites", ["token_hash"], unique=True)
    op.create_table(
        "core_module_grants",
        sa.Column(
            "user_id",
            sa.Integer,
            sa.ForeignKey("core_users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("module", sa.String(64), primary_key=True),
        sa.Column("granted_by", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "core_audit",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("at", sa.DateTime, nullable=False),
        sa.Column("actor_user_id", sa.Integer, nullable=True),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("subject_user_id", sa.Integer, nullable=True),
        sa.Column("space_id", sa.Integer, nullable=True),
        sa.Column("detail", sa.String(200), nullable=True),
    )
    op.create_index("ix_core_audit_at", "core_audit", ["at"])

    if owner_id is not None:
        bind.execute(_users.update().where(_users.c.id == owner_id).values(role="owner"))
    now = datetime.now(UTC).replace(tzinfo=None)
    for user_id, _username in users:
        space_id = bind.execute(
            _spaces.insert()
            .values(kind="personal", name="", owner_user_id=user_id, created_at=now)
            .returning(_spaces.c.id)
        ).scalar_one()
        bind.execute(
            _members.insert().values(
                space_id=space_id, user_id=user_id, role="manager", status="active", created_at=now
            )
        )


def downgrade() -> None:
    op.drop_table("core_audit")
    op.drop_table("core_module_grants")
    op.drop_table("core_invites")
    op.drop_table("core_space_members")
    op.drop_table("core_spaces")
    op.drop_index("uq_core_users_owner", table_name="core_users")
    with op.batch_alter_table("core_users") as batch:
        batch.drop_column("role")
        batch.drop_column("display_name")
