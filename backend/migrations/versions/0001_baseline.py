"""Baseline: the schema created by sql/00-04 (38 tables in schema lq).

Revision ID: 0001
Revises:
Created: 2026-11-20

This migration changes nothing. It marks the starting point, because the tables were created
by the SQL scripts. On an existing database run once:

    scripts\\migrate.ps1 stamp

All later schema changes are added as 0002, 0003, ... and applied with:

    scripts\\migrate.ps1 upgrade
"""

from collections.abc import Sequence

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
