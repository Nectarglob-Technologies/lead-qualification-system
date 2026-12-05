"""Migration 0002 is applied correctly (read-only checks on your database)."""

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


def test_database_has_migration_0002_or_later(conn):
    assert conn.execute(text("SELECT version_num FROM lq.alembic_version")).scalar() >= "0002"


def test_staff_credential_table_exists_with_trigger(conn):
    assert conn.execute(text("SELECT to_regclass('lq.staff_credential')")).scalar() is not None
    trigger = conn.execute(
        text(
            "SELECT count(*) FROM pg_trigger "
            "WHERE tgname = 'trg_staff_credential_updated' AND NOT tgisinternal"
        )
    ).scalar()
    assert trigger == 1


def test_app_login_can_read_and_write_credentials_but_not_alter_them(conn):
    for privilege, expected in [
        ("SELECT", True),
        ("INSERT", True),
        ("UPDATE", True),
        ("DELETE", True),
        ("TRUNCATE", False),
        ("REFERENCES", False),
    ]:
        has = conn.execute(
            text("SELECT has_table_privilege(current_user, 'lq.staff_credential', :p)"),
            {"p": privilege},
        ).scalar()
        assert has is expected, privilege


def test_credentials_are_removed_with_the_staff_user(conn):
    rule = conn.execute(
        text(
            "SELECT confdeltype FROM pg_constraint "
            "WHERE conrelid = 'lq.staff_credential'::regclass AND contype = 'f'"
        )
    ).scalar()
    assert rule == "c"  # ON DELETE CASCADE


def test_existing_staff_user_table_unchanged(conn):
    columns = conn.execute(
        text(
            "SELECT count(*) FROM information_schema.columns "
            "WHERE table_schema = 'lq' AND table_name = 'staff_user'"
        )
    ).scalar()
    assert columns == 13  # same as created by sql/01
