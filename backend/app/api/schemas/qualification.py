"""Qualification setup requests and responses (Step 8)."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.api.schemas.common import ApiModel, Money
from app.models.enums import Dimension, QuestionChannel, ValueType
from app.services.qualification_service import (
    normalise_code,
    normalise_language,
    normalise_option_code,
    normalise_parameter_code,
    normalise_quick_replies,
)

Points = Annotated[Decimal, Field(ge=0, le=100, decimal_places=2)]
Label = Annotated[str, Field(min_length=1, max_length=200)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _tidy(value):
    if isinstance(value, str):
        text = " ".join(value.split())
        return text or None
    return value


def _not_null(model: BaseModel, nullable: set[str]) -> None:
    empty = sorted(n for n in model.model_fields_set - nullable if getattr(model, n) is None)
    if empty:
        raise ValueError(f"these fields cannot be null: {', '.join(empty)}")


def _dump(model: BaseModel, **kwargs) -> dict[str, Any]:
    """model_dump with enum members turned into their text values."""
    data = model.model_dump(**kwargs)
    return {k: (str(v) if hasattr(v, "value") else v) for k, v in data.items()}


# --- data points --------------------------------------------------------------------------
class _DataPointFields(_In):
    @field_validator("label", "extraction_hint", mode="before", check_fields=False)
    @classmethod
    def _text(cls, value):
        return _tidy(value)

    @field_validator("parameter_code", mode="before", check_fields=False)
    @classmethod
    def _param(cls, value):
        return normalise_parameter_code(value)


class DataPointCreateIn(_DataPointFields):
    code: str = Field(examples=["fee_fit"], description="Lowercase name; never changes")
    label: Label
    dimension: Dimension
    parameter_code: str | None = Field(default=None, examples=["B1"])
    value_type: ValueType
    max_points: Points = Decimal(0)
    is_required: bool = False
    extraction_hint: str | None = Field(default=None, max_length=1000)
    sort_order: int = Field(default=100, ge=0, le=10000)
    is_active: bool = True

    @field_validator("code", mode="before")
    @classmethod
    def _code(cls, value):
        return normalise_code(value)

    def values(self) -> dict[str, Any]:
        return _dump(self, exclude={"code"})


class DataPointUpdateIn(_DataPointFields):
    label: Label | None = None
    dimension: Dimension | None = None
    parameter_code: str | None = None
    value_type: ValueType | None = None
    max_points: Points | None = None
    is_required: bool | None = None
    extraction_hint: str | None = Field(default=None, max_length=1000)
    sort_order: int | None = Field(default=None, ge=0, le=10000)
    is_active: bool | None = None

    @model_validator(mode="after")
    def _required(self):
        _not_null(self, {"parameter_code", "extraction_hint"})
        return self

    def changes(self) -> dict[str, Any]:
        return _dump(self, exclude_unset=True)


class AnswerOptionOut(ApiModel):
    id: int
    code: str
    label: str
    points: Money
    is_disqualifier: bool
    sort_order: int
    is_active: bool


class QuestionOut(ApiModel):
    id: int
    language: str
    channel: str
    question_text: str
    quick_replies: list[Any]
    is_active: bool


class DataPointOut(ApiModel):
    id: int
    code: str
    label: str
    dimension: str
    parameter_code: str | None
    value_type: str
    max_points: Money
    is_required: bool
    extraction_hint: str | None
    sort_order: int
    is_active: bool
    answer_options: list[AnswerOptionOut]
    questions: list[QuestionOut]


# --- answer options -----------------------------------------------------------------------
class AnswerOptionCreateIn(_In):
    code: str = Field(examples=["emi"], description="Lowercase name; never changes")
    label: Label
    points: Points = Decimal(0)
    is_disqualifier: bool = False
    sort_order: int = Field(default=100, ge=0, le=10000)
    is_active: bool = True

    @field_validator("code", mode="before")
    @classmethod
    def _code(cls, value):
        return normalise_option_code(value)

    @field_validator("label", mode="before")
    @classmethod
    def _label(cls, value):
        return _tidy(value)

    def values(self) -> dict[str, Any]:
        return self.model_dump(exclude={"code"})


class AnswerOptionUpdateIn(_In):
    label: Label | None = None
    points: Points | None = None
    is_disqualifier: bool | None = None
    sort_order: int | None = Field(default=None, ge=0, le=10000)
    is_active: bool | None = None

    @field_validator("label", mode="before")
    @classmethod
    def _label(cls, value):
        return _tidy(value)

    @model_validator(mode="after")
    def _required(self):
        _not_null(self, set())
        return self

    def changes(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)


# --- questions ----------------------------------------------------------------------------
class _QuestionFields(_In):
    @field_validator("language", mode="before", check_fields=False)
    @classmethod
    def _language(cls, value):
        return value if value is None else normalise_language(value)

    @field_validator("question_text", mode="before", check_fields=False)
    @classmethod
    def _text(cls, value):
        return value.strip() or None if isinstance(value, str) else value

    @field_validator("quick_replies", check_fields=False)
    @classmethod
    def _replies(cls, value):
        return value if value is None else normalise_quick_replies(value)


class QuestionCreateIn(_QuestionFields):
    language: str = Field(default="en", examples=["hi"], description="en, hi, mr ... or hinglish")
    channel: QuestionChannel = QuestionChannel.ANY
    question_text: str = Field(min_length=1, max_length=1000)
    quick_replies: list[str] = Field(default_factory=list, examples=[["Khud", "Family ke saath"]])
    is_active: bool = True

    def values(self) -> dict[str, Any]:
        return _dump(self)


class QuestionUpdateIn(_QuestionFields):
    language: str | None = None
    channel: QuestionChannel | None = None
    question_text: str | None = Field(default=None, min_length=1, max_length=1000)
    quick_replies: list[str] | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def _required(self):
        _not_null(self, set())
        return self

    def changes(self) -> dict[str, Any]:
        return _dump(self, exclude_unset=True)


# --- per-programme differences ------------------------------------------------------------
class ProgrammeDataPointIn(_In):
    is_required: bool | None = Field(default=None, description="Empty = use the data point's own")
    max_points_override: Points | None = Field(default=None, description="Empty = use the default")
    is_excluded: bool = Field(default=False, description="Do not ask this for the programme")


class ProgrammeDataPointOut(ApiModel):
    programme_code: str
    data_point_id: int
    is_required: bool | None
    max_points_override: Money | None
    is_excluded: bool


class EffectiveDataPointOut(BaseModel):
    data_point_id: int
    code: str
    label: str
    dimension: str
    is_active: bool
    is_required: bool
    max_points: Money
    is_excluded: bool
    has_override: bool


class SetupCheckOut(BaseModel):
    ok: bool = Field(description="True when nothing blocks activating a scoring version")
    programme_code: str | None
    dimension_totals: dict[str, Money] = Field(description="Should each be 100")
    problems: list[str]
    warnings: list[str]
