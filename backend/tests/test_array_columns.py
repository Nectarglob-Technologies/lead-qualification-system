"""Array columns use the PostgreSQL ARRAY type, so array filters (@>, ANY) work (no database).

Regression test: with SQLAlchemy's generic ARRAY, `column.contains([...])` raises
NotImplementedError at query time (found in Step 6 with GET /api/v1/staff?language=hi).
"""

from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")
pytest.importorskip("pgvector")

from sqlalchemy import ARRAY as GenericARRAY  # noqa: E402
from sqlalchemy.dialects import postgresql  # noqa: E402

import app.models  # noqa: E402,F401
from app.db.base import Base  # noqa: E402
from app.services.staff_service import staff_query  # noqa: E402


def array_columns() -> dict[str, object]:
    return {
        f"{table.name}.{column.name}": column.type
        for table in Base.metadata.tables.values()
        for column in table.columns
        if isinstance(column.type, GenericARRAY)
    }


def test_every_array_column_is_the_postgresql_type():
    columns = array_columns()
    assert {"staff_user.languages", "staff_user.programme_codes"} <= set(columns)
    wrong = sorted(name for name, kind in columns.items() if not isinstance(kind, postgresql.ARRAY))
    assert wrong == [], f"use sqlalchemy.dialects.postgresql.ARRAY for: {wrong}"


def render(stmt) -> tuple[str, list]:
    """PostgreSQL SQL text and the values that would be sent with it."""
    compiled = stmt.compile(dialect=postgresql.dialect())
    return str(compiled), list(compiled.params.values())


def test_language_filter_renders_as_array_contains():
    sql, values = render(staff_query(language=" HI "))
    assert "staff_user.languages @>" in sql
    assert ["hi"] in values


def test_programme_filter_includes_staff_who_handle_all_programmes():
    sql, values = render(staff_query(programme="NVU-OMBA"))
    assert "staff_user.programme_codes @>" in sql
    assert ["NVU-OMBA"] in values
    assert "cardinality(" in sql


def test_all_filters_together_render():
    sql, values = render(
        staff_query(
            role="counsellor", active=True, available=True, language="mr", programme="X", q="pri"
        )
    )
    for part in ("is_active IS true", "is_available IS true", "ILIKE", "@>"):
        assert part in sql
    assert "counsellor" in values and ["mr"] in values and "%pri%" in values
