"""Column types that SQLAlchemy does not provide out of the box."""

from __future__ import annotations

from enum import Enum

from sqlalchemy.types import Text, TypeDecorator, UserDefinedType


class EnumSafeText(TypeDecorator):
    """Text column that stores an enum member's value ("qualified"), never its name.

    All plain str model fields use this type, so LeadStatus.QUALIFIED and "qualified" are
    stored identically whichever database driver is used.
    """

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if isinstance(value, Enum):
            return value.value
        return value


class CIText(UserDefinedType):
    """PostgreSQL citext (case-insensitive text, from the citext extension).

    Values are ordinary Python strings; comparisons in the database ignore case,
    so "Rahul@Example.com" and "rahul@example.com" are the same email.
    """

    cache_ok = True

    def get_col_spec(self, **kw) -> str:
        return "CITEXT"
