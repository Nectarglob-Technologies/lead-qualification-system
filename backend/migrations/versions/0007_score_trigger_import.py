"""Allow 'import' as a score_history trigger (leads are scored straight after a CSV import).

Revision ID: 0007
Revises: 0006
Created: 2026-12-02

lead_import scores each new lead right after an import with trigger 'import'
(ScoreTrigger.IMPORT), but the score_history.trigger check did not list 'import', so the
database refused those rows and the import counted the scores as failed.

Changes: only the check constraint score_history_trigger_check (the allowed values gain
'import'). No table, column or row is changed.

The downgrade restores the old list. PostgreSQL checks existing rows when the old constraint
is added back, so the downgrade stops with an error (and changes nothing) if score rows with
trigger 'import' exist; nothing is deleted or rewritten automatically.

Preview (no database connection): scripts\\migrate.ps1 upgrade 0006:0007 --sql
Apply only when approved:            scripts\\migrate.ps1 upgrade
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "lq"
CHECK = "score_history_trigger_check"
OLD = "'answer','message','call','click','silence','time','disposition','config_change','manual'"
NEW = OLD.replace("'disposition',", "'disposition','import',", 1)


def upgrade() -> None:
    # op.f(): the name is final (the naming convention would otherwise add "_check" again)
    op.drop_constraint(op.f(CHECK), "score_history", schema=SCHEMA, type_="check")
    op.create_check_constraint(op.f(CHECK), "score_history", f"trigger IN ({NEW})", schema=SCHEMA)


def downgrade() -> None:
    op.drop_constraint(op.f(CHECK), "score_history", schema=SCHEMA, type_="check")
    op.create_check_constraint(op.f(CHECK), "score_history", f"trigger IN ({OLD})", schema=SCHEMA)
