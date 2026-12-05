"""Declarative base shared by all models.

- Every table lives in the PostgreSQL schema "lq".
- Python types map to the PostgreSQL types used in sql/01_lead_qualification_schema.sql
  (text, timestamptz, numeric, uuid ...), so model fields can be declared with plain hints.
- Helpers below keep repeated column definitions (ids, timestamps) short and identical.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    FetchedValue,
    Identity,
    MetaData,
    Numeric,
    Time,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, mapped_column

from app.db.types import EnumSafeText

SCHEMA = "lq"

# Consistent names for constraints created by future migrations
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "%(table_name)s_%(column_0_N_name)s_key",
    "ck": "%(table_name)s_%(constraint_name)s_check",
    "fk": "%(table_name)s_%(column_0_name)s_fkey",
    "pk": "%(table_name)s_pkey",
}


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA, naming_convention=NAMING_CONVENTION)

    type_annotation_map = {
        str: EnumSafeText(),  # text; stores enum values, not names
        datetime: DateTime(timezone=True),  # always timestamptz (stored in UTC)
        date: Date(),
        time: Time(),
        Decimal: Numeric(),
        uuid.UUID: Uuid(as_uuid=True),
    }

    def __repr__(self) -> str:
        pk = ", ".join(
            f"{c.key}={getattr(self, c.key, None)!r}" for c in self.__mapper__.primary_key
        )
        return f"<{type(self).__name__} {pk}>"


# ---------------------------------------------------------------------------
# Column helpers (use as: id: Mapped[int] = identity_pk())
# They return mapped_column(...) objects; a new column object is created on every call.
# ---------------------------------------------------------------------------
def identity_pk() -> Any:
    """bigint GENERATED ALWAYS AS IDENTITY primary key: the database assigns the id."""
    return mapped_column(BigInteger, Identity(always=True), primary_key=True)


def uuid_pk() -> Any:
    """uuid primary key with DEFAULT gen_random_uuid()."""
    return mapped_column(
        Uuid(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def created_at() -> Any:
    """timestamptz NOT NULL DEFAULT now()."""
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


def updated_at() -> Any:
    """timestamptz kept current by the database trigger lq.touch_updated_at()."""
    return mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        server_onupdate=FetchedValue(),
    )
