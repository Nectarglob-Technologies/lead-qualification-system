"""After stamping, the application login can read but not change lq.alembic_version.

Read-only check (privilege lookup only). Skipped until the database has been stamped.
"""

from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import text  # noqa: E402

from app.db.session import get_engine  # noqa: E402

pytestmark = pytest.mark.integration


def test_app_login_has_read_only_access_to_version_table():
    with get_engine().connect() as conn:
        if conn.execute(text("SELECT to_regclass('lq.alembic_version')")).scalar() is None:
            pytest.skip("lq.alembic_version does not exist yet (database not stamped)")
        rights = {
            privilege: conn.execute(
                text("SELECT has_table_privilege(current_user, 'lq.alembic_version', :p)"),
                {"p": privilege},
            ).scalar()
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
        }
    assert rights == {
        "SELECT": True,
        "INSERT": False,
        "UPDATE": False,
        "DELETE": False,
        "TRUNCATE": False,
    }
