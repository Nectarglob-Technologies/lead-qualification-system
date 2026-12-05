"""Catalogue requests and responses (Step 7): programmes, eligibility, intakes, offers, import.

OfferOut lives in schemas/programmes.py (it is part of the programme detail).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.api.schemas.common import ApiModel, Money
from app.api.schemas.programmes import OfferOut  # noqa: F401 - re-exported for the routes
from app.models.enums import ProgrammeLevel, ProgrammeMode, Qualification
from app.services.catalogue_service import (
    check_dates,
    check_fees,
    normalise_aliases,
    normalise_code,
    normalise_offer_code,
    tidy_list,
    tidy_text,
)

Fee = Annotated[Decimal, Field(ge=0, le=Decimal("9999999999.99"), decimal_places=2)]
ShortText = Annotated[str, Field(min_length=1, max_length=200)]
LongText = Annotated[str, Field(max_length=5000)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _strip_text(value):
    return tidy_text(value) if isinstance(value, str) else value


def _not_null(model: BaseModel, nullable: set[str]) -> None:
    empty = sorted(n for n in model.model_fields_set - nullable if getattr(model, n) is None)
    if empty:
        raise ValueError(f"these fields cannot be null: {', '.join(empty)}")


# ---------------------------------------------------------------------------
# Programmes
# ---------------------------------------------------------------------------
class _ProgrammeFields(_In):
    @field_validator(
        "name", "university", "description", "brochure_url", mode="before", check_fields=False
    )
    @classmethod
    def _text(cls, value):
        return _strip_text(value)

    @field_validator("brochure_url", check_fields=False)
    @classmethod
    def _url(cls, value):
        if value is not None and not value.lower().startswith(("http://", "https://")):
            raise ValueError("must be a web address starting with https://")
        return value

    @field_validator("aliases", check_fields=False)
    @classmethod
    def _aliases(cls, value):
        return value if value is None else normalise_aliases(value)

    @field_validator("specialisations", "accreditations", check_fields=False)
    @classmethod
    def _lists(cls, value, info):
        return value if value is None else tidy_list(value, info.field_name)


class ProgrammeCreateIn(_ProgrammeFields):
    code: str = Field(examples=["NVU-OMBA"], description="Letters, digits, dashes; never changes")
    name: ShortText
    university: str | None = Field(default=None, max_length=200)
    level: ProgrammeLevel | None = None
    mode: ProgrammeMode | None = None
    specialisations: list[str] = Field(default_factory=list)
    duration_months: int | None = Field(default=None, ge=1, le=120)
    total_fee_inr: Fee | None = None
    emi_from_inr: Fee | None = None
    aliases: list[str] = Field(
        default_factory=list, description="Names used in CRM leads", examples=[["online mba"]]
    )
    description: LongText | None = None
    accreditations: list[str] = Field(default_factory=list)
    brochure_url: str | None = Field(default=None, max_length=500)
    is_active: bool = True

    @field_validator("code", mode="before")
    @classmethod
    def _code(cls, value):
        return normalise_code(value)

    @model_validator(mode="after")
    def _fees(self):
        check_fees(self.total_fee_inr, self.emi_from_inr)
        return self

    def values(self) -> dict[str, Any]:
        data = self.model_dump(exclude={"code", "is_active"})
        for key in ("level", "mode"):
            data[key] = str(data[key]) if data[key] is not None else None
        return data


class ProgrammeUpdateIn(_ProgrammeFields):
    """Send only the fields to change. The code cannot change; use deactivate/activate."""

    name: ShortText | None = None
    university: str | None = Field(default=None, max_length=200)
    level: ProgrammeLevel | None = None
    mode: ProgrammeMode | None = None
    specialisations: list[str] | None = None
    duration_months: int | None = Field(default=None, ge=1, le=120)
    total_fee_inr: Fee | None = None
    emi_from_inr: Fee | None = None
    aliases: list[str] | None = None
    description: LongText | None = None
    accreditations: list[str] | None = None
    brochure_url: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _required(self):
        _not_null(
            self,
            nullable={
                "university",
                "level",
                "mode",
                "duration_months",
                "total_fee_inr",
                "emi_from_inr",
                "description",
                "brochure_url",
            },
        )
        return self

    def changes(self) -> dict[str, Any]:
        data = self.model_dump(exclude_unset=True)
        for key in ("level", "mode"):
            if data.get(key) is not None:
                data[key] = str(data[key])
        return data


class EligibilityIn(_In):
    """The whole rule: fields left out become empty."""

    min_qualification: Qualification | None = None
    min_graduation_pct: Decimal | None = Field(default=None, ge=0, le=100, decimal_places=2)
    min_work_experience_years: Decimal | None = Field(default=None, ge=0, le=50, decimal_places=1)
    min_age: int | None = Field(default=None, ge=10, le=100)
    other_rules: dict[str, Any] = Field(
        default_factory=dict,
        description='Extra conditions as a JSON object, e.g. {"stream": ["commerce"]}; '
        "their meaning is defined by the eligibility engine (Step 16)",
    )
    notes: LongText | None = None

    @field_validator("notes", mode="before")
    @classmethod
    def _notes(cls, value):
        return _strip_text(value)

    @field_validator("other_rules")
    @classmethod
    def _size(cls, value):
        if len(str(value)) > 5000:
            raise ValueError("other_rules is too large (5000 characters at most)")
        return value

    def values(self) -> dict[str, Any]:
        data = self.model_dump()
        if data["min_qualification"] is not None:
            data["min_qualification"] = str(data["min_qualification"])
        return data


class EligibilityOut(ApiModel):
    min_qualification: str | None
    min_graduation_pct: Money | None
    min_work_experience_years: Money | None
    min_age: int | None
    other_rules: dict[str, Any]
    notes: str | None


# ---------------------------------------------------------------------------
# Intakes
# ---------------------------------------------------------------------------
class _IntakeFields(_In):
    @field_validator("programme_code", mode="before", check_fields=False)
    @classmethod
    def _programme(cls, value):
        return None if value is None or str(value).strip() == "" else normalise_code(value)

    @field_validator("name", mode="before", check_fields=False)
    @classmethod
    def _name(cls, value):
        return _strip_text(value)


class IntakeCreateIn(_IntakeFields):
    programme_code: str | None = Field(default=None, description="Empty = all programmes")
    name: ShortText = Field(examples=["January 2027"])
    starts_on: date
    application_deadline: date | None = None
    is_open: bool = True

    @model_validator(mode="after")
    def _dates(self):
        check_dates(
            self.application_deadline,
            self.starts_on,
            "the application deadline must be on or before the start date",
        )
        return self


class IntakeUpdateIn(_IntakeFields):
    programme_code: str | None = None
    name: ShortText | None = None
    starts_on: date | None = None
    application_deadline: date | None = None
    is_open: bool | None = None

    @model_validator(mode="after")
    def _required(self):
        _not_null(self, nullable={"programme_code", "application_deadline"})
        return self

    def changes(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)


class IntakeOut(ApiModel):
    id: int
    programme_code: str | None
    name: str
    starts_on: date
    application_deadline: date | None
    is_open: bool


# ---------------------------------------------------------------------------
# Offers
# ---------------------------------------------------------------------------
class _OfferFields(_In):
    @field_validator("programme_code", mode="before", check_fields=False)
    @classmethod
    def _programme(cls, value):
        return None if value is None or str(value).strip() == "" else normalise_code(value)

    @field_validator("title", "description", "terms", mode="before", check_fields=False)
    @classmethod
    def _text(cls, value):
        return _strip_text(value)


class OfferCreateIn(_OfferFields):
    code: str = Field(examples=["early_bird_jan27"], description="Unique; never changes")
    programme_code: str | None = Field(default=None, description="Empty = all programmes")
    title: ShortText = Field(examples=["Early-bird scholarship up to Rs 15,000"])
    description: LongText | None = None
    terms: LongText | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    is_active: bool = True

    @field_validator("code", mode="before")
    @classmethod
    def _code(cls, value):
        return normalise_offer_code(value)

    @model_validator(mode="after")
    def _dates(self):
        check_dates(self.valid_from, self.valid_to, "the offer must end on or after it starts")
        return self

    def values(self) -> dict[str, Any]:
        return self.model_dump(exclude={"code"})


class OfferUpdateIn(_OfferFields):
    programme_code: str | None = None
    title: ShortText | None = None
    description: LongText | None = None
    terms: LongText | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def _required(self):
        _not_null(
            self, nullable={"programme_code", "description", "terms", "valid_from", "valid_to"}
        )
        return self

    def changes(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True)


# ---------------------------------------------------------------------------
# CSV import report
# ---------------------------------------------------------------------------
class ProgrammeImportRowOut(BaseModel):
    line: int = Field(description="Line number in the file (the header is line 1)")
    code: str | None
    outcome: str = Field(description="created, updated, unchanged or error")
    changes: list[str]
    errors: list[str]


class ProgrammeImportReportOut(BaseModel):
    dry_run: bool
    saved: bool = Field(description="True only when the changes were saved")
    total_rows: int
    created: int
    updated: int
    unchanged: int
    errors: int
    warnings: list[str]
    rows: list[ProgrammeImportRowOut]
