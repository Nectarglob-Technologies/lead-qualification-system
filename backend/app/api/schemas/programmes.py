"""Programme responses: which fields the API returns."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import Field

from app.api.schemas.common import ApiModel, Money


class ProgrammeSummary(ApiModel):
    """One row in the programme list."""

    code: str
    name: str
    university: str | None
    level: str | None
    mode: str | None
    specialisations: list[str]
    duration_months: int | None
    total_fee_inr: Money | None
    emi_from_inr: Money | None
    accreditations: list[str]
    is_active: bool


class EligibilityRuleOut(ApiModel):
    min_qualification: str | None
    min_graduation_pct: Money | None
    min_work_experience_years: Money | None
    min_age: int | None
    other_rules: dict[str, Any] = Field(default_factory=dict)
    notes: str | None


class IntakeOut(ApiModel):
    id: int
    name: str
    starts_on: date
    application_deadline: date | None
    is_open: bool


class OfferOut(ApiModel):
    id: int
    code: str
    programme_code: str | None
    title: str
    description: str | None
    terms: str | None
    valid_from: date | None
    valid_to: date | None
    is_active: bool


class ProgrammeDetail(ProgrammeSummary):
    """A single programme with its eligibility rule and intakes."""

    description: str | None
    brochure_url: str | None
    aliases: list[str]
    eligibility_rule: EligibilityRuleOut | None
    intakes: list[IntakeOut]
    current_offers: list[OfferOut] = Field(
        default_factory=list,
        description="Offers valid today for this programme, including all-programme offers",
    )
