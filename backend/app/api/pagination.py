"""paginate(): run a query one page at a time and return the standard Page response."""

from __future__ import annotations

from typing import TypeVar

from pydantic import BaseModel
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.api.schemas.common import Page, PageParams

S = TypeVar("S", bound=BaseModel)


def paginate(session: Session, stmt: Select, params: PageParams, schema: type[S]) -> Page[S]:  # noqa: UP047
    """Count all matching rows, fetch the requested page, convert rows to `schema`.

    `stmt` should have an ORDER BY, so pages are stable.
    """
    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = session.scalars(stmt.limit(params.page_size).offset(params.offset)).all()
    return Page[schema].create([schema.model_validate(row) for row in rows], total, params)
