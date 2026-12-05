"""The models describe the real database exactly (tables, columns, nullability, keys).

If someone changes the database without updating the models (or the other way round),
this test fails and names the difference.
"""

from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import inspect  # noqa: E402

import app.models  # noqa: E402,F401
from app.db.base import SCHEMA, Base  # noqa: E402
from app.db.session import get_engine  # noqa: E402

pytestmark = pytest.mark.integration

IGNORED_TABLES = {"alembic_version"}


@pytest.fixture(scope="module")
def inspector():
    return inspect(get_engine())


def model_tables():
    return {t.name: t for t in Base.metadata.tables.values()}


def test_same_tables(inspector):
    db_tables = set(inspector.get_table_names(schema=SCHEMA)) - IGNORED_TABLES
    assert db_tables == set(model_tables())


@pytest.mark.parametrize("table_name", sorted(t.name for t in Base.metadata.tables.values()))
def test_columns_match(inspector, table_name):
    model = model_tables()[table_name]
    db_columns = {c["name"]: c for c in inspector.get_columns(table_name, schema=SCHEMA)}

    assert set(db_columns) == set(model.c.keys()), (
        f"{table_name}: only in DB {set(db_columns) - set(model.c.keys())}, "
        f"only in model {set(model.c.keys()) - set(db_columns)}"
    )
    for name, column in model.c.items():
        assert column.nullable == db_columns[name]["nullable"], (
            f"{table_name}.{name}: model nullable={column.nullable}, "
            f"DB nullable={db_columns[name]['nullable']}"
        )


@pytest.mark.parametrize("table_name", sorted(t.name for t in Base.metadata.tables.values()))
def test_keys_match(inspector, table_name):
    model = model_tables()[table_name]

    db_pk = set(inspector.get_pk_constraint(table_name, schema=SCHEMA)["constrained_columns"])
    assert db_pk == {c.name for c in model.primary_key.columns}, f"{table_name}: primary key"

    db_fks = {
        (tuple(fk["constrained_columns"]), fk["referred_table"], tuple(fk["referred_columns"]))
        for fk in inspector.get_foreign_keys(table_name, schema=SCHEMA)
    }
    model_fks = {
        (
            tuple(c.name for c in fk.columns),
            fk.referred_table.name,
            tuple(e.column.name for e in fk.elements),
        )
        for fk in model.foreign_key_constraints
    }
    assert db_fks == model_fks, f"{table_name}: foreign keys differ"
