"""Shapes shared by all endpoints: paged lists, errors, money values."""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

T = TypeVar("T")

# Money and other decimals are returned as JSON numbers (e.g. 160000.0), not strings
Money = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]


class ApiModel(BaseModel):
    """Base for response models: can be built directly from database model objects."""

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Paging
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PageParams:
    """Validated paging input (?page=1&page_size=50)."""

    page: int
    page_size: int

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def page_count(total: int, page_size: int) -> int:
    """Number of pages needed for `total` items (0 when there are no items)."""
    return math.ceil(total / page_size) if total > 0 else 0


class Page(BaseModel, Generic[T]):  # noqa: UP046 - classic generics: proven with pydantic/FastAPI
    """Standard list response: one page of items plus totals."""

    items: list[T]
    total: int = Field(description="Number of items across all pages")
    page: int = Field(description="Current page (starts at 1)")
    page_size: int = Field(description="Items per page")
    pages: int = Field(description="Number of pages")

    @classmethod
    def create(cls, items: list[T], total: int, params: PageParams) -> Page[T]:
        return cls(
            items=items,
            total=total,
            page=params.page,
            page_size=params.page_size,
            pages=page_count(total, params.page_size),
        )


# ---------------------------------------------------------------------------
# Errors: every error response has this shape
# ---------------------------------------------------------------------------
class ErrorBody(BaseModel):
    code: str = Field(examples=["not_found"])
    message: str = Field(examples=["Programme 'XYZ' was not found."])
    details: Any | None = None
    request_id: str | None = Field(default=None, examples=["6f1c2e0b9d4a4c4e8a1f3b2d5c6e7f80"])


class ErrorResponse(BaseModel):
    error: ErrorBody


def error_payload(
    code: str, message: str, details: Any | None = None, request_id: str | None = None
) -> dict[str, Any]:
    """The JSON body for an error response."""
    return ErrorResponse(
        error=ErrorBody(code=code, message=message, details=details, request_id=request_id)
    ).model_dump(mode="json")
