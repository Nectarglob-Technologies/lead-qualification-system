"""Migration helpers: permission SQL, safe identifiers, and which commands may write."""

from __future__ import annotations

import pytest
from scripts import migrate

from app.db.migration_support import (
    WRITE_COMMANDS,
    quote_identifier,
    version_table_permission_sql,
)


def test_permission_sql_makes_version_table_read_only():
    assert version_table_permission_sql("lq", "lq_app") == [
        'REVOKE ALL ON TABLE "lq"."alembic_version" FROM "lq_app"',
        'GRANT SELECT ON TABLE "lq"."alembic_version" TO "lq_app"',
    ]


@pytest.mark.parametrize("bad", ["lq_app; DROP TABLE x", 'lq"app', "LQ_APP", "", "1abc", "a b"])
def test_unsafe_identifiers_are_rejected(bad):
    with pytest.raises(ValueError):
        quote_identifier(bad)


def test_safe_identifier_is_quoted():
    assert quote_identifier("lq_app") == '"lq_app"'


def test_sql_flag_available_on_writing_commands_only():
    parser = migrate.build_parser()
    for argv in (["stamp", "--sql"], ["upgrade", "--sql"], ["downgrade", "0002:0001", "--sql"]):
        assert parser.parse_args(argv).sql is True
    assert parser.parse_args(["stamp"]).sql is False
    assert parser.parse_args(["stamp"]).revision == "0001"
    with pytest.raises(SystemExit):
        parser.parse_args(["current", "--sql"])


def test_previews_and_file_commands_do_not_need_admin_login():
    parser = migrate.build_parser()
    assert not migrate.needs_admin_login(parser.parse_args(["stamp", "--sql"]))
    assert not migrate.needs_admin_login(parser.parse_args(["upgrade", "--sql"]))
    assert not migrate.needs_admin_login(parser.parse_args(["history"]))
    assert not migrate.needs_admin_login(parser.parse_args(["new", "x"]))
    assert migrate.needs_admin_login(parser.parse_args(["stamp"]))
    assert migrate.needs_admin_login(parser.parse_args(["current"]))


def test_only_writing_commands_change_permissions():
    parser = migrate.build_parser()
    assert {"stamp", "upgrade", "downgrade"} == WRITE_COMMANDS
    assert migrate.restricts_version_table(parser.parse_args(["stamp"]))
    assert migrate.restricts_version_table(parser.parse_args(["upgrade"]))
    assert not migrate.restricts_version_table(parser.parse_args(["current"]))
    assert not migrate.restricts_version_table(parser.parse_args(["history"]))
