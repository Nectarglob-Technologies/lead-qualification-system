"""Eligibility: requests and responses (Step 16)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.api.schemas.common import ApiModel

Qualification = Literal["10th", "12th", "diploma", "graduate", "postgraduate"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProfileIn(_In):
    """Typed-in answers for a "what if" check."""

    qualification: Qualification | None = Field(default=None, examples=["graduate"])
    graduation_pct: float | None = Field(default=None, ge=0, le=100, examples=[64])
    work_experience_years: float | None = Field(default=None, ge=0, le=60, examples=[4])
    age: int | None = Field(default=None, ge=10, le=100)
    final_year: bool = Field(default=False, description="still studying for the next level")
    reserved_category: bool | None = None


class CheckIn(_In):
    programme_code: str | None = Field(
        default=None, description="default: the lead's programme; none = all programmes"
    )
    all_programmes: bool = Field(default=False, description="also check every active programme")


class WhatIfIn(_In):
    profile: ProfileIn
    programme_code: str | None = None


class ReviewIn(_In):
    programme_code: str = Field(examples=["NVU-OMBA"])
    status: Literal["eligible", "not_eligible"]
    note: str = Field(min_length=3, max_length=1000, examples=["CGPA 7.8 = 74% (NVU formula)"])


class RecheckIn(_In):
    programme_code: str = Field(examples=["NVU-OMBA"])


class CheckOut(BaseModel):
    rule: str
    outcome: str = Field(description="pass, fail, review, missing or unverified")
    required: Any = None
    actual: Any = None
    note: str


class DecisionOut(BaseModel):
    programme_code: str
    programme_name: str
    university: str | None
    status: str = Field(description="eligible, not_eligible, needs_review or incomplete")
    summary: str
    checks: list[CheckOut]
    missing: list[str] = Field(description="questions still to ask (data point codes)")
    unverified: list[str] = Field(description="checked with the documents at admission")
    counsellor_decision: str | None = Field(
        default=None, description="a person's decision, kept instead of the engine's status"
    )


class ProfileOut(BaseModel):
    qualification: str | None
    graduation_pct: float | None
    work_experience_years: float | None
    age: int | None
    final_year: bool
    unconfirmed: list[str] = Field(description="answers from CRM notes, not yet confirmed")


class LeadEligibilityOut(BaseModel):
    lead_id: uuid.UUID
    outcome: str = Field(
        description="eligible, rerouted, needs_review, incomplete, not_eligible or no_programme"
    )
    route_to: str | None = Field(description="programme to talk about (not changed on the lead)")
    profile: ProfileOut
    enquired: DecisionOut | None
    alternatives: list[DecisionOut]
    checked: list[DecisionOut] = []
    saved: int = Field(description="results stored by this check")


class WhatIfOut(BaseModel):
    decisions: list[DecisionOut]
    alternatives: list[DecisionOut]


class EligibilityResultOut(ApiModel):
    id: int
    programme_code: str
    status: str
    checked_by: str
    reasons: list[Any]
    checked_at: datetime


class RecheckOut(BaseModel):
    programme: str
    leads: int
    changed: int
    by_status: dict[str, int]
