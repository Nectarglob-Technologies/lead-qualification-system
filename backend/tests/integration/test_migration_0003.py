"""Migration 0003 is applied correctly (read-only checks on your database)."""

from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import text  # noqa: E402

from app.db.session import get_engine  # noqa: E402

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def conn():
    with get_engine().connect() as connection:
        yield connection


def test_import_batch_table_and_links_exist(conn):
    assert conn.execute(text("SELECT to_regclass('lq.import_batch')")).scalar() is not None
    rows = conn.execute(
        text(
            "SELECT table_name, is_nullable FROM information_schema.columns "
            "WHERE table_schema = 'lq' AND column_name = 'import_batch_id' ORDER BY table_name"
        )
    ).all()
    assert [tuple(r) for r in rows] == [("crm_history", "YES"), ("lead_source_record", "YES")]


def test_links_are_cleared_not_deleted_with_a_batch(conn):
    rules = (
        conn.execute(
            text(
                "SELECT confdeltype FROM pg_constraint WHERE contype = 'f' "
                "AND confrelid = 'lq.import_batch'::regclass"
            )
        )
        .scalars()
        .all()
    )
    assert sorted(rules) == ["n", "n"]  # ON DELETE SET NULL on both


def test_app_login_can_write_batches(conn):
    for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert conn.execute(
            text("SELECT has_table_privilege(current_user, 'lq.import_batch', :p)"),
            {"p": privilege},
        ).scalar()


def test_existing_tables_keep_their_other_columns(conn):
    counts = dict(
        conn.execute(
            text(
                "SELECT table_name, count(*) FROM information_schema.columns "
                "WHERE table_schema = 'lq' AND table_name IN ('lead_source_record', 'crm_history') "
                "GROUP BY table_name"
            )
        ).all()
    )
    assert counts == {"lead_source_record": 10, "crm_history": 9}  # 9 and 8 from sql/01, + 1
