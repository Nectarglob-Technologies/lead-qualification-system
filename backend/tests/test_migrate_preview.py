"""`migrate stamp --sql` prints the exact SQL and never connects to the database.

Runs Alembic in offline mode. Any attempt to open a database connection fails the test.
"""

from __future__ import annotations

import io

import pytest

pytest.importorskip("alembic")
pytest.importorskip("sqlalchemy")

from scripts import migrate  # noqa: E402

from app.core.config import get_settings  # noqa: E402


@pytest.fixture
def no_database(monkeypatch):
    """Fail if anything tries to create a database engine; no admin password available."""
    import sqlalchemy

    def forbidden(*args, **kwargs):
        raise AssertionError("a database connection was attempted during an offline preview")

    monkeypatch.setattr(sqlalchemy, "create_engine", forbidden)
    monkeypatch.setenv("DB_ADMIN_PASSWORD", "")  # previews must not need it
    monkeypatch.setenv("DB_USER", "lq_app")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_stamp_preview_shows_sql_without_connecting(no_database):
    buffer = io.StringIO()
    assert migrate.main(["stamp", "--sql"], output=buffer) == 0
    sql = buffer.getvalue()

    assert "PREVIEW ONLY" in sql
    assert "CREATE TABLE lq.alembic_version" in sql
    assert "INSERT INTO lq.alembic_version" in sql
    assert "'0001'" in sql
    assert 'REVOKE ALL ON TABLE "lq"."alembic_version" FROM "lq_app"' in sql
    assert 'GRANT SELECT ON TABLE "lq"."alembic_version" TO "lq_app"' in sql
    # The baseline must not touch any existing table
    for keyword in ("ALTER TABLE", "DROP ", "lq.lead ", "UPDATE lq.lead", "staff_credential"):
        assert keyword not in sql


def test_stamp_without_admin_login_refuses_to_connect(no_database, capsys):
    assert migrate.main(["stamp"]) == 1
    assert "DB_ADMIN_USER and DB_ADMIN_PASSWORD" in capsys.readouterr().out


def test_upgrade_0002_preview_creates_only_the_new_table(no_database):
    buffer = io.StringIO()
    assert migrate.main(["upgrade", "0001:0002", "--sql"], output=buffer) == 0
    sql = buffer.getvalue()

    assert "CREATE TABLE lq.staff_credential" in sql
    assert "REFERENCES lq.staff_user (id) ON DELETE CASCADE" in sql
    assert "CREATE TRIGGER trg_staff_credential_updated" in sql
    assert 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE lq.staff_credential TO "lq_app"' in sql
    assert "'0002'" in sql  # version moves to 0002
    # Nothing existing is altered, dropped or rewritten
    for keyword in ("ALTER TABLE", "DROP ", "DELETE FROM", "UPDATE lq.staff_user"):
        assert keyword not in sql, keyword


def test_downgrade_0002_preview_drops_only_the_new_table(no_database):
    buffer = io.StringIO()
    assert migrate.main(["downgrade", "0002:0001", "--sql"], output=buffer) == 0
    sql = buffer.getvalue()
    assert "DROP TABLE lq.staff_credential" in sql
    assert sql.count("DROP TABLE") == 1


def test_upgrade_0003_preview_adds_one_table_and_two_optional_columns(no_database):
    buffer = io.StringIO()
    assert migrate.main(["upgrade", "0002:0003", "--sql"], output=buffer) == 0
    sql = buffer.getvalue()
    assert "CREATE TABLE lq.import_batch" in sql
    assert "GENERATED ALWAYS AS IDENTITY" in sql
    assert sql.count("ADD COLUMN import_batch_id BIGINT") == 2
    assert "ON DELETE SET NULL" in sql
    assert 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE lq.import_batch TO "lq_app"' in sql
    assert "'0003'" in sql
    # nothing existing is dropped, rewritten or made required
    for keyword in ("DROP ", "DELETE FROM", "UPDATE lq.lead", "SET NOT NULL", "ALTER COLUMN"):
        assert keyword not in sql, keyword


def test_downgrade_0003_preview_removes_exactly_what_it_added(no_database):
    buffer = io.StringIO()
    assert migrate.main(["downgrade", "0003:0002", "--sql"], output=buffer) == 0
    sql = buffer.getvalue()
    assert "DROP TABLE lq.import_batch" in sql
    assert sql.count("DROP TABLE") == 1
    assert sql.count("DROP COLUMN import_batch_id") == 2


def test_upgrade_0004_preview_adds_whatsapp_persistence_without_rewriting_existing_data(
    no_database,
):
    buffer = io.StringIO()
    assert migrate.main(["upgrade", "0003:0004", "--sql"], output=buffer) == 0
    sql = buffer.getvalue()

    assert "CREATE TABLE lq.whatsapp_identity" in sql
    assert "CREATE TABLE lq.whatsapp_webhook_event" in sql
    assert "UNIQUE (business_account_id, whatsapp_user_id)" in sql
    assert "UNIQUE (business_account_id, event_key)" in sql
    assert "CREATE UNIQUE INDEX ux_touchpoint_whatsapp_cloud_message_id" in sql
    assert "WHERE provider = 'whatsapp_cloud' AND provider_message_id IS NOT NULL" in sql
    assert "ADD COLUMN failed_at TIMESTAMP WITH TIME ZONE" in sql
    assert 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE lq.whatsapp_identity TO "lq_app"' in sql
    assert (
        'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE lq.whatsapp_webhook_event TO "lq_app"' in sql
    )
    assert "'0004'" in sql
    for keyword in ("DROP TABLE", "DELETE FROM", "UPDATE lq.touchpoint", "SET NOT NULL"):
        assert keyword not in sql, keyword


def test_downgrade_0004_preview_removes_only_whatsapp_foundation(no_database):
    buffer = io.StringIO()
    assert migrate.main(["downgrade", "0004:0003", "--sql"], output=buffer) == 0
    sql = buffer.getvalue()

    assert "DROP TABLE lq.whatsapp_webhook_event" in sql
    assert "DROP TABLE lq.whatsapp_identity" in sql
    assert "DROP COLUMN failed_at" in sql
    assert "DROP INDEX lq.ux_touchpoint_whatsapp_cloud_message_id" in sql
    assert sql.count("DROP TABLE") == 2


def test_upgrade_0005_preview_only_allows_sending_and_adds_claimed_at(no_database):
    buffer = io.StringIO()
    assert migrate.main(["upgrade", "0004:0005", "--sql"], output=buffer) == 0
    sql = buffer.getvalue()

    assert "ALTER TABLE lq.touchpoint DROP CONSTRAINT touchpoint_status_check" in sql
    assert "'queued', 'sending'" in sql or "'queued','sending'" in sql
    assert "ADD COLUMN claimed_at TIMESTAMP WITH TIME ZONE" in sql
    assert "CREATE INDEX ix_touchpoint_sending" in sql
    assert "'0005'" in sql
    for keyword in ("DROP TABLE", "DELETE FROM", "UPDATE lq.touchpoint", "SET NOT NULL"):
        assert keyword not in sql, keyword


def test_downgrade_0005_preview_marks_sending_failed_then_restores_the_check(no_database):
    buffer = io.StringIO()
    assert migrate.main(["downgrade", "0005:0004", "--sql"], output=buffer) == 0
    sql = buffer.getvalue()

    assert "UPDATE lq.touchpoint SET status = 'failed'" in sql
    assert "DROP COLUMN claimed_at" in sql
    assert "DROP INDEX lq.ix_touchpoint_sending" in sql
    assert "'sending'" not in sql.split("ADD CONSTRAINT touchpoint_status_check", 1)[1]


def test_upgrade_0006_preview_adds_two_email_tables_and_changes_nothing_else(no_database):
    buffer = io.StringIO()
    assert migrate.main(["upgrade", "0005:0006", "--sql"], output=buffer) == 0
    sql = buffer.getvalue()

    assert "CREATE TABLE lq.email_event" in sql
    assert "CREATE TABLE lq.mailbox_sync" in sql
    assert "UNIQUE (event_key)" in sql
    assert "kind IN ('click','open','bounce','reply','unsubscribe')" in sql
    assert 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE lq.email_event TO "lq_app"' in sql
    assert 'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE lq.mailbox_sync TO "lq_app"' in sql
    assert "'0006'" in sql
    # Alembic necessarily updates its own version row; no application table is modified.
    assert "UPDATE lq.alembic_version SET version_num" in sql
    sql_without_version_tracking = sql.replace(
        "UPDATE lq.alembic_version SET version_num", "UPDATE alembic_version SET version_num"
    )
    for keyword in ("ALTER TABLE", "DROP", "DELETE FROM", "UPDATE lq."):
        assert keyword not in sql_without_version_tracking, keyword


def test_downgrade_0006_preview_drops_only_the_two_email_tables(no_database):
    buffer = io.StringIO()
    assert migrate.main(["downgrade", "0006:0005", "--sql"], output=buffer) == 0
    sql = buffer.getvalue()

    assert "DROP TABLE lq.mailbox_sync" in sql
    assert "DROP TABLE lq.email_event" in sql
    assert sql.count("DROP TABLE") == 2


def test_upgrade_0007_preview_only_widens_the_score_trigger_check(no_database):
    buffer = io.StringIO()
    assert migrate.main(["upgrade", "0006:0007", "--sql"], output=buffer) == 0
    sql = buffer.getvalue()

    assert "ALTER TABLE lq.score_history DROP CONSTRAINT score_history_trigger_check" in sql
    added = sql.split("ADD CONSTRAINT score_history_trigger_check", 1)[1].split(";", 1)[0]
    assert "'import'" in added and "'manual'" in added and "'answer'" in added
    assert "'0007'" in sql
    for keyword in ("CREATE TABLE", "DROP TABLE", "DROP COLUMN", "ADD COLUMN", "DELETE FROM"):
        assert keyword not in sql, keyword
    assert sql.count("UPDATE lq.") == sql.count("UPDATE lq.alembic_version")


def test_downgrade_0007_preview_restores_the_old_list(no_database):
    buffer = io.StringIO()
    assert migrate.main(["downgrade", "0007:0006", "--sql"], output=buffer) == 0
    sql = buffer.getvalue()

    added = sql.split("ADD CONSTRAINT score_history_trigger_check", 1)[1].split(";", 1)[0]
    assert "'import'" not in added and "'manual'" in added
    assert "DELETE FROM lq.score_history" not in sql
