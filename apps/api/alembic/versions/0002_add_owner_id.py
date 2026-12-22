"""Add owner_id columns for Supabase multi-tenant operator scoping.

Revision ID: 0002_add_owner_id
Revises: 0001_initial
Create Date: 2026-12-13
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_add_owner_id"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

_TABLES = ("data_sources", "watchlists", "analysis_runs", "alert_rules")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(table, sa.Column("owner_id", sa.Uuid(as_uuid=True), nullable=True))
        op.create_index(f"ix_{table}_owner_id", table, ["owner_id"])


def downgrade() -> None:
    for table in _TABLES:
        op.drop_index(f"ix_{table}_owner_id", table_name=table)
        op.drop_column(table, "owner_id")
